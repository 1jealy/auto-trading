"""관찰 '크게 버는 모양' 계산: 공식과 손실 한도 확인 (자료는 받지 않음)."""

from __future__ import annotations

import importlib.util
import math
from pathlib import Path

import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location("obs_payoff", Path(__file__).resolve().parents[1] / "scripts" / "obs_payoff.py")
obs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(obs)


def _d(path):
    return pd.DataFrame({"close": path, "low": path, "vol": 50.0, "funding": 0.0}, index=pd.date_range("2024-01-01", periods=len(path)))


def test_option_price_parity_and_size():
    c, p = obs.option_price(100, 110, 30, 0.6), obs.option_price(100, 110, 30, 0.6, call=False)
    assert c - p == pytest.approx(100 - 110 * math.exp(-0.05 * 30 / 365))
    assert obs.option_price(100, 100, 30, 0.6, carry=0) == pytest.approx(0.4 * 60 * math.sqrt(30 / 365), rel=0.01)


def test_ticket_loss_is_limited_to_what_was_paid():
    crash = _d([100.0 * 0.98 ** i for i in range(91)])
    assert obs.tickets(crash, 0, 0.10) == pytest.approx(0.9 ** 3) and obs.tickets(crash, 0, 0.10, up=0.15) == pytest.approx(0.9 ** 3)
    assert obs.tickets(crash, 0, 0.10, both=True) > 1.5  # 내려도 버는 쪽이 있음
    assert obs.lever(crash, 0, 3) < 0.05


def test_leverage_one_is_just_holding():
    up = _d([100.0 * 1.01 ** i for i in range(91)])
    assert obs.lever(up, 0, 1) == pytest.approx(1.01 ** 90 * (1 - obs.SIDE) ** 2)
