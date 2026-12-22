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
