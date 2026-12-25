"""공모주 달력 (#39 앞으로의 기록). 공개 표만 읽고, 청약·주문 기능은 없다. 규칙은 docs/experiments.md '#39 앞으로의 기록'.

- 두 시간마다 38커뮤니케이션 표 셋(청약 일정, 수요예측 결과, 신규 상장)을 받아 '청약/건너뛰기'를 정한다. 고르는 식은 과거 시험과 같은 ipo.picks.
- 공모가와 확약 비율이 다 나온 것을 처음 본 순간 굳혀서 paper.db 의 ipo 표에 남긴다. 굳힌 뒤에는 자료가 바뀌어도 고치지 않는다.
- 받은 주식 수는 DART 공식 API 로만 구한다(키가 없으면 1주당 금액만). DART 웹 화면은 자동 접속을 금지하므로 쓰지 않는다.
"""

from __future__ import annotations

import json
import os
import re
import time

import pandas as pd

from autotrade import ipo
from autotrade.paper.store import DATA_DIR, Store

IPO_PATH = DATA_DIR / "ipo.json"
START, LAST = pd.Timestamp("2026-12-28"), pd.Timestamp("2027-12-31")  # 이 사이에 청약을 시작한 것만 판정에 넣는다
EVERY, RETRY = 2 * 3600.0, 900.0
SHOW_DAYS = 75
CUTOFF, CLOSE = pd.Timedelta(hours=10), pd.Timedelta(hours=16)  # 마감일 10시: 확약이 비어 있어도 굳힘 / 16시: 청약이 끝남
PAST = {"from": "2023-06-26", "to": "2026-12-24", "all": {"n": 262, "year": 903_644, "loss": 0.15},
        "pick": {"n": 119, "year": 584_725, "loss": 0.05}, "rest": {"n": 143, "year": 318_919, "loss": 0.22}}  # scripts/exp39_ipo.py 결과


def kst(t: float) -> pd.Timestamp:
    return pd.Timestamp(t + 9 * 3600, unit="s")


def names_of(name: str) -> set[str]:
    """이름이 바뀐 회사: '피지티(구.옛이름)' → 두 이름 모두. 표마다 새 이름이 올라오는 때가 달라서 하나만 맞아도 같은 회사로 본다."""
    old = re.findall(r"\(구[.,\s]*([^)]*)\)", str(name))
    return {n for n in (ipo.clean_name(x) for x in (re.sub(r"\(구[^)]*\)", "", str(name)), *old)) if n}


def _match(table: pd.DataFrame, names: set[str]):
    for i in table.index:
        if table.at[i, "_names"] & names:
            return table.loc[i]
    return None


def _num(v) -> float | None:
    return None if v is None or v != v else float(v)


def _day(v) -> str | None:
    return None if v is None or v != v else v.strftime("%Y-%m-%d")


def judge(offer: float | None, top: float | None, lock: float | None, mid: float | None) -> str:
    """지금까지 나온 것만으로 'buy' / 'skip' / 'wait'. 가격이 낮으면 확약을 볼 것도 없이 건너뛴다."""
    if offer is None or top is None:
        return "wait"
    if offer < top:
        return "skip"
    if lock is None or mid is None:
        return "wait"
    return "buy" if lock >= mid else "skip"


