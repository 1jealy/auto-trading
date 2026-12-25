"""관찰: 단기간에 크게 버는 '모양' 비교 (전략 시험 아님, 신호 없음). 계획은 docs/experiments.md (2026-12-25).

    python scripts/obs_payoff.py      # 자료는 Deribit·바이낸스 공개 자료(키 필요 없음)
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

START, END, DAYS, ROLL = "2021-03-24", "2026-11-30", 90, 30
CARRY, SIDE = 0.05, 0.0005            # 선물 웃돈(연), 선물 한쪽 비용
FEE_IN, FEE_OUT = 0.0003, 0.00015     # 옵션 수수료(비트코인 값 기준)
FUNDING = Path(__file__).resolve().parents[1] / "data" / "cache" / "exp37" / "funding.pkl"


def _n(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def option_price(s: float, k: float, days: float, vol: float, call: bool = True, carry: float = CARRY) -> float:
    """블랙-숄즈(선물 기준). vol 은 0.6 = 60%."""
    t = days / 365
    f, sd = s * math.exp(carry * t), vol * math.sqrt(t)
    d = math.log(f / k) / sd + sd / 2
    disc = math.exp(-carry * t)
    c = disc * (f * _n(d) - k * _n(d - sd))
    return c if call else c - disc * (f - k)


def _get(name: str, **q) -> dict:
    return requests.get(f"https://www.deribit.com/api/v2/public/{name}", params=q, timeout=20).json()["result"]


def load() -> pd.DataFrame:
    a, b = (int(pd.Timestamp(x, tz="UTC").timestamp() * 1000) for x in (START, END))
    rows, end = [], b
    while end:
        r = _get("get_volatility_index_data", currency="BTC", start_timestamp=a, end_timestamp=end, resolution="1D")
        rows, end = rows + r["data"], r.get("continuation")
    v = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c"]).drop_duplicates("t").set_index("t")["c"]
    px = []
    for i in range(a, b, 700 * 86_400_000):
        r = _get("get_tradingview_chart_data", instrument_name="BTC-PERPETUAL", start_timestamp=i, end_timestamp=min(b, i + 699 * 86_400_000), resolution="1D")
        px.append(pd.DataFrame({"close": r["close"], "low": r["low"]}, index=r["ticks"]))
    p = pd.concat(px)
    p = p[~p.index.duplicated()]
    for x in (v, p):
        x.index = pd.to_datetime(x.index, unit="ms").normalize()
    d = p.join(v.rename("vol"), how="inner").sort_index()
    f = pd.read_pickle(FUNDING)
    f = f[f["symbol"] == "BTCUSDT"]
    d["funding"] = f.groupby(f["t"].dt.normalize())["rate"].sum().reindex(d.index)
    return d


def lever(d: pd.DataFrame, i: int, lev: float) -> float:
    """매일 배율을 맞추는 선물. 하루 안에 95% 넘게 잃으면 청산으로 본다."""
    eq, c, lo, fu = 1 - lev * SIDE, d["close"].values, d["low"].values, d["funding"].fillna(0).values
    for j in range(i + 1, i + DAYS + 1):
        r = c[j] / c[j - 1] - 1
        if lev * (lo[j] / c[j - 1] - 1) <= -0.95:
            return 0.0
        eq *= max(0.0, 1 + lev * r - (lev * fu[j] if lev > 1 else 0) - abs(lev * (lev - 1) * r) * SIDE)
    return eq * (1 - lev * SIDE)


def tickets(d: pd.DataFrame, i: int, frac: float, up: float = 0.0, both: bool = False) -> float:
    """30일 복권을 세 번. 그때 계좌의 frac 만큼 산다."""
    eq, c, vol = 1.0, d["close"].values, d["vol"].values
    for a in range(i, i + DAYS, ROLL):
        s, k, e = c[a], c[a] * (1 + up), c[a + ROLL]
        prem = option_price(s, k, ROLL, vol[a] / 100) + (option_price(s, k, ROLL, vol[a] / 100, call=False) if both else 0)
        cost = prem * (1.04 if up else 1.02) + s * FEE_IN * (2 if both else 1)
        pay = max(e - k, 0) + (max(k - e, 0) if both else 0)
        eq *= 1 + frac * (max(pay - e * FEE_OUT * (pay > 0), 0) / cost - 1)
    return eq


SHAPES = {
    "비트코인 1배": lambda d, i: lever(d, i, 1), "비트코인 2배": lambda d, i: lever(d, i, 2), "비트코인 3배": lambda d, i: lever(d, i, 3),
    "콜 10%씩": lambda d, i: tickets(d, i, 0.10), "콜 30%씩": lambda d, i: tickets(d, i, 0.30),
    "+15% 콜 10%씩": lambda d, i: tickets(d, i, 0.10, up=0.15), "양쪽 복권 10%씩": lambda d, i: tickets(d, i, 0.10, both=True),
}


def main() -> None:
    t0 = time.time()
    d = load()
    print(f"{d.index[0].date()} ~ {d.index[-1].date()}  {len(d)}일, 펀딩비 없는 날 {int(d['funding'].isna().sum())}")
    n = len(d) - DAYS
    r = pd.DataFrame({k: [f(d, i) - 1 for i in range(n)] for k, f in SHAPES.items()}, index=d.index[:n])

    def table(x: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame({"가운데": x.median(), "평균": x.mean(), "+50%↑": (x >= .5).mean(), "+100%↑": (x >= 1).mean(),
                             "반토막↓": (x <= -.5).mean(), "나쁜 10%": x.quantile(.1), "가장 나쁨": x.min(), "가장 좋음": x.max()})
    fmt = lambda v: f"{v:+.1%}"  # noqa: E731
    print(table(r).map(fmt).to_string())
    print("\n시작한 해마다 평균"), print(r.groupby(r.index.year).mean().map(fmt).to_string())
    print("\n시작한 해마다 +50% 넘을 확률"), print((r >= .5).groupby(r.index.year).mean().map(fmt).to_string())
    print(f"\n{time.time() - t0:.0f}초")


if __name__ == "__main__":
    main()
