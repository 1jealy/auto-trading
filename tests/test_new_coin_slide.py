"""#37: 들어가는 날, 손절, 펀딩비 방향, 사라진 코인, 미래 참조, 코인 고르기, 계좌."""
import numpy as np
import pandas as pd
import pytest

from autotrade.new_coin_slide import BTC, COIN, Rule, account, monthly_t, trades
from autotrade.new_perps import new_coins

D0 = pd.Timestamp("2024-01-01")
R = Rule(wait=3, hold=5)
COST = lambda p, b: COIN.sell_rate + COIN.buy_rate * p + BTC.buy_rate + BTC.sell_rate * b  # noqa: E731


def bars(sym, close, start=D0, open_=None):
    idx = pd.date_range(start, periods=len(close), freq="D")
    c = np.asarray(close, float)
    return pd.DataFrame({"symbol": sym, "date": idx, "open": c if open_ is None else open_, "high": c, "low": c, "close": c, "quote_volume": 1.0})


NOFUND = pd.DataFrame({"symbol": pd.Series(dtype=str), "t": pd.Series(dtype="datetime64[ns]"), "rate": pd.Series(dtype=float)})


def test_enters_on_fourth_day_open_and_holds_fixed_days():
    coin = [10, 50, 50, 50, 100, 90, 80, 70, 60, 50, 1, 1]
    k = pd.concat([bars("AUSDT", coin), bars("BTCUSDT", np.full(12, 100.0))])
    t = trades(pd.Series({"AUSDT": D0}), k, NOFUND, R)
    assert t.enter[0] == D0 + pd.Timedelta(days=4) and t.exit[0] == D0 + pd.Timedelta(days=9)
    assert t.coin[0] == pytest.approx(0.5) and t.ret[0] == pytest.approx(0.5 - COST(0.5, 1.0))
    k2 = k.copy()
    k2.loc[k2.date > t.exit[0], ["open", "close"]] = 999.0  # 나간 뒤 값은 결과에 영향 없음
    assert trades(pd.Series({"AUSDT": D0}), k2, NOFUND, R).ret[0] == t.ret[0]


def test_stop_uses_next_open_after_close_doubles():
    coin = [10, 10, 10, 10, 10, 21, 30, 5, 5, 5, 5, 5]
    k = pd.concat([bars("AUSDT", coin), bars("BTCUSDT", np.full(12, 100.0))])
    t = trades(pd.Series({"AUSDT": D0}), k, NOFUND, R)
    assert t.why[0] == "손절" and t.exit[0] == D0 + pd.Timedelta(days=6) and t.coin[0] == pytest.approx(-2.0)


def test_short_receives_positive_funding_and_btc_long_pays():
    k = pd.concat([bars("AUSDT", np.full(12, 10.0)), bars("BTCUSDT", np.full(12, 100.0))])
    e = D0 + pd.Timedelta(days=4)
    f = pd.DataFrame({"symbol": ["AUSDT", "AUSDT", "AUSDT", "BTCUSDT"], "t": [e, e + pd.Timedelta(hours=8), e + pd.Timedelta(days=5), e + pd.Timedelta(hours=8)],
                      "rate": [0.5, 0.01, 0.02, 0.001]})
    t = trades(pd.Series({"AUSDT": D0}), k, f, R)
    assert t.funding[0] == pytest.approx(0.01 + 0.02 - 0.001)  # 들어간 시각 것은 안 받고, 나가는 시각 것은 받는다


def test_vanished_coin_is_closed_at_last_price_and_unfinished_is_skipped():
    k = pd.concat([bars("AUSDT", [10] * 5 + [8, 6]), bars("BUSDT", [10] * 9, start=D0 + pd.Timedelta(days=3)), bars("BTCUSDT", np.full(12, 100.0))])
    t = trades(pd.Series({"AUSDT": D0, "BUSDT": D0 + pd.Timedelta(days=3)}), k, NOFUND, R)
    assert list(t.symbol) == ["AUSDT"] and t.why[0] == "사라짐" and t.coin[0] == pytest.approx(0.4)


def test_account_compounds_and_respects_slots():
    coin = [10, 10, 10, 10, 100, 90, 80, 70, 60, 50, 50, 50]
    k = pd.concat([bars("AUSDT", coin), bars("BUSDT", coin), bars("BTCUSDT", np.full(12, 100.0))])
    t = trades(pd.Series({"AUSDT": D0, "BUSDT": D0}), k, NOFUND, R)
    days = pd.date_range(D0, periods=12)
    eq, taken = account(t, days, Rule(wait=3, hold=5, size=0.1, slots=1))
    assert taken == [0] and eq.iloc[3] == 10_000 and eq.iloc[-1] == pytest.approx(10_000 * (1 + 0.1 * t.ret[0]))
    eq2, taken2 = account(t, days, Rule(wait=3, hold=5, size=0.1, slots=2))
    assert len(taken2) == 2 and eq2.iloc[-1] == pytest.approx(10_000 * (1 + 0.2 * t.ret[0]))


def test_new_coins_drops_stocks_pegs_and_first_month():
    def v(sym, start, weekend):
        d = bars(sym, np.full(60, 1.0), start=pd.Timestamp(start))
        d["quote_volume"] = np.where(d.date.dt.dayofweek >= 5, weekend, 1.0)
        return d
    k = pd.concat([v("OLDUSDT", "2020-01-05", 1), v("COINUSDT", "2026-01-05", 0.8), v("AAPLUSDT", "2026-02-02", 0.2),
                   v("EARLYUSDT", "2021-02-02", 0.2), v("PAXGUSDT", "2025-03-01", 1), v("BTCUSDT", "2020-03-01", 1)])
    assert list(new_coins(k).index) == ["EARLYUSDT", "COINUSDT"]


def test_monthly_t_groups_by_entry_month():
    t = pd.DataFrame({"enter": pd.to_datetime(["2024-01-05", "2024-01-09", "2024-02-05", "2024-03-05", "2024-04-05"]), "ret": [0.1, 0.3, 0.1, 0.05, -0.1]})
    s = monthly_t(t)
    assert s["months"] == 4 and s["n"] == 5 and s["ex_top3"] == pytest.approx(-0.1)