def build(k: pd.DataFrame, r1: pd.DataFrame, nw: pd.DataFrame, now: float) -> list[dict]:
    """세 표 → 공모주 한 줄씩(최근에 상장한 것과 앞으로 청약할 것). 저장은 하지 않는다."""
    t = kst(now)
    p = ipo.picks(r1[ipo.number(r1["공모가(원)"]).notna()])  # 결과가 아직 안 나온 줄이 가운데 값을 흐리지 않게
    p["raw"] = ipo.number(p["의무보유 확약"])  # '-' 는 아직 안 나온 것일 수도, 0 일 수도 있다
    s = ipo.schedule(k[~k["종목명"].str.contains(ipo.SKIP)]).dropna(subset=["sub", "end"])
    s = s[s["sub"] >= t - pd.Timedelta(days=SHOW_DAYS)]
    n = nw[~nw["기업명"].str.contains(ipo.SKIP)].copy()
    n["list"], n["open"] = pd.to_datetime(n["신규상장일"], format="%Y/%m/%d", errors="coerce"), ipo.number(n["시초가(원)"])
    for table in (p, n):
        table["_names"] = [names_of(x) for x in table["기업명"]]
    rows = []
    for x in s.sort_values("sub", kind="stable").to_dict("records"):
        who = names_of(x["종목명"])
        a, b = _match(p, who), _match(n, who)
        band = [_num(v) for v in ipo.number(pd.Series(str(x["희망공모가"]).split("~")))]
        lo, top = band[0], band[-1]
        offer = _num(ipo.number(pd.Series([x["확정공모가"]]))[0])
        lock = mid = None
        if a is not None:
            offer, lock, mid = offer or _num(a["offer"]), _num(a["raw"]), _num(a["lock_mid"])
        elif offer is not None:  # 수요예측 결과 표에 아직 없음 → 가운데 값은 이미 나온 것 중 최근 20개로
            prior = p.loc[p["book"] < x["sub"], "lock"].tail(ipo.PRIOR)
            mid = _num(prior.median()) if len(prior) == ipo.PRIOR else None
        listed = b["list"] if b is not None and b["list"] > x["end"] else None
        opened = _num(b["open"]) if listed is not None and listed <= t else None
        if offer is None and x["end"] + CLOSE <= t:  # 공모가 없이 날짜가 지남: 미뤄졌거나 그만둔 것
            continue
        blank = lock is None and t >= x["end"] + CUTOFF
        rows.append({"name": str(x["종목명"])[:60], "sub": _day(x["sub"]), "end": _day(x["end"]), "lead": [w.strip()[:20] for w in str(x["주간사"]).split(",") if w.strip()][:6],
                     "low": lo, "top": top, "offer": offer, "lock": 0.0 if blank and offer is not None else lock, "mid": mid,
                     "rate": _num(ipo.number(pd.Series([str(x["청약경쟁률"]).split(":")[0]]))[0]), "list": _day(listed), "open": opened if opened else None})
        r = rows[-1]
        r["verdict"], r["ready"] = judge(offer, top, r["lock"], mid), offer is not None and r["lock"] is not None and mid is not None
    return rows


def record(store: Store, rows: list[dict], now: float) -> list[dict]:
    """굳힐 것은 굳히고(START 이후 청약만), 화면에는 굳힌 값을 쓴다. 결과(시초가)도 처음 본 값으로 남긴다."""
    t = kst(now)
    saved = store.ipo_rows()
    for r in rows:
        r["frozen"], r["late"], r["counted"], r["shares"] = None, False, False, None
        if not START <= pd.Timestamp(r["sub"]) <= LAST:
            continue
        old = next((v for v in saved if names_of(v["name"]) & names_of(r["name"]) and abs((pd.Timestamp(v["sub"]) - pd.Timestamp(r["sub"])).days) <= 60), None)
        if old is None:
            if not r["ready"]:
                continue
            old = {"name": r["name"], "sub": r["sub"], "end": r["end"], "pick": int(r["verdict"] == "buy"), "offer": r["offer"], "top": r["top"], "lock": r["lock"],
                   "mid": r["mid"], "decided": now, "late": int(t >= pd.Timestamp(r["end"]) + CLOSE), "listed": None, "open": None, "shares": None}
            store.ipo_freeze(old)
            saved.append(old)
        if r["open"] and not old["open"]:
            old.update(listed=r["list"], open=r["open"])
            store.ipo_result(old["name"], old["sub"], r["list"], r["open"])
        r.update(offer=old["offer"], top=old["top"], lock=old["lock"], mid=old["mid"], verdict="buy" if old["pick"] else "skip", frozen=old["decided"],
                 late=bool(old["late"]), counted=not old["late"], shares=old["shares"], open=old["open"] or r["open"], saved=[old["name"], old["sub"]])
    return rows


def money(rows: list[dict]) -> None:
    for r in rows:
        r["deposit"] = ipo.MIN_ORDER * (r["offer"] or r["top"] or 0) * 0.5 or None
        r["ret"] = r["open"] / r["offer"] - 1 if r["open"] and r["offer"] else None
        r["each"] = r["open"] * (1 - ipo.SELL_COST) - r["offer"] if r["ret"] is not None else None  # 1주당 남는 돈(청약 수수료 빼기 전)
        r["won"] = ipo.profit(r["shares"], r["offer"], r["open"]) if r["ret"] is not None and r["shares"] else None


