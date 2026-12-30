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


# ── #34 테더 김프 주차장 · #36 내 판단 거꾸로 ──
def _tether(premium, fx=None):
    idx = pd.date_range("2026-08-01", periods=len(premium), freq="D")
    rate = pd.Series(1400.0 if fx is None else fx, index=idx.union([idx[0] - pd.Timedelta(days=1)])).ffill()
    known = slow.previous_close(rate, idx)
    px = pd.DataFrame({slow.USDT: known * (1 + np.asarray(premium))}, index=idx)
    return slow.with_tether(Prices(px.copy(), px.copy()), rate)


def test_tether_buys_only_when_low_and_far_below_median_then_waits_for_median():
    base = 0.01 + np.sin(np.arange(160)) * 0.001
    k = base.copy()
    k[120] = 0.007          # 하위 10% 지만 가운데 값보다 0.3%p 만 쌈 → 안 산다
    k[130:150] = 0.002      # 0.8%p 쌈 → 산다. 날짜 제한 없음
    p = _tether(k)
    s = slow.TetherPark(p.dates[100])
    assert s.walk(p.until(p.dates[120]))[0] is False
    assert s.walk(p.until(p.dates[129]))[0] is False  # 미래 참조 없음
    assert s.walk(p.until(p.dates[130]))[0] is True and s.walk(p.until(p.dates[149]))[0] is True
    held = [s.walk(p.until(d))[0] for d in p.dates[150:157]]
    assert held[-1] is False


def test_tether_rate_uses_only_confirmed_fx_and_premium_only_ignores_fx():
    n = 160
    k = np.full(n, 0.01) + np.sin(np.arange(n)) * 0.001
    k[130:140] = 0.0
    days = pd.date_range("2026-08-01", periods=n, freq="D")
    fx = pd.Series(np.linspace(1400, 1300, n), index=days)
    q = slow.with_tether(Prices(pd.DataFrame({slow.USDT: 1400.0}, index=days), pd.DataFrame({slow.USDT: 1400.0}, index=days)), fx)
    assert pd.isna(q.close[slow.FX].iloc[0]) and q.close[slow.FX].iloc[5] == fx.iloc[4]  # 그날 환율은 아직 모름
    p = _tether(k, np.linspace(1400, 1300, n + 1))  # 환율은 계속 내려감
    from autotrade.engine import run_backtest
    res = run_backtest(p, slow.TetherPark(p.dates[100]), "D", slow.COIN_COSTS, 1e7, integer_shares=False, min_trade_frac=0.03)
    out = slow.premium_only(res.trades, p, slow.COIN_COSTS)
    assert len(out) == 1
    b, s = res.trades.date.iloc[0], res.trades.date.iloc[1]
    i, j = p.dates.get_loc(b), p.dates.get_loc(s)
    assert i == 131 and out[0] == pytest.approx((1 + k[j]) / (1 + k[i]) - 1 - 0.003)
    assert res.equity.iloc[-1] < 1e7 * (1 + out[0])  # 계좌는 환율이 내린 만큼 더 나쁨


def _fake_market(monkeypatch, end="2026-12-27"):
    """진짜 인터넷 대신 정해 둔 시세로 compute_slow 를 돌린다."""
    from autotrade.paper import run

    idx = pd.date_range("2026-07-01", end, freq="D")
    rng = np.random.default_rng(7)

    def frame(m):
        c = pd.Series(1400 + rng.normal(0, 3, len(idx)) if m == slow.USDT else np.linspace(100, 160, len(idx)), index=idx)
        return pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1.0, "Value": 1e9})

    def crypto(markets=slow.COINS4, start=None, session=None, frames=None):
        got = {m: frame(m) for m in markets}
        if frames is not None:
            frames.update(got)
        t = pd.DataFrame({m: f["Close"] for m, f in got.items()})
        return Prices(t.copy(), t)

    monkeypatch.setattr(run, "crypto_prices", crypto)
    monkeypatch.setattr(run, "etf_prices", lambda: (_ for _ in ()).throw(RuntimeError("안 씀")))
    monkeypatch.setattr(run, "small_prices", lambda: (_ for _ in ()).throw(RuntimeError("안 씀")))
    monkeypatch.setattr(run, "rising_prices", lambda feeds: (_ for _ in ()).throw(RuntimeError("안 씀")))  # 빠뜨리면 시험이 진짜 인터넷에 나간다

    class F:
        s = None
        funding = staticmethod(lambda: pd.Series(0.0001, index=pd.date_range("2026-07-01", end, freq="8h")))
        usdt_daily = staticmethod(lambda: pd.Series(np.linspace(0.07, 0.11, len(idx)), index=idx))
        usdkrw_daily = staticmethod(lambda: pd.Series(1390.0, index=idx))
    return run, F()


