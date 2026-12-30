"""모의 투자 기록 저장소 (SQLite). 엔진이 쓰고, 화면 서버가 읽는다.

시각은 모두 유닉스 초(UTC). 날짜 묶음은 한국 시간 기준.
저장 위치는 data/paper/ (Git 제외). 환경 변수 PAPER_DATA_DIR 로 바꿀 수 있다(테스트·시험용).
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.environ.get("PAPER_DATA_DIR") or ROOT / "data" / "paper")
DB_PATH = DATA_DIR / "paper.db"
LIVE_PATH = DATA_DIR / "live.json"
SLOW_PATH = DATA_DIR / "slow.json"
COINS_PATH = DATA_DIR / "coins10.json"  # #33 화면 그래프용
KST = 9 * 3600
OFFICIAL_SOURCE = "okx_swap"  # 2026-11-15 시작 전 바이낸스 선물에서 변경 (docs/experiments.md)
# 밖에서 읽기 전용으로 볼 수 있는 표와 칸(/api/paper/table). 쓰는 기능은 없다
TABLES = {
    "decisions": "key, day, weights, first_seen",
    "overrides": "t, key, coin, action, reason",
    "refills": "key, source, t, amount",
    "uptime": "start, last, source",
    "skips": "key, coin, source, t, why, move, lag",
    "ipo": 'name, sub, "end", pick, offer, top, lock, mid, decided, late, listed, open, shares',
    "listing44": "market, state, seen, t0, inst, why, size, in_t, in_px, in_mid, out_t, out_px, out_mid, reason, book, fund, fund_n, ret, bench, final, detail",
    "news_answers": "link, code, positive_new, strength, reason, signal, why_not, t_answer",
}
EVENT_BUCKET = 60.0  # #21 은 신호가 끊임없이 이어져 이어 붙이기로는 사건이 안 나뉘므로, 신호 시각을 60초 칸으로 나눠 센다
EVENT_GAP = 60.0  # 신호가 이 초 안에 이어지면 한 사건으로 묶는다(동시에 움직인 코인을 따로 세지 않게)

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY, key TEXT, coin TEXT, source TEXT, signal_t REAL, entry_t REAL, exit_signal_t REAL,
  exit_t REAL, amount REAL, entry_price REAL, exit_price REAL, reason TEXT, gross_pct REAL, net_pct REAL,
  net_krw REAL, alt_net_pct REAL, move REAL, lag REAL, detail TEXT);
CREATE INDEX IF NOT EXISTS trades_key ON trades(key, source, exit_t);
CREATE TABLE IF NOT EXISTS skips (id INTEGER PRIMARY KEY, key TEXT, coin TEXT, source TEXT, t REAL, why TEXT,
  move REAL, lag REAL);
CREATE TABLE IF NOT EXISTS radar (id INTEGER PRIMARY KEY, coin TEXT, source TEXT, t0 REAL, move REAL, lag REAL,
  ref_ask REAL, ask0 REAL, bid0 REAL, spread REAL, points TEXT);
CREATE INDEX IF NOT EXISTS radar_src ON radar(source, t0);
CREATE TABLE IF NOT EXISTS costs (id INTEGER PRIMARY KEY, t REAL, coin TEXT, exchange TEXT, spread REAL,
  rt1 REAL, rt5 REAL, rt10 REAL);
CREATE INDEX IF NOT EXISTS costs_t ON costs(exchange, coin, t);
CREATE TABLE IF NOT EXISTS uptime (id INTEGER PRIMARY KEY, start REAL, last REAL, source TEXT);
CREATE TABLE IF NOT EXISTS refills (id INTEGER PRIMARY KEY, key TEXT, source TEXT, t REAL, amount REAL);
CREATE TABLE IF NOT EXISTS funding (t REAL PRIMARY KEY, rate REAL, source TEXT);
CREATE TABLE IF NOT EXISTS decisions (key TEXT, day TEXT, weights TEXT, first_seen REAL, PRIMARY KEY (key, day));
CREATE TABLE IF NOT EXISTS overrides (id INTEGER PRIMARY KEY, t REAL, key TEXT, coin TEXT, action INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS news (link TEXT PRIMARY KEY, source TEXT, title TEXT, summary TEXT, published REAL,
  fetched REAL, status TEXT, candidates TEXT);
CREATE INDEX IF NOT EXISTS news_fetched ON news(fetched);
CREATE TABLE IF NOT EXISTS news_asks (id INTEGER PRIMARY KEY, t_ask REAL, t_answer REAL, model TEXT, n INTEGER,
  ok INTEGER, error TEXT, raw TEXT, cost REAL);
CREATE TABLE IF NOT EXISTS news_answers (link TEXT PRIMARY KEY, ask_id INTEGER, code TEXT, positive_new INTEGER,
  strength INTEGER, reason TEXT, signal INTEGER, why_not TEXT, t_answer REAL, answer TEXT);
CREATE TABLE IF NOT EXISTS ipo (name TEXT, sub TEXT, "end" TEXT, pick INTEGER, offer REAL, top REAL, lock REAL, mid REAL, decided REAL,
  late INTEGER, listed TEXT, open REAL, shares REAL, PRIMARY KEY (name, sub));
CREATE TABLE IF NOT EXISTS listing_seen (market TEXT PRIMARY KEY, t REAL);
CREATE TABLE IF NOT EXISTS listing44 (market TEXT PRIMARY KEY, state TEXT, seen REAL, t0 REAL, inst TEXT, unit REAL, why TEXT, size REAL,
  in_t REAL, in_px REAL, in_mid REAL, btc_in REAL, checked REAL, out_t REAL, out_px REAL, out_mid REAL, reason TEXT, book INTEGER, btc_out REAL,
  fund REAL, fund_n INTEGER, ret REAL, bench REAL, final INTEGER, detail TEXT);
"""


