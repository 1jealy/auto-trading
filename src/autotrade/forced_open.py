"""#35 강제로 팔리는 아침: 지수가 크게 빠진 뒤, 빚낸 주식이 강제로 팔리는 이틀 뒤 아침 시가에 ETF 를 사서 그날 종가에 판다.

신호는 D 일 종가로 정해지고 매매는 D+2 일이라 미래 참조가 없다. 하루 안에 끝나므로 엔진(run_backtest) 대신 여기서 계산한다.
"""

from __future__ import annotations

import math

import pandas as pd

from autotrade.config import CostModel

DROP, WAIT = -0.03, 2
EVENT_GAP = 5  # 신호가 5거래일 안에 이어지면 한 사건


def trades(index_close: pd.Series, etf: pd.DataFrame, costs: CostModel, drop: float = DROP, wait: int = WAIT) -> pd.DataFrame:
    """신호마다 한 줄. index_close: 지수 종가(거래일마다), etf: Open/Close. 산 날 ETF 값이 없으면 뺀다(missing 에 셈)."""
    change = index_close.pct_change()
    days = index_close.index
    rows, missing, event, last = [], 0, -1, -10**9
    for i in range(1, len(days) - wait):
        if not change.iloc[i] <= drop:
            continue
        d = days[i + wait]
        o = etf["Open"].get(d, float("nan"))
        c = etf["Close"].get(d, float("nan"))
        if pd.isna(o) or pd.isna(c) or o <= 0:
            missing += d >= etf.index[0]
            continue
        event += i - last > EVENT_GAP
        last = i
        gross = c / o - 1
        net = (1 + gross) * (1 - costs.sell_rate) / (1 + costs.buy_rate) - 1
        rows.append({"signal": days[i], "day": d, "drop": change.iloc[i], "gross": gross, "net": net, "event": event})
    out = pd.DataFrame(rows, columns=["signal", "day", "drop", "gross", "net", "event"])
    out.attrs["missing"] = int(missing)
    return out


def stats(t: pd.DataFrame) -> dict:
    """거래 평균과, 사건 단위 t값·가장 많이 번 사건 3개를 뺀 평균."""
    if t.empty:
        return {"n": 0, "events": 0, "gross": None, "net": None, "win": None, "t": None, "ex_top3": None}
    ev = t.groupby("event")["net"].mean().sort_values()
    sd = ev.std()
    rest = t[~t["event"].isin(ev.index[-3:])]["net"]
    return {"n": len(t), "events": len(ev), "gross": t["gross"].mean(), "net": t["net"].mean(), "win": (t["net"] > 0).mean(),
            "t": ev.mean() / (sd / math.sqrt(len(ev))) if len(ev) > 1 and sd > 0 else None,
            "ex_top3": rest.mean() if len(rest) else None}


def account(t: pd.DataFrame, days: pd.DatetimeIndex, capital: float = 10_000_000) -> pd.Series:
    """신호가 있는 날만 계좌 전부로 사고판 계좌 가치(나머지는 현금, 이자 0)."""
    r = pd.Series(0.0, index=days)
    r.loc[t["day"]] = t["net"].to_numpy()
    return capital * (1 + r).cumprod()
