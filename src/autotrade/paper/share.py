"""구경용 페이지(/share): 접속 코드 없이 누구나 보는 성적표.

- **보여 줄 것만 골라 담는다**(public_rows·public_curve·public_ipo). 성적표(view.scoreboard)에 새 항목이 생겨도 여기에는 저절로 나오지 않는다.
  보이는 것: 전략 이름과 한 줄 설명, 시작일·판정일, 수익률과 그 그래프(비율만, 금액 없음), 비교 기준보다 얼마나, 가장 크게 떨어졌을 때, 거래 횟수,
  공모주 기록의 개수, 고정된 글(share_text.py: 지난 시험 결과·배운 것·일정).
  안 보이는 것: 들고 있는 종목·회사 이름, 내 판단과 이유, 계좌, 뉴스, 실시간 단타, 오류 내용, #36(view.HIDE_HOME).
  #33 은 그래프를 안 그린다(NO_CURVE): 규칙만 따른 #31 과 견주면 언제 무엇을 막았는지 짐작할 수 있다.
- 서버가 작으므로 10분에 한 번만 만들고, 그 사이에는 만들어 둔 것을 그대로 준다. 스크립트도 버튼도 없다(그래프는 그림으로 그려 보낸다).
"""

from __future__ import annotations

import gzip
import math
import threading
import time
from datetime import date
from html import escape

from autotrade.paper.ipo_cal import IPO_PATH
from autotrade.paper.scalp import ALWAYS, EXTREME, EXTREME_ON, FORMAL
from autotrade.paper.share_text import ABOUT, IPO_YEARS, JUDGE, JUDGE_NOTE, LESSONS, PAST, STEPS, TRIES, VERDICT, plan
from autotrade.paper.store import OFFICIAL_SOURCE, SLOW_PATH, Store, read_json
from autotrade.paper.view import HIDE_HOME, _scalp, _thin, scoreboard

EVERY = 600.0       # 다시 만드는 간격(초)
EVERY_EMPTY = 30.0  # 아직 보여 줄 것이 없을 때
STALE = 3600.0      # 마지막 계산이 이보다 오래됐으면 화면에 알린다
NO_CURVE = {"s33"}  # 사람의 판단이 드러날 수 있어 그래프를 안 그린다
MIN_POINTS = 3      # 점이 이보다 적으면 그래프를 안 그린다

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
            "key": r["key"], "name": r["name"], "control": r["group"] == "control", "fast": r["group"] == "scalp", "ok": ok,
            "started": bool(r.get("started")), "start": r.get("start"), "ret": r.get("ret") if ok else None,
            "mdd": r.get("mdd") if ok and r["key"] not in NO_CURVE else None, "trades": r.get("trades") if ok else None,
            "each": r.get("mean_net") if ok else None, "diff": r.get("diff"), "against": r.get("against"),
        })
    return rows


def public_curve(row: dict, scalp: dict, items: dict) -> list[tuple[str, float, float | None]]:
    """그래프 점 [(날짜, 수익률, 비교 기준 수익률)]. 금액은 담지 않는다. 그리면 안 되는 것은 빈 목록."""
    key = row["key"]
    if row["control"] or not row["ok"] or not row["started"] or key in NO_CURVE or key in HIDE_HOME:
        return []
    if key in scalp:
        cap = scalp[key]["capital"]
        return [(time.strftime("%Y-%m-%d", time.gmtime(t + 9 * 3600)), v / cap, None) for t, v in _thin(scalp[key].get("curve") or [])]

    def rate(item: dict | None) -> dict[str, float]:
        c = (item or {}).get("curve") or []
        return {d: v / c[0][1] - 1 for d, v in c}

    me = rate(items.get(key))
    vs = rate(next((it for it in items.values() if it["name"] == row["against"] and not it.get("error")), None)) if row["against"] else {}
    return [(d, me[d], vs.get(d)) for d in _thin([d for d in me if not vs or d in vs])]


def public_ipo(data: dict | None) -> dict:
    """공모주 기록은 개수만(회사 이름은 담지 않는다)."""
    s = ((data or {}).get("score") or {}).get("all") or {}
    return {"done": int(s.get("n") or 0), "loss": int(s.get("loss") or 0)}


