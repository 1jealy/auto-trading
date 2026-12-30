"""구경용 페이지: 접속 코드 없이 누구나 보는 기록. 글보다 숫자를 먼저 보여 준다.

같은 화면을 두 곳에서 쓴다: 서버의 /share(page)와, 한 시간마다 공개 시세로 다시 계산하는 깃허브 공개 주소(scripts/build_public.py).

- **보여 줄 것만 골라 담는다**(public_rows·public_curve·public_daily·public_market·public_ipo·public_listing). 성적표(view.scoreboard)에 새 항목이 생겨도 저절로 나오지 않는다.
  보이는 것: 전략 이름과 한 줄 설명, 시작일·판정일, 날짜별 수익률(비율만, 금액 없음), 비교 기준보다 얼마나, 가장 크게 떨어졌을 때, 거래 횟수,
  누구나 볼 수 있는 시장 숫자와 규칙의 기준값, 공모주 기록의 개수, 고정된 자료(share_text.py: 지난 시험 결과).
  안 보이는 것: 들고 있는 종목·회사 이름, 내 판단과 이유, 계좌, 뉴스, 실시간 단타, 오류 내용, #36(view.HIDE_HOME).
  #33 은 날짜별 값을 안 보인다(NO_CURVE): 규칙만 따른 #31 과 견주면 언제 무엇을 막았는지 짐작할 수 있다.
- 서버가 작으므로 10분에 한 번만 만들고, 그 사이에는 만들어 둔 것을 그대로 준다. 스크립트도 버튼도 없다(그래프는 그림으로 그려 보낸다).
"""

from __future__ import annotations

import gzip
import math
import threading
import time
from datetime import date, timedelta
from html import escape

from autotrade.paper.ipo_cal import IPO_PATH
from autotrade.paper.listing import LISTING_PATH
from autotrade.paper.scalp import ALWAYS, EXTREME, EXTREME_ON, FORMAL
from autotrade.paper import slow
from autotrade.paper.share_text import ABOUT, IPO_YEARS, JUDGE, JUDGE_NOTE, NUMBERS, PAST, SHORT, TRIES, VERDICT
from autotrade.paper.store import OFFICIAL_SOURCE, SLOW_PATH, Store, read_json
from autotrade.paper.view import HIDE_HOME, _scalp, _thin, scoreboard

EVERY = 600.0       # 다시 만드는 간격(초)
EVERY_EMPTY = 30.0  # 아직 보여 줄 것이 없을 때
STALE = 3600.0      # 마지막 계산이 이보다 오래됐으면 화면에 알린다
NO_CURVE = {"s33"}  # 사람의 판단이 드러날 수 있어 그래프를 안 그린다
MIN_POINTS = 3      # 점이 이보다 적으면 그래프를 안 그린다
DAYS_OPEN = 8       # 날짜별 표에서 바로 보이는 날 수. 나머지는 접어 둔다
REPO = "https://github.com/1jealy/auto-trading"

_PAGE: dict = {"at": 0.0, "ttl": 0.0, "body": None}
_LOCK = threading.Lock()


def _start(key: str) -> str | None:
    """등록한 시작일. 자료를 못 받은 전략도 제자리에 '못 받았다'고 나오게 한다."""
    return slow.SPECS[key].start.strftime("%Y-%m-%d") if key in slow.SPECS else None


def public_rows(board: list[dict]) -> list[dict]:
    """공개해도 되는 항목만 새로 담는다. 여기에 없는 것은 페이지에 나올 수 없다."""
    rows = []
    for r in board:
        if r["key"] in HIDE_HOME:
            continue
        ok = not r.get("error")
        rows.append({
            "key": r["key"], "name": r["name"], "control": r["group"] == "control", "fast": r["group"] == "scalp", "ok": ok,
            "started": bool(r.get("started")), "start": r.get("start") or _start(r["key"]), "ret": r.get("ret") if ok else None,
            "mdd": r.get("mdd") if ok and r["key"] not in NO_CURVE else None, "trades": r.get("trades") if ok else None,
            "each": r.get("mean_net") if ok else None, "diff": r.get("diff"), "against": r.get("against"),
        })
    return rows


def _rate(item: dict | None) -> dict[str, float]:
    c = (item or {}).get("curve") or []
    return {d: v / c[0][1] - 1 for d, v in c}


def public_daily(rows: list[dict], items: dict) -> dict[str, dict[str, float]]:
    """날짜별 수익률 {전략: {날짜: 시작한 뒤 수익률}}. 비율만 담고, 사람 판단이 섞인 것과 숨긴 것은 뺀다."""
    ok = [r["key"] for r in rows if r["ok"] and r["started"] and r["key"] not in NO_CURVE and r["key"] not in HIDE_HOME]
    return {k: _rate(items[k]) for k in ok if k in items}


