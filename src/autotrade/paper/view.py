"""화면에 보낼 요약 만들기 (기록 읽기 전용)."""

from __future__ import annotations

import calendar
import threading
import time

from autotrade.paper import ipo_cal, listing
from autotrade.paper.feeds import SOURCE_NAMES
from autotrade.paper.news import NEWS_PATH
from autotrade.paper.scalp import ALWAYS, EXTREME, EXTREME_ON, FORMAL
from autotrade.paper.store import LIVE_PATH, OFFICIAL_SOURCE, SLOW_PATH, Store, read_json
from autotrade.paper.tape import TAPE

RULES = {
    "s17": {"move": FORMAL.move, "lag": FORMAL.lag, "amount": FORMAL.amount, "max_hold": FORMAL.max_hold,
            "take": FORMAL.take, "stop": FORMAL.stop, "fee": FORMAL.fee, "min_events": 100},
    "s18": {"move": ALWAYS.move, "cost_gap": ALWAYS.cost_gap, "amount": ALWAYS.amount, "max_hold": ALWAYS.max_hold,
            "fee": ALWAYS.fee, "min_events": 200},
    "s21": {"move": EXTREME.move, "lag": EXTREME.lag, "amount": EXTREME.amount, "max_hold": EXTREME.max_hold,
            "fee": EXTREME.fee, "min_events": 300},
}
_CACHE: dict = {}  # 이름 → (계산한 시각, 기록 표시, 값)
_BUSY: set = set()
_LOCK = threading.Lock()


def cached(name: tuple, stamp, ttl: float, fn):
    """기록이 그대로면(stamp 가 같으면) 지난 값을 그대로 쓴다. 바뀌었어도 ttl 초 안이면 지난 값.

    다시 계산할 때는 지난 값을 먼저 돌려주고 뒤에서 계산한다(화면이 기다리지 않게). 처음 한 번만 기다린다.
    """
    hit = _CACHE.get(name)
    now = time.monotonic()
    if hit is not None and (hit[1] == stamp or now - hit[0] < ttl):
        return hit[2]
    if hit is None or ttl <= 0:
        value = fn()
        _CACHE[name] = (now, stamp, value)
        return value

    def work() -> None:
        try:
            value = fn()
            _CACHE[name] = (time.monotonic(), stamp, value)
        finally:
            with _LOCK:
                _BUSY.discard(name)

    with _LOCK:
        start = name not in _BUSY
        _BUSY.add(name)
    if start:
        threading.Thread(target=work, daemon=True, name="paper-view").start()
    return hit[2]


def _scalp(store: Store, p, source: str) -> dict:
    """새 거래가 있거나 날짜가 바뀌었을 때만 다시 계산한다. 거래가 아주 많은 s21 은 그래도 2분에 한 번만."""
    stamp = store.trade_stamp(p.key)
    return dict(cached((id(store), "scalp", p.key, source), stamp, 120 if p.key == "s21" else 0,
                       lambda: store.scalp_summary(p.key, source, p.capital)))


SCALP_NAMES = {"s17": "#17 틈 단타 (정식)", "s18": "#18 비용을 넘는 틈만 자주", "s21": "#21 극도로 낮춘 단타"}


def _thin(points: list, n: int = 60) -> list:
    """작은 그림용으로 점을 n 개쯤만 남긴다(처음과 끝은 꼭 남김)."""
    if len(points) <= n:
        return points
    return [points[round(i * (len(points) - 1) / (n - 1))] for i in range(n)]


HIDE_HOME = {"s36"}  # 내가 판단할 때 성적을 보면 판단이 흔들린다(#36 등록 규칙): 첫 화면·최근 기록에서 빼고 '전략별'에서만 보인다


def scoreboard(scalp: dict, slow: dict | None) -> list[dict]:
    """'한눈에' 표. 전략마다 지금 값과, 등록해 둔 비교 기준 중 가장 잘된 것보다 얼마나 앞섰나(diff).

    단타는 비교 기준을 따로 등록하지 않았으므로 diff 가 없다(건당 평균으로 채점).
    """
    rows = []
    for key, s in scalp.items():
        rows.append({"key": key, "name": SCALP_NAMES[key], "group": "scalp", "value": s["value"], "ret": s["value"] / s["capital"] - 1,
                     "trades": s["n"], "started": s["n"] > 0, "mdd": None, "diff": None, "against": None,
                     "refills": s["refills"], "mean_net": s.get("mean_net"), "spark": [v for _, v in _thin(s.get("curve") or [])]})
    items = (slow or {}).get("items") or {}
    for key, it in items.items():
        row = {"key": key, "name": it["name"], "group": "control" if it["kind"] == "control" else "slow",
               "home": key not in HIDE_HOME}
        if it.get("error"):
            rows.append({**row, "error": it["error"], "started": False})
            continue
        started = bool(it["trades"]) or (it["started"] and len(it["curve"]) > 1)
        rivals = [items[c] for c in it["controls"] if c in items and not items[c].get("error")] if started else []
        best = max(rivals, key=lambda c: c["ret"], default=None)
        rows.append({**row, "value": it["value"], "ret": it["ret"], "mdd": it["max_drawdown"], "trades": len(it["trades"]),
                     "started": started, "start": it["start"], "holding": [h["name"] for h in it["holdings"]],
                     "diff": it["ret"] - best["ret"] if best else None, "against": best["name"] if best else None,
                     "spark": [v for _, v in _thin(it["curve"])]})
    rows.sort(key=lambda r: -(r["ret"] if r.get("ret") is not None else -9))
    return rows