# ── 글자 ──
def _pct(v: float, unit: str = "%") -> str:
    s = f"{v * 100:+.1f}"
    return ("0.0" if s in ("+0.0", "-0.0") else s.replace("-", "−")) + unit


def _dir(v: float) -> str:
    return "up" if round(v, 3) > 0 else "down" if round(v, 3) < 0 else "flat"


def _day(s: str | None) -> str:
    return f"{int(s[:4])}년 {int(s[5:7])}월 {int(s[8:10])}일" if s else ""


def _md(s: str) -> str:
    return f"{int(s[5:7])}월 {int(s[8:10])}일"


def _kst(t: float) -> str:
    k = time.gmtime(t + 9 * 3600)
    return f"{k.tm_mon}월 {k.tm_mday}일 {k.tm_hour:02d}:{k.tm_min:02d}"


def _today(now: float) -> date:
    k = time.gmtime(now + 9 * 3600)
    return date(k.tm_year, k.tm_mon, k.tm_mday)


def _judged(rows: list[dict]) -> list[dict]:
    return [r for r in rows if not r["control"] and r["started"] and r["diff"] is not None]


def _lead(rows: list[dict]) -> str:
    judged = _judged(rows)
    if not judged:
        return "아직 비교할 만큼 기록이 쌓이지 않았어요."
    ahead = [r for r in judged if round(r["diff"], 3) > 0]
    if not ahead:
        return f"비교할 수 있는 전략 {len(judged)}개 중 비교 기준을 앞선 것은 아직 없어요."
    idle = sum(not r["trades"] for r in ahead)
    more = "" if not idle else " 모두 아직 사지 않고 쉰 덕분이에요." if idle == len(ahead) else f" 그중 {idle}개는 아직 사지 않고 쉰 덕분이에요."
    return f"비교할 수 있는 전략 {len(judged)}개 중 {len(ahead)}개가 비교 기준을 앞서 있어요.{more}"


# ── 그림 ──
def _scale(values: list[float]) -> tuple[float, float, list[float]]:
    """위아래 끝과 눈금. 0(시작한 값)은 늘 들어가고, 거의 안 움직인 것이 크게 보이지 않게 폭은 2%p 이상으로 한다."""
    lo, hi = min(0.0, *values), max(0.0, *values)
    if hi - lo < 0.02:
        mid = (hi + lo) / 2
        lo, hi = min(lo, mid - 0.01), max(hi, mid + 0.01)
    step = next((s for s in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0) if (hi - lo) / s <= 3.5), 10.0)
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad, [k * step for k in range(math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9) + 1)]


def _tick(t: float) -> str:
    return "0%" if abs(t) < 1e-9 else f"{t * 100:+.0f}%".replace("-", "−")


def _chart(points: list[tuple[str, float, float | None]], against: str | None) -> str:
    lo, hi, ticks = _scale([v for p in points for v in p[1:] if v is not None])
    n = len(points) - 1

    def y(v: float) -> float:
        return (hi - v) / (hi - lo) * 100

    def line(i: int) -> str:
        return "M" + "L".join(f"{k / n * 100:.2f} {y(p[i]):.2f}" for k, p in enumerate(points))

    both, name = points[0][2] is not None, escape(against or "")
    (first, _, _), (last, mine, other) = points[0], points[-1]
    grid = "".join(f'<path class="{"zero" if abs(t) < 1e-9 else "grid"}" d="M0 {y(t):.2f}H100"/>' for t in ticks)
    marks = "".join(f'<span style="top:{y(t):.1f}%">{_tick(t)}</span>' for t in ticks)
    lines, tips, dots = f'<path class="me" d="{line(1)}"/>', "", f'<i class="me" style="top:{y(mine):.1f}%"></i>'
    keys, say = f'<span><i class="me"></i>이 전략 <b>{_pct(mine)}</b></span>', f"{_md(first)}부터 {_md(last)}까지. 이 전략 {_pct(mine)}"
    if both:
        lines, dots = f'<path class="vs" d="{line(2)}"/>' + lines, f'<i class="vs" style="top:{y(other):.1f}%"></i>' + dots
        keys, say = keys + f'<span><i class="vs"></i>{name} <b>{_pct(other)}</b></span>', say + f", {name} {_pct(other)}"
    for k, (d, me, vs) in enumerate(points):  # 마우스를 올리면 그날 값이 뜬다(스크립트 없이)
        text = f"{_md(d)} · 이 전략 {_pct(me)}" + (f" · {name} {_pct(vs)}" if both else "")
        tips += f'<rect x="{(k - 0.5) / n * 100:.2f}" width="{100 / n:.2f}" height="100"><title>{text}</title></rect>'
    return (f'<figure><figcaption>{keys}</figcaption><div class="plot"><div class="ticks" aria-hidden="true">{marks}</div>'
            f'<div class="area"><svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="{say}">{grid}{lines}<g class="tips">{tips}</g></svg>{dots}</div></div>'
            f'<div class="days" aria-hidden="true"><span>{_md(first)}</span><span>{_md(last)}</span></div></figure>')