def public_market(items: dict) -> dict:
    """누구나 볼 수 있는 시장 숫자와, 등록해 둔 규칙의 '사는 기준'. 무엇을 들고 있는지는 담지 않는다."""
    def ex(key: str) -> dict:
        it = items.get(key) or {}
        return {} if it.get("error") else it.get("explain") or {}

    rows: list[dict] = []

    def add(name: str, key: str, now: float | None, line: float | None, above: bool, fmt) -> None:
        if now is not None and line is not None:
            rows.append({"name": name, "key": key, "now": fmt(now), "line": f"{fmt(line)} {'초과' if above else '이하'}", "ok": now > line if above else now <= line})

    a, b, c, d, e = ex("s13"), ex("s32"), ex("s29"), ex("s30"), ex("s34")
    btc, fund, kimchi, tether = "비트코인 가격", "비트코인 펀딩비 (3일 평균)", "김치 프리미엄", "테더의 환율 대비 프리미엄"
    add(btc, "s13", a.get("close"), a.get("ma"), True, _won)
    add(btc, "s32", b.get("close"), b["ma"] * (1 + slow.VolTargetTrend.BAND) if b.get("ma") else None, True, _won)
    add(fund, "s13", a.get("funding"), slow.FundingKimchi.BUY_FUNDING if a else None, False, _pct4)
    add(fund, "s29", c.get("funding"), c.get("line"), False, _pct4)
    add(kimchi, "s13", a.get("kimchi"), a.get("k_buy"), False, _pct2)
    add(kimchi, "s30", d.get("kimchi"), d.get("low"), False, _pct2)
    add(tether, "s34", e.get("premium"), min(e["low"], e["gap_line"]) if e.get("low") is not None and e.get("gap_line") is not None else None, False, _pct2)
    coins = [r for r in ex("s31").get("rows") or [] if r.get("close") and r.get("ma")]
    if coins:
        n = sum(r["close"] > r["ma"] * (1 + slow.TrendBasket.BAND) for r in coins)
        rows.append({"name": f"대형 코인 {len(coins)}개 중 60일 평균을 2% 넘게 웃도는 수", "key": "s31", "now": f"{n}개", "line": "1개 이상, 비트코인도 60일 평균 상회", "ok": n > 0 and bool(ex("s31").get("btc_in"))})
    coins = ex("s14").get("rows") or []
    if coins:
        n = sum(r["ret"] > 0 for r in coins)
        rows.append({"name": f"대형 코인 {len(coins)}개 중 21일간 상승한 수", "key": "s14", "now": f"{n}개", "line": "1개 이상 (매주 월요일)", "ok": n > 0})
    for r in ex("s12").get("rows") or []:
        if r["is_stock"]:
            rows.append({"name": f"{r['name']} ETF (120일 평균 대비)", "key": "s12", "now": _pct(r["close"] / r["ma"] - 1), "line": "0% 초과 (매주 금요일)", "ok": bool(r["above"])})
    band = slow.RisingTwoX(slow.rise_slots(), "SAFE", slow.START_41).band
    for r in ex("s41").get("rows") or []:
        if r.get("ready"):
            gap = r["close"] / r["ma"] - 1
            rows.append({"name": f"{r['name']} (200일 평균 대비)", "key": "s41", "now": _pct(gap), "line": f"{_pct(band)} 초과", "ok": gap > band})
    return {"rows": rows, "as_of": next((x["date"] for x in (a, b, c, d, e) if x.get("date")), None)}


def public_curve(row: dict, scalp: dict, items: dict) -> list[tuple[str, float, float | None]]:
    """그래프 점 [(날짜, 수익률, 비교 기준 수익률)]. 금액은 담지 않는다. 그리면 안 되는 것은 빈 목록."""
    key = row["key"]
    if row["control"] or not row["ok"] or not row["started"] or key in NO_CURVE or key in HIDE_HOME:
        return []
    if key in scalp:
        cap = scalp[key]["capital"]
        return [(time.strftime("%Y-%m-%d", time.gmtime(t + 9 * 3600)), v / cap, None) for t, v in _thin(scalp[key].get("curve") or [])]

    me = _rate(items.get(key))
    vs = _rate(next((it for it in items.values() if it["name"] == row["against"] and not it.get("error")), None)) if row["against"] else {}
    return [(d, me[d], vs.get(d)) for d in _thin([d for d in me if not vs or d in vs])]