def test_opposite_account_flips_only_pressed_coins(monkeypatch, tmp_path):
    from autotrade.paper.store import Store

    monkeypatch.setenv("PAPER_DATA_DIR", str(tmp_path))
    run, feeds = _fake_market(monkeypatch)
    monkeypatch.setattr(run, "COINS_PATH", tmp_path / "coins10.json")
    st = Store(tmp_path / "t.db")
    t = pd.Timestamp("2026-12-23 05:00").timestamp()
    st.add_override("s33", "KRW-BTC", -1, "시험", t=t)
    items = run.compute_slow(feeds, st)["items"]
    held = lambda k: {h["ticker"] for h in items[k]["holdings"]}  # noqa: E731
    assert not [k for k in ("s31", "s33", "s34", "s36", "c_usdt") if items[k].get("error")]
    assert held("s31") == set(slow.COINS10)                      # 규칙은 모두 보유
    assert held("s33") == set(slow.COINS10) - {"KRW-BTC"}        # 내가 막은 것
    assert held("s36") == set(slow.COINS10)                      # 거꾸로 = 들고 가기
    st.add_override("s33", "KRW-ETH", 1, "시험", t=t)
    items = run.compute_slow(feeds, Store(tmp_path / "t.db"))["items"]
    held2 = {h["ticker"] for h in items["s36"]["holdings"]}
    assert held2 == set(slow.COINS10) - {"KRW-ETH"} and "overrides" not in items["s36"] and items["s33"]["overrides"]
    assert items["s34"]["explain"]["mid"] is not None and items["c_usdt"]["holdings"][0]["ticker"] == slow.USDT


def test_history_window_starts_before_first_decisions():
    """몇 달 뒤에도 시작 전 90일 자료가 남아 있어야 지난 결정이 그대로다."""
    from autotrade.paper import run

    assert (slow.START_COIN - run.HISTORY_FROM).days >= 100 and (slow.START_ETF - run.ETF_FROM).days >= 200


def test_opposite_account_is_hidden_from_home():
    from autotrade.paper import view

    it = lambda k: {"key": k, "name": k, "kind": "strategy", "controls": [], "ret": 0.1, "value": 1, "max_drawdown": 0,  # noqa: E731
                    "trades": [{"date": "2026-12-24", "side": "buy", "name": "BTC", "amount": 1}], "started": True,
                    "start": "2026-12-23", "holdings": [], "curve": [["2026-12-23", 1], ["2026-12-24", 1]]}
    slow_d = {"items": {"s33": it("s33"), "s36": it("s36")}}
    assert {r["key"]: r["home"] for r in view.scoreboard({}, slow_d)} == {"s33": True, "s36": False}

    class S:
        trades = staticmethod(lambda *a: [])
    assert [r["key"] for r in view.recent_moves(S(), "okx_swap", slow_d)] == ["s33"]


# ── #38 면제된 회사 줍기 ──
def test_equal_once_buys_next_open_and_sells_after_hold_days():
    n = 60
    idx = pd.bdate_range("2026-12-21", periods=n)
    codes = [f"{i:06d}" for i in range(40)]  # 한 종목이 2.5% 라도(3% 미만) 사야 한다
    c = pd.DataFrame({x: 1000.0 + np.arange(n) * (i % 3) for i, x in enumerate(codes)}, index=idx)
    p = Prices(c - 0.5, c)
    res = slow.replay("s38", p)
    d_in = idx[idx >= slow.START_EXEMPT][0]
    i = idx.get_loc(d_in)
    assert list(res.decisions.index) == [d_in, idx[i + slow.EXEMPT_HOLD]]
    buys, sells = res.trades[res.trades.side == "buy"], res.trades[res.trades.side == "sell"]
    assert len(buys) == 40 and set(buys.date) == {idx[i + 1]} and set(sells.date) == {idx[i + 1 + slow.EXEMPT_HOLD]} and len(sells) == 40
    assert buys.price.iloc[0] == p.open.iloc[i + 1, 0]
    # 아직 파는 날이 안 왔으면 들고 있기만 하고, 중간에 더 사고팔지 않는다
    mid = slow.replay("s38", p.until(idx[i + 20]))
    assert set(mid.trades.side) == {"buy"} and len(mid.trades) == 40
    # 시작 전에는 아무것도 안 한다
    assert slow.replay("s38", p.until(idx[i - 1])).trades.empty


def test_exempt_list_is_frozen():
    """목록은 등록할 때 고정했다. 바꾸면 새 시도로 기록해야 한다."""
    ex, other = slow.exempt_list("exempt"), slow.exempt_list("other")
    assert (len(ex), len(other)) == (24, 110) and not set(ex) & set(other)
    t = pd.read_csv(slow.EXEMPT_FILE, dtype={"code": str})
    assert ((t["profit"] >= t["need"]) == (t["group"] == "exempt")).all()
    assert (t["cap"] < t["market"].map({"KOSDAQ": 200, "KOSPI": 300})).all() and (t["value20"] >= 0.2).all()


