"""오를 때만 2배 (실험 #40, docs/experiments.md 참고).

돈을 칸 수만큼 똑같이 나눈다. 칸마다 기준 지수가 200일 평균보다 2% 넘게 높아지면 그 칸을 켜고, 2% 넘게 낮아지면 끈다.
켠 칸은 배율 L = min(가장 큰 배율, 목표 흔들림 ÷ 최근 20일 흔들림)만큼, 끈 칸은 전부 피난처(단기채권)로 둔다.
2배 상품으로 L 배를 만들려면 칸의 L/2 만 2배 상품에 넣고 나머지는 피난처에 둔다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
import pandas as pd

from autotrade.data import Prices
from autotrade.strategies.base import Strategy


@dataclass(frozen=True)
class Slot:
    signal: str  # 흐름과 흔들림을 재는 지수(가격표 안의 열, 사고팔지 않음)
    hold: str  # 실제로 사는 상품
    leverage: float  # 그 상품의 배율(2배 상품이면 2)
    days_per_year: int = 252  # 흔들림을 1년으로 바꿀 때 쓰는 날 수(코인은 365)


class RisingTwoX(Strategy):
    name = "rising_2x"

    def __init__(self, slots: Sequence[Slot], safe: str, start: str | pd.Timestamp, ma: int = 200, band: float = 0.02,
                 target_vol: float = 0.40, vol_days: int = 20) -> None:
        if not slots:
            raise ValueError("칸이 하나 이상 있어야 합니다")
        self.slots, self.safe, self.start = list(slots), safe, pd.Timestamp(start)
        self.ma, self.band, self.target_vol, self.vol_days = ma, band, target_vol, vol_days

    def is_rising(self, close: np.ndarray) -> bool:
        """마지막으로 띠 밖으로 나간 쪽이 위인가. 띠 안에 있는 동안은 앞의 상태를 이어 간다."""
        n = self.ma
        if len(close) < n:
            return False
        total = np.concatenate([[0.0], np.cumsum(close)])
        mean = (total[n:] - total[:-n]) / n
        now = close[n - 1:]
        up, down = now > mean * (1 + self.band), now < mean * (1 - self.band)
        out = np.flatnonzero(up | down)
        return bool(len(out) and up[out[-1]])

    def exposure(self, close: np.ndarray, slot: Slot) -> float:
        """이 칸이 져야 할 배율(0 이면 피난처)."""
        if not self.is_rising(close):
            return 0.0
        last = close[-self.vol_days - 1:]
        vol = float(np.std(last[1:] / last[:-1] - 1, ddof=1)) * slot.days_per_year ** 0.5
        return min(slot.leverage, self.target_vol / vol) if vol > 0 else slot.leverage

    def target_weights(self, history: Prices) -> pd.Series:
        if history.dates[-1] < self.start:
            return pd.Series(dtype=float)
        share, weights = 1.0 / len(self.slots), {self.safe: 0.0}
        for s in self.slots:
            close = history.close[s.signal].to_numpy(dtype=float)
            part = share * self.exposure(close[~np.isnan(close)], s) / s.leverage
            weights[s.hold] = weights.get(s.hold, 0.0) + part
            weights[self.safe] += share - part
        return pd.Series(weights, dtype=float)


class FixedMix(Strategy):
    """정한 비중으로 계속 들고 있기(비교용). 얼마나 어긋나면 맞출지는 엔진의 min_trade_frac 이 정한다."""

    name = "fixed_mix"

    def __init__(self, weights: dict[str, float], start: str | pd.Timestamp) -> None:
        self.weights, self.start = dict(weights), pd.Timestamp(start)

    def target_weights(self, history: Prices) -> pd.Series:
        return pd.Series(self.weights if history.dates[-1] >= self.start else {}, dtype=float)
