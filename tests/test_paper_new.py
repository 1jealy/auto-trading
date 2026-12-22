"""#29~#33 모의 전략: 미래 참조 없음, 신호·띠·보유 기간, 사람 판단 시점, 그냥 보유 대조군."""
import numpy as np
import pandas as pd
import pytest

from autotrade.data import Prices
from autotrade.paper import slow


def prices(close: dict, start="2026-06-01"):
    idx = pd.date_range(start, periods=len(next(iter(close.values()))), freq="D")
    c = pd.DataFrame(close, index=idx)
    return Prices(c.copy(), c.copy())


def with_cols(p: Prices, **cols):
    c, o = p.close.copy(), p.open.copy()
    for k, v in cols.items():
        c[k] = v
        o[k] = np.nan
    return Prices(o, c)


def test_funding_dip_buys_on_low_and_sells_three_days_after_last_signal():
    n = 200
    f = 0.0001 + np.random.default_rng(0).uniform(0, 0.0001, n)  # 실제처럼 값이 조금씩 다름
    f[150:] = 0.00015 + np.random.default_rng(1).uniform(0, 0.00005, n - 150)  # 시작 뒤에는 하위 10% 위
    sig = 180
    f[sig] = -0.0005
    p = with_cols(prices({slow.BTC: np.linspace(100, 120, n)}), **{slow.FUNDING: f})
    start = p.dates[150]
    s = slow.FundingDip(start)
    assert s.walk(p.until(p.dates[sig]))[0] is True
    assert s.walk(p.until(p.dates[sig + 2]))[0] is True
    assert s.walk(p.until(p.dates[sig + 3]))[0] is False  # 신호 뒤 3일
    # 미래 참조 없음: 신호 전날까지만 보면 안 산다
    assert s.walk(p.until(p.dates[sig - 1]))[0] is False


def test_kimchi_dip_exits_on_median_or_seven_days():
    n = 200
    k = np.full(n, 0.02) + np.sin(np.arange(n)) * 0.001
    k[180] = -0.01
    p = with_cols(prices({slow.BTC: np.full(n, 100.0)}), **{slow.KIMCHI: k})
    s = slow.KimchiDip(p.dates[150])
    assert s.walk(p.until(p.dates[180]))[0] is True
    # 다음 날 김프가 평소(가운데 값 근처)로 돌아오면 판다
    held = [s.walk(p.until(p.dates[180 + i]))[0] for i in range(1, 9)]
    assert False in held and held.index(False) <= 7


def test_trend_basket_band_and_btc_filter():
    n = 140
    up = np.concatenate([np.full(70, 100.0), np.linspace(100, 130, 70)])
    alt = np.concatenate([np.full(70, 50.0), np.linspace(50, 70, 70)])
    p = prices({slow.BTC: up, "KRW-AAA": alt})
    s = slow.TrendBasket(p.dates[60], coins=[slow.BTC, "KRW-AAA"])
    final, rows = s.walk(p)
    assert final[slow.BTC] and final["KRW-AAA"]
    w = s.target_weights(p)
    assert w[slow.BTC] == pytest.approx(0.5)  # 칸마다 1/코인 수
    # 비트코인이 무너지면 알트도 판다
    down = np.concatenate([up, np.linspace(130, 80, 30)])
    alt2 = np.concatenate([alt, np.full(30, 75.0)])
    p2 = prices({slow.BTC: down, "KRW-AAA": alt2})
    final2, _ = slow.TrendBasket(p2.dates[60], coins=[slow.BTC, "KRW-AAA"]).walk(p2)
    assert not final2["KRW-AAA"]


def test_overrides_apply_only_after_pressed():
    n = 140
    p = prices({slow.BTC: np.concatenate([np.full(70, 100.0), np.linspace(100, 130, 70)]),
                "KRW-AAA": np.concatenate([np.full(70, 50.0), np.linspace(50, 70, 70)])})
    pressed = (p.dates[130] + pd.Timedelta(hours=3)).timestamp()  # 130번째 날 도중에 '금지'
    q = slow.with_overrides(p, [(pressed, "KRW-AAA", -1)], coins=[slow.BTC, "KRW-AAA"])
    s = slow.TrendBasket(p.dates[60], coins=[slow.BTC, "KRW-AAA"], use_overrides=True)
    assert s.walk(q.until(p.dates[129]))[0]["KRW-AAA"] is True   # 누르기 전 결정은 그대로
    assert s.walk(q.until(p.dates[130]))[0]["KRW-AAA"] is False  # 누른 날 캔들이 끝난 뒤 결정부터


def test_vol_target_weight_caps_at_one_and_shrinks_when_volatile():
    n = 120
    rng = np.random.default_rng(1)
    calm = 100 * np.cumprod(1 + 0.004 + rng.normal(0, 0.005, n))
    p = prices({slow.BTC: calm})
    w, last = slow.VolTargetTrend(p.dates[70]).walk(p)
    assert w == pytest.approx(1.0)
    wild = 100 * np.cumprod(1 + 0.006 + rng.normal(0, 0.06, n))
    w2, last2 = slow.VolTargetTrend(p.dates[70]).walk(prices({slow.BTC: wild}))
    assert 0 <= w2 < 1


def test_hold_from_start_keeps_initial_amounts():
    p = prices({"KRW-A": [10.0, 10, 20, 20], "KRW-B": [10.0, 10, 10, 10]})
    w = slow.HoldFromStart(p.dates[1]).target_weights(p)
    assert w["KRW-A"] == pytest.approx(2 / 3)  # 처음 반반 → A 가 두 배가 되면 2:1


