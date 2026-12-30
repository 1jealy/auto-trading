"""#44 원화 상장날 팔기 — 앞으로의 기록(모의). 규칙은 docs/experiments.md '#44 앞으로의 기록'. 주문 기능 없음.

업비트에 새 원화 마켓이 보이면 **첫 체결이 생길 때까지 기다렸다가**, 5분 뒤 OKX 선물을 판 것으로 적고 24시간 뒤(또는 20% 손절) 나온 것으로 적는다.
상태: wait(첫 체결 기다림) → ready(5분 기다림) → open → closed. 거래하지 않으면 skip(대상 아님)·missed(놓침).
들어가고 나온 값은 한 번만 쓴다. 다시 켜져도 paper.db 의 listing44 표에서 이어 간다.
"""

from __future__ import annotations

import calendar
import csv
import json
import math
import time
from pathlib import Path

from autotrade.config import COIN_RUSH
from autotrade.paper.feeds import Feeds
from autotrade.paper.store import DATA_DIR, Store

LISTING_PATH = DATA_DIR / "listing.json"
PAST_FILE = Path(__file__).with_name("past44.csv")  # 과거 시험 130건의 달과 수익(판정 5번용, 고정)
UPBIT, OKX = "https://api.upbit.com/v1/", "https://www.okx.com/api/v5/"
START = 1_798_675_200.0  # 2026-12-31 09:00 한국 시간. 첫 체결이 이 뒤인 것만
JUDGE_DAY, JUDGE_N = "2027-12-31", 30
WAIT, HOLD, STOP, GRACE = 300.0, 86400.0, 0.20, 120.0
MIN_AGE, MIN_VALUE = 7 * 86400.0, 50_000.0
CAPITAL, PART, REF_SIZES = 10_000.0, 0.10, (5_000.0, 20_000.0)
FEE, SLIP = COIN_RUSH.commission, COIN_RUSH.slippage  # SLIP 은 호가창이 없을 때만 쓴다
STABLE = {"USDC", "USDT", "USDS", "USD1", "USDE", "TUSD", "DAI", "FDUSD", "PYUSD", "RLUSD", "USDG"}
RENAMED = {"MEME2": "MEME"}
MARKETS_EVERY, CANDLE_EVERY, PRICE_EVERY, MINUTE_EVERY, FUND_EVERY = 60.0, 10.0, 5.0, 60.0, 600.0


def walk(rows: list[tuple[float, float]], qty: float) -> tuple[float, bool]:
    """호가를 위에서부터 qty 개 채운 평균값. 잔량이 모자라면 나머지는 받은 것 중 가장 나쁜 값으로 본다."""
    left, paid = qty, 0.0
    for price, size in rows:
        take = min(size, left)
        paid, left = paid + take * price, left - take
        if left <= qty * 1e-12:
            return paid / qty, True
    return (paid + left * rows[-1][0]) / qty, False


