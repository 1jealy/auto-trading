"""하루·주 단위 모의 전략(#12·#13·#14)과 대조군. 규칙은 docs/experiments.md 에 등록한 그대로.

저장해 두는 상태가 없다. 시작일 이후 시세에 백테스트 엔진(run_backtest)을 그대로 돌려 **매번 다시 계산**하므로
컴퓨터가 꺼져 있던 날도 빠지지 않고, 체결은 엔진 규칙대로 결정 다음 봉 시가다.
아직 끝나지 않은 오늘 봉은 표의 마지막 줄로 들어가는데, 엔진은 마지막 줄에서 결정을 내리지 않으므로 평가에만 쓰인다.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import pandas as pd

from autotrade.config import CostModel
from autotrade.data import Prices
from autotrade.engine import BacktestResult, run_backtest
from autotrade.strategies.base import Strategy
from autotrade.strategies.buy_and_hold import BuyAndHold

CAPITAL = 10_000_000
ETF_COSTS = CostModel(commission=0.00015, sell_tax=0.0, slippage=0.0005)
COIN_COSTS = CostModel(commission=0.0005, sell_tax=0.0, slippage=0.0010)  # 한쪽 0.15%

ETF_NAMES = {"069500": "한국주식", "143850": "미국주식", "148070": "국고채10년", "138230": "달러", "411060": "금",
             "153130": "단기채권"}
ETF5 = ["069500", "143850", "148070", "138230", "411060"]
ETF4 = ["069500", "143850", "148070", "138230"]
ETF_STOCKS = ["069500", "143850"]
ETF_SAFE = "153130"
COINS4 = ["KRW-BTC", "KRW-ETH", "KRW-XRP", "KRW-SOL"]
BTC, USDT = "KRW-BTC", "KRW-USDT"
TETHER, FX = "_tether", "_fx"  # #34: 테더 김프와 그날 쓸 수 있는 환율
FUNDING, KIMCHI = "_funding", "_kimchi"  # #13 보조 자료를 가격 표의 열로 넘긴다(전략이 따로 자료를 읽지 않도록)

START_COIN = pd.Timestamp("2026-11-15")  # 이 날짜(UTC) 캔들 마감 결정부터
START_ETF = pd.Timestamp("2026-11-20")  # #12 첫 결정(금요일 마감). 대조군도 같은 날 결정 → 같은 날(11-23) 시가 체결


class StartAt(Strategy):
    """start 이전에는 현금. 그 뒤로는 안쪽 전략 그대로."""

    def __init__(self, inner: Strategy, start: pd.Timestamp) -> None:
        self.inner, self.start = inner, pd.Timestamp(start)
        self.name = inner.name

    def target_weights(self, history: Prices) -> pd.Series:
        if history.dates[-1] < self.start:
            return pd.Series(dtype=float)
        return self.inner.target_weights(history)


class InverseVolTrend(Strategy):
    """#12: 흔들림의 역수로 비중, 주식만 120일 평균 아래면 피난처로."""

    name = "inverse_vol_trend"

    def __init__(self, assets: Sequence[str] = ETF5, stocks: Sequence[str] = ETF_STOCKS, safe: str = ETF_SAFE,
                 vol_window: int = 60, ma_window: int = 120) -> None:
        self.assets, self.stocks, self.safe = list(assets), set(stocks), safe
        self.vol_window, self.ma_window = vol_window, ma_window

    def table(self, history: Prices) -> list[dict] | None:
        """자산별 흔들림·기본 비중·추세. 자료가 모자란 자산이 있으면 None."""
        rows = []
        for a in self.assets:
            c = history.close[a].dropna()
            if len(c) < max(self.ma_window, self.vol_window + 1):
                return None
            sd = float(c.pct_change().iloc[-self.vol_window:].std())
            if not sd > 0:
                return None
            ma = float(c.iloc[-self.ma_window:].mean())
            rows.append({"ticker": a, "vol": sd, "close": float(c.iloc[-1]), "ma": ma,
                         "above": bool(c.iloc[-1] >= ma), "is_stock": a in self.stocks})
        total = sum(1 / r["vol"] for r in rows)
        for r in rows:
            r["base"] = (1 / r["vol"]) / total
            r["hold"] = not (r["is_stock"] and not r["above"])
        return rows

    def target_weights(self, history: Prices) -> pd.Series:
        rows = self.table(history)
        if rows is None:
            return pd.Series({self.safe: 1.0})
        w: dict[str, float] = {}
        for r in rows:
            key = r["ticker"] if r["hold"] else self.safe
            w[key] = w.get(key, 0.0) + r["base"]
        return pd.Series(w, dtype=float)


class WeeklySharpeRotation(Strategy):
    """#14: 21일 수익률 ÷ 21일 흔들림 상위 2개(수익률이 플러스인 것만)에 50%씩."""

    name = "weekly_sharpe_rotation"

    def __init__(self, coins: Sequence[str] = COINS4, window: int = 21, top: int = 2) -> None:
        self.coins, self.window, self.top = list(coins), window, top

    def table(self, history: Prices) -> list[dict]:
        rows = []
        for coin in self.coins:
            c = history.close[coin].dropna()
            if len(c) < self.window + 1:
                continue
            ret = float(c.iloc[-1] / c.iloc[-1 - self.window] - 1)
            sd = float(c.pct_change().iloc[-self.window:].std())
            if sd > 0:
                rows.append({"ticker": coin, "ret": ret, "vol": sd, "score": ret / sd})
        rows.sort(key=lambda r: r["score"], reverse=True)
        picked = [r["ticker"] for r in rows if r["ret"] > 0][: self.top]
        for r in rows:
            r["pick"] = r["ticker"] in picked
        return rows

    def target_weights(self, history: Prices) -> pd.Series:
        return pd.Series({r["ticker"]: 1.0 / self.top for r in self.table(history) if r["pick"]}, dtype=float)


