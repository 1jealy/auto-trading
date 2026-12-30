"""#44 원화 상장날 팔기, #45 큰 발표 따라가기 — 1분봉으로 하는 하루 안 거래 계산(백테스트 전용, 주문 없음).

규칙과 합격 기준은 docs/experiments.md. 봉의 이름은 '시작 시각'이고 체결은 언제나 결정 뒤에 시작하는 봉의 시가다.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from autotrade.config import CostModel

M = pd.Timedelta(minutes=1)
WAIT, HOLD44, STOP = 5, 24 * 60, 0.20
WATCH, HOLD45, MOVE, BUSY = {"CPI": 30, "FOMC": 90}, 4 * 60, 0.005, 2.0


def trade(k: pd.DataFrame, side: int, start: pd.Timestamp, minutes: int, cost: CostModel, fund: pd.Series | None = None, stop: float | None = None) -> dict | None:
    """start 봉 시가에 들어가 minutes 뒤 봉 시가에 나온다. side=+1 사기, −1 팔기. ret 은 들어간 금액 대비, 비용·펀딩비 뺀 값.

    stop: 들어간 값에서 그만큼 불리해지면 나온다. 체결은 손절선과 '다음 봉 시가' 중 더 나쁜 쪽.
    """
    end = start + minutes * M
    w = k.loc[start:end]
    if w.empty or w.index[0] != start or w.index[-1] != end:
        return None
    px, out, at, hit = float(w["open"].iloc[0]), float(w["open"].iloc[-1]), end, False
    if stop is not None:
        line = px * (1 - side * stop)
        bad = (w["low"] <= line) if side > 0 else (w["high"] >= line)
        bad.iloc[-1] = False  # 마지막 봉은 시가에 이미 나온다
        if bad.any():
            i = int(np.argmax(bad.to_numpy()))
            nxt = float(w["open"].iloc[i + 1])
            out, at, hit = (min(line, nxt) if side > 0 else max(line, nxt)), w.index[i + 1], True
    one = cost.commission + cost.slippage
    gross = side * (out / px - 1)
    f = 0.0 if fund is None or fund.empty else -side * float(fund[(fund.index > start) & (fund.index <= at)].sum())
    return {"in": start, "out": at, "px": px, "exit": out, "gross": gross, "fund": f, "ret": gross + f - one * (1 + out / px), "stopped": hit}


def signal(k: pd.DataFrame, t: pd.Timestamp, watch: int) -> tuple[float, float]:
    """발표 순간 시가 → watch 분 뒤 시가의 움직임, 그 사이 거래량 ÷ 발표 전 같은 길이의 거래량."""
    v = k["volume"]
    return float(k["open"].loc[t + watch * M] / k["open"].loc[t] - 1), float(v.loc[t:t + (watch - 1) * M].sum() / v.loc[t - watch * M:t - M].sum())


def follow(k: pd.DataFrame, t: pd.Timestamp, watch: int, cost: CostModel, fund: pd.Series | None = None, hold: int = HOLD45, move: float = MOVE, busy: float = BUSY) -> dict | None:
    """#45: 발표 뒤 watch 분을 지켜보고, 크게(move) 움직였고 거래가 몰렸으면(busy) 1분 뒤 같은 방향으로 들어간다."""
    mv, vr = signal(k, t, watch)
    if abs(mv) < move or vr < busy:
        return None
    r = trade(k, 1 if mv > 0 else -1, t + (watch + 1) * M, hold, cost, fund)
    return r and {**r, "side": 1 if mv > 0 else -1, "move": mv, "busy": vr}


def month_t(ret: pd.Series, when: pd.Series) -> float:
    """같은 달 거래는 한 덩이로 묶은 t값."""
    m = ret.groupby(pd.DatetimeIndex(when).to_period("M")).mean()
    return float(m.mean() / m.std(ddof=1) * len(m) ** 0.5) if len(m) > 2 else float("nan")


def account(t: pd.DataFrame, days: pd.DatetimeIndex, part: float) -> pd.Series:
    """거래마다 그때 계좌의 part 만큼. 손익은 나온 날에 적는다(하루 안에 끝나는 거래라 도중 평가 손실은 빠진다)."""
    d = t.groupby(t["out"].dt.normalize())["ret"].sum() * part
    return (1 + d.reindex(days, fill_value=0.0)).cumprod()