# ── #33 화면 자료 ──
def _frame(closes, start="2026-09-01"):
    idx = pd.date_range(start, periods=len(closes), freq="D")
    c = pd.Series(closes, index=idx, dtype=float)
    return pd.DataFrame({"Open": c, "High": c * 1.01, "Low": c * 0.99, "Close": c, "Volume": 1.0, "Value": 2e8})


def test_coin_charts_uses_finished_bars_for_facts():
    f = _frame([100.0] * 100 + [110.0, 500.0])  # 마지막 줄 500 은 진행 중인 오늘
    ev = [{"t": f.index[100].timestamp() + 3600, "coin": "KRW-BTC", "action": -1, "reason": "이유"}]
    d = slow.coin_charts({"KRW-BTC": f}, ev, done=f.index[100])["KRW-BTC"]
    assert d["price"] == 500.0 and d["open_bar"] and len(d["bars"]) == 102
    ma = (59 * 100 + 110) / 60
    assert d["facts"]["close"] == 110.0 and abs(d["facts"]["ma"] - ma) < 1e-9
    assert abs(d["facts"]["buy_line"] - ma * 1.02) < 1e-9 and abs(d["facts"]["chg7"] - 0.1) < 1e-9
    assert d["bars"][0][6] is None and d["marks"][0]["date"] == f.index[100].strftime("%Y-%m-%d")


def test_judge_overrides_measures_from_first_fill_to_next_decision():
    idx = pd.date_range("2026-12-20", periods=10, freq="D")
    px = pd.DataFrame({"KRW-BTC": [100.0 + i for i in range(10)]}, index=idx)
    p = Prices(px, px + 0.5)
    at = lambda day, h=1: pd.Timestamp(day).timestamp() + h * 3600  # noqa: E731
    ev = [{"t": at("2026-12-20"), "coin": "KRW-BTC", "action": -1, "reason": "a"},   # 시작 전 → 첫 결정(12-23) 다음 날 12-24 시가
          {"t": at("2026-12-26"), "coin": "KRW-BTC", "action": 0, "reason": ""},      # 12-27 시가부터
          {"t": at("2026-12-29"), "coin": "KRW-BTC", "action": 1, "reason": "b"}]     # 아직 체결 전
    out = slow.judge_overrides(ev, p)
    assert abs(out[0]["move"] - (107 / 104 - 1)) < 1e-9
    assert abs(out[1]["move"] - (109.5 / 107 - 1)) < 1e-9
    assert out[2]["move"] is None and [o["active"] for o in out] == [False, False, True]


def test_engine_shortcut_when_nothing_to_do():
    from autotrade.config import CostModel
    from autotrade.engine import _execute

    px, none = pd.Series({"A": 10.0}), pd.Series(dtype=float)
    assert _execute(none, None, px, px, 100.0, pd.Series({"A": 0.0}), CostModel(), True) == (100.0, [], 0.0)
    cash, trades, _ = _execute(none, None, px, px, 100.0, pd.Series({"A": 3.0}), CostModel(), True)
    assert trades[0]["side"] == "sell" and cash > 100  # 들고 있으면 평소처럼 판다


def test_view_cache_and_scoreboard():
    import time

    from autotrade.paper import view

    calls = []
    f = lambda: calls.append(1) or len(calls)  # noqa: E731
    name = ("시험", object())
    assert view.cached(name, 1, 60, f) == 1 and view.cached(name, 2, 60, f) == 1  # ttl 안이면 지난 값
    assert view.cached(name, 2, 0, f) == 2 and view.cached(name, 2, 0, f) == 2     # 기록이 그대로면 다시 안 함
    view._CACHE[name] = (time.monotonic() - 100, 2, 2)
    assert view.cached(name, 3, 60, f) == 2  # 지난 값을 먼저 주고 뒤에서 계산
    for _ in range(100):
        if view._CACHE[name][2] == 3:
            break
        time.sleep(0.01)
    assert view.cached(name, 3, 60, f) == 3

    item = lambda k, kind, ret, controls=(), n=1: {"key": k, "name": k, "kind": kind, "controls": list(controls), "ret": ret, "value": 1,  # noqa: E731
                                                   "max_drawdown": -0.1, "trades": [0] * n, "started": True, "start": "2026-11-15",
                                                   "holdings": [], "curve": [["2026-11-14", 1], ["2026-11-15", 1]]}
    rows = view.scoreboard({}, {"items": {"a": item("a", "strategy", 0.0, ["c", "d"], 0), "c": item("c", "control", -0.3),
                                          "d": item("d", "control", -0.1)}})
    a = next(r for r in rows if r["key"] == "a")
    assert a["against"] == "d" and abs(a["diff"] - 0.1) < 1e-9 and rows[0]["key"] == "a"


def test_next_decision_waits_for_start_day():
    from datetime import datetime, timezone

    from autotrade.paper.run import next_times

    t = next_times(datetime(2026, 12, 22, 10, tzinfo=timezone.utc))
    assert t["s33"] == datetime(2026, 12, 24, tzinfo=timezone.utc).timestamp()  # 12-23 봉이 끝나는 때
    assert t["s13"] == datetime(2026, 12, 23, tzinfo=timezone.utc).timestamp()
    t = next_times(datetime(2026, 12, 25, 10, tzinfo=timezone.utc))
    assert t["s33"] == t["s13"]


def test_tape_keeps_only_recent_points():
    from autotrade.paper.tape import Tape

    tp = Tape(keep=10)
    for i in range(30):
        tp.add("BTC", float(i), 2.0, 101.0, 99.0)
    assert [r[0] for r in tp.since("BTC", 0)] == [float(i) for i in range(19, 30)]
    assert [r[0] for r in tp.since("BTC", 27)] == [28.0, 29.0] and tp.since("없음", 0) == []
    assert [r[0] for r in tp.clip("BTC", 21, 23)] == [21.0, 22.0, 23.0] and tp.ratio("BTC") == 50.0
