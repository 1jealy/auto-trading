"""실험 #40: 오를 때만 2배. 규칙과 합격 기준은 docs/experiments.md 에 미리 정해 둠.

    python scripts/exp40_rising_2x.py check    # 자료만 확인(수익률은 계산하지 않음)
    python scripts/exp40_rising_2x.py run      # 세 시험을 한 번에 계산

자료: 지수·국내 ETF 는 네이버(FinanceDataReader), 미국 ETF 는 야후, 금리·환율은 FRED, 비트코인은 업비트 일봉. data/cache/exp40/ 에 저장해 다시 쓴다.
"""

from __future__ import annotations

import pickle
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from autotrade import Prices, run_backtest  # noqa: E402
from autotrade.checks import warn_big_jumps  # noqa: E402
from autotrade.config import COIN, KR_ETF, KR_LEVERAGED_ETF, US_ETF  # noqa: E402
from autotrade.metrics import summarize  # noqa: E402
from autotrade.strategies import FixedMix, RisingTwoX, Slot  # noqa: E402

CACHE = ROOT / "data" / "cache" / "exp40"
END = "2026-12-24"
WINDOWS = {  # 이름: (시작, 끝, 칸, 흉내 낸 상품을 쓰나)
    "옛날3칸": ("1999-04-01", "2015-12-31", ("KOSPI", "KOSDAQ", "NASDAQ"), True),
    "요즘3칸": ("2016-01-04", END, ("KOSPI", "KOSDAQ", "NASDAQ"), False),
    "요즘4칸": ("2018-05-01", END, ("KOSPI", "KOSDAQ", "NASDAQ", "BTC"), False),
}
MIN_TRADE = 0.03
CASH = 10_000_000
FEE_KR, FEE_US = 0.0064, 0.0095  # 2배 상품 보수(1년)
RULE = {"ma": 200, "band": 0.02, "target_vol": 0.40, "vol_days": 20}
NEIGHBORS = [{"ma": 150}, {"ma": 250}, {"band": 0.01}, {"band": 0.03}, {"target_vol": 0.30}, {"target_vol": 0.50},
             {"vol_days": 10}, {"vol_days": 40}]
NEED = {"extra": 0.03, "worst": -0.50, "neighbors": 6}  # 합격 기준의 숫자
NAMES = {"KOSPI": "코스피200", "KOSDAQ": "코스닥", "NASDAQ": "나스닥100", "BTC": "비트코인"}


# ---------------------------------------------------------------- 자료


def raw(code: str) -> pd.DataFrame:
    f = CACHE / f"raw_{code.replace('/', '_').replace('^', '').replace('FRED:', '')}.pkl"
    if f.exists():
        return pd.read_pickle(f)
    CACHE.mkdir(parents=True, exist_ok=True)
    if code == "KRW-BTC":
        from autotrade.upbit import days_between

        df = days_between(code, datetime(2017, 9, 1), datetime(2026, 12, 25))
    else:
        import FinanceDataReader as fdr

        df = fdr.DataReader(code, "1997-01-01" if code.startswith("FRED") else "1998-01-01", END)
    df.to_pickle(f)
    return df


def ohlc(code: str) -> pd.DataFrame:
    """시가·종가. 미국 ETF 는 배당을 반영한 값."""
    d = raw(code)
    k = d["Adj Close"] / d["Close"] if "Adj Close" in d.columns and code in ("QQQ", "QLD") else 1.0
    out = pd.DataFrame({"Open": d["Open"] * k, "Close": d["Close"] * k})
    return out.where(out > 0).loc[:END]


def rate(code: str) -> pd.Series:
    """3개월 금리(월별). 그 달에는 앞 달 값만 안다고 본다."""
    return (raw(f"FRED:{code}").iloc[:, 0].dropna() / 100).shift(1).dropna()


def _days(i: pd.DatetimeIndex) -> pd.Series:
    return pd.Series(i, index=i).diff().dt.days.fillna(0) / 365


def double(base: pd.DataFrame, interest: pd.Series, fee: float) -> pd.DataFrame:
    """1배 가격으로 흉내 낸 2배 상품: 하루 수익률의 2배 − 빌린 돈 이자 − 보수."""
    prev = base["Close"].shift(1)
    q = interest.reindex(base.index, method="ffill").fillna(0.0)
    cost = (q + fee) * _days(base.index)
    close = (1 + 2 * (base["Close"] / prev - 1).fillna(0) - cost).cumprod()
    open_ = close.shift(1) * (1 + 2 * (base["Open"] / prev - 1) - cost)
    return pd.DataFrame({"Open": open_, "Close": close})