def public_ipo(data: dict | None) -> dict:
    """공모주 기록은 개수만(회사 이름은 담지 않는다)."""
    s = ((data or {}).get("score") or {}).get("all") or {}
    return {"done": int(s.get("n") or 0), "loss": int(s.get("loss") or 0)}


def public_listing(data: dict | None) -> dict:
    """#44 상장 기록은 개수와 비율만(코인 이름과 보유 여부는 담지 않는다). 끝나고 굳힌 거래만 센다."""
    s = (data or {}).get("score") or {}
    return {k: s.get(k) for k in ("n", "missed", "mean", "win", "worst", "fund", "slip", "equity")}


# ── 글자 ──
def _pct(v: float, unit: str = "%") -> str:
    s = f"{v * 100:+.1f}"
    return ("0.0" if s in ("+0.0", "-0.0") else s.replace("-", "−")) + unit


def _pct2(v: float) -> str:
    return f"{v * 100:+.2f}%".replace("-", "−")


def _pct4(v: float) -> str:
    return f"{v * 100:+.4f}%".replace("-", "−")


def _won(v: float) -> str:
    return f"{v:,.0f}원"


def _dir(v: float) -> str:
    return "up" if round(v, 3) > 0 else "down" if round(v, 3) < 0 else "flat"


def _day(s: str | None) -> str:
    return f"{int(s[:4])}년 {int(s[5:7])}월 {int(s[8:10])}일" if s else ""


def _dot(s: str | None) -> str:
    return f"{s[:4]}.{int(s[5:7])}.{int(s[8:10])}" if s else ""


def _md(s: str) -> str:
    return f"{int(s[5:7])}월 {int(s[8:10])}일"


def _kst(t: float) -> str:
    k = time.gmtime(t + 9 * 3600)
    return f"{k.tm_mon}월 {k.tm_mday}일 {k.tm_hour:02d}:{k.tm_min:02d}"


def _today(now: float) -> date:
    k = time.gmtime(now + 9 * 3600)
    return date(k.tm_year, k.tm_mon, k.tm_mday)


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


# ── 표 ──
_NIL = '<td class="nil">–</td>'  # 폰에서는 빈칸을 아예 숨긴다


def _table(head: list[str], rows: list[str], label: str, cls: str = "") -> str:
    """옆으로 긴 표는 표만 옆으로 밀어서 본다."""
    ths = "".join(f'<th scope="col">{h}</th>' for h in head)
    return f'<div class="scroll" role="region" aria-label="{label}" tabindex="0"><table class="{cls}"><thead><tr>{ths}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


def _rate_td(v: float | None, cls: str = "") -> str:
    return f'<td class="nil {cls}">–</td>' if v is None else f'<td class="{_dir(v)} {cls}">{_pct(v)}</td>'


def _bar(v: float | None, top: float) -> str:
    """0 을 가운데 두고 왼쪽이 손해, 오른쪽이 이익. 같은 표 안에서 가장 큰 값이 끝까지 간다."""
    if v is None:
        return '<td class="barcell"></td>'
    w = abs(v) / top * 50 if top else 0
    side = f"left:50%;width:{w:.1f}%" if v >= 0 else f"left:{50 - w:.1f}%;width:{w:.1f}%"
    return f'<td class="barcell"><div><i style="{side}"></i></div></td>'


def _name(r: dict) -> str:
    small = "비교 기준" if r["control"] else ABOUT.get(r["key"], "")
    if r["key"] in NO_CURVE:
        small += " 날짜별 값은 판정일에 공개."
    return f'<th scope="row">{escape(r["name"])}<small>{escape(small)}</small></th>'


def _score_row(r: dict, top: float) -> str:
    cls = "ctl" if r["control"] else ""
    if not r["ok"]:
        return f'<tr class="{cls}">{_name(r)}<td colspan="6" class="none">자료 수신 실패 · 다음 갱신 때 재시도</td></tr>'
    diff = f'<td class="{_dir(r["diff"])}">{_pct(r["diff"], "%p")}</td>' if r["diff"] is not None else _NIL
    trades = _NIL if r["control"] or r["trades"] is None else f"<td>{r['trades']:,}회</td>"
    low, judged = _NIL if r["mdd"] is None else f"<td>{_pct(r['mdd'])}</td>", f"<td>{_dot(JUDGE[r['key']])}</td>" if r["key"] in JUDGE else _NIL
    return (f'<tr class="{cls}">{_name(r)}{_rate_td(r["ret"], "big")}{_bar(r["ret"], top)}{diff}{low}{trades}{judged}</tr>')


