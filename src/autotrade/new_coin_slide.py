"""#37 새 코인 미끄럼틀: 선물에 새로 올라온 코인을 며칠 뒤 팔고(내리면 이익) 같은 금액의 비트코인을 산다.

엔진(run_backtest)은 공매도를 다루지 않으므로 날마다 따라가며 계산한다.
결정은 그날 봉이 끝난 뒤, 체결은 다음 날 시가. 펀딩비는 들고 있는 동안 받은 것·낸 것을 모두 넣는다.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from autotrade.config import CostModel

COIN = CostModel(commission=0.0005, sell_tax=0.0, slippage=0.0010)  # 한쪽 0.15%
BTC = CostModel(commission=0.0005, sell_tax=0.0, slippage=0.0002)  # 한쪽 0.07%


@dataclass(frozen=True)
class Rule:
    wait: int = 3  # 올라온 날을 뺀 온전한 날 수. 그 마지막 날 봉이 끝나면 결정
    hold: int = 30  # 들고 있는 날 수
    stop: float = 1.0  # 하루 종가가 판 값의 (1+stop)배 이상이면 다음 날 시가에 정리. 없애려면 inf
    size: float = 0.03  # 코인 하나에 계좌의 3% (비트코인도 같은 금액)
    slots: int = 33  # 동시에 들 수 있는 개수
    hedge: bool = True


def trades(first: pd.Series, k: pd.DataFrame, f: pd.DataFrame, rule: Rule = Rule()) -> pd.DataFrame:
    """코인마다 한 줄. ret = (코인 쪽 + 비트코인 쪽) 손익 ÷ 코인 금액, 비용·펀딩비 뺀 값. path = 날마다의 누적 손익(비용 전).

    자료 끝까지 다 들고 있지 못하는 것은 뺀다. 도중에 사라진 코인은 마지막 종가에 정리한 것으로 본다.
    """
    btc = k[k["symbol"] == "BTCUSDT"].set_index("date")
    end = btc.index[-1]
    ks = {s: g.set_index("date") for s, g in k[k["symbol"].isin(first.index)].groupby("symbol")}
    fs = {s: g.set_index("t")["rate"].sort_index() for s, g in f.groupby("symbol")}
    day = pd.Timedelta(days=1)
    rows = []
    for s, d0 in first.items():
        g = ks[s]
        enter, last = d0 + day * (rule.wait + 1), d0 + day * (rule.wait + 1 + rule.hold)
        if last > end or enter not in g.index:
            continue
        p0, b0 = g["open"][enter], btc["open"][enter]
        out, why = last, "기간"
        held = g.loc[enter:last - day]
        hit = held.index[held["close"] >= p0 * (1 + rule.stop)]
        if len(hit) and hit[0] + day < last:
            out, why = hit[0] + day, "손절"
        if out not in g.index:  # 정리할 날 시세가 없음 = 사라진 코인
            gone = g.loc[enter:out].index[-1]
            p1, b1, out, why = g["close"][gone], btc["close"][gone], gone + day, "사라짐"
        else:
            p1, b1 = g["open"][out], btc["open"][out]
        days = pd.date_range(enter, out - day)
        close = g["close"].reindex(days).ffill()
        bclose = btc["close"].reindex(days)

        def fund(sym: str, px: pd.Series, base: float) -> pd.Series:
            r = fs.get(sym)
            if r is None:
                return pd.Series(0.0, index=days)
            r = r[(r.index > enter) & (r.index <= out)]  # 시가에 들어가므로 그 시각의 펀딩은 안 받고, 나가는 시각 것은 냄
            at = (r.index - pd.Timedelta(seconds=60)).normalize()  # 자정(±몇 초) 펀딩은 앞날 것으로
            v = pd.Series(r.to_numpy() * (px.reindex(at).to_numpy() / base), index=at)
            return v.groupby(level=0).sum().reindex(days).fillna(0.0)

        coin_f = fund(s, close, p0)  # 판 쪽은 펀딩비가 +면 받음
        btc_f = -fund("BTCUSDT", bclose, b0) if rule.hedge else pd.Series(0.0, index=days)
        h = 1.0 if rule.hedge else 0.0
        path = (1 - close / p0) + h * (bclose / b0 - 1) + (coin_f + btc_f).cumsum()
        coin, hedge = 1 - p1 / p0, h * (b1 / b0 - 1)
        funding = float(coin_f.sum() + btc_f.sum())
        cost = COIN.sell_rate + COIN.buy_rate * p1 / p0 + h * (BTC.buy_rate + BTC.sell_rate * b1 / b0)
        rows.append({"symbol": s, "listed": d0, "enter": enter, "exit": out, "why": why, "coin": coin, "hedge": hedge,
                     "funding": funding, "cost": cost, "ret": coin + hedge + funding - cost, "path": path,
                     "worst": float(path.min()), "no_funding": s not in fs})
    return pd.DataFrame(rows).sort_values(["enter", "symbol"], ignore_index=True) if rows else pd.DataFrame()


def account(t: pd.DataFrame, days: pd.DatetimeIndex, rule: Rule = Rule(), capital: float = 10_000.0) -> tuple[pd.Series, list[int]]:
    """날마다의 계좌 가치(그날 종가)와 실제로 들어간 거래 번호. 자리가 없으면 그 코인은 건너뛴다."""
    by_day = {d: list(g.index) for d, g in t.groupby("enter")}
    cash, value, held, taken = capital, capital, {}, []
    out = []
    for d in days:
        for i in [i for i in held if t.at[i, "exit"] == d]:
            cash += held.pop(i) * (1 + t.at[i, "ret"])
        for i in by_day.get(d, []):
            if len(held) >= rule.slots:
                continue
            n = value * rule.size
            held[i] = n
            cash -= n  # 손익만 오가지만, 계산을 쉽게 하려고 금액을 떼어 두었다가 손익과 함께 돌려받는다
            taken.append(i)
        value = cash + sum(n * (1 + t.at[i, "path"][d] - (COIN.sell_rate + (BTC.buy_rate if rule.hedge else 0))) for i, n in held.items())
        out.append(value)
    return pd.Series(out, index=days), taken


def monthly_t(t: pd.DataFrame) -> dict:
    """같은 때 들어간 코인끼리는 같이 움직이므로 들어간 달을 한 묶음으로 본다."""
    m = t.groupby(t["enter"].dt.to_period("M"))["ret"].mean()
    rest = t[~t["enter"].dt.to_period("M").isin(m.sort_values().index[-3:])]["ret"]
    sd = m.std()
    return {"n": len(t), "months": len(m), "mean": t["ret"].mean(), "median": t["ret"].median(), "win": (t["ret"] > 0).mean(),
            "t": m.mean() / (sd / math.sqrt(len(m))) if len(m) > 1 and sd > 0 else float("nan"), "ex_top3": rest.mean()}