class FundingKimchi(Strategy):
    """#13: 펀딩비·김치 프리미엄이 과열이 아니고 20일 평균 위일 때만 비트코인 보유.

    들고 있는지에 따라 조건이 달라서, start 부터 하루씩 규칙을 따라가며 지금 상태를 구한다(넘겨받은 history 만 사용).
    """

    name = "funding_kimchi"
    BUY_FUNDING, SELL_FUNDING = 0.0003, 0.0006
    BUY_PCT, SELL_PCT = 0.80, 0.95
    MA, BUFFER, LOOKBACK = 20, 0.985, 90

    def __init__(self, start: pd.Timestamp, asset: str = BTC) -> None:
        self.start, self.asset = pd.Timestamp(start), asset

    def frame(self, history: Prices) -> pd.DataFrame:
        c = history.close[self.asset]
        k = history.close[KIMCHI]
        prev = k.shift(1).rolling(self.LOOKBACK, min_periods=self.LOOKBACK)  # 오늘을 뺀 직전 90일
        return pd.DataFrame({"close": c, "funding": history.close[FUNDING], "kimchi": k,
                             "ma": c.rolling(self.MA, min_periods=self.MA).mean(),
                             "k_buy": prev.quantile(self.BUY_PCT), "k_sell": prev.quantile(self.SELL_PCT)})

    def walk(self, history: Prices) -> tuple[bool, dict | None]:
        """(지금 보유 여부, 마지막 날의 조건 표)."""
        df = self.frame(history)
        holding, last = False, None
        for row in df.loc[self.start:].itertuples():
            complete = not any(pd.isna(v) for v in row[1:])
            if complete:
                sell = {"funding": row.funding > self.SELL_FUNDING, "kimchi": row.kimchi > row.k_sell,
                        "trend": row.close < row.ma * self.BUFFER}
                buy = {"funding": row.funding <= self.BUY_FUNDING, "kimchi": row.kimchi <= row.k_buy,
                       "trend": row.close > row.ma}
                if holding and any(sell.values()):
                    holding = False
                elif not holding and all(buy.values()):
                    holding = True
            else:
                sell = buy = None
            last = {"date": row.Index, "complete": complete, "buy": buy, "sell": sell, "holding": holding,
                    **{f: (None if pd.isna(getattr(row, f)) else float(getattr(row, f)))
                       for f in ("close", "funding", "kimchi", "ma", "k_buy", "k_sell")}}
        return holding, last

    def target_weights(self, history: Prices) -> pd.Series:
        holding, _ = self.walk(history)
        return pd.Series({self.asset: 1.0} if holding else {}, dtype=float)


# ── #29 ~ #33 (2026-12-22 등록, 앞으로의 데이터로 먼저 시험) ──
START_NEW = pd.Timestamp("2026-12-23")
COINS10 = ["KRW-BTC", "KRW-XRP", "KRW-ETH", "KRW-O", "KRW-SOL", "KRW-NEAR", "KRW-MMT", "KRW-ONDO", "KRW-ENA", "KRW-CFG"]
OVR = "_ovr_"  # #33 사람 판단을 가격 표의 열로 넘긴다: 1 = 고정, -1 = 금지, 0 = 규칙대로


def prev_quantile(s: pd.Series, q: float, n: int = 90) -> pd.Series:
    """그날을 뺀 직전 n일 값의 q 분위."""
    return s.shift(1).rolling(n, min_periods=n).quantile(q)


def _num(v) -> float | None:
    return None if v is None or pd.isna(v) else float(v)


class FundingDip(Strategy):
    """#29: 펀딩 평균이 직전 90일 하위 10% 이하인 날 사고, 마지막 신호 뒤 3일 지나면 판다."""

    name = "funding_dip"
    Q, HOLD = 0.10, 3

    def __init__(self, start: pd.Timestamp = START_NEW, asset: str = BTC) -> None:
        self.start, self.asset = pd.Timestamp(start), asset

    def walk(self, history: Prices) -> tuple[bool, dict | None]:
        f = history.close[FUNDING]
        line = prev_quantile(f, self.Q)
        holding, left, last = False, 0, None
        for d in f.loc[self.start:].index:
            sig = pd.notna(f[d]) and pd.notna(line[d]) and f[d] <= line[d]
            if sig:
                holding, left = True, self.HOLD
            elif holding:
                left -= 1
                holding = left > 0
            last = {"date": d, "signal": bool(sig), "holding": holding, "left": left if holding else 0,
                    "funding": _num(f[d]), "line": _num(line[d])}
        return holding, last

    def target_weights(self, history: Prices) -> pd.Series:
        return pd.Series({self.asset: 1.0} if self.walk(history)[0] else {}, dtype=float)