def _score(rows: list[dict]) -> str:
    top = max((abs(r["ret"]) for r in rows if r["ret"] is not None), default=0)
    rows = sorted(rows, key=lambda r: -(r["ret"] if r["ret"] is not None else -9))
    return _table(["이름", "수익률", '<span class="sr">그림</span>', "기준 대비", "최대 낙폭", "거래", "판정일"], [_score_row(r, top) for r in rows], "성적", "score")


def _daily(rows: list[dict], daily: dict[str, dict[str, float]], today: date) -> str:
    """최근 날부터 내려가는 날짜별 수익률. 아직 한 번도 사지 않은 전략은 늘 0이라 뺀다."""
    cols = [r for r in rows if r["key"] in daily and (r["control"] or r["trades"])]
    days = sorted({d for r in cols for d in daily[r["key"]]}, reverse=True)
    if not cols or len(days) < 2:
        return ""
    head = ["날짜"] + [escape(SHORT.get(r["key"], r["name"].split()[0])) for r in cols]
    live = {today.isoformat(), (today - timedelta(days=1)).isoformat()} if any(r["key"] in ("c_btc", "c_btc2") for r in cols) else {today.isoformat()}

    def row(d: str) -> str:
        cells = "".join(_rate_td(daily[r["key"]].get(d), "" if r["control"] else "mine") for r in cols)
        return f'<tr><th scope="row">{_md(d)}{" <small>(진행 중)</small>" if d == days[0] and d in live else ""}</th>{cells}</tr>'

    more = _table(head, [row(d) for d in days[DAYS_OPEN:]], "더 오래된 날짜별 수익률", "daily") if len(days) > DAYS_OPEN else ""
    return (f'<div><h3>날짜별 수익률</h3>{_table(head, [row(d) for d in days[:DAYS_OPEN]], "날짜별 수익률", "daily")}'
            + (f"<details><summary>이전 {len(days) - DAYS_OPEN}일 펼치기</summary>{more}</details>" if more else "") + "</div>")


def _groups(rows: list[dict], daily: dict, curves: dict, today: date) -> str:
    """같은 날 시작한 전략과 비교 기준을 한 표에 둔다(시작한 날이 다르면 수익률을 바로 견줄 수 없다)."""
    slow_rows = [r for r in rows if not r["fast"] and r["start"] and r["start"] <= today.isoformat() and (r["started"] or not r["ok"])]
    out = []
    for start in sorted({r["start"] for r in slow_rows}):
        mine = [r for r in slow_rows if r["start"] == start]
        charts = "".join(f'<div><h3>{escape(r["name"])}</h3>{_chart(curves[r["key"]], r["against"])}</div>' for r in mine if r["trades"] and len(curves.get(r["key"]) or []) >= MIN_POINTS)
        table = _daily(mine, daily, today)
        n = (today - date.fromisoformat(start)).days + 1
        out.append(f'<section><h2>{_day(start)} 시작 <span>{n:,}일째</span></h2>{_score(mine)}<div class="two">{charts}{table}</div></section>')
    return "".join(out)


def _fast(rows: list[dict]) -> str:
    rows = [r for r in rows if r["fast"] and r["started"]]
    if not rows:
        return ""
    body = [f'<tr>{_name(r)}{_rate_td(r["ret"], "big")}<td>{r["trades"]:,}회</td><td>{"–" if r["each"] is None else _pct2(r["each"])}</td><td>{escape(JUDGE_NOTE.get(r["key"], "–"))}</td></tr>' for r in rows]
    return f'<section><h2>초 단위 매매 전략</h2>{_table(["이름", "수익률", "거래", "거래당 평균", "판정"], body, "초 단위 전략 성적", "score fast")}</section>'


def _market(m: dict) -> str:
    if not m["rows"]:
        return ""
    body = [f'<tr><th scope="row">{escape(r["name"])}</th><td class="big">{r["now"]}</td><td>{escape(r["line"])}</td><td><em class="{"yes" if r["ok"] else "no"}">{"충족" if r["ok"] else "미충족"}</em></td><td>#{r["key"][1:]}</td></tr>' for r in m["rows"]]
    when = f' <span>{_md(m["as_of"])} 마감 기준</span>' if m["as_of"] else ""
    return f'<section><h2>시장 지표와 매수 조건{when}</h2>{_table(["지표", "현재값", "매수 조건", "충족 여부", "전략"], body, "시장 지표와 매수 조건", "market")}</section>'