def score(rows: list[dict]) -> dict:
    """판정에 들어가는 것(START 이후, 늦게 보지 않은 것) 중 상장한 것의 지금까지 성적."""
    done = [r for r in rows if r["open"] and not r["late"]]

    def of(xs: list[dict]) -> dict:
        got = [r for r in xs if r["won"] is not None]
        return {"n": len(xs), "loss": sum(r["ret"] < 0 for r in xs), "each": sum(r["each"] for r in xs), "won": sum(r["won"] for r in got) if got else None, "known": len(got)}
    return {"all": of(done), "pick": of([r for r in done if r["verdict"] == "buy"]), "rest": of([r for r in done if r["verdict"] != "buy"])}


def phase(r: dict, now: float) -> str:
    """soon(청약 전) / open(청약 중) / wait(상장 기다림) / done(상장함). 날짜가 바뀌면 달라지므로 볼 때마다 계산한다."""
    t = kst(now)
    if r["list"] and pd.Timestamp(r["list"]) + pd.Timedelta(hours=9) <= t:
        return "done"
    if t >= pd.Timestamp(r["end"]) + CLOSE:
        return "wait"
    return "open" if t >= pd.Timestamp(r["sub"]) else "soon"


def fill_shares(store: Store, dart, limit: int = 3) -> int:
    """상장했는데 받은 주식 수를 모르는 것을 DART 실적보고서로 채운다. 공모가가 맞는 보고서만 쓴다."""
    need = [r for r in store.ipo_rows() if r["open"] and not r["shares"]][-limit:]
    n = 0
    for r in need:
        a = pd.Timestamp(r["sub"])
        q = {"bgn_de": a.strftime("%Y%m%d"), "end_de": (a + pd.Timedelta(days=21)).strftime("%Y%m%d"), "pblntf_detail_ty": "C001", "page_count": 100}
        j = json.loads(dart._get("list.json", q))
        for d in j.get("list", []):
            if "증권발행실적보고서" not in d["report_nm"] or not names_of(d["corp_name"]) & names_of(r["name"]):
                continue
            x = ipo.parse_allotment(dart.document(d["rcept_no"]))
            if x and abs(x["price"] / r["offer"] - 1) < 0.001:
                store.ipo_shares(r["name"], r["sub"], ipo.equal_shares(x["people"], x["asked"], x["given"]))
                n += 1
                break
    return n


def refresh(store: Store, now: float | None = None, fetch=ipo.download, dart=None) -> dict:
    now = now or time.time()
    k, r1, nw = fetch("k", 2, 1), fetch("r1", 4, 2), fetch("nw", 3, 2)
    if k.empty or len(r1) < ipo.PRIOR * 2 or nw.empty:
        raise RuntimeError("공모주 표를 받지 못함")
    rows = record(store, build(k, r1, nw, now), now)
    note = None
    if dart is None and os.environ.get("DART_API_KEY", "").strip():
        from autotrade.dart import DartClient

        dart = DartClient()
    if dart is not None:
        try:
            if fill_shares(store, dart):
                rows = record(store, rows, now)
        except Exception as e:  # noqa: BLE001  (주식 수를 못 구해도 달력은 보여 준다)
            note = f"DART: {type(e).__name__}"
    money(rows)
    saved = [{**r, "verdict": "buy" if r["pick"] else "skip", "late": bool(r["late"])} for r in store.ipo_rows()]
    money(saved)
    lock = ipo.picks(r1[ipo.number(r1["공모가(원)"]).notna()])["lock"].tail(ipo.PRIOR)
    return {"t": now, "bar": _num(lock.median()), "start": _day(START), "last": _day(LAST), "past": PAST, "dart": dart is not None, "note": note, "rows": rows, "score": score(saved)}


def with_phase(data: dict | None, now: float | None = None) -> dict | None:
    if not data:
        return None
    now = now or time.time()
    return {**data, "now": now, "rows": [{**r, "phase": phase(r, now)} for r in data["rows"]]}


def brief(data: dict | None, now: float | None = None) -> dict | None:
    """2초마다 가는 요약에는 다음 청약만 담는다. stamp 가 바뀌면 화면이 전체를 다시 받는다."""
    d = with_phase(data, now)
    if d is None:
        return None
    todo = [r for r in d["rows"] if r["phase"] in ("open", "soon")]
    first = sorted(todo, key=lambda r: (r["phase"] != "open", r["phase"] == "open" and r["verdict"] != "buy", r["sub"]))[:1]
    return {"stamp": f"{d['t']:.0f}:" + "".join(r["phase"][0] for r in d["rows"]), "n": len(todo), "open": sum(r["phase"] == "open" for r in todo),
            "next": [{k: r[k] for k in ("name", "sub", "end", "verdict", "phase")} for r in first]}