class KimchiDip(Strategy):
    """#30: 김프가 직전 90일 하위 10% 이하면 사고, 가운데 값 이상으로 돌아오거나 7일 지나면 판다."""

    name = "kimchi_dip"
    Q, DAYS = 0.10, 7

    def __init__(self, start: pd.Timestamp = START_NEW, asset: str = BTC) -> None:
        self.start, self.asset = pd.Timestamp(start), asset

    def walk(self, history: Prices) -> tuple[bool, dict | None]:
        k = history.close[KIMCHI]
        low, mid = prev_quantile(k, self.Q), prev_quantile(k, 0.5)
        holding, since, last = False, None, None
        for d in k.loc[self.start:].index:
            ok = pd.notna(k[d]) and pd.notna(low[d]) and pd.notna(mid[d])
            if ok and holding and (k[d] >= mid[d] or (d - since).days >= self.DAYS):
                holding, since = False, None
            elif ok and not holding and k[d] <= low[d]:
                holding, since = True, d
            last = {"date": d, "holding": holding, "since": since, "kimchi": _num(k[d]), "low": _num(low[d]),
                    "mid": _num(mid[d])}
        return holding, last

    def target_weights(self, history: Prices) -> pd.Series:
        return pd.Series({self.asset: 1.0} if self.walk(history)[0] else {}, dtype=float)


class TrendBasket(Strategy):
    """#31·#33: 10칸 10%씩, 코인마다 60일선 ±2% 띠, 비트코인이 60일선 아래면 알트도 안 듦. use_overrides=True 면 #33."""

    name = "trend_basket"
    MA, BAND = 60, 0.02

    def __init__(self, start: pd.Timestamp = START_NEW, coins: Sequence[str] = COINS10, btc: str = BTC,
                 use_overrides: bool = False) -> None:
        self.start, self.coins, self.btc, self.use_overrides = pd.Timestamp(start), list(coins), btc, use_overrides

    def walk(self, history: Prices) -> tuple[dict[str, bool], list[dict]]:
        c = history.close
        ma = c[self.coins].rolling(self.MA, min_periods=self.MA).mean()
        rule = {x: False for x in self.coins}
        final = dict(rule)
        rows: list[dict] = []
        for d in c.loc[self.start:].index:
            b, bm = c.at[d, self.btc], ma.at[d, self.btc]
            btc_in = pd.notna(b) and pd.notna(bm) and b > bm
            btc_out = not (pd.notna(b) and pd.notna(bm)) or b < bm * (1 - self.BAND)
            rows = []
            for x in self.coins:
                p, m = c.at[d, x], ma.at[d, x]
                if pd.isna(p) or pd.isna(m):
                    rule[x] = False
                elif rule[x] and (p < m * (1 - self.BAND) or btc_out):
                    rule[x] = False
                elif not rule[x] and btc_in and p > m * (1 + self.BAND):
                    rule[x] = True
                ovr = 0
                if self.use_overrides and f"{OVR}{x}" in c.columns and pd.notna(c.at[d, f"{OVR}{x}"]):
                    ovr = int(c.at[d, f"{OVR}{x}"])
                final[x] = True if ovr == 1 else False if ovr == -1 else rule[x]
                rows.append({"ticker": x, "close": _num(p), "ma": _num(m), "rule": rule[x], "override": ovr, "hold": final[x]})
            rows.append({"ticker": "_btc", "btc_in": bool(btc_in), "btc_out": bool(btc_out), "date": d})
        return final, rows

    def target_weights(self, history: Prices) -> pd.Series:
        final, _ = self.walk(history)
        return pd.Series({x: 1.0 / len(self.coins) for x, h in final.items() if h}, dtype=float)


class VolTargetTrend(Strategy):
    """#32: 비트코인 60일선 ±2% 띠 위면 보유, 비중 = min(1, 연 50% ÷ 최근 20일 흔들림)."""

    name = "vol_target_trend"
    MA, BAND, TARGET, VOL_N = 60, 0.02, 0.50, 20

    def __init__(self, start: pd.Timestamp = START_NEW, asset: str = BTC) -> None:
        self.start, self.asset = pd.Timestamp(start), asset

    def walk(self, history: Prices) -> tuple[float, dict | None]:
        c = history.close[self.asset]
        ma = c.rolling(self.MA, min_periods=self.MA).mean()
        vol = c.pct_change().rolling(self.VOL_N, min_periods=self.VOL_N).std() * (365 ** 0.5)
        holding, last = False, None
        for d in c.loc[self.start:].index:
            if pd.notna(c[d]) and pd.notna(ma[d]):
                if holding and c[d] < ma[d] * (1 - self.BAND):
                    holding = False
                elif not holding and c[d] > ma[d] * (1 + self.BAND):
                    holding = True
            w = min(1.0, self.TARGET / vol[d]) if holding and pd.notna(vol[d]) and vol[d] > 0 else 0.0
            last = {"date": d, "holding": holding, "weight": w, "close": _num(c[d]), "ma": _num(ma[d]), "vol": _num(vol[d])}
        return (last or {}).get("weight", 0.0), last

    def target_weights(self, history: Prices) -> pd.Series:
        w, _ = self.walk(history)
        return pd.Series({self.asset: w} if w > 0 else {}, dtype=float)