def _tiles(rows: list[dict], today: date) -> str:
    on = [r for r in rows if not r["control"] and r["started"]]
    starts = [r["start"] for r in on if r["start"]]
    days = (today - date.fromisoformat(min(starts))).days + 1 if starts else 0
    good = sum(p[3] != "fail" for p in PAST)
    cells = [("운영 중인 전략", f"{len(on)}개"), ("기록 기간", f"{days:,}일" if days > 0 else "시작 전"),
             ("모의 거래", f"{sum(r['trades'] or 0 for r in on):,}회"), ("과거 시험 통과", f"{good} / {len(PAST)}개"), ("누적 시도", f"{TRIES}회")]
    return '<dl class="tiles">' + "".join(f"<div><dt>{a}</dt><dd>{b}</dd></div>" for a, b in cells) + "</dl>"


def _past() -> str:
    count = {v: sum(p[3] == v for p in PAST) for v in VERDICT}

    def pct(v) -> str:
        return _NIL if v is None else f"<td>{escape(v)}</td>" if isinstance(v, str) else f'<td class="{_dir(v / 100)}">{_pct(v / 100)}</td>'

    def row(n: int, name: str, text: str, verdict: str) -> str:
        when, ret, against, theirs, mdd, their_mdd = NUMBERS[n]
        low = _NIL if mdd is None else f'<td>{_pct(mdd / 100)}{"" if their_mdd is None else f" <small>/ {_pct(their_mdd / 100)}</small>"}</td>'
        vs = _NIL if theirs is None else f'<td>{_pct(theirs / 100)}<small>{escape(against)}</small></td>'
        return f'<tr><th scope="row">#{n} {escape(name)}<small>{escape(text)}</small></th><td><em class="{verdict}">{VERDICT[verdict]}</em></td>{pct(ret)}{vs}{low}<td>{when}</td></tr>'

    order = [p for v in VERDICT for p in PAST if p[3] == v]
    note = ("판정에 쓴 기간의 숫자이며 매매 비용을 반영했습니다. 수익률이 비교 대상보다 높아도 사전에 정한 다른 기준에 미달하면 탈락입니다. "
            "#5·#6·#7은 수수료가 0인 거래소 기준(호가 차이만 반영), #15는 세 공시 중 가장 나은 실적 공시, #35는 두 방법 중 나은 코스닥150의 값입니다.")
    return (f'<section><h2>과거 자료 시험 {len(PAST)}개 <span>통과 {count["pass"]} · 겨우 통과 {count["weak"]} · 탈락 {count["fail"]}</span></h2>'
            f'{_table(["방법", "판정", "연평균 수익률", "비교 대상", "최대 낙폭 <small>/ 비교 대상</small>", "기간"], [row(*p) for p in order], "지난 시험 결과", "past")}<p class="sub">{note}</p></section>')


def _ipo(ipo: dict) -> str:
    body = [f'<tr><th scope="row">{y}</th><td>+{a}만 원</td><td>+{b}만 원</td></tr>' for y, a, b in IPO_YEARS]
    now = (f"모의 기록: 상장 {ipo['done']}개 중 {ipo['loss']}개가 공모가 아래에서 시작했습니다." if ipo["done"]
           else "모의 기록은 2026년 12월 28일 청약분부터 시작합니다.")
    return (f'<section><h2>#39 공모주 첫날 팔기 <span>1인 순이익, 과거 자료 계산</span></h2>'
            f'{_table(["연도", "전체 청약", "선별 청약"], body, "공모주 순이익", "ipo")}<p class="sub">최소 수량만 청약해 상장일 아침에 전량 매도한 경우입니다. {now}</p></section>')


def _listing(x: dict) -> str:
    n = x.get("n") or 0
    real = [str(n) + "건"] + ([_pct2(x["mean"]), f"{x['win'] * 100:.0f}%", _pct(x["worst"]), _pct2(x["fund"]), f"{x['slip'] * 100:.2f}%", _pct(x["equity"])] if n else ["–"] * 6)
    old = ["130건", "+3.59%", "70%", "−33.2%", "−2.08%", "0.20% (가정)", "연평균 +7.0%"]
    names = ["거래", "거래당 평균 (비용·펀딩비 차감)", "이긴 비율", "최악의 거래", "펀딩비 평균", "체결 손해 (한쪽)", "계좌 수익률 (1회 10%)"]
    body = [f'<tr><th scope="row">{a}</th><td>{b}</td><td>{c}</td></tr>' for a, b, c in zip(names, old, real)]
    return (f'<section><h2>#44 원화 상장날 해외 선물 매도 <span>2026년 12월 31일 시작</span></h2>{_table(["항목", "과거 시험", "모의 기록"], body, "상장 기록", "ipo")}'
            '<p class="sub">업비트 원화 시장 첫 체결 5분 뒤 매도하고 24시간 뒤 정리합니다. 모의 기록은 실제 호가창과 실제 정산된 펀딩비로 계산합니다. 판정은 2027년 12월 31일(30건 미만이면 30건이 되는 날)입니다.</p></section>')


