"""서버 기록을 붙여 넣기 좋은 짧은 글로 요약한다(읽기만 함, 비밀 값 없음).

    .venv/bin/python scripts/paper_report.py        # 모의 투자 + 차익 관찰 요약을 화면에 출력

출력에는 접속 코드·키·계좌 정보가 들어가지 않는다. 그대로 복사해서 보여 주면 된다.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def ts(t) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(t)) if t else "—"


def pct(v, d=1) -> str:
    return "—" if v is None else f"{v * 100:+.{d}f}%"


def paper() -> None:
    from autotrade.paper.store import Store
    from autotrade.paper.view import build_summary

    s = build_summary(Store())
    e, up = s["engine"], s.get("uptime") or {}
    print(f"[엔진] {'켜짐' if e['alive'] else '꺼짐'} · 마지막 기록 {ts(e.get('last'))} · 출처 {e.get('source_name')} · "
          f"켜져 있던 시간 {(up.get('seconds') or 0) / 3600:.0f}시간 · 첫 기록 {ts(up.get('first'))}")
    if e.get("errors"):
        print("  오류:", {k: str(v)[:80] for k, v in e["errors"].items()})
    for key, sc in s["scalp"].items():
        cap = sc.get("capital") or 1
        print(f"[단타 {key}] 거래 {sc.get('n', 0)} · 사건 {sc.get('n_events', 0)} · 계좌 {sc.get('value', cap):,.0f}원 ({pct(sc.get('value', cap) / cap - 1, 2)})"
              + (f" · 이긴 비율 {sc['win']:.0%}" if isinstance(sc.get("win"), (int, float)) else ""))
    slow = s.get("slow") or {}
    print(f"[느린 전략] 계산 {ts(slow.get('updated'))}")
    for it in (slow.get("items") or {}).values():
        print(f"  {it.get('name', it.get('key'))[:30]:30s} {it.get('kind', ''):8s} {pct(it.get('ret'))}  거래 {len(it.get('trades') or [])}")
    news = s.get("news") or {}
    if news:
        sm = news.get("summary") or {}
        print(f"[#16 뉴스] 기사 {news.get('counts')} · 신호 {sm.get('trades', '—')} · 초과수익 평균 {pct(sm.get('mean_excess'), 2)}")


def arb() -> None:
    from autotrade.arb_view import summary

    d = summary()
    if d.get("empty"):
        print("[차익] 기록 없음")
        return
    print(f"[차익] 시작 {ts(d['t0'])} · {d['minutes'] / 60:.1f}시간 · 기록 {d['records']:,}건 · 막힌 코인 뺌 {d['excluded']}")
    for title, rows in (("기존판 S", d["late"]), ("현실판 R", d.get("real") or [])):
        print(f"  [{title}] (처음 5분 뺌, 10만 원 시작·한 번 5만 원)")
        if not rows:
            print("    거래 없음")
        for r in rows:
            print(f"    {r['key']:12s} 체결 {r['filled']:5d} 이김 {('—' if r['win'] is None else format(r['win'], '.0%')):>4s} "
                  f"신호 {pct(r['signal'], 3)} 실제 {pct(r['net'], 3)} → {r['balance']:,.0f}원 ({pct(r['ret'], 2)}) "
                  f"최악 {pct(r['worst'], 1)} 몰림 {(r.get('top_dir') or {}).get('dir', '—')}")
    rc = d.get("real_coins") or {}
    if rc.get("coins"):
        print("  [R 코인별 가장 큰 틈 / 옮기는 비용]", ", ".join(
            f"{c} {pct(rc['max_gap'].get(c), 2)}/{pct(rc['move_pct'].get(c), 1)}" for c in rc["coins"]))


def stock() -> None:
    try:
        from autotrade.stock_arb import summary
    except Exception:  # noqa: BLE001
        return
    rows = summary()
    if rows:
        print("[주식 차익 관찰]")
        for r in rows[:15]:
            print(f"  {r['kind']} {r['name'][:24]:24s} {r['dir']:10s} {r['n']}번(보통 수수료로도 {r['n_std'] or 0}) "
                  f"최대 {pct(r['max'], 3)} 평균 {r['dur']:.1f}초")


if __name__ == "__main__":
    for part in (paper, arb, stock):
        try:
            part()
        except Exception as ex:  # noqa: BLE001
            print(f"[{part.__name__}] 읽기 실패: {type(ex).__name__}: {str(ex)[:100]}")
