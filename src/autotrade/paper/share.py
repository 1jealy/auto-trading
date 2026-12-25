"""구경용 페이지(/share): 접속 코드 없이 누구나 보는 성적표.

- **보여 줄 것만 골라 담는다**(public_rows). 성적표(view.scoreboard)에 새 항목이 생겨도 여기에는 저절로 나오지 않는다.
  보이는 것: 전략 이름과 한 줄 설명, 시작일, 수익률, 비교 기준보다 얼마나, 거래 횟수.
  안 보이는 것: 들고 있는 종목·회사 이름, 내 판단과 이유, 계좌, 뉴스, 실시간 단타, 오류 내용, #36(view.HIDE_HOME).
- 서버가 작으므로 10분에 한 번만 만들고, 그 사이에는 만들어 둔 것을 그대로 준다. 스크립트도 버튼도 없다.
"""

from __future__ import annotations

import gzip
import threading
import time
from html import escape

from autotrade.paper.scalp import ALWAYS, EXTREME, EXTREME_ON, FORMAL
from autotrade.paper.store import OFFICIAL_SOURCE, SLOW_PATH, Store, read_json
from autotrade.paper.view import HIDE_HOME, _scalp, scoreboard

EVERY = 600.0       # 다시 만드는 간격(초)
EVERY_EMPTY = 30.0  # 아직 보여 줄 것이 없을 때
STALE = 3600.0      # 마지막 계산이 이보다 오래됐으면 화면에 알린다

ABOUT = {
    "s12": "ETF 5개를 덜 흔들리는 것일수록 많이 담고, 주식이 내리는 흐름이면 단기채권으로 피해요.",
    "s13": "선물 시장과 국내 가격이 과열되지 않고 오르는 흐름일 때만 비트코인을 들어요.",
    "s14": "큰 코인 4개 중 흔들림에 비해 잘 오른 둘을 매주 갈아타요.",
    "s17": "해외 가격이 갑자기 올랐는데 국내가 뒤처진 몇 초를 노려요. 길어야 1분 들고 있어요.",
    "s18": "뒤처진 폭이 비용보다 클 때만 자주 사고팔아요. 길어야 30초 들고 있어요.",
    "s21": "코인 여러 개에서 아주 작은 틈도 노려요.",
    "s29": "비트코인이 내린다에 건 사람이 유난히 많은 날 사요.",
    "s30": "국내 비트코인이 해외보다 유난히 싸진 날 사요.",
    "s31": "큰 코인 10개를 오르는 흐름일 때만 들어요.",
    "s32": "비트코인이 오르는 흐름일 때만, 많이 흔들릴수록 적게 들어요.",
    "s33": "'코인 10개' 규칙에 사람의 판단을 더해요.",
    "s34": "1달러짜리 코인 테더가 국내에서 싸지면 바꿔 두었다가 평소 값이 되면 되돌려요.",
    "s38": "상장 규정이 바뀌어 살아나는 작은 흑자 회사 24개를 한 번만 사서 40거래일 들고 있어요.",
}

_PAGE: dict = {"at": 0.0, "ttl": 0.0, "body": None}
_LOCK = threading.Lock()


def public_rows(board: list[dict]) -> list[dict]:
    """공개해도 되는 항목만 새로 담는다. 여기에 없는 것은 페이지에 나올 수 없다."""
    rows = []
    for r in board:
        if r["key"] in HIDE_HOME:
            continue
        ok = not r.get("error")
        rows.append({
            "key": r["key"], "name": r["name"], "control": r["group"] == "control", "ok": ok, "started": bool(r.get("started")),
            "start": r.get("start"), "ret": r.get("ret") if ok else None, "trades": r.get("trades") if ok else None,
            "diff": r.get("diff"), "against": r.get("against"),
        })
    return rows


def _pct(v: float, unit: str = "%") -> str:
    s = f"{v * 100:+.1f}"
    return ("0.0" if s in ("+0.0", "-0.0") else s.replace("-", "−")) + unit


def _dir(v: float) -> str:
    return "up" if round(v, 3) > 0 else "down" if round(v, 3) < 0 else "flat"