def render(rows: list[dict], updated: float | None, now: float, curves: dict[str, list] | None = None, ipo: dict | None = None,
           daily: dict | None = None, market: dict | None = None, public: bool = False, listing: dict | None = None) -> str:
    """public=True 는 깃허브 공개 주소용: 서버에만 있는 기록이 빠졌다는 말과 자료 내려받기가 붙는다."""
    today = _today(now)
    when = f"{_kst(updated)} 기준" if updated else "첫 계산 대기 중"
    if updated and now - updated > STALE:
        when += " · 갱신 지연"
    groups = _groups(rows, daily or {}, curves or {}, today)
    wait = [r for r in rows if not r["control"] and not r["fast"] and r["ok"] and not r["started"] and r["start"]]
    soon = "".join(f'<p class="sub"><b>{escape(r["name"])}</b>: {_day(r["start"])} 시작. {escape(ABOUT.get(r["key"], ""))}</p>' for r in wait)
    parts = [groups or '<p class="sub">아직 기록이 없습니다.</p>', _fast(rows)]
    if soon:
        parts.append(f'<section><h2>시작 예정</h2>{soon}</section>')
    parts += [_market(market or {"rows": [], "as_of": None}), _ipo(ipo or public_ipo(None)), "" if public else _listing(listing or {}), _past()]
    if public:
        foot = (f'<p>자료 내려받기: <a href="daily.csv">날짜별 수익률 (CSV)</a> · 규칙과 상세 결과: <a href="{REPO}">깃허브 저장소</a></p>'
                "<p>공개 시세로 1시간마다 다시 계산한 값입니다. 정식 기록은 별도 서버에 저장하므로 숫자가 조금 다를 수 있습니다. 서버에서만 기록하는 #16(뉴스), #17·#18(초 단위 매매), #33(사람 판단), #44(상장)는 제외했습니다.</p>")
    else:
        foot = f'<p>10분마다 갱신합니다. 규칙과 상세 결과: <a href="{REPO}">깃허브 저장소</a></p>'
    return (_HTML.replace("{{icon}}", "icon.png" if public else "/icons/icon-192.png").replace("{{when}}", when).replace("{{tiles}}", _tiles(rows, today))
            .replace("{{foot}}", foot).replace("{{body}}", "".join(parts)))


def build(scalp: dict, slow_data: dict | None, ipo: dict | None, now: float, public: bool = False, hide: frozenset = frozenset(), listing: dict | None = None) -> str:
    """계산해 둔 자료에서 골라 담아 화면 하나를 만든다."""
    items = (slow_data or {}).get("items") or {}
    rows = [r for r in public_rows(scoreboard(scalp, slow_data)) if r["key"] not in hide]
    curves = {r["key"]: public_curve(r, scalp, items) for r in rows}
    return render(rows, (slow_data or {}).get("updated"), now, curves, public_ipo(ipo), public_daily(rows, items), public_market(items), public, public_listing(listing))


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
        data = read_json(SLOW_PATH)
        body = build(scalp, data, read_json(IPO_PATH), now, listing=read_json(LISTING_PATH)).encode("utf-8")
        _PAGE.update(at=now, ttl=EVERY if data else EVERY_EMPTY, body=(body, gzip.compress(body, 6)))
        return _PAGE["body"]
    finally:
        _LOCK.release()