def kst_day(t: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(t + KST))


class Store:
    def __init__(self, path: Path | str = DB_PATH) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            self.db.commit()

    # ── 쓰기 (엔진) ──
    def add_event(self, ev: dict) -> None:
        with self.lock:
            if ev["type"] == "trade":
                self.db.execute(
                    "INSERT INTO trades (key, coin, source, signal_t, entry_t, exit_signal_t, exit_t, amount, entry_price,"
                    " exit_price, reason, gross_pct, net_pct, net_krw, alt_net_pct, move, lag, detail)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ev["key"], ev["coin"], ev["source"], ev["signal_t"], ev["entry_t"], ev["exit_signal_t"], ev["exit_t"],
                     ev["amount"], ev["entry_price"], ev["exit_price"], ev["reason"], ev["gross_pct"], ev["net_pct"],
                     ev["net_krw"], ev["alt_net_pct"], ev["move"], ev["lag"], json.dumps(ev["detail"])))
            elif ev["type"] == "skip":
                self.db.execute("INSERT INTO skips (key, coin, source, t, why, move, lag) VALUES (?,?,?,?,?,?,?)",
                                (ev["key"], ev["coin"], ev["source"], ev["t"], ev["why"], ev["move"], ev["lag"]))
            elif ev["type"] == "refill":
                self.db.execute("INSERT INTO refills (key, source, t, amount) VALUES (?,?,?,?)",
                                (ev["key"], ev["source"], ev["t"], ev["amount"]))
            elif ev["type"] == "radar":
                self.db.execute(
                    "INSERT INTO radar (coin, source, t0, move, lag, ref_ask, ask0, bid0, spread, points)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (ev["coin"], ev["source"], ev["t0"], ev["move"], ev["lag"], ev["ref_ask"], ev["ask0"], ev["bid0"],
                     ev["spread"], json.dumps(ev["points"])))
            self.db.commit()

    def add_cost(self, t: float, coin: str, exchange: str, spread: float, rt1, rt5, rt10) -> None:
        with self.lock:
            self.db.execute("INSERT INTO costs (t, coin, exchange, spread, rt1, rt5, rt10) VALUES (?,?,?,?,?,?,?)",
                            (t, coin, exchange, spread, rt1, rt5, rt10))
            self.db.commit()

    def heartbeat(self, t: float, source: str, gap: float = 90.0) -> None:
        """켜져 있던 시간 기록. 직전 기록에서 gap 초 안이면 이어 붙이고, 아니면 새 구간."""
        with self.lock:
            row = self.db.execute("SELECT id, last, source FROM uptime ORDER BY id DESC LIMIT 1").fetchone()
            if row and row["source"] == source and 0 <= t - row["last"] <= gap:
                self.db.execute("UPDATE uptime SET last=? WHERE id=?", (t, row["id"]))
            else:
                self.db.execute("INSERT INTO uptime (start, last, source) VALUES (?,?,?)", (t, t, source))
            self.db.commit()

    def realized(self, key: str) -> float:
        """이 전략이 지금까지 번 돈(원) + 다시 채운 돈. 다시 켰을 때 남은 돈을 되살리는 데 쓴다."""
        with self.lock:
            won = self.db.execute("SELECT COALESCE(SUM(net_krw), 0) FROM trades WHERE key=?", (key,)).fetchone()[0]
            added = self.db.execute("SELECT COALESCE(SUM(amount), 0) FROM refills WHERE key=?", (key,)).fetchone()[0]
            return won + added

    # ── 느린 전략 보조 기록 ──
    def add_funding(self, series, source: str) -> None:
        """받은 펀딩비를 쌓아 둔다(거래소가 오래된 기록을 지워도 다시 계산할 수 있게). 이미 있는 시각은 그대로 둔다."""
        with self.lock:
            self.db.executemany("INSERT OR IGNORE INTO funding (t, rate, source) VALUES (?,?,?)",
                                [(ts.timestamp(), float(v), source) for ts, v in series.items()])
            self.db.commit()

    def funding(self, source: str):
        import pandas as pd

        rows = self._rows("SELECT t, rate FROM funding WHERE source=? ORDER BY t", (source,))
        return pd.Series({pd.Timestamp(r["t"], unit="s"): r["rate"] for r in rows}, dtype=float)

    # ── #33 사람 판단 ──
    def add_override(self, key: str, coin: str, action: int, reason: str, t: float | None = None) -> None:
        """action: 1 = 고정(규칙과 상관없이 듦), -1 = 금지, 0 = 규칙대로. 지우지 않고 쌓는다(언제 무엇을 눌렀는지 남김)."""
        if action not in (1, -1, 0):
            raise ValueError("action 은 1, -1, 0 중 하나")
        with self.lock:
            self.db.execute("INSERT INTO overrides (t, key, coin, action, reason) VALUES (?,?,?,?,?)",
                            (time.time() if t is None else t, key, coin, action, reason[:300]))
            self.db.commit()

    def overrides(self, key: str) -> list[dict]:
        return [dict(r) for r in self._rows("SELECT t, coin, action, reason FROM overrides WHERE key=? ORDER BY t", (key,))]

    def freeze_decisions(self, key: str, decisions: dict[str, dict], t: float | None = None) -> dict:
        """결정을 처음 본 순간의 값으로 저장하고, 지금 다시 계산한 값과 다른 날을 돌려준다.

        다시 계산하는 방식이라 자료가 나중에 고쳐지면 지나간 결정이 바뀔 수 있다 → 판정은 저장된 결정으로 하고, 어긋나면 화면에 표시.
        """
        t = time.time() if t is None else t
        with self.lock:
            saved = {r["day"]: (json.loads(r["weights"]), r["first_seen"]) for r in self.db.execute(
                "SELECT day, weights, first_seen FROM decisions WHERE key=?", (key,)).fetchall()}
            new = [(key, d, json.dumps(w, sort_keys=True), t) for d, w in decisions.items() if d not in saved]
            if new:
                self.db.executemany("INSERT INTO decisions (key, day, weights, first_seen) VALUES (?,?,?,?)", new)
                self.db.commit()
        changed = sorted(d for d, (w, _) in saved.items() if d in decisions and not _same(w, decisions[d]))
        return {"n": len(saved) + len(new), "changed": changed}

    # ── #39 공모주 (한 번 적은 결정·시초가·주식 수는 덮어쓰지 않는다) ──
    def ipo_freeze(self, r: dict) -> None:
        with self.lock:
            self.db.execute('INSERT OR IGNORE INTO ipo (name, sub, "end", pick, offer, top, lock, mid, decided, late) VALUES (?,?,?,?,?,?,?,?,?,?)',
                            tuple(r[k] for k in ("name", "sub", "end", "pick", "offer", "top", "lock", "mid", "decided", "late")))
            self.db.commit()

    def ipo_result(self, name: str, sub: str, listed: str, open_: float) -> None:
        with self.lock:
            self.db.execute("UPDATE ipo SET listed=?, open=? WHERE name=? AND sub=? AND open IS NULL", (listed, open_, name, sub))
            self.db.commit()

    def ipo_shares(self, name: str, sub: str, shares: float) -> None:
        with self.lock:
            self.db.execute("UPDATE ipo SET shares=? WHERE name=? AND sub=? AND shares IS NULL", (shares, name, sub))
            self.db.commit()

    def ipo_rows(self) -> list[dict]:
        return [dict(r) for r in self._rows("SELECT * FROM ipo ORDER BY sub, name")]

    # ── 읽기 (화면) ──
    # ── #16 뉴스 ──
    # ── #44 상장 기록 ──
    def listing_seen(self) -> set[str]:
        return {r["market"] for r in self._rows("SELECT market FROM listing_seen")}

    def listing_found(self, markets: list[str], new: list[str], t: float) -> None:
        """본 마켓을 적고, 새 마켓은 '첫 체결 기다림'으로 올린다."""
        with self.lock:
            self.db.executemany("INSERT OR IGNORE INTO listing_seen (market, t) VALUES (?,?)", [(m, t) for m in markets])
            self.db.executemany("INSERT OR IGNORE INTO listing44 (market, state, seen, final) VALUES (?, 'wait', ?, 0)", [(m, t) for m in new])
            self.db.commit()

    def listing_rows(self, active: bool = False) -> list[dict]:
        """active: 아직 할 일이 남은 것(기다림·보유 중·펀딩비 확인 전)."""
        more = " WHERE state IN ('wait','ready','open') OR (state='closed' AND final=0)" if active else ""
        return [dict(r) for r in self._rows(f"SELECT * FROM listing44{more} ORDER BY seen")]

    def listing_set(self, market: str, **v) -> None:
        """들어간 값과 나온 값은 한 번 적으면 고치지 않는다."""
        guard = " AND in_t IS NULL" if "in_t" in v else " AND out_t IS NULL" if "out_t" in v else ""
        with self.lock:
            self.db.execute(f"UPDATE listing44 SET {', '.join(f'{k}=?' for k in v)} WHERE market=?{guard}", (*v.values(), market))
            self.db.commit()

    def news_add(self, items: list[dict]) -> list[dict]:
        """처음 보는 기사만 저장하고 돌려준다(링크 기준)."""
        new = []
        with self.lock:
            for n in items:
                cur = self.db.execute(
                    "INSERT OR IGNORE INTO news (link, source, title, summary, published, fetched, status) "
                    "VALUES (?,?,?,?,?,?, 'new')",
                    (n["link"], n["source"], n["title"], n.get("summary", ""), n.get("published"), n["fetched"]))
                if cur.rowcount:
                    new.append(dict(n))
            self.db.commit()
        return new

    def news_mark(self, link: str, status: str, candidates) -> None:
        with self.lock:
            self.db.execute("UPDATE news SET status=?, candidates=? WHERE link=?",
                            (status, json.dumps(candidates, ensure_ascii=False), link))
            self.db.commit()

    def news_ask(self, t_ask, t_answer, model, n, ok, error, raw, cost) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO news_asks (t_ask, t_answer, model, n, ok, error, raw, cost) VALUES (?,?,?,?,?,?,?,?)",
                (t_ask, t_answer, model, n, int(ok), error, raw, cost))
            self.db.commit()
            return int(cur.lastrowid)

    def news_answer(self, link, ask_id, code, answer: dict, signal: bool, why_not: str, t_answer: float) -> None:
        with self.lock:
            self.db.execute(
                "INSERT OR REPLACE INTO news_answers (link, ask_id, code, positive_new, strength, reason, signal, why_not, "
                "t_answer, answer) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (link, ask_id, code, int(bool(answer.get("positive_new"))), int(answer.get("strength") or 0),
                 str(answer.get("reason", ""))[:200], int(signal), why_not, t_answer,
                 json.dumps(answer, ensure_ascii=False)))
            self.db.commit()

    def news_recent_titles(self, code: str, since: float, exclude_link: str) -> list[str]:
        """since 이후 받은 기사 중 후보에 code 가 든 기사 제목(자기 자신 제외)."""
        rows = self._rows("SELECT link, title, candidates FROM news WHERE fetched >= ? AND link != ?",
                          (since, exclude_link))
        out = []
        for r in rows:
            try:
                if any(c[0] == code for c in json.loads(r["candidates"] or "[]")):
                    out.append(r["title"])
            except (ValueError, TypeError, IndexError):
                pass
        return out

    def news_signals(self) -> list[dict]:
        return [dict(r) for r in self._rows(
            "SELECT a.link, a.code, a.strength, a.reason, a.t_answer, n.title, n.source FROM news_answers a "
            "JOIN news n ON n.link = a.link WHERE a.signal = 1 ORDER BY a.t_answer")]

    def news_counts(self) -> dict:
        rows = self._rows("SELECT status, COUNT(*) AS n FROM news GROUP BY status")
        return {r["status"]: r["n"] for r in rows}

    def news_recent(self, limit: int = 30) -> list[dict]:
        return [dict(r) for r in self._rows(
            "SELECT n.title, n.source, n.link, n.fetched, a.code, a.strength, a.positive_new, a.signal, a.why_not, "
            "a.reason, a.t_answer FROM news_answers a JOIN news n ON n.link = a.link ORDER BY a.t_answer DESC LIMIT ?",
            (limit,))]

    def news_ask_stats(self, since: float) -> dict:
        r = self._rows("SELECT COUNT(*) AS calls, SUM(ok) AS ok, SUM(n) AS items, MAX(t_answer) AS last "
                       "FROM news_asks WHERE t_ask >= ?", (since,))[0]
        err = self._rows("SELECT error, t_ask FROM news_asks WHERE ok = 0 ORDER BY id DESC LIMIT 1")
        return {"calls": r["calls"] or 0, "ok": r["ok"] or 0, "items": r["items"] or 0, "last": r["last"],
                "last_error": dict(err[0]) if err else None}

    def _rows(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def table(self, name: str, after: int = 0, limit: int = 200) -> list[dict] | None:
        """정해 둔 표(TABLES)를 rowid 순서로. 다음 쪽은 마지막 rid 를 after 로 넘긴다. 없는 표면 None."""
        if name not in TABLES:
            return None
        return [dict(r) for r in self._rows(f"SELECT rowid AS rid, {TABLES[name]} FROM {name} WHERE rowid>? ORDER BY rowid LIMIT ?",
                                            (after, max(1, min(int(limit), 500))))]

    def last_id(self, table: str) -> int:
        """표에 새 기록이 있는지 빨리 보는 값."""
        if table not in ("radar", "costs"):
            raise ValueError(table)
        return self._rows(f"SELECT MAX(id) FROM {table}")[0][0] or 0

    def trade_stamp(self, key: str) -> tuple:
        """이 전략의 거래 요약이 바뀌었는지 보는 값: 마지막 거래, 다시 채운 횟수, 오늘 날짜."""
        t = self._rows("SELECT MAX(id) FROM trades WHERE key=?", (key,))[0][0]
        r = self._rows("SELECT COUNT(*) FROM refills WHERE key=?", (key,))[0][0]
        return t, r, kst_day(time.time())

    def sources(self) -> list[str]:
        return [r[0] for r in self._rows("SELECT source FROM uptime GROUP BY source ORDER BY MAX(last) DESC")]

    def uptime(self, source: str | None = None) -> dict:
        rows = self._rows("SELECT start, last, source FROM uptime" + (" WHERE source=?" if source else ""),
                          (source,) if source else ())
        total = sum(r["last"] - r["start"] for r in rows)
        return {"seconds": total, "first": min((r["start"] for r in rows), default=None),
                "last": max((r["last"] for r in rows), default=None), "segments": len(rows)}

    def scalp_summary(self, key: str, source: str, capital: float = 10_000_000) -> dict:
        rows = self._rows("SELECT signal_t, exit_t, coin, reason, gross_pct, net_pct, net_krw, alt_net_pct FROM trades"
                          " WHERE key=? AND source=? ORDER BY exit_t", (key, source))
        refills = self._rows("SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM refills WHERE key=? AND source=?",
                             (key, source))[0]
        out = {"key": key, "source": source, "n": len(rows), "capital": capital, "refills": refills[0],
               "value": capital + sum(r["net_krw"] for r in rows), "n_events": 0}
        if not rows:
            return out
        net = [r["net_pct"] for r in rows]
        gross = [r["gross_pct"] for r in rows]
        alt = [r["alt_net_pct"] for r in rows if r["alt_net_pct"] is not None]
        by_day: dict[str, list[float]] = {}
        for r in rows:
            by_day.setdefault(kst_day(r["exit_t"]), []).append(r["net_pct"])
        # 채점은 '사건' 단위: 신호가 EVENT_GAP 초 안에 이어진 거래들은 하나로 묶어 평균 낸다
        events = group_events(rows, EVENT_BUCKET if key == "s21" else None)
        ev_net = [e["net"] for e in events]
        ev_day: dict[str, list[float]] = {}
        for e in events:
            ev_day.setdefault(e["day"], []).append(e["net"])
        top_days = sorted(ev_day, key=lambda d: sum(ev_day[d]), reverse=True)[:3]
        rest = [x for d, v in ev_day.items() if d not in top_days for x in v]
        half = len(ev_net) // 2
        reasons: dict[str, dict] = {}
        coins: dict[str, dict] = {}
        for r in rows:
            for group, k in ((reasons, r["reason"]), (coins, r["coin"])):
                g = group.setdefault(k, {"n": 0, "sum": 0.0})
                g["n"] += 1
                g["sum"] += r["net_pct"]
        step = max(1, len(rows) // 240)
        cum, curve = 0.0, []
        for i, r in enumerate(rows):
            cum += r["net_krw"]
            if i % step == 0 or i == len(rows) - 1:
                curve.append([round(r["exit_t"]), round(cum)])
        today = kst_day(time.time())
        out.update(
            mean_net=_mean(net), median_net=sorted(net)[len(net) // 2], mean_gross=_mean(gross),
            win_rate=sum(x > 0 for x in net) / len(net), t=_t(ev_net), t_trades=_t(net), n_events=len(events),
            mean_event=_mean(ev_net), net_krw=sum(r["net_krw"] for r in rows),
            mean_alt=_mean(alt) if alt else None, n_alt=len(alt), days=len(by_day),
            mean_ex_top3=_mean(rest) if rest else None, top_days=top_days,
            first_half=_mean(ev_net[:half]) if half else None, second_half=_mean(ev_net[half:]) if half else None,
            reasons={k: {"n": v["n"], "mean": v["sum"] / v["n"]} for k, v in reasons.items()},
            coins={k: {"n": v["n"], "mean": v["sum"] / v["n"]} for k, v in coins.items()},
            curve=curve, today=len(by_day.get(today, [])), first_t=rows[0]["exit_t"], last_t=rows[-1]["exit_t"],
        )
        return out

    def trades(self, key: str | None = None, source: str | None = None, limit: int = 50, before: int | None = None) -> list[dict]:
        sql, args = "SELECT id, key, coin, source, signal_t, entry_t, exit_t, amount, entry_price, exit_price, reason," \
                    " gross_pct, net_pct, net_krw, alt_net_pct, move, lag FROM trades WHERE 1=1", []
        for col, val in (("key", key), ("source", source)):
            if val:
                sql += f" AND {col}=?"
                args.append(val)
        if before:
            sql += " AND id<?"
            args.append(before)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(max(1, min(int(limit), 500)))
        return [dict(r) for r in self._rows(sql, tuple(args))]

    def trade(self, trade_id: int) -> dict | None:
        rows = self._rows("SELECT * FROM trades WHERE id=?", (trade_id,))
        if not rows:
            return None
        d = dict(rows[0])
        d["detail"] = json.loads(d["detail"] or "{}")
        return d

    def jumps(self, coin: str, since: float) -> list[float]:
        """since 뒤에 해외가 3초에 +0.15% 넘게 튄 순간들 (실시간 그래프 표시용)."""
        rows = self._rows("SELECT coin, t0 FROM radar ORDER BY id DESC LIMIT 60")
        return [r["t0"] for r in rows if r["coin"] == coin and r["t0"] > since][::-1]

    def skips(self, source: str, limit: int = 30) -> list[dict]:
        return [dict(r) for r in self._rows("SELECT key, coin, t, why, move, lag FROM skips WHERE source=?"
                                            " ORDER BY id DESC LIMIT ?", (source, limit))]

    def radar_summary(self, source: str, limit: int = 5000) -> dict:
        """해외가 3초에 +0.15% 넘게 움직인 뒤 업비트 매도 1호가가 그 움직임의 몇 %를 따라왔나 (시간별 평균)."""
        rows = self._rows("SELECT coin, t0, move, lag, ref_ask, ask0, points FROM radar WHERE source=?"
                          " ORDER BY id DESC LIMIT ?", (source, limit))
        out = {"source": source, "n": len(rows)}
        if not rows:
            return out
        from autotrade.paper.scalp import RADAR_OFFSETS

        by_day: dict[str, int] = {}
        per: dict[float, list[tuple[str, float, float]]] = {0.0: []}
        for r in rows:
            day = kst_day(r["t0"])
            by_day[day] = by_day.get(day, 0) + 1
            per[0.0].append((day, (r["ask0"] / r["ref_ask"] - 1) / r["move"], 0.0))
            for nominal, pt in zip(RADAR_OFFSETS, json.loads(r["points"])):
                per.setdefault(nominal, []).append((day, (pt["ask"] / r["ref_ask"] - 1) / r["move"], pt["at"]))
        top_day = max(by_day, key=by_day.get)
        curve = []
        for off in sorted(per):
            vals = per[off]
            rest = [v for d, v, _ in vals if d != top_day]
            curve.append({"offset": off, "n": len(vals), "catch": _mean([v for _, v, _ in vals]),
                          "catch_median": sorted(v for _, v, _ in vals)[len(vals) // 2],
                          "catch_ex_top_day": _mean(rest) if rest else None,
                          "actual": _mean([a for _, _, a in vals])})
        out.update(curve=curve, days=len(by_day), top_day=top_day, top_day_n=by_day[top_day],
                   mean_move=_mean([r["move"] for r in rows]), mean_lag0=_mean([r["lag"] for r in rows]),
                   coins={c: sum(1 for r in rows if r["coin"] == c) for c in sorted({r["coin"] for r in rows})})
        return out

    def cost_summary(self, since: float | None = None) -> list[dict]:
        rows = self._rows("SELECT coin, exchange, spread, rt1, rt5, rt10 FROM costs WHERE t>=?", (since or 0,))
        groups: dict[tuple[str, str], list] = {}
        for r in rows:
            groups.setdefault((r["exchange"], r["coin"]), []).append(r)
        out = []
        for (ex, coin), rs in sorted(groups.items()):
            out.append({"exchange": ex, "coin": coin, "n": len(rs), "spread": _median([r["spread"] for r in rs]),
                        "rt1": _median([r["rt1"] for r in rs]), "rt5": _median([r["rt5"] for r in rs]),
                        "rt10": _median([r["rt10"] for r in rs])})
        return out


def group_events(rows, bucket: float | None = None) -> list[dict]:
    """신호 시각 순으로 정렬해, 직전 신호에서 EVENT_GAP 초 안이면 같은 사건으로 묶는다. 사건 값 = 묶인 거래 순수익의 평균.

    bucket 을 주면(#21) 이어 붙이지 않고 신호 시각을 bucket 초 칸으로 나눠 한 칸을 한 사건으로 센다."""
    events: list[dict] = []
    last = None
    cur = None
    for r in sorted(rows, key=lambda r: r["signal_t"]):
        if bucket:
            b = int(r["signal_t"] // bucket)
            new = cur != b
            cur = b
        else:
            new = last is None or r["signal_t"] - last > EVENT_GAP
        if new:
            events.append({"t": r["signal_t"], "day": kst_day(r["signal_t"]), "nets": []})
        events[-1]["nets"].append(r["net_pct"])
        last = r["signal_t"]
    for e in events:
        e["net"] = _mean(e.pop("nets"))
    return events


def _same(a: dict, b: dict, tol: float = 1e-3) -> bool:
    return all(abs(a.get(k, 0.0) - b.get(k, 0.0)) <= tol for k in set(a) | set(b))


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def _median(xs: list) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    return xs[len(xs) // 2] if xs else None


def _t(xs: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    m = _mean(xs)
    var = sum((x - m) ** 2 for x in xs) / (n - 1)
    return m / math.sqrt(var / n) if var > 0 else None


def write_json(path: Path, data: dict) -> None:
    """읽는 쪽이 반쯤 쓰인 파일을 보지 않도록 임시 파일에 쓴 뒤 바꿔치기."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
