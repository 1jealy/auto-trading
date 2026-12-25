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
    if not (v[2] > 0 and v[7] > 0):
        return None
    # 회사가 칸을 잘못 채운 보고서: 사람 수 칸에 주식 수가 들어갔으면 배정받은 건수를 쓴다 (한 사람은 최소 10주를 넣으므로 알 수 있다)
    people, asked = (v[2], v[3]) if v[2] * MIN_ORDER <= max(v[3], v[7]) or v[6] == v[2] or not v[6] else (v[6], v[2])
    return {"people": people, "asked": asked, "given": v[7], "price": v[8] / v[7]}


def equal_shares(people: float, asked: float, given: float, order: int = MIN_ORDER) -> float:
    """최소 수량만 넣은 한 사람이 받는 주식 수의 기댓값. 절반을 사람 수로 똑같이 나누고, 미달이면 넣은 만큼 다 받는다."""
    if asked <= given and asked >= people * order:  # 진짜 미달. (청약 수량 칸에 배정 수량을 적은 보고서는 사람 수와 안 맞아서 걸러진다)
        return float(order)
    return min(order, 0.5 * given / people)


# ── 계산 (#39) ──
CASH, SUB_FEE = 1_000_000, 2_000      # 계좌, 청약 수수료(원)
SELL_COST = 0.0023 + 0.00015 + 0.005  # 거래세 + 수수료 + 체결 손해
PRIOR = 20                            # 확약 비율을 견줄 바로 앞 공모주 수
NEW_RULE = pd.Timestamp("2023-06-26")  # 첫날 가격 범위가 공모가의 60~400%로 바뀐 날


SKIP = "스팩|기업인수|리츠|부동산투자회사"


def picks(r1: pd.DataFrame) -> pd.DataFrame:
    """수요예측 결과 표 → 공모주마다 고를지(pick). 청약 전에 공개된 값만 쓴다. 과거 시험과 달력(paper/ipo_cal.py)이 같은 함수를 쓴다."""
    a = r1[~r1["기업명"].str.contains(SKIP)].copy()
    a["book"] = pd.to_datetime(a["예측일"], format="%Y.%m.%d")
    band = a["공모희망가(원)"].str.split("~", expand=True)
    a["top"], a["offer"], a["lock"] = number(band[1]), number(a["공모가(원)"]), number(a["의무보유 확약"]).fillna(0.0)
    a = a.sort_values("book", kind="stable").drop_duplicates("기업명", keep="last")
    a["lock_mid"] = a["lock"].rolling(PRIOR).median().shift(1)  # 바로 앞 20개만 (자기 자신 제외)
    a["pick"] = (a["offer"] >= a["top"]) & (a["lock"] >= a["lock_mid"])
    return a


def schedule(k: pd.DataFrame) -> pd.DataFrame:
    """청약 일정 표에 시작일(sub)·마감일(end)을 붙인다. 해를 넘기는 일정도 맞춘다."""
    s = k["공모주일정"].str.extract(r"(\d{4})\.(\d\d)\.(\d\d)~(\d\d)\.(\d\d)")
    k = k.assign(sub=pd.to_datetime(s[0] + s[1] + s[2], errors="coerce"), end=pd.to_datetime(s[0] + s[3] + s[4], errors="coerce"))
    k.loc[k["end"] < k["sub"], "end"] += pd.DateOffset(years=1)
    return k


def table(r1: pd.DataFrame, k: pd.DataFrame, nw: pd.DataFrame, allot: pd.DataFrame) -> pd.DataFrame:
    """공모주 한 줄씩: 청약일·상장일·가격·받는 주식 수·고를지(pick)."""
    a, k = picks(r1), schedule(k)
    n = nw.assign(list=pd.to_datetime(nw["신규상장일"], format="%Y/%m/%d"), open=number(nw["시초가(원)"]), close=number(nw["첫날종가(원)"]),
                  offer2=number(nw["공모가(원)"]))
    t = a.merge(n[["기업명", "list", "open", "close", "offer2"]], on="기업명").merge(
        k.drop_duplicates("종목명")[["종목명", "sub", "end"]], left_on="기업명", right_on="종목명")
    t = t.merge(allot[["name", "people", "asked", "given"]], left_on="기업명", right_on="name", how="left")
    t = t[(t["sub"] >= "2021-01-01") & (t["list"] > t["end"])]
    t["shares"] = [equal_shares(*x) if x[0] == x[0] else float("nan") for x in zip(t["people"], t["asked"], t["given"])]
    return t[["기업명", "book", "sub", "end", "list", "offer", "offer2", "top", "lock", "lock_mid", "pick", "shares", "open", "close"]].rename(
        columns={"기업명": "name"}).sort_values("sub", kind="stable").reset_index(drop=True)


def profit(shares: float, offer: float, price: float) -> float:
    """한 사람의 순이익(원). 청약 수수료는 받을 확률이 1보다 작으면 그만큼만."""
    return shares * (price * (1 - SELL_COST) - offer) - SUB_FEE * min(1.0, shares)


def run(t: pd.DataFrame, price: str = "open") -> pd.DataFrame:
    """청약 순서대로. 증거금(10주 절반)이 모자라면 건너뛴다. 이익은 다시 넣지 않는다."""
    tied: list[tuple[pd.Timestamp, float]] = []
    rows = []
    for x in t.itertuples():
        tied = [(d, m) for d, m in tied if d >= x.sub]
        need = MIN_ORDER * x.offer * 0.5
        if x.shares != x.shares or sum(m for _, m in tied) + need > CASH:
            continue
        tied.append((x.end + pd.offsets.BDay(2), need))
        p = getattr(x, price)
        won = profit(x.shares, x.offer, p)
        rows.append({"name": x.name, "list": x.list, "pick": x.pick, "shares": x.shares, "paid": x.shares * x.offer, "gross": p / x.offer - 1,
                     "won": won, "net": won / (x.shares * x.offer)})
    return pd.DataFrame(rows)


def summary(r: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> dict:
    r = r[(r["list"] >= start) & (r["list"] <= end)]
    years = ((end - start).days + 1) / 365.25
    m = r.groupby(r["list"].dt.to_period("M"))["net"].agg(["sum", "count"])  # 달로 묶은 t: 같은 달 상장은 같이 움직인다
    e = m["sum"] - r["net"].mean() * m["count"]
    g = len(m)
    se = float((e.pow(2).sum() * g / (g - 1)) ** 0.5 / len(r))
    return {"n": len(r), "months": g, "year_won": r["won"].sum() / years, "total": r["won"].sum(), "mean_net": r["net"].mean(), "t": r["net"].mean() / se,
            "median_net": r["net"].median(), "loss": (r["gross"] < 0).mean(), "gross": r["gross"].mean(), "shares": r["shares"].median(),
            "ex5": r["won"].sum() - r["won"].nlargest(5).sum(), "worst": r["won"].min(), "best": r["won"].max(),
            "weighted": (r["gross"] * r["paid"]).sum() / r["paid"].sum(), "by_year": r.groupby(r["list"].dt.year)["won"].sum().round().to_dict()}