class TetherPark(Strategy):
    """#34: 테더 김프가 직전 90일 하위 10% 이하이면서 가운데 값보다 0.6%p 넘게 싸면 테더를 사고, 가운데 값 이상이면 원화로."""

    name = "tether_park"
    Q, GAP = 0.10, 0.006

    def __init__(self, start: pd.Timestamp = START_NEW, asset: str = USDT) -> None:
        self.start, self.asset = pd.Timestamp(start), asset

    def walk(self, history: Prices) -> tuple[bool, dict | None]:
        k = history.close[TETHER]
        low, mid = prev_quantile(k, self.Q), prev_quantile(k, 0.5)
        holding, since, last = False, None, None
        for d in k.loc[self.start:].index:
            if pd.notna(k[d]) and pd.notna(mid[d]):
                if holding and k[d] >= mid[d]:
                    holding, since = False, None
                elif not holding and k[d] <= low[d] and k[d] < mid[d] - self.GAP:
                    holding, since = True, d
            last = {"date": d, "holding": holding, "since": since, "premium": _num(k[d]), "low": _num(low[d]),
                    "mid": _num(mid[d]), "gap_line": _num(mid[d] - self.GAP)}
        return holding, last

    def target_weights(self, history: Prices) -> pd.Series:
        return pd.Series({self.asset: 1.0} if self.walk(history)[0] else {}, dtype=float)


# ── #38 (한 번뿐인 사건): 정한 날 똑같이 나눠 사서 정한 날수 뒤 전부 판다 ──
START_EXEMPT = pd.Timestamp("2027-01-04")  # 새 상장규정 시행 뒤 첫 거래일. 시행이 늦어지면 여기만 바꾼다(목록은 그대로)
EXEMPT_HOLD = 40
EXEMPT_FILE = Path(__file__).with_name("exempt38.csv")
KQ150 = "229200"
SMALL_COSTS = CostModel(commission=0.00015, sell_tax=0.0020, slippage=0.0050)  # 거래가 적은 작은 회사


def exempt_list(group: str) -> dict[str, str]:
    """등록할 때 고정한 회사 목록 {종목코드: 이름}. group: 'exempt'(면제) | 'other'(면제 안 됨)."""
    t = pd.read_csv(EXEMPT_FILE, dtype={"code": str})
    return dict(t[t["group"] == group].set_index("code")["name"])


def once_dates(dates: pd.DatetimeIndex, start: pd.Timestamp, hold: int) -> list[pd.Timestamp]:
    """[사기로 정하는 날, 팔기로 정하는 날]. 다음 날 시가에 체결되므로 hold 거래일 동안 들게 된다. 아직 안 온 날은 뺀다."""
    i = int(dates.searchsorted(pd.Timestamp(start)))
    return [dates[j] for j in (i, i + hold) if j < len(dates)]


class EqualOnce(Strategy):
    """들고 있지 않은 첫 결정에서 똑같이 나눠 사고, 그다음 결정에서 모두 판다(결정일은 once_dates)."""

    name = "equal_once"

    def __init__(self, start: pd.Timestamp = START_EXEMPT, hold: int = EXEMPT_HOLD) -> None:
        self.start, self.hold = pd.Timestamp(start), hold

    def target_weights(self, history: Prices) -> pd.Series:
        if once_dates(history.dates, self.start, self.hold) != [history.dates[-1]]:  # 사는 날이 아니면(= 파는 날) 현금
            return pd.Series(dtype=float)
        return pd.Series(1.0 / len(history.tickers), index=history.tickers)


class HoldFromStart(Strategy):
    """대조군: start 에 똑같이 나눠 사서 그냥 보유(다시 맞추지 않음 = 시작 뒤 가격 변화만큼 비중이 변한 상태를 목표로)."""

    name = "hold_from_start"

    def __init__(self, start: pd.Timestamp = START_NEW) -> None:
        self.start = pd.Timestamp(start)

    def target_weights(self, history: Prices) -> pd.Series:
        c = history.close
        base = c.loc[self.start:].iloc[0] if len(c.loc[self.start:]) else c.iloc[-1]
        rel = (c.iloc[-1] / base).dropna()
        rel = rel[[t for t in rel.index if not str(t).startswith("_")]]
        return rel / rel.sum() if len(rel) else pd.Series(dtype=float)


def with_overrides(prices: Prices, events: list[tuple[float, str, int]], coins: Sequence[str] = COINS10) -> Prices:
    """#33: 사람 판단 [(누른 시각 epoch, 코인, 1/−1/0)] → 날짜 D 에는 D 캔들이 끝나는 시각 전에 누른 마지막 값."""
    close, open_ = prices.close.copy(), prices.open.copy()
    ends = [(d + pd.Timedelta(days=1)).timestamp() for d in close.index]
    for x in coins:
        ev = sorted((t, a) for t, c, a in events if c == x)
        col, j, cur = [], 0, 0
        for e in ends:
            while j < len(ev) and ev[j][0] < e:
                cur = ev[j][1]
                j += 1
            col.append(cur)
        close[f"{OVR}{x}"] = col
        open_[f"{OVR}{x}"] = float("nan")
    return Prices(open_, close)


