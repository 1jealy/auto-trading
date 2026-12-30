"""#44 앞으로의 기록: 세 가지 함정(첫 체결 시각, 실제 펀딩비 회차, 호가창 체결)과 이어 하기."""
import json
import time

import pytest

from autotrade.paper import listing as L
from autotrade.paper.store import Store

T0 = L.START + 86400 * 3 + 5 * 3600  # 첫 체결
IN, OUT = T0 + L.WAIT, T0 + L.WAIT + L.HOLD


class World:
    """가짜 업비트·OKX. price(t) 로 값을 정하고, now 를 옮기며 엔진을 돌린다."""

    def __init__(self):
        self.now, self.listed, self.opened, self.price, self.last = T0 - 7200, T0 - 5400, T0, (lambda t: 1.0), None
        self.fund, self.days, self.age, self.value, self.down, self.has = [], [], 30, 1e6, False, True
        self.high = lambda t: self.price(t)

    def clock(self):
        return self.now

    def _get(self, url, q=None, timeout=None):
        if self.down:
            raise RuntimeError("끊김")
        q, path = q or {}, url.split("/v1/")[-1].split("/v5/")[-1]
        ok = lambda d: {"code": "0", "data": d}  # noqa: E731
        if path == "market/all":
            return [{"market": m} for m in ["KRW-BTC", "BTC-NEW"] + (["KRW-NEW"] if self.now >= self.listed else [])]
        if path == "ticker/all":
            return [{"market": "KRW-BTC", "trade_timestamp": 1}]
        if path == "candles/minutes/1":
            n = int((self.now - self.opened) // 60) + 1 if self.now >= self.opened else 0
            return [{"candle_date_time_utc": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(self.opened + 60 * k))} for k in range(n)][::-1][:200]
        if path == "public/instruments":
            return ok([{"state": "live", "listTime": str(int((T0 - self.age * 86400) * 1000)), "ctVal": "10", "ctMult": "1"}]) if self.has else {"code": "51001", "data": []}
        if path == "market/books":
            p = self.price(self.now)
            return ok([{"asks": [[str(p * 1.001), "20"], [str(p * 1.01), "1000"]], "bids": [[str(p * 0.999), "20"], [str(p * 0.99), "1000"]], "ts": str(int(self.now * 1000))}])
        if path == "market/ticker":
            p = 100.0 if q["instId"].startswith("BTC") else self.price(self.now)
            return ok([{"last": str(p), "askPx": str(p), "bidPx": str(p)}])
        if path == "public/funding-rate-history":
            return ok([{"fundingTime": str(int(t * 1000)), "fundingRate": "9", "realizedRate": str(r)} for t, r in self.fund if t <= self.now][::-1])
        if path == "market/history-mark-price-candles":
            t = (q["after"] - 1) // 3600_000 * 3600
            return ok([[str(int((t - 3600 * k) * 1000)), str(self.price(t - 3600 * k))] for k in range(100)])
        if q.get("bar") == "1Dutc":
            return ok([[str(q["after"] - 1), "1", "1", "1", "1", "1", "1", str(self.value), "1"]])
        t, out = (min(q["after"] / 1000, self.now + 60) - 1) // 60 * 60, []
        for k in range(100):
            out.append([str(int((t - 60 * k) * 1000)), str(self.price(t - 60 * k)), str(self.high(t - 60 * k))])
        return ok(out)


@pytest.fixture()
def world(tmp_path):
    w = World()
    w.store = Store(tmp_path / "t.db")
    w.e = L.ListingShort(w.store, w, w.clock)
    w.fund = [(T0 - 3600 * 8, 0.0), (T0, 0.7)] + [(T0 + 3600 * k, -0.001) for k in range(1, 25)] + [(T0 + 28 * 3600, -0.5)]
    return w


def run(w, until, most=None):
    """엔진이 시키는 대로 쉬어 가며 until 까지. most 는 한 번에 넘길 최대 초(느린 시험을 줄이려고 크게 준다)."""
    while w.now < until:
        wait = w.e.step()
        w.now = min(until, w.now + max(wait, most or 0))
    w.e.step()
    return w.store.listing_rows()[0] if w.store.listing_rows() else None


def test_waits_for_first_trade_not_for_the_market_name(world):
    """목록에 90분 먼저 올라오고 그동안 값이 튀어도, 첫 체결이 생기기 전에는 아무것도 하지 않는다."""
    world.price = lambda t: 1.5 if t < T0 else 1.0
    r = run(world, T0 - 1)
    assert r["state"] == "wait" and r["t0"] is None
    r = run(world, IN - 1)
    assert r["state"] == "ready" and r["t0"] == T0 and r["in_t"] is None
    r = run(world, IN + 3)
    assert r["state"] == "open" and 0 <= r["in_t"] - IN < 1.5 and r["in_px"] < 1.0