def _until(r: dict, today: date) -> str:
    """판정까지 얼마나 왔나. 날짜가 정해진 것만 막대를 그린다."""
    if r["key"] not in JUDGE or not r["start"]:
        return ""
    a, b = date.fromisoformat(r["start"]), date.fromisoformat(JUDGE[r["key"]])
    left, part = (b - today).days, min(1.0, max(0.0, (today - a).days / (b - a).days))
    text = f"판정까지 {left}일" if left > 0 else "판정할 날이 됐어요"
    return f'<div class="until"><span>{text}</span><div class="bar"><i style="width:{part * 100:.0f}%"></i></div><span>{_day(JUDGE[r["key"]])}</span></div>'


def _card(r: dict, points: list, today: date) -> str:
    about = f"<p>{escape(ABOUT[r['key']])}</p>" if r["key"] in ABOUT else ""
    head = f'<div><h3>{escape(r["name"])}</h3>{about}</div>'
    if not r["ok"]:
        return f'<li><header>{head}</header><p class="note">지금은 자료를 받지 못했어요</p></li>'
    if len(points) >= MIN_POINTS:
        body = _chart(points, r["against"])
    elif r["key"] in NO_CURVE:
        body = '<p class="note">사람의 판단이 섞여 있어서, 판정하는 날까지 그래프는 보여 주지 않아요.</p>'
    else:
        body = '<p class="note">그래프는 기록이 며칠 쌓이면 나와요.</p>'
    facts = []
    if r["diff"] is not None:
        facts.append(f"{escape(r['against'])}보다 <b>{_pct(r['diff'], '%p')}</b>")
    facts.append(f"거래 {r['trades']:,}번")
    if r["each"] is not None:
        facts.append(f"한 번에 평균 <b>{r['each'] * 100:+.2f}%</b>".replace("-", "−"))
    if r["mdd"] is not None:
        facts.append(f"가장 크게 떨어졌을 때 {_pct(r['mdd'])}")
    if r["start"]:
        facts.append(f"{_day(r['start'])} 시작")
    if r["key"] in JUDGE_NOTE:
        facts.append(f"{JUDGE_NOTE[r['key']]} 판정")
    return (f'<li><header>{head}<strong class="{_dir(r["ret"])}">{_pct(r["ret"])}</strong></header>{body}'
            f'<p class="facts">{"".join(f"<span>{f}</span>" for f in facts)}</p>{_until(r, today)}</li>')


def _waiting(rows: list[dict]) -> str:
    """아직 한 번도 사지 않은 전략. 수익률이 모두 0이라 그래프 대신 한 줄로 보여 준다."""
    if not rows:
        return ""
    out = []
    for r in rows:
        about = f"<p>{escape(ABOUT[r['key']])}</p>" if r["key"] in ABOUT else ""
        if not r["started"]:
            side = f"<small>{_day(r['start'])} 시작</small>" if r["start"] else ""
        else:
            side = f'<small>쉬는 동안 {escape(r["against"])}보다 <b>{_pct(r["diff"], "%p")}</b></small>' if r["diff"] is not None else ""
        out.append(f'<li><div><h3>{escape(r["name"])}</h3>{about}</div>{side}</li>')
    return ('<section><h2>아직 사지 않고 기다리는 전략</h2><p class="sub">정해 둔 신호가 나오면 그때 사요. 쉬는 것도 규칙이에요.</p>'
            f'<ul class="list wait">{"".join(out)}</ul></section>')


