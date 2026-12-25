"""#40 오를 때만 2배: 흐름 띠, 흔들림에 따른 배율, 미래 참조 금지, 종목별 비용, 흉내 낸 2배 상품."""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from autotrade import CostModel, Prices, run_backtest
from autotrade.strategies import FixedMix, RisingTwoX, Slot

SLOT = Slot("S", "X2", 2.0)


def frame(signal, x2=None, safe=None):
    i = pd.bdate_range("2020-01-01", periods=len(signal))
    c = pd.DataFrame({"S": signal, "X2": signal if x2 is None else x2, "SAFE": 100.0 if safe is None else safe}, index=i, dtype=float)
    return Prices(c.assign(S=np.nan), c)


def strat(**k):
    return RisingTwoX([SLOT], "SAFE", "2020-01-01", **{"ma": 5, "vol_days": 3, **k})


def test_band_keeps_previous_state_until_price_leaves_it():
    s = strat(band=0.02)
    flat = [100.0] * 5
    assert not s.is_rising(np.array(flat))  # 띠 안에서 시작하면 켜지 않음
    up = flat + [110.0]
    assert s.is_rising(np.array(up))
    inside = up + [103.5]  # 평균 102.7 의 위아래 2% 안 → 앞 상태(켬) 유지
    assert s.is_rising(np.array(inside))
    assert not s.is_rising(np.array(inside + [90.0]))
    assert not s.is_rising(np.array([1.0, 2.0]))  # 자료가 모자라면 끔


def test_exposure_shrinks_when_market_shakes_and_never_exceeds_product():
    calm = np.array([100, 100.5, 101.2, 101.9, 102.8, 105.0, 106.0, 107.1])
    wild = np.array([100, 100, 100, 100, 100, 112.0, 104.0, 118.0])
    s = strat()
    assert s.exposure(calm, SLOT) == 2.0
    r = wild[-3:] / wild[-4:-1] - 1
    assert s.exposure(wild, SLOT) == pytest.approx(0.40 / (np.std(r, ddof=1) * 252 ** 0.5)) and s.exposure(wild, SLOT) < 2
    w = s.target_weights(frame(wild))
    assert w["X2"] == pytest.approx(s.exposure(wild, SLOT) / 2) and w.sum() == pytest.approx(1.0)
    assert s.target_weights(frame(wild[::-1].copy()))["SAFE"] == 1.0  # 내리는 흐름이면 전부 피난처


def test_future_prices_do_not_change_past_decisions():
    rng = np.random.default_rng(1)
    p = 100 * np.cumprod(1 + rng.normal(0.001, 0.02, 120))
    q = p.copy()
    q[80:] *= 3
    a, b = (run_backtest(frame(x), strat(), "D", integer_shares=False) for x in (p, q))
    pd.testing.assert_frame_equal(a.decisions.iloc[:80], b.decisions.iloc[:80])


def test_costs_by_ticker_only_changes_named_ticker():
    px = frame(np.linspace(100, 130, 12))
    base, high = CostModel(0.001, 0.0, 0.0), CostModel(0.01, 0.0, 0.0)
    mix = FixedMix({"X2": 0.5, "SAFE": 0.5}, "2020-01-01")
    same = run_backtest(px, mix, "D", base, integer_shares=False, min_trade_frac=0.4)
    named = run_backtest(px, mix, "D", base, integer_shares=False, min_trade_frac=0.4, costs_by_ticker={"X2": high})
    t = named.trades.set_index("ticker")
    assert t.loc["X2", "cost"] == pytest.approx(t.loc["X2", "amount"] * 0.01)
    assert t.loc["SAFE", "cost"] == pytest.approx(t.loc["SAFE", "amount"] * 0.001)
    assert named.total_cost > same.total_cost
    pd.testing.assert_series_equal(same.equity, run_backtest(px, mix, "D", base, integer_shares=False, min_trade_frac=0.4, costs_by_ticker={}).equity)
    with pytest.raises(ValueError):
        run_backtest(px, mix, "D", base, costs_by_ticker={"없음": high})


def test_made_up_double_fund_moves_twice_and_pays_interest():
    spec = importlib.util.spec_from_file_location("exp40", Path(__file__).resolve().parents[1] / "scripts" / "exp40_rising_2x.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    i = pd.to_datetime(["2020-01-02", "2020-01-03", "2020-01-06"])
    base = pd.DataFrame({"Open": [100, 101, 110.0], "Close": [100, 110, 99.0]}, index=i)
    out = m.double(base, pd.Series(0.0, index=i), 0.0)
    assert out.Close.tolist() == pytest.approx([1.0, 1.2, 0.96])  # +10% → +20%, −10% → −20%
    assert out.Open.tolist()[1:] == pytest.approx([1.02, 1.2])
    paid = m.double(base, pd.Series(0.0365, index=i), 0.0365)
    assert paid.Close.iloc[1] == pytest.approx(1.2 - 0.0002)  # 하루치 이자와 보수
