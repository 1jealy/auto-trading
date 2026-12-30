"""서버의 모의 투자 기록을 밖에서 읽는다(읽기 전용, 저장·주문 없음).

    COIN_SERVER_URL=https://이름.ts.net python scripts/server_view.py            # 한눈에
    ... python scripts/server_view.py table decisions                             # 표 하나를 끝까지 (JSON 한 줄씩)
    ... python scripts/server_view.py trades s18                                  # 단타 거래를 끝까지

- 준비는 서버에서 deploy/remote_read.sh 한 번(docs/server_setup.md 의 '밖에서 기록 읽기').
- 열쇠는 환경의 비밀 보관함이 요청에 붙인다. 이 컴퓨터에서 직접 쓸 때만 환경 변수 COIN_READ_KEY 에 넣는다.
- 주소와 열쇠를 코드·커밋에 적지 않는다(공개 저장소).
- #36(내 판단 거꾸로)은 판단에 영향을 줄 수 있어 '한눈에'에 넣지 않는다.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

KST = 9 * 3600


def fetch(path: str, /, **q) -> dict:
    base = os.environ.get("COIN_SERVER_URL", "").strip().rstrip("/")
    if not base:
        raise SystemExit("환경 변수 COIN_SERVER_URL 에 서버 주소가 필요합니다(예: https://이름.ts.net)")
    if not base.startswith("https://") and not base.startswith("http://127.0.0.1"):
        raise SystemExit("열쇠가 드러나지 않게 https 주소만 씁니다")
    url = f"{base}/api/paper/{path}" + (f"?{urllib.parse.urlencode(q)}" if q else "")
    req = urllib.request.Request(url, headers={"User-Agent": "auto-trading-view"})
    if os.environ.get("COIN_READ_KEY"):
        req.add_unredirected_header("Authorization", f"Bearer {os.environ['COIN_READ_KEY']}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit("열쇠가 없거나 맞지 않습니다(401)" if e.code == 401 else f"서버 응답 {e.code}: {e.read()[:200].decode('utf-8', 'replace')}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise SystemExit(f"서버에 닿지 않습니다: {e}")


def when(t: float | None) -> str:
    return "—" if not t else time.strftime("%m-%d %H:%M", time.gmtime(t + KST))


def pct(v: float | None, d: int = 2) -> str:
    return "—" if v is None else f"{v * 100:+.{d}f}%"


def overview(h: dict, s: dict) -> str:
    m, e, out = h["memory_mb"], s["engine"], []
    out.append(f"[서버] {when(h['t'])} · 코드 {h['code']} · 켜진 지 {h['up_seconds'] / 3600:.1f}시간 · 부하 {h['load']} · 디스크 여유 {h['disk_free_gb']}GB · 기록 {h['db_mb']}MB")
    out.append("[메모리 MB] " + " · ".join(f"{k} {v}" for k, v in m.items()))
    out.append(f"[엔진] {'켜짐' if e['alive'] else '꺼짐'} · 해외 가격 {e['source_name']}{'' if e['official'] else ' (채점 제외)'} · 마지막 기록 {h['live_age']}초 전 · 느린 전략 계산 {h['slow_age']}초 전")
    for k, v in (e.get("errors") or {}).items():
        out.append(f"  오류 {k}: {v}")
    out.append("[전략] 이름 | 수익률 | 기준 대비 | 최대 낙폭 | 상태")
    for r in s["board"]:
        if r.get("home") is False:
            continue
        if r.get("error"):
            out.append(f"  {r['name']} | 자료 수신 실패")
            continue
        state = f"거래 {r['trades']}건, 건당 {pct(r['mean_net'], 3)}" if r["group"] == "scalp" else ", ".join(r.get("holding") or []) or "현금"
        diff = "—" if r.get("diff") is None else f"{r['diff'] * 100:+.1f}%p"
        out.append(f"  {r['name']} | {pct(r['ret'])} | {diff} | {pct(r['mdd'], 1)} | {state if r['started'] else '시작 전'}")
    for k, v in s["scalp"].items():
        out.append(f"[단타 {k}] 거래 {v['n']}건 = 사건 {v['n_events']}회 / 채점 {v['rules']['min_events']}회 · t값 {'—' if v.get('t') is None else round(v['t'], 2)} · 비용 차감 전 {pct(v.get('mean_gross'), 3)}")
    logs = ((s.get("slow") or {}).get("items") or {}).get("s33", {}).get("overrides") or []
    out.append(f"[내 판단] {len(logs)}회" + "".join(f"\n  {when(o['t'])} {o['coin']} {({1: '들고 가기', -1: '사지 않기', 0: '규칙대로'})[o['action']]} · {o['reason']}" for o in logs[-5:]))
    l = s.get("listing")
    if l:
        out.append(f"[상장 #44] 끝난 거래 {l['n']}건 · 평균 {pct(l.get('mean'))} · 놓침 {l['missed']}건" + "".join(f"\n  {r['market']} {r['state']}" for r in l["active"]))
    n = s.get("news")
    if n:
        a = (n.get("asks") or {}).get("last_error")
        out.append(f"[뉴스] 신호 {n.get('n_signals')}건 · 판독 {(n.get('counts') or {}).get('asked', 0)}건" + (f" · 최근 오류 {when(a['t_ask'])} {a['error']}" if a else ""))
    return "\n".join(out)


def pages(path: str, field: str, cursor: str, /, **q):
    """끝까지 넘기며 한 줄씩."""
    while True:
        rows = fetch(path, limit=500, **q)[field]
        yield from rows
        if len(rows) < 500:
            return
        q[cursor] = rows[-1]["rid" if cursor == "after" else "id"]


def main(argv: list[str]) -> None:
    if not argv:
        print(overview(fetch("health"), fetch("summary")))
    elif argv[0] in ("summary", "health", "coins", "ipo", "listing"):
        print(json.dumps(fetch(argv[0]), ensure_ascii=False))
    elif argv[0] == "table" and len(argv) == 2:
        for r in pages("table", "rows", "after", name=argv[1]):
            print(json.dumps(r, ensure_ascii=False))
    elif argv[0] == "trades" and len(argv) == 2:
        for r in pages("trades", "trades", "before", key=argv[1]):
            print(json.dumps(r, ensure_ascii=False))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