def _tiles(rows: list[dict], today: date) -> str:
    on = [r for r in rows if not r["control"] and r["started"]]
    starts = [r["start"] for r in on if r["start"]]
    days = (today - date.fromisoformat(min(starts))).days + 1 if starts else 0
    cells = [("지금 돌아가는 전략", f"{len(on)}개"), ("기록한 날", f"{days:,}일째" if days > 0 else "곧 시작"),
             ("가짜로 사고판 횟수", f"{sum(r['trades'] or 0 for r in on):,}번"), ("지금까지의 시도", f"{TRIES}번")]
    return '<dl class="tiles">' + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in cells) + "</dl>"


def _past() -> str:
    count = {v: sum(p[3] == v for p in PAST) for v in VERDICT}
    cells = "".join(f'<li class="{v}" title="#{n} {escape(name)}: {VERDICT[v]}">{n}</li>' for n, name, _, v in PAST)
    legend = "".join(f'<span><i class="{v}"></i>{VERDICT[v]} {count[v]}개</span>' for v in VERDICT)

    def table(kinds: tuple[str, ...]) -> str:
        return '<ul class="list">' + "".join(f'<li><div><h3>#{n} {escape(name)}</h3><p>{escape(text)}</p></div><em class="{v}">{VERDICT[v]}</em></li>'
                                              for want in kinds for n, name, text, v in PAST if v == want) + "</ul>"

    return (f'<section><h2>과거 자료로 시험한 방법 {len(PAST)}개</h2><p class="sub">잘 안 된 것도 빼지 않고 적어요. 칸 하나가 방법 하나예요.</p>'
            f'<ol class="cells">{cells}</ol><p class="legend">{legend}</p>{table(("pass", "weak"))}'
            f'<details><summary>탈락한 {count["fail"]}개도 보기</summary>{table(("fail",))}</details></section>')


def _ipo(ipo: dict, today: date) -> str:
    top = max(v for _, v in IPO_YEARS)
    bars = "".join(f'<li><span>{y}</span><div><i style="width:{v / top * 100:.0f}%"></i><b>{v}만 원</b></div></li>' for y, v in IPO_YEARS)
    if ipo["done"]:
        now = f"앞으로의 기록에서는 지금까지 {ipo['done']}개가 상장했고, 그중 {ipo['loss']}개가 공모가보다 낮게 시작했어요."
    else:
        now = "2026년 12월 28일부터 청약하는 공모주로 같은 규칙을 다시 확인하고 있어요. 아직 상장한 것은 없어요."
    return (f'<section><h2>유일하게 뚜렷이 통과한 방법: 공모주 첫날 팔기</h2><p class="sub">한 사람이 매번 가장 적은 수량만 청약하고, 상장한 날 아침에 모두 팔았다면 번 돈 (과거 계산, 비용 뺌)</p>'
            f'<div class="side"><ul class="bars">{bars}</ul><p>받을 수 있는 주식이 사람마다 정해져 있어 돈을 더 넣어도 이익은 커지지 않아요. 공모주 일곱 개 중 하나쯤은 첫날 손해였고, 제도가 바뀌면 달라질 수 있어요.<br><br>{now}</p></div></section>')


def _plan(today: date) -> str:
    rows = [(d, text) for d, text in plan() if date.fromisoformat(d) >= today]
    if not rows:
        return ""
    return '<section><h2>앞으로의 일정</h2><ol class="plan">' + "".join(
        f'<li><time datetime="{d}">{_day(d)}</time><span>{escape(text)}</span></li>' for d, text in rows) + "</ol></section>"


def _pairs(title: str, rows: list[tuple[str, str]], kind: str) -> str:
    return f'<section><h2>{title}</h2><{kind} class="pairs">' + "".join(f"<li><h3>{escape(a)}</h3><p>{escape(b)}</p></li>" for a, b in rows) + f"</{kind}></section>"


