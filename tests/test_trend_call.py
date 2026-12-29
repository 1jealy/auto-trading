"""#42 콜옵션 계산: 미래 참조 금지, 체결 시점, 한 해 한도."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from autotrade import trend_call as tc


def make(path, above=True, start="2024-01-01"):
    p = np.asarray(path, float)
    return pd.DataFrame({"open": p, "close": p, "vol": 60.0, "funding": 0.0, "go": above}, index=pd.date_range(start, periods=len(p)))


def test_losing_streak_stops_at_three_and_restarts_next_year():
    d = make([100.0] * 500)
    eq, log = tc.calls(d, trend=False)
    assert [x["in"].year for x in log[:4]] == [2024, 2024, 2024, 2025] and log[3]["in"] == pd.Timestamp("2025-01-01")
    assert eq["2024-12-31"] == pytest.approx(0.9 ** 3)  # 네 번째는 -34.4%가 되므로 사지 않는다


def test_big_win_first_keeps_buying():
    d = make([100.0] * 30 + [200.0] * 300)
    _, log = tc.calls(d, trend=False)
    assert log[0]["mult"] > 10 and len(log) > 4  # 연초보다 넉넉히 위에 있는 동안은 세 번 넘게 잃어도 계속


def test_buys_the_open_after_the_signal_and_holds_to_expiry():
    above = np.zeros(100, bool)
    above[11] = True  # 하루만 위였다가 바로 내려가도 만기까지 든다
    d = make(np.linspace(100, 199, 100), above)
    _, log = tc.calls(d)
    assert len(log) == 1 and log[0]["in"] == d.index[11] and log[0]["s"] == d["open"].iloc[11] and log[0]["out"] == d.index[41]
    pay = d["open"].iloc[41] - log[0]["k"]
    unit = tc.option_price(log[0]["s"], log[0]["k"], 30, 0.6) * 1.04 + log[0]["s"] * 0.0003
    assert log[0]["mult"] == pytest.approx((pay - d["open"].iloc[41] * 0.00015) / unit)


def test_future_prices_do_not_change_the_past():
    rng = np.random.default_rng(1)
    p = 100 * np.exp(np.cumsum(rng.normal(0, 0.03, 400)))
    d = make(p)
    d["go"] = tc.signal(d["close"])
    e = d.copy()
    e.iloc[250:, :2] *= 3
    e["go"] = tc.signal(e["close"])
    for f in (lambda x: tc.calls(x)[0], lambda x: tc.lever(x, 2, True, True), lambda x: tc.lever(x, 1, True, False)):
        assert np.allclose(f(d).iloc[:250], f(e).iloc[:250])


def test_leverage_costs_and_funding():
    d = make(100 * 1.01 ** np.arange(50))
    assert tc.lever(d, 1, False, False).iloc[-1] == pytest.approx(1.01 ** 49 * (1 - tc.SIDE) ** 2, rel=1e-4)
    d["funding"] = 0.001
    assert tc.lever(d, 2, False, True).iloc[-1] < 1.018 ** 49 and tc.lever(d, 2, False, True).iloc[-1] == pytest.approx(1.018 ** 49, rel=0.003)


def test_skipping_the_best_option_is_like_never_buying_it():
    d = make([100.0] * 30 + [200.0] * 40)
    assert tc.calls(d, trend=False)[0].iloc[-1] > 1.5
    assert tc.calls(d, trend=False, skip=0)[0].iloc[40] <= 1.0