class ListingShort:
    def __init__(self, store: Store, feeds: Feeds | None = None, clock=time.time) -> None:
        self.store, self.feeds, self.clock = store, feeds or Feeds(timeout=8.0), clock
        self.due: dict[str, float] = {}   # 코인 → 다음에 볼 시각
        self.funded: dict[str, float] = {}
        self.live: dict[str, float] = {}  # 들고 있는 코인의 마지막 체결가
        self.next_markets = 0.0
        self.errors: dict[str, str] = {}

    # ── 받기 ──
    def _okx(self, path: str, **q) -> list:
        d = self.feeds._get(OKX + path, q)
        if d.get("code") == "51001":  # 없는 상품
            return []
        if d.get("code") != "0":
            raise RuntimeError(f"OKX {path} {d.get('code')}")
        return d["data"]

    def _book(self, inst: str, unit: float) -> tuple[list, list]:
        """(매도 호가, 매수 호가) — (값, 코인 수). 낡았거나 비었으면 오류."""
        b = self._okx("market/books", instId=inst, sz=400)[0]
        if abs(self.clock() - int(b["ts"]) / 1000) > 10:
            raise RuntimeError("낡은 호가창")
        asks, bids = ([(float(r[0]), float(r[1]) * unit) for r in b[k]] for k in ("asks", "bids"))
        if not asks or not bids or asks[0][0] <= bids[0][0]:
            raise RuntimeError("빈 호가창")
        return asks, bids

    def _btc(self) -> float:
        t = self._okx("market/ticker", instId="BTC-USDT-SWAP")[0]
        return (float(t["askPx"]) + float(t["bidPx"])) / 2

    def _minutes(self, inst: str, since: float, until: float) -> list[tuple[float, float, float]]:
        """[since, until] 안에 시작한 OKX 1분봉 (시작, 시가, 고가), 오래된 것부터."""
        out, after = {}, (math.floor(until / 60) * 60 + 60) * 1000
        while True:
            old = after / 1000 < self.clock() - 7200  # 최근 것은 candles, 지난 것은 history-candles 가 준다
            rows = self._okx("market/history-candles" if old else "market/candles", instId=inst, bar="1m", after=int(after), limit=100)
            for r in rows:
                if int(r[0]) / 1000 >= since:
                    out[int(r[0]) / 1000] = (float(r[1]), float(r[2]))
            if len(rows) < 100 or int(rows[-1][0]) / 1000 <= since:
                return [(t, *out[t]) for t in sorted(out)]
            after = int(rows[-1][0])

    # ── 한 바퀴 ──
    def step(self) -> float:
        """할 일을 하고, 다음에 부를 때까지 쉴 초를 돌려준다."""
        if self.clock() >= self.next_markets:
            self._guard("markets", self._markets)
            self.next_markets = self.clock() + MARKETS_EVERY
        for r in self.store.listing_rows(active=True):
            m = r["market"]
            if self.clock() >= self.due.get(m, 0.0):
                self.due[m] = self.clock() + 2.0  # 오류가 나면 2초 뒤 다시
                self._guard(m, lambda r=r: self.due.__setitem__(r["market"], getattr(self, "_" + r["state"])(r)))
        now = self.clock()
        left = [self.next_markets, *(self.due.get(r["market"], now) for r in self.store.listing_rows(active=True))]
        return min(60.0, max(0.2, min(left) - now))

    def _guard(self, name: str, fn) -> None:
        try:
            fn()
            self.errors.pop(name, None)
        except Exception as e:  # noqa: BLE001  (한 코인의 오류로 다른 코인 기록이 멈추지 않게)
            self.errors[name] = f"{type(e).__name__}: {str(e)[:100]}"

    def _markets(self) -> None:
        """새로 생긴 원화 마켓을 찾는다. **여기서는 기다리기만 시작한다** — 목록에 올라온 때는 상장 시각이 아니다."""
        now = self.clock()
        ms = [x["market"] for x in self.feeds._get(UPBIT + "market/all") if x["market"].startswith("KRW-")]
        seen = self.store.listing_seen()
        new = [m for m in ms if m not in seen]
        if not seen:  # 처음 켠 날: 이미 거래 중인 것은 대상이 아니다. 목록에만 있고 체결이 없는 것은 기다린다
            traded = {x["market"] for x in self.feeds._get(UPBIT + "ticker/all", {"quote_currencies": "KRW"}) if x.get("trade_timestamp")}
            new = [m for m in ms if m not in traded]
        self.store.listing_found(ms, new, now)

    def _wait(self, r: dict) -> float:
        now = self.clock()
        c = self.feeds._get(UPBIT + "candles/minutes/1", {"market": r["market"], "count": 200})
        if not c:
            return now + CANDLE_EVERY  # 아직 첫 체결이 없다
        t0 = float(calendar.timegm(time.strptime(c[-1]["candle_date_time_utc"], "%Y-%m-%dT%H:%M:%S")))
        coin = RENAMED.get(r["market"][4:], r["market"][4:])
        why, inst, unit = self._check(coin, t0) if t0 >= START else ("시작 전 상장", None, None)
        late = len(c) >= 200 or now > t0 + WAIT + GRACE
        self.store.listing_set(r["market"], t0=t0, inst=inst, unit=unit, why=why or ("늦게 발견" if late else None), state="skip" if why else "missed" if late else "ready")
        return max(now, t0 + WAIT)

    def _check(self, coin: str, t0: float) -> tuple[str | None, str | None, float | None]:
        if coin in STABLE:
            return "달러 코인", None, None
        inst = f"{coin}-USDT-SWAP"
        d = self._okx("public/instruments", instType="SWAP", instId=inst)
        if not d or d[0]["state"] != "live":
            return "OKX 선물 없음", None, None
        if int(d[0]["listTime"]) / 1000 > t0 - MIN_AGE:
            return "OKX 선물이 생긴 지 7일 미만", inst, None
        day = (int(t0 // 86400) - 6) * 86400_000
        c = self._okx("market/history-candles", instId=inst, bar="1Dutc", after=day + 1, limit=1)
        if not c or int(c[0][0]) != day or float(c[0][7]) < MIN_VALUE:
            return "OKX 거래가 거의 없음", inst, None
        return None, inst, float(d[0]["ctVal"]) * float(d[0]["ctMult"] or 1)

    def _ready(self, r: dict) -> float:
        now, at = self.clock(), r["t0"] + WAIT
        if now < at:
            return at
        if now > at + GRACE:
            self.store.listing_set(r["market"], state="missed", why="호가창을 제때 못 받음")
            return now
        btc = self._btc()
        asks, bids = self._book(r["inst"], r["unit"])
        mid = (asks[0][0] + bids[0][0]) / 2
        size = CAPITAL * equity(self.store.listing_rows()) * PART
        px, full = walk(bids, size / bids[0][0])
        ref = {f"{int(s)}": round(1 - walk(bids, s / bids[0][0])[0] / mid, 6) for s in REF_SIZES}
        t = self.clock()
        self.store.listing_set(r["market"], state="open", in_t=t, in_px=px, in_mid=mid, size=size, btc_in=btc, checked=t,
                               detail=json.dumps({"in_full": full, "in_ref": ref, "in_top": bids[:5]}))
        return self.clock() + PRICE_EVERY

    def _open(self, r: dict) -> float:
        now, out_at, line = self.clock(), r["t0"] + WAIT + HOLD, r["in_px"] * (1 + STOP)
        gap = now - r["checked"]
        if gap >= MINUTE_EVERY or now >= out_at:  # 5초 사이에 스쳐 간 값과, 꺼져 있던 동안의 값
            bars = self._minutes(r["inst"], max(math.floor(r["checked"] / 60) * 60, r["in_t"] - 5), min(now, out_at + 60))
            hit = next((i for i, (t, _, high) in enumerate(bars) if t < out_at - 1 and high >= line), None)
            if hit is not None:
                t = bars[hit][0]
                if now - t > 180 and hit + 1 < len(bars):  # 그 순간의 호가창이 없다
                    return self._close(r, "손절", bars[hit + 1][0], max(line, bars[hit + 1][1]) * (1 + SLIP), None)
                return self._close(r, "손절", now, line)
            if now > out_at + GRACE:
                bar = next((b for b in bars if b[0] >= out_at - 1), None)
                if bar is None:
                    raise RuntimeError("나올 때의 1분봉이 없음")
                return self._close(r, "24시간", bar[0], bar[1] * (1 + SLIP), None)
            self.store.listing_set(r["market"], checked=now)
        if now >= out_at:
            return self._close(r, "24시간", now, 0.0)
        last = float(self._okx("market/ticker", instId=r["inst"])[0]["last"])
        self.live[r["market"]] = last
        if last >= line:
            return self._close(r, "손절", now, line)
        if now - self.funded.get(r["market"], 0.0) >= FUND_EVERY:
            self.funded[r["market"]] = now
            self._funding(r, now)
        return min(now + PRICE_EVERY, out_at)

    def _close(self, r: dict, reason: str, t: float, floor: float, book: bool | None = True) -> float:
        """book=True 면 지금 호가창으로 사고 floor 와 견줘 나쁜 값, None 이면 floor 를 그대로 쓴다(호가 없음)."""
        info, mid = json.loads(r["detail"] or "{}"), None
        if book:
            btc = self._btc()
            asks, bids = self._book(r["inst"], r["unit"])
            mid = (asks[0][0] + bids[0][0]) / 2
            avg, full = walk(asks, r["size"] / r["in_px"])
            px, t = max(floor, avg), self.clock()
            info.update(out_full=full, out_book=avg, out_top=asks[:5], out_ref={f"{int(s)}": round(walk(asks, s / r["in_px"])[0] / mid - 1, 6) for s in REF_SIZES})
        else:
            px, btc = floor, self._minutes("BTC-USDT-SWAP", t, t + 59)[0][1]
        self.store.listing_set(r["market"], state="closed", out_t=t, out_px=px, out_mid=mid, reason=reason, btc_out=btc, book=int(bool(book)), detail=json.dumps(info))
        self.live.pop(r["market"], None)
        self._funding({**r, "state": "closed", "out_t": t, "out_px": px, "btc_out": btc, "detail": json.dumps(info)}, t)
        return self.clock() + FUND_EVERY

    def _closed(self, r: dict) -> float:
        self._funding(r, r["out_t"])
        return self.clock() + FUND_EVERY

    def _funding(self, r: dict, until: float) -> None:
        """실제로 정산된 회차를 모두 더한다(판 쪽은 비율이 +면 받고 −면 낸다). 나온 뒤 회차까지 보이면 굳힌다."""
        rows = [(int(x["fundingTime"]) / 1000, float(x["realizedRate"] or x["fundingRate"])) for x in self._okx("public/funding-rate-history", instId=r["inst"], limit=100)]
        held = sorted((t, v) for t, v in rows if r["in_t"] < t <= until)
        marks = {}
        if held:
            marks = {int(c[0]) / 1000: float(c[1]) for c in self._okx("market/history-mark-price-candles", instId=r["inst"], bar="1H", after=int(held[-1][0] * 1000) + 1, limit=100)}
        paid = [[t, v, marks.get(t // 3600 * 3600)] for t, v in held]  # 정산은 정각마다
        fund = sum(v * (m or r["in_px"]) / r["in_px"] for _, v, m in paid)
        done = r["state"] == "closed" and any(t > until for t, _ in rows) and any(t <= r["in_t"] for t, _ in rows) and all(m for *_, m in paid)
        info = {**json.loads(r["detail"] or "{}"), "funding": paid}
        put = {"fund": fund, "fund_n": len(paid), "detail": json.dumps(info)}
        if r["state"] == "closed":
            put.update(final=int(done), ret=result(r["in_px"], r["out_px"], fund), bench=-(r["btc_out"] / r["btc_in"] - 1))
        self.store.listing_set(r["market"], **put)


# ── 셈 ──
def result(in_px: float, out_px: float, fund: float) -> float:
    """들어간 금액 대비 수익. 체결 손해는 값에 이미 들어 있으므로 수수료만 뺀다."""
    return 1 - out_px / in_px + fund - FEE * (1 + out_px / in_px)


def equity(rows: list[dict]) -> float:
    e = 1.0
    for r in sorted((r for r in rows if r["ret"] is not None), key=lambda r: r["out_t"]):
        e *= 1 + PART * r["ret"]
    return e


def month_t(pairs: list[tuple[str, float]]) -> float | None:
    """(달, 수익) → 달 평균으로 잰 t값."""
    by: dict[str, list[float]] = {}
    for m, v in pairs:
        by.setdefault(m, []).append(v)
    x = [sum(v) / len(v) for v in by.values()]
    if len(x) < 3:
        return None
    mean = sum(x) / len(x)
    sd = math.sqrt(sum((v - mean) ** 2 for v in x) / (len(x) - 1))
    return mean / sd * math.sqrt(len(x)) if sd else None


def past() -> list[tuple[str, float]]:
    with PAST_FILE.open(encoding="utf-8") as f:
        return [(r["month"], float(r["ret"])) for r in csv.DictReader(f)]


def score(rows: list[dict]) -> dict:
    """굳힌 거래만으로 낸 성적과 다섯 기준."""
    done = sorted((r for r in rows if r["final"]), key=lambda r: r["out_t"])
    miss, x = sum(r["state"] == "missed" for r in rows), [r["ret"] for r in done]
    out = {"n": len(x), "missed": miss, "need": JUDGE_N, "judge": JUDGE_DAY, "equity": equity(done) - 1}
    if not x:
        return out
    mean = lambda v: sum(v) / len(v) if v else None  # noqa: E731
    slips = [1 - r["in_px"] / r["in_mid"] for r in done] + [json.loads(r["detail"])["out_book"] / r["out_mid"] - 1 for r in done if r["out_mid"]]
    both = month_t(past() + [(time.strftime("%Y-%m", time.gmtime(r["in_t"])), r["ret"]) for r in done])
    rest, excess = mean(sorted(x)[:-3]), mean([r["ret"] - r["bench"] for r in done])
    out.update(mean=mean(x), win=sum(v > 0 for v in x) / len(x), worst=min(x), fund=mean([r["fund"] for r in done]), slip=mean(slips), rest=rest, excess=excess, t_all=both,
               checks=[mean(x) > 0, rest is not None and rest > 0, excess > 0, mean(slips) <= SLIP, both is not None and both >= 2.5])
    return out


SHOW = ("market", "state", "seen", "t0", "why", "in_t", "in_px", "in_mid", "out_t", "out_px", "out_mid", "reason", "fund", "fund_n", "ret", "bench", "final", "book")


def summary(store: Store, live: dict[str, float] | None = None, errors: dict | None = None, now: float | None = None) -> dict:
    """화면용. 들고 있는 것은 지금까지의 수익(나갈 때 수수료 포함)을 붙인다."""
    rows, out = store.listing_rows(), []
    for r in rows:
        d = {k: r[k] for k in SHOW}
        if r["state"] == "open" and (live or {}).get(r["market"]):
            d.update(last=live[r["market"]], now_ret=result(r["in_px"], live[r["market"]], r["fund"] or 0.0))
        out.append(d)
    return {"t": now or time.time(), "start": START, "rows": sorted(out, key=lambda r: -(r["t0"] or r["seen"])), "score": score(rows), "errors": errors or {}}


def brief(d: dict | None) -> dict | None:
    """첫 화면용 짧은 요약."""
    if not d:
        return None
    s = d["score"]
    return {"stamp": d["t"], "n": s["n"], "mean": s.get("mean"), "equity": s["equity"], "missed": s["missed"],
            "active": [{k: r.get(k) for k in ("market", "state", "t0", "in_t", "now_ret")} for r in d["rows"] if r["state"] in ("wait", "ready", "open")]}