def recent_moves(store: Store, source: str, slow: dict | None, limit: int = 8) -> list[dict]:
    """전략을 가리지 않고 가장 최근에 사고판 기록. 단타는 산 것과 판 것을 한 줄로 묶는다."""
    rows = [{"t": t["exit_t"], "key": t["key"], "kind": "scalp", "id": t["id"], "coin": t["coin"], "held": t["exit_t"] - t["entry_t"],
             "net": t["net_pct"], "amount": t["amount"]} for t in store.trades(None, source, limit)]
    for key, it in ((slow or {}).get("items") or {}).items():
        if it.get("kind") != "strategy" or key in HIDE_HOME:
            continue
        rows += [{"t": _open_time(tr["date"]), "key": key, "kind": tr["side"], "coin": tr["name"], "amount": tr["amount"]}
                 for tr in (it.get("trades") or [])[-limit:]]
    return sorted(rows, key=lambda r: -r["t"])[:limit]


def _open_time(date: str) -> float:
    """그날 시가 시각. 코인은 UTC 0시(한국 9시), 국내 ETF 도 한국 9시라 같다."""
    return float(calendar.timegm(time.strptime(date, "%Y-%m-%d")))


def live_tape(store: Store, coin: str, since: float, now: float | None = None) -> dict:
    """실시간 그래프 한 코인: since 뒤에 생긴 점과, 최근 10분 안에 사고판 자리·지금 들고 있는 것·해외가 튄 순간."""
    now = now or time.time()
    t0 = now - TAPE.keep
    live = read_json(LIVE_PATH) or {}
    snap = live.get("scalp") or {}
    source = live.get("source") or OFFICIAL_SOURCE
    return {
        "now": now, "coin": coin, "ratio": TAPE.ratio(coin), "points": TAPE.since(coin, max(since, t0)),
        "trades": [{k: t[k] for k in ("id", "key", "entry_t", "exit_t", "entry_price", "exit_price", "net_pct")}
                   for t in store.trades(None, source, 60) if t["coin"] == coin and t["exit_t"] > t0],
        "open": [{k: p[k] for k in ("key", "fill_t", "price", "exit_due")} for p in snap.get("positions") or [] if p["coin"] == coin],
        "jumps": store.jumps(coin, t0),
        "move": (snap.get("coins") or {}).get(coin, {}).get("move"),
        "need": {"s17": FORMAL.move, "s18": ALWAYS.move},
    }


def build_summary(store: Store, now: float | None = None) -> dict:
    now = now or time.time()
    live = read_json(LIVE_PATH)
    alive = bool(live and not live.get("stopped") and now - live.get("t", 0) < 20)
    sources = store.sources()
    source = (live or {}).get("source") or (sources[0] if sources else OFFICIAL_SOURCE)
    scalp = {}
    for p in ((FORMAL, ALWAYS, EXTREME) if EXTREME_ON else (FORMAL, ALWAYS)):
        s = _scalp(store, p, source)
        s["rules"] = RULES[p.key]
        scalp[p.key] = s
    slow = read_json(SLOW_PATH)
    return {
        "now": now,
        "board": scoreboard(scalp, slow),
        "recent": recent_moves(store, source, slow),
        "engine": {"alive": alive, "last": (live or {}).get("t"), "started": (live or {}).get("started"),
                   "source": source, "source_name": SOURCE_NAMES.get(source, source),
                   "official": source == OFFICIAL_SOURCE, "loop_ms": (live or {}).get("loop_ms"),
                   "errors": (live or {}).get("errors") or {}, "other_sources": [s for s in sources if s != source]},
        "uptime": store.uptime(source),
        "scalp": scalp,
        "live": (live or {}).get("scalp") if alive else None,
        "radar": cached((id(store), "radar", source), store.last_id("radar"), 60, lambda: store.radar_summary(source)),
        "costs": cached((id(store), "costs"), store.last_id("costs"), 600, lambda: store.cost_summary(now - 7 * 86400)),
        "skips": store.skips(source, 20),
        "slow": slow,
        "news": read_json(NEWS_PATH),
        "ipo": ipo_cal.brief(read_json(ipo_cal.IPO_PATH), now),
        "listing": listing.brief(read_json(listing.LISTING_PATH)),
    }