_HTML = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<meta name="color-scheme" content="light dark">
<title>자동매매 모의 투자 기록</title>
<meta property="og:title" content="자동매매 모의 투자 기록">
<meta property="og:description" content="사전에 정한 규칙을 모의 자금으로 시험하는 기록입니다. 투자 권유가 아닙니다.">
<link rel="icon" href="{{icon}}">
<style>
:root{--page:#f6f6f3;--surface:#fcfcfb;--soft:#f0efeb;--ink:#0b0b0b;--ink-2:#52514e;--ink-3:#6f6e69;--hair:#e1e0d9;--axis:#b5b4aa;--up:#c92f2e;--down:#1f68c0;--me:#6250d6;--me-soft:#efedfb;--vs:#8a8983;--ok:#0a7a0a}
@media (prefers-color-scheme:dark){:root{--page:#0d0d0d;--surface:#1a1a19;--soft:#232321;--ink:#f0efec;--ink-2:#c3c2b7;--ink-3:#9c9b93;--hair:#2c2c2a;--axis:#55544f;--up:#ef6b6a;--down:#5598e7;--me:#9085e9;--me-soft:#262338;--vs:#8f8e86;--ok:#4cc04c}}
*{box-sizing:border-box;margin:0}
body{background:var(--page);color:var(--ink);font:15px/1.55 "Pretendard Variable",Pretendard,system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;word-break:keep-all;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}
main{max-width:1120px;margin:0 auto;padding:32px 20px 56px}
.top{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:4px 20px}
h1{font-size:24px;line-height:1.35;letter-spacing:-.02em}
.when,.warn,.sub,footer{color:var(--ink-3);font-size:13px}
.warn b,.sub b{color:var(--ink-2)}
.tiles{display:grid;grid-template-columns:repeat(5,1fr);gap:12px 20px;margin-top:20px;padding:14px 18px;border:1px solid var(--hair);border-radius:10px;background:var(--surface)}
dt{font-size:13px;color:var(--ink-3)}
dd{margin:0;font-size:21px;font-weight:650;line-height:1.4;letter-spacing:-.01em}
section{margin-top:36px}
h2{font-size:18px;line-height:1.4;letter-spacing:-.01em}
h2 span{margin-left:6px;font-size:13px;font-weight:400;letter-spacing:0;color:var(--ink-3)}
h3{font-size:14px;line-height:1.5;margin-bottom:6px}
.sub{margin-top:8px;max-width:86ch;text-wrap:pretty}
.scroll{margin-top:10px;overflow-x:auto;border:1px solid var(--hair);border-radius:10px;background:var(--surface)}
.scroll:focus-visible{outline:2px solid var(--me);outline-offset:2px}
h3+.scroll{margin-top:0}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{padding:9px 14px;text-align:right;vertical-align:middle;white-space:nowrap}
thead th{padding-block:7px;font-size:12px;font-weight:500;color:var(--ink-3);border-bottom:1px solid var(--hair)}
tbody tr+tr>*{border-top:1px solid var(--hair)}
th:first-child{text-align:left}
tbody th{font-weight:600}
th small,td small{font-weight:400;font-size:12px;color:var(--ink-3)}
.score tbody th,.past tbody th{white-space:normal;min-width:220px}
.score th small,.past th small,.past td small{display:block;line-height:1.45}
.past td:nth-child(5) small,thead small{display:inline}
.big{font-size:16px;font-weight:650}
.ctl{background:var(--soft)}.ctl th{font-weight:500;color:var(--ink-2)}
.none{text-align:left;color:var(--ink-3)}
.up{color:var(--up)}.down{color:var(--down)}.flat{color:var(--ink-3)}
.barcell{width:150px;padding-inline:0}
.barcell div{position:relative;width:150px;height:14px;background:linear-gradient(var(--axis),var(--axis)) 50% 0/1px 100% no-repeat}
.barcell i{position:absolute;top:2px;height:10px;min-width:1px;border-radius:2px;background:var(--me)}
.ctl .barcell i{background:var(--vs)}
.daily th,.daily td{padding-block:6px}
.daily .mine{background:var(--me-soft);font-weight:600}
.daily tbody th{font-weight:500}
.market td:nth-child(3),.market th:nth-child(3){text-align:left}
.market td:nth-child(n+4),.market th:nth-child(n+4){text-align:center}
.market tbody th{white-space:normal;min-width:150px;font-weight:500}
.past td:nth-child(2),.past th:nth-child(2){text-align:center}
.scroll:has(.ipo){max-width:460px}
em{font-style:normal;font-size:13px;font-weight:600;color:var(--ink-3)}
em.pass,em.weak,em.yes{color:var(--ok)}em.weak{font-weight:500}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr));gap:20px 24px;margin-top:16px}
.two>div{min-width:0}
figure{padding:14px 16px 12px;border:1px solid var(--hair);border-radius:10px;background:var(--surface)}
figcaption{display:flex;flex-wrap:wrap;gap:2px 16px;font-size:13px;color:var(--ink-2)}
figcaption b{color:var(--ink);font-weight:650}
figcaption i{display:inline-block;width:14px;height:3px;margin-right:6px;border-radius:2px;vertical-align:middle}
i.me{background:var(--me)}i.vs{background:var(--vs)}
.plot{display:flex;height:216px;margin-top:12px}
.ticks{position:relative;flex:none;width:40px}
.ticks span{position:absolute;right:8px;white-space:nowrap;transform:translateY(-50%);font-size:12px;line-height:1;color:var(--ink-3)}
.area{position:relative;flex:1;min-width:0;margin-right:6px}
svg{display:block;width:100%;height:100%;overflow:visible}
svg path{fill:none;vector-effect:non-scaling-stroke;stroke-linejoin:round;stroke-linecap:round}
.grid{stroke:var(--hair);stroke-width:1}.zero{stroke:var(--axis);stroke-width:1}
svg .vs{stroke:var(--vs);stroke-width:1.5}svg .me{stroke:var(--me);stroke-width:2}
.tips rect{fill:transparent}
.area i{position:absolute;left:100%;width:12px;height:12px;margin:-6px 0 0 -6px;border:2px solid var(--surface);border-radius:50%;pointer-events:none}
.days{display:flex;justify-content:space-between;margin:6px 0 0 40px;font-size:12px;color:var(--ink-3)}
summary{display:list-item;list-style-position:inside;width:fit-content;padding:8px 2px;color:var(--ink-2);font-size:13px;font-weight:600;cursor:pointer}
summary:focus-visible,a:focus-visible{outline:2px solid var(--me);outline-offset:2px;border-radius:4px}
details .scroll{margin-top:0}
a{color:var(--me);text-underline-offset:2px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
footer{margin-top:40px}
footer p+p{margin-top:4px}
@media (max-width:640px){
main{padding:22px 14px 44px}h1{font-size:21px}.tiles{grid-template-columns:1fr 1fr;padding:12px 14px}dd{font-size:18px}section{margin-top:30px}.plot{height:180px}
th,td{padding:8px}
.score,.past,.market,.score tbody,.past tbody,.market tbody{display:block}
.score thead,.past thead,.market thead,.barcell,.nil{display:none}
.score tr,.past tr,.market tr{display:grid;gap:4px 10px;padding:10px 12px}
.score tr+tr,.past tr+tr,.market tr+tr{border-top:1px solid var(--hair)}
.score tr>*,.past tr>*,.market tr>*{padding:0;border:0!important;min-width:0!important;text-align:left;white-space:normal;font-size:13px;line-height:1.45}
.score tbody th,.past tbody th,.market tbody th{font-size:14px}
.score tr{grid-template-columns:1fr 1.4fr .5fr 1.1fr}.score td:nth-child(7),.past td:nth-child(6){white-space:nowrap}.score tbody th{grid-column:1/4}
.score .big,.market .big{text-align:right;font-size:16px}
.past tr{grid-template-columns:.8fr 1.15fr 1.15fr 1fr}.past tbody th{grid-column:1/4}.past td:nth-child(2){text-align:right}
.score td:nth-child(n+4)::before,.past td:nth-child(n+3)::before,.fast td:nth-child(3)::before{display:block;font-size:11px;font-weight:400;color:var(--ink-3)}
.score td:nth-child(4)::before{content:"기준 대비"}.score td:nth-child(5)::before{content:"최대 낙폭"}.score td:nth-child(6)::before{content:"거래"}.score td:nth-child(7)::before{content:"판정일"}
.score .ctl{gap:0 10px}.score .ctl td:nth-child(5){grid-column:1/-1;font-size:12px;color:var(--ink-2)}.score .ctl td:nth-child(5)::before{display:inline;margin-right:4px}
.fast td:nth-child(3)::before{content:"거래"}.fast td:nth-child(4)::before{content:"거래당 평균"}.fast td:nth-child(5)::before{content:"판정"}.fast td:nth-child(5){grid-column:3/5}
.past td:nth-child(3)::before{content:"연평균"}.past td:nth-child(4)::before{content:"비교 대상"}.past td:nth-child(5)::before{content:"최대 낙폭 / 비교"}.past td:nth-child(6)::before{content:"기간"}
.market tr{grid-template-columns:1fr auto 34px}.market tbody th{grid-column:1/2}.market .big{grid-column:2/4}.market td:nth-child(3)::before{content:"매수 조건 ";color:var(--ink-3)}.market td:nth-child(5){text-align:right}
}
</style></head><body><main>
<div class="top"><h1>자동매매 모의 투자 기록</h1><p class="when">{{when}}</p></div>
<p class="warn">실제 주문 기능이 없는 모의 투자 기록이며, <b>투자 권유가 아닙니다.</b> 전략별 모의 자금 1,000만 원 기준, 매매 비용 반영.</p>
{{tiles}}
{{body}}
<footer>{{foot}}</footer>
</main></body></html>
"""
