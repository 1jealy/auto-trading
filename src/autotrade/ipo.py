"""공모주 자료 받기 (#39). 공개 화면과 DART 만 읽는다. 청약·주문 기능은 없다.

- 38커뮤니케이션: 수요예측 결과(희망 가격·확정 공모가·기관 경쟁률·의무보유 확약), 청약 일정, 신규 상장(시초가·첫날 종가)
- DART 증권발행실적보고서: 일반청약자에게 간 주식 수와 청약 건수 → 한 사람이 똑같이 나눠 받는 몫(균등 배정)
"""

from __future__ import annotations

import html
import re
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

URL = "http://www.38.co.kr/html/fund/index.htm"  # 이 사이트는 https 가 되지 않는다(공개 표만 읽음)
HEAD = {"User-Agent": "Mozilla/5.0 (research; public pages)"}
KINDS = {"r1": ("기업명", "예측일"), "k": ("종목명", "공모주일정"), "nw": ("기업명", "신규상장일")}


def _cells(row: str) -> list[str]:
    return [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S)]


def parse_table(text: str, first: tuple[str, str]) -> pd.DataFrame:
    """제목 줄이 first 로 시작하는 표만 읽는다."""
    head, rows = None, []
    for row in re.findall(r"<tr[^>]*>((?:(?!<tr).)*?)</tr>", text, re.S):
        c = _cells(row)
        if head is None:
            if len(c) >= 2 and (c[0], c[1]) == first:
                head = c
        elif len(c) == len(head) and c[0]:
            rows.append(c)
    return pd.DataFrame(rows, columns=head)


def download(kind: str, pages: int, workers: int = 4) -> pd.DataFrame:
    def one(n: int) -> pd.DataFrame:
        for k in range(4):
            try:
                r = requests.get(URL, params={"o": kind, "page": n}, headers=HEAD, timeout=20)
                r.encoding = "euc-kr"
                t = parse_table(r.text, KINDS[kind])
                if len(t):
                    return t
            except requests.RequestException:
                pass
            time.sleep(1 + k)
        return pd.DataFrame()

    with ThreadPoolExecutor(workers) as ex:
        return pd.concat(list(ex.map(one, range(1, pages + 1))), ignore_index=True).drop_duplicates()


def number(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(r"[^\d.\-]", "", regex=True), errors="coerce")


# ── 한 사람이 받는 주식 수 (DART 증권발행실적보고서) ──
MIN_ORDER = 10  # 균등 배정을 받으려고 넣는 최소 청약 수량(주)


def clean_name(s: str) -> str:
    s = re.sub(r"\(구[.\s].*?\)|\(유가\)|\(코스닥\)|\(코스피\)|\(주\)|㈜|주식회사", "", str(s))
    return re.sub(r"[\s().,·&\-]", "", s).upper()


def parse_allotment(text: str) -> dict | None:
    """'청약 및 배정현황' 표의 일반투자자 줄 → 청약 건수, 청약 수량, 최종 배정 수량."""
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))
    i = t.find("배정현황")
    m = re.search(r"일반\s*(?:투자자|청약자|공모)\s+((?:[\d,.\-%]+\s+){10,11})", t[max(i, 0):])
    if not m:
        return None
    v = [float(x.replace(",", "").replace("%", "")) if re.search(r"\d", x) else 0.0 for x in m.group(1).split()][:10]
    # 최초 수량·비율 | 청약 건수·수량·금액·비율 | 배정 건수·수량·금액·비율
    return {"people": v[2], "asked": v[3], "given": v[7]} if v[2] > 0 and v[7] > 0 else None


def equal_shares(people: float, asked: float, given: float, order: int = MIN_ORDER) -> float:
    """최소 수량만 넣은 한 사람이 받는 주식 수의 기댓값. 절반을 사람 수로 똑같이 나누고, 미달이면 넣은 만큼 다 받는다."""
    if asked <= given:
        return float(order)
    return min(order, 0.5 * given / people)
