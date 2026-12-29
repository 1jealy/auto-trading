"""#42 오르는 흐름에서만 사는 콜옵션(과거 시험). 규칙은 docs/experiments.md 의 #42.

날마다의 표 d: open, close, vol(그날 시가 때의 DVOL, 60 = 60%), funding, go(전날 종가 > 전날까지의 60일 평균).
결정은 전날 종가까지만 보고(go), 사고파는 것은 그날 시가로 한다.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

DAYS, UP, FRAC, FLOOR, SMA = 30, 0.15, 0.10, 0.70, 60
CARRY, MARKUP, SIDE = 0.05, 1.04, 0.0005      # 선물 웃돈(연), 옵션을 사는 비용, 현물·선물 한쪽 비용
FEE_IN, FEE_OUT = 0.0003, 0.00015             # 옵션 수수료(코인 값 기준)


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


def signal(close: pd.Series, n: int = SMA) -> pd.Series:
    """그날 시가에 살 수 있나: 전날 종가까지로 정한다."""
    return (close > close.rolling(n).mean()).shift(1, fill_value=False)


def calls(d: pd.DataFrame, trend: bool = True, start: int = 0, cheap: float = 1.0, monthly: bool = False, skip: int | None = None) -> tuple[pd.Series, list[dict]]:
    """날마다 시가 때의 계좌(1에서 시작)와 산 옵션 목록. skip = 그 번째 옵션은 산 값만 돌려받은 것으로 친다(없던 일)."""
    o, vol = d["open"].to_numpy(), d["vol"].to_numpy()
    ok = d["go"].to_numpy() if trend else np.ones(len(d), bool)
    cash, held, base, year, eq, log = 1.0, None, 1.0, None, [], []
    for i in range(start, len(d)):
        day = d.index[i]
        if held and i == held["end"]:
            pay = max(o[i] - held["k"], 0.0)
            got = held["n"] * max(pay - o[i] * FEE_OUT * (pay > 0), 0.0)
            if skip == len(log) - 1:
                got = held["paid"]
            cash += got
            log[-1].update(out=day, got=got, mult=got / held["paid"])
            held = None
        value = cash + (held["n"] * option_price(o[i], held["k"], held["end"] - i, vol[i] / 100) if held else 0.0)
        if day.year != year:
            year, base = day.year, value
        if held is None and ok[i] and i + DAYS < len(d) and (not monthly or day.day == 1) and cash * (1 - FRAC) >= FLOOR * base - 1e-12:
            k, paid = o[i] * (1 + UP), cash * FRAC
            unit = option_price(o[i], k, DAYS, vol[i] / 100) * MARKUP * cheap + o[i] * FEE_IN
            held = {"k": k, "n": paid / unit, "end": i + DAYS, "paid": paid}
            log.append({"in": day, "s": o[i], "k": k, "paid": paid, "account": cash})
            cash -= paid
            value = cash + paid  # 산 순간은 낸 값으로
        eq.append(value)
    return pd.Series(eq, index=d.index[start:]), log


def lever(d: pd.DataFrame, lev: float, trend: bool, futures: bool, start: int = 0) -> pd.Series:
    """시가에서 시가까지 배율을 매일 맞춰 든다. 비용은 바뀐 비중만큼. 마지막 날 시가에 정리."""
    o, fu = d["open"].to_numpy(), d["funding"].fillna(0).to_numpy()
    ok = d["go"].to_numpy() if trend else np.ones(len(d), bool)
    value, w, eq = 1.0, 0.0, []
    for i in range(start, len(d)):
        if i > start:
            r = o[i] / o[i - 1] - 1
            grow = max(0.0, 1 + w * r - (w * fu[i - 1] if futures else 0.0))
            value *= grow
            w = w * (1 + r) / grow if grow > 0 else 0.0
        to = lev if ok[i] and i < len(d) - 1 else 0.0
        if lev == 1 and to and w:  # 1배는 계속 들면 그대로
            to = w
        value *= 1 - abs(to - w) * SIDE
        w = to
        eq.append(value)
    return pd.Series(eq, index=d.index[start:])


def stats(eq: pd.Series) -> dict:
    years = (eq.index[-1] - eq.index[0]).days / 365
    r = eq.pct_change().dropna()
    sd = r.std() * math.sqrt(365)
    peak = np.maximum(eq.cummax(), 1.0)
    return {"cagr": max(eq.iloc[-1], 0.0) ** (1 / years) - 1, "vol": sd, "ratio": r.mean() * 365 / sd if sd else 0.0,
            "mdd": (eq / peak - 1).min(), "end": eq.iloc[-1]}