def _day(s: str | None) -> str:
    return f"{int(s[:4])}년 {int(s[5:7])}월 {int(s[8:10])}일" if s else ""


def _kst(t: float) -> str:
    k = time.gmtime(t + 9 * 3600)
    return f"{k.tm_mon}월 {k.tm_mday}일 {k.tm_hour:02d}:{k.tm_min:02d}"


def _lead(rows: list[dict]) -> str:
    judged = [r for r in rows if not r["control"] and r["started"] and r["diff"] is not None]
    if not judged:
        return "아직 비교할 만큼 기록이 쌓이지 않았어요."
    ahead = [r for r in judged if round(r["diff"], 3) > 0]
    if not ahead:
        return f"비교할 수 있는 전략 {len(judged)}개 중 비교 기준을 앞선 것은 아직 없어요."
    idle = sum(not r["trades"] for r in ahead)
    more = "" if not idle else " 모두 아직 사지 않고 쉰 덕분이에요." if idle == len(ahead) else f" 그중 {idle}개는 아직 사지 않고 쉰 덕분이에요."
    return f"비교할 수 있는 전략 {len(judged)}개 중 {len(ahead)}개가 비교 기준을 앞서 있어요.{more}"


def _item(r: dict) -> str:
    about = f"<p>{escape(ABOUT[r['key']])}</p>" if r["key"] in ABOUT else ""
    if not r["ok"]:
        return f'<li><div><h3>{escape(r["name"])}</h3>{about}<small>지금은 자료를 받지 못했어요</small></div><b class="flat">—</b></li>'
    facts = []
    if r["start"]:
        facts.append(f"{_day(r['start'])} 시작")
    if not r["control"]:
        facts.append(f"거래 {r['trades']:,}번")
    if r["diff"] is not None:
        facts.append(f"{escape(r['against'])}보다 {_pct(r['diff'], '%p')}")
    return (f'<li><div><h3>{escape(r["name"])}</h3>{about}<small>{" · ".join(facts)}</small></div>'
            f'<b class="{_dir(r["ret"])}">{_pct(r["ret"])}</b></li>')


def render(rows: list[dict], updated: float | None, now: float) -> str:
    on = [r for r in rows if not r["control"] and (r["started"] or not r["ok"])]
    soon = [r for r in rows if not r["control"] and r["ok"] and not r["started"]]
    controls = [r for r in rows if r["control"] and r["ok"] and r["started"]]
    when = f"{_kst(updated)} 기준" if updated else "첫 계산을 기다리는 중"
    if updated and now - updated > STALE:
        when += " · 기록이 잠시 멈춰 있어요"
    parts = [f"<h2>전략별 성적</h2><ul>{''.join(map(_item, on))}</ul>" if on else "<p>아직 시작한 전략이 없어요.</p>"]
    if controls:
        parts.append(f'<h2>비교 기준</h2><p class="sub">아무것도 안 하고 그냥 들고 있었다면</p><ul>{"".join(map(_item, controls))}</ul>')
    if soon:
        parts.append("<h2>첫 거래를 기다리는 전략</h2><ul>" + "".join(
            f'<li><div><h3>{escape(r["name"])}</h3>{"<p>" + escape(ABOUT[r["key"]]) + "</p>" if r["key"] in ABOUT else ""}'
            f'<small>{_day(r["start"]) + " 시작" if r["start"] else ""}</small></div></li>' for r in soon) + "</ul>")
    return _HTML.replace("{{lead}}", _lead(rows)).replace("{{when}}", when).replace("{{body}}", "".join(parts))


