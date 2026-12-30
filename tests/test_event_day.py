import numpy as np
import pandas as pd
import pytest

from autotrade.config import CostModel
from autotrade.event_day import M, account, follow, month_t, trade

ZERO = CostModel.zero()
T = pd.Timestamp("2024-01-10 12:00")


def bars(prices, start=T, vol=1.0):
    p = np.asarray(prices, float)
    return pd.DataFrame({"open": p, "high": p, "low": p, "close": p, "volume": vol}, index=pd.date_range(start, periods=len(p), freq="min"))


def test_short_earns_when_price_falls_and_pays_cost_on_both_sides():
    k = bars([100, 100, 90])
    assert trade(k, -1, T, 2, ZERO)["ret"] == pytest.approx(0.10)
    c = CostModel(commission=0.001, sell_tax=0.0, slippage=0.001)
    assert trade(k, -1, T, 2, c)["ret"] == pytest.approx(0.10 - 0.002 * 1.9)


def test_stop_fills_at_worse_of_line_and_next_open():
    k = bars([100, 100, 100, 100])
    k.iloc[1, 1] = 125  # 고가만 손절선을 넘음 → 다음 봉 시가(100)보다 나쁜 손절선(120)
    r = trade(k, -1, T, 3, ZERO, stop=0.2)
    assert r["stopped"] and r["exit"] == pytest.approx(120) and r["out"] == T + 2 * M
    k.iloc[2, 0] = 140  # 다음 봉이 더 높이 열리면 그 값
    assert trade(k, -1, T, 3, ZERO, stop=0.2)["ret"] == pytest.approx(-0.40)
    k2 = bars([100, 100, 130])  # 나오기로 한 봉의 고가는 손절로 세지 않는다
    assert not trade(k2, -1, T, 2, ZERO, stop=0.2)["stopped"]


def test_funding_goes_to_short_only_while_holding():
    fund = pd.Series([0.01, 0.02, 0.04], index=[T, T + M, T + 5 * M])
    k = bars([100] * 4)
    assert trade(k, -1, T, 3, ZERO, fund)["ret"] == pytest.approx(0.02)
    assert trade(k, 1, T, 3, ZERO, fund)["ret"] == pytest.approx(-0.02)


def test_missing_bars_mean_no_trade():
    assert trade(bars([100] * 3), -1, T, 5, ZERO) is None


def test_follow_uses_only_the_watch_window_and_enters_after_it():
    n = 30
    k = bars([100] * 30 + [100 + i * 0.1 for i in range(31)] + [103] * 300, T - n * M)
    k.loc[T:, "volume"] = 5.0
    r = follow(k, T, 30, ZERO, hold=10)
    assert r["side"] == 1 and r["in"] == T + 31 * M and r["move"] == pytest.approx(0.03)
    later = k.copy()
    later.loc[T + 31 * M:, ["open", "high", "low", "close"]] = 50.0  # 뒤의 값이 바뀌어도 결정은 같다
    q = follow(later, T, 30, ZERO, hold=10)
    assert (q["side"], q["move"], q["busy"]) == (r["side"], r["move"], r["busy"])
    assert follow(k.assign(volume=1.0), T, 30, ZERO, hold=10) is None  # 거래가 안 몰리면 안 산다
    assert follow(bars([100] * 400, T - n * M), T, 30, ZERO, hold=10) is None


def test_month_t_groups_same_month():
    when = pd.to_datetime(["2024-01-02"] * 50 + ["2024-02-02", "2024-03-02"])
    assert month_t(pd.Series([0.1] * 50 + [-0.1, 0.0]), when) == pytest.approx(0.0)


def test_account_books_profit_on_exit_day():
    t = pd.DataFrame({"out": [T, T + pd.Timedelta(days=1)], "ret": [0.1, -0.1]})
    eq = account(t, pd.date_range("2024-01-09", periods=3), 0.5)
    assert eq.tolist() == pytest.approx([1.0, 1.05, 1.05 * 0.95])