# ── #33 화면: 사람이 보고 판단할 자료 (표시용. 규칙·판정에는 쓰지 않는다) ──
def coin_charts(frames: dict[str, pd.DataFrame], events: list[dict], done: pd.Timestamp,
                coins: Sequence[str] = COINS10) -> dict[str, dict]:
    """코인마다 일봉 그래프와 숫자. done = 마지막으로 끝난 봉(그 뒤 한 줄은 진행 중인 오늘).

    bars: [날짜, 시가, 고가, 저가, 종가, 거래대금(억 원), 60일 평균]. facts 는 규칙과 같은 기준인 '끝난 봉'까지로만 계산하고,
    price 만 진행 중인 값이다.
    """
    out = {}
    for x in coins:
        f = frames.get(x)
        if f is None or f.empty:
            continue
        ma = f["Close"].rolling(TrendBasket.MA, min_periods=TrendBasket.MA).mean()
        bars = [[d.strftime("%Y-%m-%d"), *(float(f.at[d, k]) for k in ("Open", "High", "Low", "Close")),
                 round(float(f.at[d, "Value"]) / 1e8, 2), _num(ma[d])] for d in f.index]
        c, v = f["Close"].loc[:done], f["Value"].loc[:done]
        m = ma.loc[:done]
        last = float(c.iloc[-1])

        def back(n: int) -> float | None:
            return last / float(c.iloc[-1 - n]) - 1 if len(c) > n else None

        high, low = f["High"].loc[:done].iloc[-90:], f["Low"].loc[:done].iloc[-90:]
        line = _num(m.iloc[-1])
        out[x] = {
            "bars": bars, "price": float(f["Close"].iloc[-1]), "open_bar": bool(f.index[-1] > done),
            "facts": {
                "date": c.index[-1].strftime("%Y-%m-%d"), "close": last, "ma": line,
                "gap": last / line - 1 if line else None,
                "buy_line": line * (1 + TrendBasket.BAND) if line else None,
                "sell_line": line * (1 - TrendBasket.BAND) if line else None,
                "ma_slope": line / float(m.iloc[-11]) - 1 if line and len(m) > 10 and pd.notna(m.iloc[-11]) else None,
                "chg7": back(7), "chg30": back(30),
                "from_high": last / float(high.max()) - 1, "from_low": last / float(low.min()) - 1,
                "vol20": float(c.pct_change().iloc[-20:].std() * 365 ** 0.5) if len(c) > 20 else None,
                "value_ratio": float(v.iloc[-7:].mean() / v.iloc[-37:-7].mean()) if len(v) >= 37 and v.iloc[-37:-7].mean() > 0 else None,
            },
            "marks": [{"t": e["t"], "date": pd.Timestamp(e["t"], unit="s").strftime("%Y-%m-%d"), "action": int(e["action"]),
                       "reason": e["reason"]} for e in events if e["coin"] == x],
        }
    return out


def judge_overrides(events: list[dict], prices: Prices) -> list[dict]:
    """누른 판단마다 그 뒤 가격이 얼마나 움직였나(참고). 판단이 처음 적용되는 결정의 체결가(다음 날 시가)부터,
    같은 코인의 다음 판단이 적용될 때(없으면 지금)까지. 아직 적용 전이면 move=None."""
    out = []
    for i, e in enumerate(events):
        nxt = next((n for n in events[i + 1:] if n["coin"] == e["coin"]), None)
        a, b = _applied(e["t"], prices.dates), _applied(nxt["t"], prices.dates) if nxt else None
        o = prices.open[e["coin"]]
        move = None
        if a is not None and pd.notna(o[a]):
            end = float(o[b]) if b is not None and pd.notna(o[b]) else float(prices.close[e["coin"]].ffill().iloc[-1])
            move = end / float(o[a]) - 1 if a != b else None
        out.append({**e, "move": move, "active": nxt is None})
    return out


def _applied(t: float, dates: pd.DatetimeIndex) -> pd.Timestamp | None:
    """t 에 누른 판단이 처음 체결되는 날: 누른 뒤 처음 끝나는 봉(UTC)에서 결정 → 그다음 봉 시가."""
    day = max(pd.Timestamp(t, unit="s").normalize(), START_NEW) + pd.Timedelta(days=1)
    return day if day in dates else None


# ── #41 오를 때만 1배 (#40 '요즘 4칸'을 배율 상한 1로, 2026-12-26 등록) ──
from autotrade.config import COIN as _COIN, KR_ETF as _KR_ETF, US_ETF as _US_ETF  # noqa: E402
from autotrade.strategies.rising_2x import FixedMix, RisingTwoX, Slot  # noqa: E402

START_41 = pd.Timestamp("2026-12-28")
RISE_KEYS = ("KOSPI", "KOSDAQ", "NASDAQ", "BTC")
RISE_NAMES = {"ONE_KOSPI": "KODEX 200", "ONE_KOSDAQ": "KODEX 코스닥150", "ONE_NASDAQ": "QQQ", "ONE_BTC": "비트코인",
              "SAFE": "단기채권", "S_KOSPI": "코스피200", "S_KOSDAQ": "코스닥", "S_NASDAQ": "나스닥100", "S_BTC": "비트코인"}
RISE_COSTS = (("ONE_KOSPI", _KR_ETF), ("ONE_KOSDAQ", _KR_ETF), ("ONE_NASDAQ", _US_ETF), ("ONE_BTC", _COIN), ("SAFE", _KR_ETF))


def rise_slots() -> list[Slot]:
    """#40 scripts/exp40_rising_2x.slots_of(keys, "ONE") 와 같다: 배율 1, 코인은 365일."""
    return [Slot(f"S_{k}", f"ONE_{k}", 1.0, 365 if k == "BTC" else 252) for k in RISE_KEYS]