def in_won(d: pd.DataFrame) -> pd.DataFrame:
    fx = raw("FRED:DEXKOUS").iloc[:, 0].dropna().reindex(d.index, method="ffill")
    return d.mul(fx, axis=0)


def build(name: str) -> tuple[Prices, dict]:
    start, end, slots, made_up = WINDOWS[name]
    ks, kq = ohlc("KS200"), ohlc("KQ11")
    cols: dict[str, pd.DataFrame] = {}
    if made_up:
        cols["ONE_KOSPI"], cols["ONE_KOSDAQ"], cols["ONE_NASDAQ"] = ks, kq, in_won(ohlc("QQQ"))
        kr, us = rate("IR3TIB01KRM156N"), rate("TB3MS")
        cols["X_KOSPI"], cols["X_KOSDAQ"] = double(ks, kr, FEE_KR), double(kq, kr, FEE_KR)
        cols["X_NASDAQ"] = in_won(double(ohlc("QQQ"), us, FEE_US))
        cash = (1 + kr.reindex(ks.index, method="ffill").fillna(0.0) * _days(ks.index)).cumprod()
        cols["SAFE"] = pd.DataFrame({"Open": cash, "Close": cash})
    else:
        for k, one, two in (("KOSPI", "069500", "122630"), ("KOSDAQ", "229200", "233740")):
            cols[f"ONE_{k}"], cols[f"X_{k}"] = ohlc(one), ohlc(two)
        cols["ONE_NASDAQ"], cols["X_NASDAQ"] = in_won(ohlc("QQQ")), in_won(ohlc("QLD"))
        safe = ohlc("153130")
        bad = (safe["Open"] / safe["Close"].shift(1) - 1).abs() > 0.003  # 거의 안 움직이는 상품이라 자료 오류로 봄
        safe["Open"] = safe["Open"].where(~bad, safe["Close"].shift(1))
        cols["SAFE"] = safe
    signals = {"KOSPI": ks["Close"], "KOSDAQ": kq["Close"], "NASDAQ": ohlc("^NDX")["Close"]}
    if "BTC" in slots:
        btc = ohlc("KRW-BTC")
        cols["X_BTC"] = cols["ONE_BTC"] = btc
        signals["BTC"] = btc["Close"]
    idx = sorted(set().union(*(s.dropna().index for s in signals.values())))
    idx = pd.DatetimeIndex([d for d in idx if pd.Timestamp(start) - pd.Timedelta(days=700) <= d <= pd.Timestamp(end)])
    o = pd.DataFrame({k: v["Open"].reindex(idx) for k, v in cols.items()})
    c = pd.DataFrame({k: v["Close"].reindex(idx) for k, v in cols.items()})
    for k, s in signals.items():
        o[f"S_{k}"], c[f"S_{k}"] = np.nan, s.reindex(idx)
    costs = {"SAFE": KR_ETF}
    for k in slots:
        one, two = {"NASDAQ": (US_ETF, US_ETF), "BTC": (COIN, COIN)}.get(k, (KR_ETF, KR_LEVERAGED_ETF))
        costs[f"ONE_{k}"], costs[f"X_{k}"] = one, two
    return Prices(o, c), costs


# ---------------------------------------------------------------- 계산


def slots_of(keys, hold: str = "X") -> list[Slot]:
    return [Slot(f"S_{k}", f"{hold}_{k}", 2.0 if hold == "X" and k != "BTC" else 1.0, 365 if k == "BTC" else 252) for k in keys]


def job(args) -> tuple[str, str, object]:
    name, label, kind, opt = args
    prices, costs = build(name)
    start, _, slots, _ = WINDOWS[name]
    if opt.get("late"):  # 결정 다음 날 시가가 아니라 종가에 체결
        prices = Prices(prices.close, prices.close)
    keys = opt.get("keys", slots)
    if kind == "rule":
        s = RisingTwoX(slots_of(keys, opt.get("hold", "X")), "SAFE", start, **{**RULE, **opt.get("set", {})})
    else:
        s = FixedMix({f"{opt.get('hold', 'ONE')}_{k}": 1 / len(keys) for k in keys}, start)
    r = run_backtest(prices, s, "D", KR_ETF, CASH, integer_shares=False, min_trade_frac=MIN_TRADE, costs_by_ticker=costs)
    r.equity = r.equity.loc[start:]
    return name, label, r


