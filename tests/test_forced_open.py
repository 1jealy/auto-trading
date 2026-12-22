"""#35: 이틀 뒤 시가→종가만 쓰는지, 비용·사건 묶음·빠진 자료 처리."""
import pandas as pd
import pytest

from autotrade.config import CostModel
from autotrade.forced_open import account, stats, trades

COSTS = CostModel(commission=0.00015, sell_tax=0.0, slippage=0.0005)
DAYS = pd.bdate_range("2024-01-01", periods=30)


def make(drops: dict[int, float]):
    ch = pd.Series(0.0, index=DAYS)
    for i, v in drops.items():
        ch.iloc[i] = v
    close = 100 * (1 + ch).cumprod()
    etf = pd.DataFrame({"Open": 100.0, "Close": 100.0}, index=DAYS)
    return close, etf


def test_buys_two_days_later_at_open_and_sells_same_close():
    ix, etf = make({5: -0.04})
    etf.iloc[7] = [100.0, 103.0]
    t = trades(ix, etf, COSTS)
    assert list(t["day"]) == [DAYS[7]] and t["gross"].iloc[0] == pytest.approx(0.03)
    assert t["net"].iloc[0] == pytest.approx(1.03 * (1 - 0.00065) / (1 + 0.00065) - 1)
    # 사는 날 이후의 지수·ETF 값을 바꿔도 결과가 같다(미래 참조 없음)
    ix2, etf2 = ix.copy(), etf.copy()
    ix2.iloc[7:] *= 1.5
    etf2.iloc[8:] = 1.0
    pd.testing.assert_frame_equal(trades(ix2, etf2, COSTS), t)


def test_threshold_events_and_missing_days():
    ix, etf = make({5: -0.0299, 8: -0.031, 10: -0.05, 20: -0.04, 29: -0.09})
    etf.loc[DAYS[12], "Open"] = float("nan")
    t = trades(ix, etf, COSTS)
    assert list(t["signal"]) == [DAYS[8], DAYS[20]] and t.attrs["missing"] == 1  # 마지막 날 신호는 살 날이 없음
    assert list(t["event"]) == [0, 1]
    ix, etf = make({8: -0.031, 10: -0.05, 20: -0.04})
    assert list(trades(ix, etf, COSTS)["event"]) == [0, 0, 1]


def test_stats_and_account():
    t = pd.DataFrame({"day": DAYS[:5], "gross": [0.01] * 5, "net": [0.10, 0.02, 0.03, 0.04, -0.01], "event": [0, 1, 2, 3, 4]})
    s = stats(t)
    assert s["events"] == 5 and s["ex_top3"] == pytest.approx(0.005) and s["win"] == pytest.approx(0.8)
    eq = account(t, DAYS)
    assert eq.iloc[-1] == pytest.approx(10_000_000 * 1.1 * 1.02 * 1.03 * 1.04 * 0.99)
    assert stats(t.iloc[:0])["n"] == 0