def _oc(d: pd.DataFrame, adjust: bool = False) -> pd.DataFrame:
    k = d["Adj Close"] / d["Close"] if adjust and "Adj Close" in d.columns else 1.0
    out = pd.DataFrame({"Open": d["Open"] * k, "Close": d["Close"] * k})
    return out.where(out > 0)


def rising_prices(ks: pd.DataFrame, kq: pd.DataFrame, ndx: pd.DataFrame, kodex200: pd.DataFrame, kodex150: pd.DataFrame,
                  qqq: pd.DataFrame, safe: pd.DataFrame, usdkrw: pd.Series, btc: pd.DataFrame) -> Prices:
    """#40 build('요즘4칸')과 같은 열 이름으로 가격표를 만든다(ONE_* 상품, SAFE, S_* 기준 지수는 시가를 비워 거래 대상 아님).
    환율은 야후 종가를 그날 값으로 쓴다(주말은 직전 값)."""
    q = _oc(qqq, adjust=True)
    fx = usdkrw.dropna().sort_index()
    fx = fx[~fx.index.duplicated(keep="last")].reindex(q.index, method="ffill")
    sf = _oc(safe)
    bad = (sf["Open"] / sf["Close"].shift(1) - 1).abs() > 0.003  # 거의 안 움직이는 상품이라 자료 오류로 봄(#40과 같음)
    sf["Open"] = sf["Open"].where(~bad, sf["Close"].shift(1))
    b = _oc(btc)
    cols = {"ONE_KOSPI": _oc(kodex200), "ONE_KOSDAQ": _oc(kodex150), "ONE_NASDAQ": q.mul(fx, axis=0), "ONE_BTC": b, "SAFE": sf}
    signals = {"KOSPI": _oc(ks)["Close"], "KOSDAQ": _oc(kq)["Close"], "NASDAQ": _oc(ndx)["Close"], "BTC": b["Close"]}
    idx = pd.DatetimeIndex(sorted(set().union(*(x.dropna().index for x in signals.values()))))
    o = pd.DataFrame({k: v["Open"].reindex(idx) for k, v in cols.items()})
    c = pd.DataFrame({k: v["Close"].reindex(idx) for k, v in cols.items()})
    for k, x in signals.items():
        o[f"S_{k}"], c[f"S_{k}"] = float("nan"), x.reindex(idx)
    return Prices(o, c)


def rising_table(history: Prices) -> list[dict]:
    """화면용: 칸마다 기준 지수·200일 평균·켜짐·흔들림·비중(지금 계산하면)."""
    r = RisingTwoX(rise_slots(), "SAFE", START_41)
    rows = []
    for sl in r.slots:
        x = history.close[sl.signal].dropna().to_numpy(dtype=float)
        if len(x) < r.ma + 1:
            rows.append({"slot": sl.signal, "name": RISE_NAMES[sl.signal], "ready": False})
            continue
        last = x[-r.vol_days - 1:]
        vol = float(pd.Series(last).pct_change().dropna().std()) * sl.days_per_year ** 0.5
        rows.append({"slot": sl.signal, "name": RISE_NAMES[sl.signal], "ready": True, "close": float(x[-1]),
                     "ma": float(x[-r.ma:].mean()), "rising": r.is_rising(x), "vol": vol,
                     "exposure": r.exposure(x, sl), "weight": r.exposure(x, sl) / len(r.slots)})
    return rows


# ── 자료 만들기 ──
def funding_average(funding: pd.Series, dates: pd.DatetimeIndex, count: int = 9) -> pd.Series:
    """날짜 D(UTC) 캔들이 끝나는 시각 **이전에** 확정된 최근 count 회 펀딩비의 평균. 자료가 끊겼으면 NaN."""
    out = {}
    for d in dates:
        end = d + pd.Timedelta(days=1)
        f = funding[funding.index < end].iloc[-count:]
        fresh = len(f) == count and f.index[-1] >= end - pd.Timedelta(hours=9)
        out[d] = float(f.mean()) if fresh else float("nan")
    return pd.Series(out, dtype=float)


def previous_close(series: pd.Series, dates: pd.DatetimeIndex) -> pd.Series:
    """날짜 D 에 'D 보다 앞선 날짜의 마지막 값'을 붙인다 (환율: 결정할 때 이미 확정돼 있던 값만, 주말은 그 전 값)."""
    s = series.dropna().sort_index()
    shifted = pd.Series(s.values, index=s.index + pd.Timedelta(days=1))  # D 의 값은 D+1 부터 쓸 수 있음
    shifted = shifted[~shifted.index.duplicated(keep="last")]
    return shifted.reindex(dates.union(shifted.index)).ffill().reindex(dates)


def with_funding_kimchi(btc: Prices, funding: pd.Series, usdt_close: pd.Series, usdkrw: pd.Series) -> Prices:
    """업비트 비트코인 일봉 표에 펀딩 평균·김치 프리미엄 열을 붙인다(시가는 비워 둬서 거래 대상이 아님)."""
    dates = btc.dates
    fx = previous_close(usdkrw, dates)
    kimchi = btc.close[BTC] / (usdt_close.reindex(dates) * fx) - 1
    close = btc.close[[BTC]].copy()
    close[FUNDING] = funding_average(funding, dates)
    close[KIMCHI] = kimchi
    open_ = btc.open[[BTC]].copy()
    open_[FUNDING] = float("nan")
    open_[KIMCHI] = float("nan")
    return Prices(open_, close)