def jobs(name: str) -> list[tuple]:
    slots = WINDOWS[name][2]
    out = [(name, "규칙", "rule", {}), (name, "비교", "mix", {}), (name, "2배보유", "mix", {"hold": "X"}),
           (name, "규칙1배", "rule", {"hold": "ONE"}), (name, "코스피보유", "mix", {"keys": ("KOSPI",)}),
           (name, "규칙_늦게", "rule", {"late": True}), (name, "비교_늦게", "mix", {"late": True})]
    out += [(name, f"이웃{i}", "rule", {"set": s}) for i, s in enumerate(NEIGHBORS)]
    for k in slots:
        out += [(name, f"칸_{k}", "rule", {"keys": (k,)}), (name, f"칸보유_{k}", "mix", {"keys": (k,)})]
    return out


def stats(eq: pd.Series) -> dict:
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    m = summarize(eq, round(len(eq) / years))
    under = eq < eq.cummax()
    longest = max((len(g) for _, g in under[under].groupby((~under).cumsum())), default=0) / (len(eq) / years)
    year = eq.resample("D").last().ffill()
    one = (year / year.shift(365) - 1).dropna()
    return {"cagr": (eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1, "vol": m["volatility"], "ratio": m["sharpe"], "mdd": m["max_drawdown"],
            "money": eq.iloc[-1] / eq.iloc[0] * CASH, "under": longest, "worst_year": one.min(), "lose_year": (one < 0).mean(),
            "worst_day": eq.pct_change().min(), "worst_month": eq.resample("ME").last().pct_change().min()}


def by_year(eq: pd.Series) -> pd.Series:
    last = eq.groupby(eq.index.year).last()
    return last / last.shift(1).fillna(eq.iloc[0]) - 1


def after_tax(r, ticker: str) -> float:
    """해외 ETF 를 판 이익에 1년 250만 원을 뺀 22% 세금을 낸다고 볼 때의 연평균(어림값)."""
    qty = cost = 0.0
    gain: dict[int, float] = {}
    for t in r.trades[r.trades.ticker == ticker].itertuples():
        if t.side == "buy":
            qty, cost = qty + t.qty, cost + t.amount + t.cost
        else:
            part = cost * t.qty / qty
            gain[t.date.year] = gain.get(t.date.year, 0.0) + t.amount - t.cost - part
            qty, cost = qty - t.qty, cost - part
    eq, f = r.equity, 1.0
    for y, last in eq.groupby(eq.index.year).last().items():
        tax = 0.22 * max(0.0, gain.get(y, 0.0) * f - 2_500_000)
        f *= 1 - tax / (last * f)
    return (eq.iloc[-1] * f / eq.iloc[0]) ** (365.25 / (eq.index[-1] - eq.index[0]).days) - 1


def judge(R: dict) -> dict:
    a, b = stats(R["규칙"].equity), stats(R["비교"].equity)
    ex = np.log1p(by_year(R["규칙"].equity)) - np.log1p(by_year(R["비교"].equity))
    near = [stats(R[f"이웃{i}"].equity)["cagr"] >= b["cagr"] + NEED["extra"] for i in range(len(NEIGHBORS))]
    return {"1 연평균이 비교보다 3%p 넘게 높음": (a["cagr"] - b["cagr"], a["cagr"] >= b["cagr"] + NEED["extra"]),
            "2 가장 크게 떨어졌을 때 -50% 안": (a["mdd"], a["mdd"] >= NEED["worst"]),
            "3 수익/흔들림이 비교 이상": (a["ratio"] - b["ratio"], a["ratio"] >= b["ratio"]),
            "4 가장 많이 앞선 해를 빼도 앞섬": (ex.drop(ex.idxmax()).sum(), ex.drop(ex.idxmax()).sum() > 0),
            "5 이웃 숫자 8개 중 6개도 1번 통과": (sum(near), sum(near) >= NEED["neighbors"])}


def report(name: str, R: dict) -> bool:
    print(f"\n===== {name} {WINDOWS[name][0]} ~ {WINDOWS[name][1]} =====")
    rows = {k: stats(R[k].equity) for k in ("규칙", "비교", "2배보유", "규칙1배", "코스피보유", "규칙_늦게", "비교_늦게")}
    t = pd.DataFrame(rows).T
    print(t.assign(money=(t.money / 1e4).round()).round(3).to_string())
    r, eq = R["규칙"], R["규칙"].equity
    d = r.decisions.loc[WINDOWS[name][0]:]
    print("칸마다 켜져 있던 날:", {k: f"{(d[f'X_{k}'] > 0).mean():.0%} 켰을 때 배율 {(d[f'X_{k}'][d[f'X_{k}'] > 0].mean() * len(WINDOWS[name][2]) * (1 if k == 'BTC' else 2)):.2f}" for k in WINDOWS[name][2]})
    print(f"매매 {len(r.trades)}건, 1년 비용 {r.trades.cost.sum() / eq.mean() / (len(eq) / 252 if name != '요즘4칸' else len(eq) / 365):.2%}(평균 자산 대비)")
    m = pd.concat([x.resample("ME").last().pct_change() for x in (eq, R["비교"].equity)], axis=1).dropna()
    e = m.iloc[:, 0] - m.iloc[:, 1]
    print(f"달마다 앞선 폭 평균 {e.mean():+.2%}, t {e.mean() / e.std() * len(e) ** 0.5:.2f} ({len(e)}달)")
    print(f"세금(해외 ETF 22%) 낸 뒤 연평균: 규칙 {after_tax(r, 'X_NASDAQ'):.1%}, 비교 {after_tax(R['비교'], 'ONE_NASDAQ'):.1%}")
    print("해마다:", {y: f"{a:+.0%}/{b:+.0%}" for y, a, b in zip(by_year(eq).index, by_year(eq), by_year(R["비교"].equity))})
    print("이웃:", {str(s): f"{stats(R[f'이웃{i}'].equity)['cagr']:.1%}/{stats(R[f'이웃{i}'].equity)['mdd']:.0%}" for i, s in enumerate(NEIGHBORS)})
    print("칸 하나만(규칙 vs 1배 보유, 연평균/가장 크게 떨어졌을 때):",
          {k: " vs ".join(f"{s['cagr']:.1%}/{s['mdd']:.0%}" for s in (stats(R[f"칸_{k}"].equity), stats(R[f"칸보유_{k}"].equity))) for k in WINDOWS[name][2]})
    res = judge(R)
    for k, (v, ok) in res.items():
        print(f"  {'통과' if ok else '미달'}  {k}: {v:.3f}")
    return all(ok for _, ok in res.values())


def check() -> None:
    for name, (start, end, slots, _) in WINDOWS.items():
        p, _ = build(name)
        q = Prices(p.open.loc[start:end], p.close.loc[start:end])
        print(f"\n{name}: {q.dates[0]:%Y-%m-%d} ~ {q.dates[-1]:%Y-%m-%d} {len(q.dates)}줄")
        for t in q.tickers:
            c, o = q.close[t].dropna(), q.open[t].dropna()
            before = int(p.close[t].loc[:start].notna().sum())
            print(f"  {t:12} 종가 {len(c)} 시가 {len(o)} 시작 전 {before} 첫날 {c.index[0]:%Y-%m-%d} 끝 {c.index[-1]:%Y-%m-%d}"
                  + (f" 종가만 있는 날 {len(c.index.difference(o.index))}" if not t.startswith("S_") else ""))
        warn_big_jumps(q, 0.30)


def main() -> None:
    if sys.argv[1:] == ["check"]:
        return check()
    if sys.argv[1:] != ["run"]:
        raise SystemExit(__doc__)
    for name in WINDOWS:
        build(name)  # 자료를 먼저 모두 받아 둔다
    R: dict[str, dict] = {n: {} for n in WINDOWS}
    with ProcessPoolExecutor() as pool:
        for name, label, r in pool.map(job, [j for n in WINDOWS for j in jobs(n)]):
            R[name][label] = r
    (CACHE / "result.pkl").write_bytes(pickle.dumps(R))
    ok = {n: report(n, R[n]) for n in WINDOWS}
    print("\n판정:", {n: "통과" if v else "미달" for n, v in ok.items()}, "→", "합격" if all(ok.values()) else "탈락")


if __name__ == "__main__":
    main()