def page(store: Store, now: float | None = None) -> tuple[bytes, bytes]:
    """(그대로, gzip) 두 가지 본문. 만드는 중에 들어온 사람은 지난 것을 받는다."""
    now = time.time() if now is None else now
    if _PAGE["body"] is not None and 0 <= now - _PAGE["at"] < _PAGE["ttl"]:
        return _PAGE["body"]
    if not _LOCK.acquire(blocking=_PAGE["body"] is None):
        return _PAGE["body"]
    try:
        if _PAGE["body"] is not None and 0 <= now - _PAGE["at"] < _PAGE["ttl"]:
            return _PAGE["body"]
        scalp = {p.key: _scalp(store, p, OFFICIAL_SOURCE) for p in ((FORMAL, ALWAYS, EXTREME) if EXTREME_ON else (FORMAL, ALWAYS))}
        slow = read_json(SLOW_PATH)
        body = render(public_rows(scoreboard(scalp, slow)), (slow or {}).get("updated"), now).encode("utf-8")
        _PAGE.update(at=now, ttl=EVERY if slow else EVERY_EMPTY, body=(body, gzip.compress(body, 6)))
        return _PAGE["body"]
    finally:
        _LOCK.release()


_HTML = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<meta name="color-scheme" content="light dark">
<title>가짜 돈으로 하는 투자 시험</title>
<meta property="og:title" content="가짜 돈으로 하는 투자 시험">
<meta property="og:description" content="규칙을 먼저 정해 두고 가짜 돈으로 시험하는 성적표입니다. 투자 권유가 아닙니다.">
<link rel="icon" href="/icons/icon-192.png">
<style>
:root{--page:#f6f6f3;--surface:#fcfcfb;--ink:#0b0b0b;--ink-2:#52514e;--ink-3:#6f6e69;--hair:#e1e0d9;--up:#c92f2e;--down:#1f68c0}
@media (prefers-color-scheme:dark){:root{--page:#0d0d0d;--surface:#1a1a19;--ink:#f0efec;--ink-2:#c3c2b7;--ink-3:#9c9b93;--hair:#2c2c2a;--up:#ef6b6a;--down:#5598e7}}
*{box-sizing:border-box;margin:0}
body{background:var(--page);color:var(--ink);font:15px/1.6 "Pretendard Variable",Pretendard,system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:720px;margin:0 auto;padding:32px 16px 48px}
h1{font-size:24px;line-height:1.3;letter-spacing:-.01em}
.lead{margin-top:8px;font-size:16px;color:var(--ink-2)}
.when{margin-top:4px;font-size:13px;color:var(--ink-3)}
.warn{margin-top:20px;padding:12px 16px;border:1px solid var(--hair);border-radius:10px;background:var(--surface);color:var(--ink-2);font-size:14px}
.warn b{color:var(--ink)}
h2{margin-top:32px;font-size:17px}
.sub{color:var(--ink-3);font-size:13px}
ul{list-style:none;padding:0;margin-top:10px;border:1px solid var(--hair);border-radius:10px;background:var(--surface)}
li{display:flex;gap:16px;align-items:flex-start;justify-content:space-between;padding:14px 16px}
li+li{border-top:1px solid var(--hair)}
li div{min-width:0}
h3{font-size:15px;line-height:1.45}
li p{color:var(--ink-2);font-size:14px}
small{display:block;margin-top:2px;color:var(--ink-3);font-size:13px}
li>b{flex:none;font-size:17px;line-height:1.3;font-variant-numeric:tabular-nums;white-space:nowrap}
.up{color:var(--up)}.down{color:var(--down)}.flat{color:var(--ink-3)}
footer{margin-top:32px;color:var(--ink-3);font-size:13px}
footer p+p{margin-top:6px}
</style></head><body><main>
<h1>가짜 돈으로 하는 투자 시험</h1>
<p class="lead">{{lead}}</p>
<p class="when">{{when}}</p>
<p class="warn"><b>실제 돈은 쓰지 않아요.</b> 규칙을 먼저 정해 두고 맞는지 지켜보는 연습이고, <b>투자 권유가 아닙니다.</b> 기간이 짧아서 지금 성적은 운일 수 있어요.</p>
{{body}}
<footer><p>시작한 날이 달라서 전략끼리 수익률을 바로 비교하면 안 돼요. 각 전략은 옆에 적힌 비교 기준과 견주어 보세요.</p>
<p>수수료와 사고팔 때 생기는 손해를 뺀 숫자예요. 10분마다 새로 계산합니다.</p></footer>
</main></body></html>
"""