def render(rows: list[dict], updated: float | None, now: float, curves: dict[str, list] | None = None, ipo: dict | None = None) -> str:
    curves, today = curves or {}, _today(now)
    mine = [r for r in rows if not r["control"]]
    on = [r for r in mine if not r["ok"] or (r["started"] and r["trades"])]
    wait = [r for r in mine if r["ok"] and not (r["started"] and r["trades"])]
    controls = [r for r in rows if r["control"] and r["ok"] and r["started"]]
    when = f"{_kst(updated)} 기준" if updated else "첫 계산을 기다리는 중"
    if updated and now - updated > STALE:
        when += " · 기록이 잠시 멈춰 있어요"

    def cards(xs: list[dict]) -> str:  # 그래프가 있는 것을 앞에
        return '<ul class="cards">' + "".join(_card(r, curves.get(r["key"]) or [], today) for r in sorted(xs, key=lambda r: len(curves.get(r["key"]) or []) < MIN_POINTS)) + "</ul>"

    parts = []
    slow_on, fast_on = [r for r in on if not r["fast"]], [r for r in on if r["fast"]]
    if slow_on:
        parts.append(f'<section><h2>하루나 한 주에 한 번 정하는 전략</h2><p class="sub">보라색이 전략, 회색이 비교 기준이에요. 보라색이 위에 있으면 앞서는 거예요.</p>{cards(slow_on)}</section>')
    if fast_on:
        parts.append(f'<section><h2>몇 초 만에 사고파는 전략</h2><p class="sub">비교 기준 없이, 한 번 거래할 때 평균으로 얼마가 남는지로 판정해요.</p>{cards(fast_on)}</section>')
    if not on:
        parts.append("<p class=\"after\">아직 사고판 전략이 없어요.</p>")
    parts.append(_waiting(wait))
    if controls:
        parts.append('<section><h2>비교 기준</h2><p class="sub">아무것도 안 하고 그냥 들고 있었다면</p><ul class="list slim">' + "".join(
            f'<li><div><h3>{escape(r["name"])}</h3><small>{_day(r["start"])} 시작</small></div><strong class="{_dir(r["ret"])}">{_pct(r["ret"])}</strong></li>'
            for r in controls) + "</ul></section>")
    parts += [_ipo(ipo or public_ipo(None), today), _past(), _pairs("여기까지 오면서 배운 것", LESSONS, "ul"), _pairs("이렇게 시험해요", STEPS, "ol"), _plan(today)]
    return (_HTML.replace("{{lead}}", _lead(rows)).replace("{{when}}", when).replace("{{tiles}}", _tiles(rows, today)).replace("{{body}}", "".join(parts)))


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
        rows, items = public_rows(scoreboard(scalp, slow)), (slow or {}).get("items") or {}
        curves = {r["key"]: public_curve(r, scalp, items) for r in rows}
        body = render(rows, (slow or {}).get("updated"), now, curves, public_ipo(read_json(IPO_PATH))).encode("utf-8")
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
:root{--page:#f6f6f3;--surface:#fcfcfb;--soft:#efeeea;--ink:#0b0b0b;--ink-2:#52514e;--ink-3:#6f6e69;--hair:#e1e0d9;--axis:#b5b4aa;--up:#c92f2e;--down:#1f68c0;--me:#6250d6;--me-soft:#dedaf6;--vs:#8a8983;--ok:#0a7a0a;--on-ok:#fff}
@media (prefers-color-scheme:dark){:root{--page:#0d0d0d;--surface:#1a1a19;--soft:#262624;--ink:#f0efec;--ink-2:#c3c2b7;--ink-3:#9c9b93;--hair:#2c2c2a;--axis:#55544f;--up:#ef6b6a;--down:#5598e7;--me:#9085e9;--me-soft:#35315a;--vs:#8f8e86;--ok:#4cc04c;--on-ok:#0d0d0d}}
*{box-sizing:border-box;margin:0}
body{background:var(--page);color:var(--ink);font:15px/1.6 "Pretendard Variable",Pretendard,system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;word-break:keep-all;overflow-wrap:anywhere}
main{max-width:1040px;margin:0 auto;padding:40px 20px 64px}
h1{font-size:28px;line-height:1.3;letter-spacing:-.02em;text-wrap:balance}
.lead{margin-top:8px;font-size:17px;color:var(--ink-2);max-width:60ch}
.when{margin-top:4px;font-size:13px;color:var(--ink-3)}
.warn{margin-top:20px;padding:12px 16px;border:1px solid var(--hair);border-radius:10px;background:var(--surface);color:var(--ink-2);font-size:14px}
.warn b{color:var(--ink)}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:20px 24px;margin-top:28px}
dt{font-size:13px;color:var(--ink-3)}
dd{margin:0;font-size:24px;font-weight:650;line-height:1.35;letter-spacing:-.01em}
section{margin-top:48px}
h2{font-size:20px;line-height:1.4;letter-spacing:-.01em;text-wrap:balance}
.sub{margin-top:2px;color:var(--ink-3);font-size:14px;max-width:70ch;text-wrap:pretty}
h3{font-size:16px;line-height:1.45}
ul,ol{list-style:none;padding:0}
.up{color:var(--up)}.down{color:var(--down)}.flat{color:var(--ink-3)}
strong{flex:none;font-size:20px;line-height:1.3;white-space:nowrap}
small{color:var(--ink-3);font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,440px),1fr));gap:16px;margin-top:16px}
.cards>li{display:flex;flex-direction:column;gap:14px;min-width:0;padding:18px;border:1px solid var(--hair);border-radius:10px;background:var(--surface)}
.cards header{display:flex;gap:16px;align-items:flex-start;justify-content:space-between}
header p,.list p{color:var(--ink-2);font-size:14px}
.note{padding:14px 16px;border-radius:8px;background:var(--soft);color:var(--ink-2);font-size:14px}
figcaption{display:flex;flex-wrap:wrap;gap:2px 16px;font-size:13px;color:var(--ink-2)}
figcaption b{color:var(--ink);font-weight:650}
figcaption i{display:inline-block;width:14px;height:3px;margin-right:6px;border-radius:2px;vertical-align:middle}
i.me{background:var(--me)}i.vs{background:var(--vs)}
.plot{display:flex;height:132px;margin-top:10px}
.ticks{position:relative;flex:none;width:40px}
.ticks span{position:absolute;right:8px;white-space:nowrap;transform:translateY(-50%);font-size:12px;line-height:1;color:var(--ink-3);font-variant-numeric:tabular-nums}
.area{position:relative;flex:1;min-width:0;margin-right:6px}
svg{display:block;width:100%;height:100%;overflow:visible}
svg path{fill:none;vector-effect:non-scaling-stroke;stroke-linejoin:round;stroke-linecap:round}
.grid{stroke:var(--hair);stroke-width:1}.zero{stroke:var(--axis);stroke-width:1}
svg .vs{stroke:var(--vs);stroke-width:1.5}svg .me{stroke:var(--me);stroke-width:2}
.tips rect{fill:transparent}
.area i{position:absolute;left:100%;width:12px;height:12px;margin:-6px 0 0 -6px;border:2px solid var(--surface);border-radius:50%;pointer-events:none}
.days{display:flex;justify-content:space-between;margin:6px 0 0 40px;font-size:12px;color:var(--ink-3)}
.facts{display:flex;flex-wrap:wrap;gap:2px 16px;margin-top:auto;color:var(--ink-2);font-size:13px}
.facts b{color:var(--ink)}
.until{display:flex;align-items:center;gap:10px;font-size:12px;color:var(--ink-3);white-space:nowrap}
.bar{flex:1;height:6px;border-radius:3px;background:var(--me-soft);overflow:hidden}
.bar i{display:block;height:100%;min-width:2px;background:var(--me)}
.list{margin-top:14px;border:1px solid var(--hair);border-radius:10px;background:var(--surface)}
.list li{display:flex;gap:16px;align-items:flex-start;justify-content:space-between;padding:14px 16px}
.list li+li{border-top:1px solid var(--hair)}
.list li>div{min-width:0}.list li>small{flex:none}
.list strong{font-size:17px}
.wait small{max-width:46%;text-align:right;color:var(--ink-2)}.wait b{white-space:nowrap;color:var(--ink)}
.slim li{align-items:center;padding:9px 16px}.slim div{display:flex;flex-wrap:wrap;align-items:baseline;gap:0 12px}.slim h3{font-size:15px;font-weight:500}
em{flex:none;font-style:normal;font-size:13px;font-weight:650;color:var(--ink-3)}
em.pass{color:var(--ok)}em.weak{color:var(--ink-2)}
.cells{display:flex;flex-wrap:wrap;gap:6px;margin-top:16px}
.cells li{width:34px;height:34px;border-radius:7px;display:grid;place-items:center;font-size:13px;font-variant-numeric:tabular-nums}
.cells .fail{background:var(--soft);color:var(--ink-3)}
.cells .weak{box-shadow:inset 0 0 0 2px var(--ok);color:var(--ink)}
.cells .pass{background:var(--ok);color:var(--on-ok);font-weight:650}
.legend{display:flex;flex-wrap:wrap;gap:4px 18px;margin-top:10px;font-size:13px;color:var(--ink-2)}
.legend i{display:inline-block;width:12px;height:12px;margin-right:6px;border-radius:3px;vertical-align:-1px}
.legend .pass{background:var(--ok)}.legend .weak{box-shadow:inset 0 0 0 2px var(--ok)}.legend .fail{background:var(--axis)}
details{margin-top:12px}
summary{display:list-item;list-style-position:inside;width:fit-content;padding:8px 2px;color:var(--ink-2);font-size:14px;font-weight:650;cursor:pointer}
summary:focus-visible{outline:2px solid var(--me);outline-offset:2px;border-radius:4px}
.side{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:16px 40px;margin-top:16px}
.side p{color:var(--ink-2);font-size:14px;max-width:60ch}
.bars li{display:grid;grid-template-columns:104px 1fr;align-items:center;gap:12px;padding:5px 0;font-size:14px;color:var(--ink-2)}
.bars div{display:flex;align-items:center;gap:8px;padding-right:72px}
.bars i{flex:none;height:18px;border-radius:0 4px 4px 0;background:var(--me)}
.bars b{flex:none;margin-right:-72px;color:var(--ink);font-weight:650}
.after{margin-top:24px;color:var(--ink-2);font-size:14px;max-width:70ch}
.pairs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:20px 40px;margin-top:16px}
.pairs p{color:var(--ink-2);font-size:14px;max-width:60ch}
ol.pairs{counter-reset:n}
ol.pairs h3::before{counter-increment:n;content:counter(n) ". "}
.plan{margin-top:14px}
.plan li{display:grid;grid-template-columns:150px 1fr;gap:4px 16px;padding:10px 0;border-top:1px solid var(--hair)}
.plan li:last-child{border-bottom:1px solid var(--hair)}
time{color:var(--ink-3);font-variant-numeric:tabular-nums}
footer{margin-top:48px;color:var(--ink-3);font-size:13px}
footer p+p{margin-top:6px}
@media (max-width:640px){main{padding:28px 16px 48px}h1{font-size:24px}.lead{font-size:16px}.tiles{grid-template-columns:1fr 1fr}dd{font-size:21px}section{margin-top:40px}.cards>li{padding:16px}.plan li{grid-template-columns:1fr}.bars li{grid-template-columns:92px 1fr}.wait li{flex-direction:column;gap:4px}.wait small{max-width:none;text-align:left}}
</style></head><body><main>
<h1>가짜 돈으로 하는 투자 시험</h1>
<p class="lead">{{lead}}</p>
<p class="when">{{when}}</p>
<p class="warn"><b>실제 돈은 쓰지 않아요.</b> 규칙을 먼저 정해 두고 맞는지 지켜보는 연습이고, <b>투자 권유가 아닙니다.</b> 기간이 짧아서 지금 성적은 운일 수 있어요.</p>
{{tiles}}
{{body}}
<footer><p>시작한 날이 달라서 전략끼리 수익률을 바로 비교하면 안 돼요. 각 전략은 옆에 적힌 비교 기준과 견주어 보세요.</p>
<p>수수료와 사고팔 때 생기는 손해를 뺀 숫자예요. 10분마다 새로 계산합니다.</p></footer>
</main></body></html>
"""