def test_fills_walk_the_book_and_every_real_settlement_is_counted(world):
    world.price = lambda t: 1.0 if t < IN + 1800 else 0.9
    r = run(world, IN + 5)
    want, full = L.walk([(0.999, 200.0), (0.99, 10_000.0)], 1000 / 0.999)  # 계약 20장 × 10개 = 200개만 맨 위에서
    assert r["in_px"] == pytest.approx(want) and full and r["in_px"] < 0.999
    run(world, OUT - 1, most=600)
    r = run(world, OUT + 5)
    assert r["state"] == "closed" and r["reason"] == "24시간" and r["final"] == 0  # 다음 정산이 나와야 굳는다
    assert r["out_px"] > 0.9 * 1.001
    r = run(world, OUT + 5 * 3600, most=600)
    assert r["final"] == 1 and r["fund_n"] == 24  # 한 시간마다 정산된 24회. 들어가기 전 +70%와 나온 뒤 −50%는 안 들어간다
    assert r["fund"] == pytest.approx(-0.001 * 24 * 0.9 / r["in_px"], rel=1e-6)
    assert r["ret"] == pytest.approx(1 - r["out_px"] / r["in_px"] + r["fund"] - 0.0005 * (1 + r["out_px"] / r["in_px"]))
    s = L.score(world.store.listing_rows())
    assert s["n"] == 1 and s["slip"] > 0 and s["checks"][0] and L.brief(L.summary(world.store))["n"] == 1


def test_stop_never_fills_better_than_the_line(world):
    spike = IN + 3600
    world.high = lambda t: 1.3 if spike <= t < spike + 60 else 1.0  # 5초 사이에 스쳐 간 값도 1분봉으로 잡는다
    run(world, IN + 5)
    run(world, spike - 5, most=600)
    r = run(world, spike + 200)
    assert r["reason"] == "손절" and r["out_px"] == pytest.approx(r["in_px"] * 1.2) and r["book"] == 1


def test_restart_keeps_the_position_and_uses_candles_for_the_gap(world, tmp_path):
    spike = IN + 7200
    world.price = lambda t: 1.5 if spike <= t < spike + 600 else 1.0
    run(world, IN + 600)
    world.now = spike + 5 * 3600  # 꺼져 있던 동안 손절선을 넘음
    world.e = L.ListingShort(Store(tmp_path / "t.db"), world, world.clock)
    r = run(world, world.now + 3)
    assert r["reason"] == "손절" and r["book"] == 0 and r["out_mid"] is None
    assert r["out_t"] == pytest.approx(spike, abs=120) and r["out_px"] == pytest.approx(1.5 * 1.002)


def test_missed_and_not_eligible_are_kept_as_records(world):
    run(world, T0 - 60)
    world.down = True
    world.now = IN + L.GRACE + 5
    world.e.step()
    world.down = False
    r = run(world, world.now + 70)
    assert r["state"] == "missed" and r["in_t"] is None and L.score([r])["missed"] == 1
    assert not world.store.listing_rows(active=True)


@pytest.mark.parametrize("change, why", [({"has": False}, "OKX 선물 없음"), ({"age": 5}, "7일 미만"), ({"value": 1000.0}, "거의 없음")])
def test_skips(world, change, why):
    vars(world).update(change)
    r = run(world, T0 + 60)
    assert r["state"] == "skip" and why in r["why"]


def test_first_run_takes_only_markets_without_trades(world):
    world.now = T0 - 3600  # 처음 켰을 때 이미 목록에 있지만 체결은 없음
    world.e.step()
    assert [r["market"] for r in world.store.listing_rows()] == ["KRW-NEW"]


def test_written_fills_cannot_be_changed(world):
    r = run(world, IN + 3)
    world.store.listing_set("KRW-NEW", in_t=1.0, in_px=9.0)
    assert world.store.listing_rows()[0]["in_px"] == r["in_px"]


def test_rules_match_the_record():
    assert (L.WAIT, L.HOLD, L.STOP, L.PART, L.FEE, L.SLIP) == (300, 86400, 0.20, 0.10, 0.0005, 0.002)
    assert time.strftime("%Y-%m-%d %H:%M", time.gmtime(L.START + 9 * 3600)) == "2026-12-31 09:00"
    p = L.past()
    assert len(p) == 130 and L.month_t(p) == pytest.approx(2.77, abs=0.005)
    assert sum(v for _, v in p) / 130 == pytest.approx(0.0359, abs=0.0001)
    assert json.loads(json.dumps(L.score([]))) == {"n": 0, "missed": 0, "need": 30, "judge": "2027-12-31", "equity": 0.0}