def with_tether(usdt: Prices, usdkrw: pd.Series) -> Prices:
    """#34: 업비트 테더 일봉에 테더 김프(종가 ÷ 이미 확정된 환율 − 1)와 환율 열을 붙인다."""
    fx = previous_close(usdkrw, usdt.dates)
    close, open_ = usdt.close[[USDT]].copy(), usdt.open[[USDT]].copy()
    close[TETHER], close[FX] = close[USDT] / fx - 1, fx
    open_[TETHER] = open_[FX] = float("nan")
    return Prices(open_, close)


def premium_only(trades: pd.DataFrame, prices: Prices, costs: CostModel) -> list[float]:
    """#34 판정 ③: 사고판 것마다 환율을 뺀 몫 = (1+팔 때 김프) ÷ (1+살 때 김프) − 1 − 비용. 김프는 체결한 날 시가 기준."""
    p = prices.open[USDT] / prices.close[FX]  # close[FX] 의 그날 값은 전날까지 확정된 환율이라 아침에 이미 안다
    out, bought = [], None
    for tr in trades.itertuples():
        if tr.side == "buy":
            bought = p[tr.date] if bought is None else bought
        elif bought is not None:
            out.append(float(p[tr.date] / bought - 1 - costs.buy_rate - costs.sell_rate))
            bought = None
    return out


# ── 다시 계산 ──
@dataclass(frozen=True)
class SlowSpec:
    key: str
    name: str
    kind: str  # "strategy" | "control"
    freq: str
    costs: CostModel
    integer_shares: bool
    start: pd.Timestamp
    controls: tuple[str, ...] = ()  # 이겨야 하는 대조군 key (전부)
    hold: int = 0  # 0 이 아니면 한 번 사서 이만큼(거래일) 들고 파는 전략
    ticker_costs: tuple = ()  # (종목, CostModel) — 종목마다 비용이 다를 때(#41)


SPECS = {
    "s12": SlowSpec("s12", "#12 흔들림 맞춰 나눠 담기 + 주식 방어", "strategy", "W", ETF_COSTS, True, START_ETF,
                    ("c_etf4", "c_etf5")),
    "s13": SlowSpec("s13", "#13 펀딩비·김치 프리미엄", "strategy", "D", COIN_COSTS, False, START_COIN, ("c_btc",)),
    "s14": SlowSpec("s14", "#14 코인 4개 주간 갈아타기", "strategy", "W", COIN_COSTS, False, START_COIN, ("c_btc",)),
    "c_btc": SlowSpec("c_btc", "비트코인 그냥 보유", "control", "D", COIN_COSTS, False, START_COIN),
    "c_etf4": SlowSpec("c_etf4", "ETF 4개 나눠 담기", "control", "D", ETF_COSTS, True, START_ETF),
    "c_etf5": SlowSpec("c_etf5", "ETF 5개 나눠 담기 (금 포함)", "control", "D", ETF_COSTS, True, START_ETF),
    "c_kodex": SlowSpec("c_kodex", "KODEX 200 보유", "control", "D", ETF_COSTS, True, START_ETF),
    "s29": SlowSpec("s29", "#29 펀딩비 바닥 매수", "strategy", "D", COIN_COSTS, False, START_NEW, ("c_btc2",)),
    "s30": SlowSpec("s30", "#30 김프 바닥 매수", "strategy", "D", COIN_COSTS, False, START_NEW, ("c_btc2",)),
    "s31": SlowSpec("s31", "#31 코인 10개 + 60일선 + 비트코인 필터", "strategy", "D", COIN_COSTS, False, START_NEW,
                    ("c_btc2", "c_coin10")),
    "s32": SlowSpec("s32", "#32 비트코인 추세 + 흔들림 맞춤", "strategy", "D", COIN_COSTS, False, START_NEW, ("c_btc2",)),
    "s33": SlowSpec("s33", "#33 코인 10개 + 사람 판단", "strategy", "D", COIN_COSTS, False, START_NEW,
                    ("s31", "c_btc2", "c_coin10")),
    "s34": SlowSpec("s34", "#34 테더 김프 주차장", "strategy", "D", COIN_COSTS, False, START_NEW, ("c_usdt",)),
    "s36": SlowSpec("s36", "#36 내 판단 거꾸로", "strategy", "D", COIN_COSTS, False, START_NEW,
                    ("s31", "s33", "c_btc2", "c_coin10")),
    "s38": SlowSpec("s38", "#38 면제된 회사 줍기", "strategy", "once", SMALL_COSTS, True, START_EXEMPT, ("c_kq150", "c_other38"), EXEMPT_HOLD),
    "c_other38": SlowSpec("c_other38", "면제 안 된 회사 나눠 담기", "control", "once", SMALL_COSTS, True, START_EXEMPT, hold=EXEMPT_HOLD),
    "c_kq150": SlowSpec("c_kq150", "KODEX 코스닥150 보유", "control", "once", ETF_COSTS, True, START_EXEMPT, hold=EXEMPT_HOLD),
    "c_usdt": SlowSpec("c_usdt", "테더 그냥 보유", "control", "D", COIN_COSTS, False, START_NEW),
    "c_btc2": SlowSpec("c_btc2", "비트코인 그냥 보유 (12-23부터)", "control", "D", COIN_COSTS, False, START_NEW),
    "c_coin10": SlowSpec("c_coin10", "코인 10개 그냥 보유", "control", "D", COIN_COSTS, False, START_NEW),
    "s41": SlowSpec("s41", "#41 오를 때만 1배 (주식 3칸 + 비트코인)", "strategy", "D", _KR_ETF, False, START_41, ("c_mix4",),  # #12 는 참고로만(시작일이 달라 견주면 틀린다)
                    ticker_costs=RISE_COSTS),
    "c_mix4": SlowSpec("c_mix4", "같은 4칸 1배로 나눠 담기", "control", "D", _KR_ETF, False, START_41, ticker_costs=RISE_COSTS),
}


