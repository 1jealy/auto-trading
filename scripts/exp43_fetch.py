"""#43 자료 받기: 자사주 취득 결정(직접 취득) 공시. 상장폐지된 회사('기타')까지. DART 공식 API 만 쓴다.

    python scripts/exp43_fetch.py
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from autotrade.dart import DartClient, DartError, DartLimitError

OUT = Path(__file__).resolve().parents[1] / "data" / "cache" / "exp43"
TITLE = re.compile(r"주요사항보고서\(자기주식취득결정\)")
START, END = "20160101", "20261130"


def _json(name: str, params: dict) -> dict:
    j = json.loads(DartClient()._get(name, params))
    if j.get("status") == "020":
        raise DartLimitError("DART 하루 호출 한도 초과")
    if j.get("status") not in ("000", "013"):
        raise DartError(f"{name} {j.get('status')}: {j.get('message')}")
    return j


def month_list(a: tuple[str, str, str]) -> list[dict]:
    """한 달치 주요사항보고서 목록(시장: Y 코스피, K 코스닥, E 기타)."""
    cls, bgn, end = a
    f = OUT / "list" / f"{cls}_{bgn}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    q = {"bgn_de": bgn, "end_de": end, "pblntf_detail_ty": "B001", "corp_cls": cls, "page_count": 100}
    first = _json("list.json", {**q, "page_no": 1})
    rows = list(first.get("list", []))
    for p in range(2, int(first.get("total_page", 1) or 1) + 1):
        rows += _json("list.json", {**q, "page_no": p}).get("list", [])
    if len({r["rcept_no"] for r in rows}) < int(first.get("total_count", 0) or 0):
        raise DartError(f"{cls} {bgn}: 목록이 모자람")
    rows = [r for r in rows if TITLE.search(re.sub(r"\s", "", r["report_nm"]))]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def decisions(corp: str) -> list[dict]:
    f = OUT / "tsstk" / f"{corp}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    rows = _json("tsstkAqDecsn.json", {"corp_code": corp, "bgn_de": START, "end_de": END}).get("list", [])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def main() -> None:
    months = pd.period_range("2016-01", "2026-11", freq="M")
    jobs = [(c, m.start_time.strftime("%Y%m%d"), m.end_time.strftime("%Y%m%d")) for m in months for c in "YKE"]
    with ThreadPoolExecutor(12) as ex:
        lst = pd.DataFrame([r for x in ex.map(month_list, jobs) for r in x]).drop_duplicates("rcept_no")
        lst.to_pickle(OUT / "list.pkl")
        print("목록", len(lst), lst["corp_cls"].value_counts().to_dict(), flush=True)
        dec = pd.DataFrame([r for x in ex.map(decisions, sorted(lst["corp_code"].unique())) for r in x]).drop_duplicates("rcept_no")
    dec.to_pickle(OUT / "decisions.pkl")
    print("결정", len(dec))


if __name__ == "__main__":
    main()