def test_compute_slow_runs_once_strategy(monkeypatch, tmp_path):
    run, feeds = _fake_market(monkeypatch)
    monkeypatch.setattr(run, "COINS_PATH", tmp_path / "c.json")
    idx = pd.bdate_range("2026-12-21", "2027-01-20")
    codes = [*slow.exempt_list("exempt"), *slow.exempt_list("other"), slow.KQ150]
    c = pd.DataFrame({x: np.linspace(1000, 1000 + 10 * (i % 7), len(idx)) for i, x in enumerate(codes)}, index=idx)
    c[codes[0]] = np.nan  # 하나는 못 받음 → 나머지 비중은 그대로 1/24
    monkeypatch.setattr(run, "small_prices", lambda: Prices(c.copy(), c))
    items = run.compute_slow(feeds)["items"]
    a, b, k = items["s38"], items["c_other38"], items["c_kq150"]
    assert not any(x.get("error") for x in (a, b, k))
    assert a["explain"]["missing"] == 1 and len(a["explain"]["rows"]) == 23 and len(a["holdings"]) == 23
    assert 0.035 < a["cash"] / a["value"] < 0.05
    assert len(b["trades"]) == 3 and b["holdings"] == [] and len(k["trades"]) == 1


def test_compute_slow_before_once_strategy_starts(monkeypatch, tmp_path):
    from autotrade.paper.store import Store

    run, feeds = _fake_market(monkeypatch)
    real = pd.DataFrame(np.nan, index=pd.date_range("2026-12-22", periods=2),
                        columns=[*slow.exempt_list("exempt"), *slow.exempt_list("other"), slow.KQ150])
    monkeypatch.setattr(run, "small_prices", lambda: Prices(real.copy(), real))
    monkeypatch.setattr(run, "crypto_prices", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("안 씀")))
    x = run.compute_slow(feeds, Store(tmp_path / "t.db"))["items"]["s38"]
    assert not x.get("error") and x["value"] == slow.CAPITAL and x["frozen"]["n"] == 0 and len(x["explain"]["names"]) == 24
    assert x["explain"]["missing"] == 0


def test_small_prices_does_not_download_before_start(monkeypatch):
    from datetime import datetime, timezone

    from autotrade.paper import run

    monkeypatch.setattr(run, "load_prices", lambda *a, **k: (_ for _ in ()).throw(AssertionError("받으면 안 됨")))
    p = run.small_prices(datetime(2026, 12, 23, 3, tzinfo=timezone.utc))
    assert len(p.tickers) == 135
    d = slow.summarize("s38", slow.replay("s38", p.select(list(slow.exempt_list("exempt")))), p)
    assert d["value"] == slow.CAPITAL and not d["trades"] and not d["started"]


def test_next_time_of_once_strategy():
    from datetime import datetime, timezone

    from autotrade.paper.run import next_times

    at = lambda *a: next_times(datetime(*a, tzinfo=timezone.utc)).get("s38")  # noqa: E731
    assert at(2026, 12, 23) == datetime(2027, 1, 4, 6, 30, tzinfo=timezone.utc).timestamp()
    assert at(2027, 1, 5) == datetime(2027, 3, 4, 6, 30, tzinfo=timezone.utc).timestamp() and at(2027, 4, 1) is None


def test_s41_uses_exp40_rule_at_one_x_and_builds_prices():
    from autotrade.strategies.rising_2x import RisingTwoX

    st = slow.make_strategy("s41")
    assert isinstance(st, RisingTwoX)
    assert (st.ma, st.band, st.target_vol, st.vol_days) == (200, 0.02, 0.40, 20)  # #40 숫자 그대로
    assert all(s.leverage == 1.0 for s in st.slots) and [s.hold for s in st.slots] == ["ONE_KOSPI", "ONE_KOSDAQ", "ONE_NASDAQ", "ONE_BTC"]
    assert dict(slow.SPECS["s41"].ticker_costs)["ONE_NASDAQ"].commission == 0.0010
    kr = pd.bdate_range("2025-01-01", periods=300)
    allday = pd.date_range("2025-01-01", periods=420)
    df = lambda idx, v: pd.DataFrame({"Open": v, "Close": v}, index=idx)  # noqa: E731
    up = np.linspace(100, 200, len(kr))
    q = df(kr, up)
    q["Adj Close"] = q["Close"] * 0.5  # 배당 반영 값으로 맞춤
    p = slow.rising_prices(df(kr, up), df(kr, up), df(kr, up), df(kr, up), df(kr, up), q, df(kr, np.full(len(kr), 100.0)),
                           pd.Series(1000.0, index=kr), df(allday, np.linspace(1e7, 2e7, len(allday))))
    assert {"S_KOSPI", "S_BTC", "ONE_NASDAQ", "SAFE"} <= set(p.tickers)
    assert p.open["S_KOSPI"].isna().all()  # 기준 지수는 거래 대상 아님
    assert p.close["ONE_NASDAQ"].dropna().iloc[0] == pytest.approx(100 * 0.5 * 1000)  # 배당 반영 × 환율
    w = RisingTwoX(slow.rise_slots(), "SAFE", p.dates[0]).target_weights(p)
    assert w.sum() == pytest.approx(1.0) and w.max() <= 0.25 + 1e-9  # 칸마다 최대 25%, 나머지는 단기채권