def make_strategy(key: str) -> Strategy:
    return {"s12": InverseVolTrend, "s14": WeeklySharpeRotation, "s13": lambda: FundingKimchi(START_COIN),
            "c_btc": BuyAndHold, "c_etf4": BuyAndHold, "c_etf5": BuyAndHold, "c_kodex": BuyAndHold,
            "s29": FundingDip, "s30": KimchiDip, "s31": TrendBasket, "s32": VolTargetTrend,
            "s33": lambda: TrendBasket(use_overrides=True), "s34": TetherPark, "s36": lambda: TrendBasket(use_overrides=True),
            "s38": EqualOnce, "c_other38": EqualOnce, "c_kq150": EqualOnce, "c_usdt": BuyAndHold, "c_btc2": BuyAndHold, "c_coin10": HoldFromStart,
            "s41": lambda: RisingTwoX(rise_slots(), "SAFE", START_41),
            "c_mix4": lambda: FixedMix({f"ONE_{k}": 1 / len(RISE_KEYS) for k in RISE_KEYS}, START_41)}[key]()


def replay(key: str, prices: Prices, capital: float = CAPITAL) -> BacktestResult:
    spec = SPECS[key]
    if spec.hold:  # 정한 두 날에만 결정하고, 종목이 많아 한 종목이 3% 보다 작아도 산다
        return run_backtest(prices, make_strategy(key), once_dates(prices.dates, spec.start, spec.hold), spec.costs, capital,
                            integer_shares=spec.integer_shares)
    return run_backtest(prices, StartAt(make_strategy(key), spec.start), spec.freq, spec.costs, capital,
                        integer_shares=spec.integer_shares, min_trade_frac=0.03,
                        costs_by_ticker=dict(spec.ticker_costs) or None)


def summarize(key: str, res: BacktestResult, prices: Prices, names: dict[str, str] | None = None) -> dict:
    """화면에 보낼 요약: 지금 값, 보유, 자산 곡선, 거래 기록."""
    spec, names = SPECS[key], names or {}
    eq = res.equity
    first = max(eq.index.searchsorted(spec.start) - 1, 0)  # 시작 직전 날부터 그린다
    curve = eq.iloc[first:]
    value = float(eq.iloc[-1])
    last_close = prices.close.ffill().iloc[-1]
    qty: dict[str, float] = {}
    for tr in res.trades.itertuples():
        qty[tr.ticker] = qty.get(tr.ticker, 0.0) + (tr.qty if tr.side == "buy" else -tr.qty)
    holdings = [{"ticker": t, "name": names.get(t, t.replace("KRW-", "")), "value": float(q * last_close[t]),
                 "weight": float(q * last_close[t] / value)} for t, q in qty.items() if q * last_close[t] > 1]
    holdings.sort(key=lambda h: -h["value"])
    invested = sum(h["value"] for h in holdings)
    peak = curve.cummax()
    return {
        "key": key, "name": spec.name, "kind": spec.kind, "controls": list(spec.controls),
        "start": spec.start.strftime("%Y-%m-%d"), "started": bool(prices.dates[-1] >= spec.start),
        "capital": float(eq.iloc[first]), "value": value, "ret": value / float(eq.iloc[first]) - 1,
        "max_drawdown": float((curve / peak - 1).min()), "cash": value - invested, "holdings": holdings,
        "curve": [[d.strftime("%Y-%m-%d"), round(float(v))] for d, v in curve.items()],
        "last_bar": prices.dates[-1].strftime("%Y-%m-%d"),
        "trades": [{"date": tr.date.strftime("%Y-%m-%d"), "ticker": tr.ticker, "name": names.get(tr.ticker, tr.ticker.replace("KRW-", "")),
                    "side": tr.side, "price": float(tr.price), "amount": float(tr.amount), "cost": float(tr.cost)}
                   for tr in res.trades.itertuples()],
        "total_cost": float(res.total_cost),
    }


def decisions(key: str, res: BacktestResult) -> dict[str, dict[str, float]]:
    """시작일 이후 결정일별 목표 비중 {날짜: {종목: 비중}} (0 인 종목은 뺀다). 결정을 그때그때 저장해 두는 데 쓴다."""
    spec = SPECS[key]
    out = {}
    if res.decisions.empty:  # 아직 결정한 적이 없음(#38 시작 전)
        return out
    for d, row in res.decisions.loc[res.decisions.index >= spec.start].iterrows():
        out[d.strftime("%Y-%m-%d")] = {t: round(float(w), 4) for t, w in row.items() if pd.notna(w) and abs(w) > 1e-9}
    return out
