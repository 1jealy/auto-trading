"""#43 회사가 3개월 안에 사야 하는 주식(자사주 장내 직접 취득). 규칙은 docs/experiments.md 의 #43.

- 공시는 접수 날짜만 안다(DART 공식 API 에 시각이 없음) → 언제 나왔든 **접수 다음 거래일 시가**에 산다.
- 거르기에 쓰는 값은 접수 전날까지의 거래대금·종가와, 사는 순간의 시가뿐이다.
- 처음 공시만 쓴다. 나중에 고친 공시(정정)의 값은 그때 몰랐던 것이므로 쓰지 않는다.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

HOLD, BEFORE_END = 40, 1                 # 거래일. 40일 뒤와 취득 종료일 하루 전 중 빠른 쪽에 판다
SHARE, MIN_VALUE, GAP = 0.20, 1e8, 0.05  # 살 양 ÷ 평소 거래, 하루 거래대금 하한, 이미 오른 폭 상한
SLOTS, FEE, SLIP = 10, 0.00015, 0.005    # 동시에 드는 회사 수, 수수료, 체결 손해(한쪽)

STAFF = re.compile(r"임직원|직원|스톡|주식매수선택권|성과|보상|상여|우리사주|인센티브|RSU|주식기준|급여|포상|복지")
OFF_MARKET = re.compile(r"장외|공개매수|OTC|코넥스|신탁|무상|시간외|대량|블록|상환|전환|매수청구|단주|비상장", re.I)


def _date(s) -> pd.Timestamp:
    m = re.search(r"(\d{4})\D*(\d{1,2})\D*(\d{1,2})", str(s))
    return pd.to_datetime("-".join(m.groups()), errors="coerce") if m else pd.NaT


def _num(s) -> float:
    t = re.sub(r"[,\s원주]", "", str(s))
    return float(t) if re.fullmatch(r"\d+(\.\d+)?", t) else np.nan


def from_doc(doc: str) -> dict:
    """처음 공시 원문에서 칸 이름표(ACODE·AUNIT)로 읽는다."""
    def cell(name: str) -> str:
        m = re.search(rf'(?s)(?:ACODE|AUNIT)="{name}"[^>]*>(.*?)</T[EU]>', doc)
        return re.sub(r"\s+", " ", re.sub(r"<[^>]+>|&cr;", " ", m[1])).strip() if m else ""
    return {"amount": cell("ACQ_OSTK_PRC"), "bgn": cell("ACQ_BGN"), "end": cell("ACQ_END"), "why": cell("ACQ_PPS"), "how": cell("ACQ_MTH")}


def purpose(why: str) -> str:
    """A 소각이 적힘 / B 주가·주주가치 등 / C 임직원에게 줄 것이 섞임(나중에 다시 풀림)."""
    w = re.sub(r"\s", "", why)
    return "C" if STAFF.search(w) else "A" if "소각" in w else "B"


def direct(how: str, why: str) -> bool:
    """장에서 직접 사는 것만. 신탁·장외·공개매수·코넥스 등은 뺀다."""
    h = re.sub(r"\s", "", how)
    return bool(re.search(r"장내|시장|거래소|유가증권|코스닥|직접", h)) and not OFF_MARKET.search(h) and not re.search(r"상장폐지|상환전환|전환우선", re.sub(r"\s", "", why))


def clean(d: pd.DataFrame) -> pd.DataFrame:
    """글자 표(rcept_no, code, date, cls, amount, bgn, end, why, how) → 숫자와 거를 이유."""
    d = d.copy()
    d["amount"], d["bgn"], d["end"] = d["amount"].map(_num), d["bgn"].map(_date), d["end"].map(_date)
    d["kind"] = d["why"].map(purpose)
    days = (d["end"] - d["bgn"]).dt.days
    d["drop"] = ""
    for name, bad in (("보통주 아님", ~d["code"].str.fullmatch(r"\d{5}0")), ("장내 직접 아님", ~pd.Series([direct(h, w) for h, w in zip(d["how"], d["why"])], index=d.index)),
                      ("금액·기간 없음", d["amount"].isna() | (d["amount"] <= 0) | days.isna()), ("기간이 30~100일 아님", ~days.between(30, 100)),
                      ("시작이 7일보다 늦음", ~(d["bgn"] - d["date"]).dt.days.between(-1, 7))):
        d.loc[(d["drop"] == "") & bad, "drop"] = name
    return d


def plan(d: pd.DataFrame, op: pd.DataFrame, cl: pd.DataFrame, vol: pd.DataFrame, share: tuple[float, float] = (SHARE, np.inf), kinds: str = "AB", gap: float | None = GAP) -> tuple[pd.DataFrame, dict]:
    """살 것과 사는 날·파는 날. 표의 줄은 거래일."""
    cal, value, out, n = op.index, cl * vol, [], {}
    def skip(why: str) -> None:
        n[why] = n.get(why, 0) + 1
    for r in d[d["drop"] == ""].sort_values(["date", "rcept_no"]).itertuples():
        if r.kind not in kinds:
            skip("임직원용" if r.kind == "C" else "다른 목적")
            continue
        if r.code not in op.columns:
            skip("가격 없음")
            continue
        j, i = int(cal.searchsorted(r.date, side="left")), int(cal.searchsorted(r.date, side="right"))
        w, c = value[r.code].iloc[max(0, j - 20):j].fillna(0.0), cl[r.code].iloc[:j].dropna()
        days = int(cal.searchsorted(r.end, side="right") - cal.searchsorted(r.bgn, side="left"))
        if len(w) < 20 or w.mean() < MIN_VALUE or c.empty:
            skip("거래대금 1억 미만")
            continue
        part = r.amount / (w.mean() * days) if days else 0.0
        if not share[0] <= part < share[1]:
            skip("살 양이 기준 밖")
            continue
        o = op[r.code].iloc[i] if i < len(cal) else np.nan
        if not np.isfinite(o):
            skip("산 날 거래 없음")
            continue
        up = o / c.iloc[-1] - 1
        if gap is not None and up > gap:
            skip("이미 5% 넘게 오름")
            continue
        out_i = min(i + HOLD, int(cal.searchsorted(r.end, side="right")) - 1 - BEFORE_END)
        if out_i - i < 10:
            skip("들 날이 10일 미만")
            continue
        out.append({"rcept_no": r.rcept_no, "code": r.code, "kind": r.kind, "mkt": r.mkt, "date": r.date, "i": i, "out": out_i, "part": part, "up": up})
    return pd.DataFrame(out), n


def simulate(p: pd.DataFrame, op: pd.DataFrame, cl: pd.DataFrame, bench: pd.DataFrame, tax, slots: int = SLOTS) -> tuple[pd.DataFrame, pd.Series, dict]:
    """하나에 계좌의 1/slots. 거래마다 같은 시장 지수(시가→시가, 비용 없음)와 견준다. 못 팔게 된 뒤 가격이 다시 없으면 0원."""
    cal, cash, held, trades, eq, n = op.index, 1.0, {}, [], [], {"보유 중": 0, "자리 없음": 0}
    last = {c: op[c].last_valid_index() for c in set(p["code"])}
    todo = {i: g.to_dict("records") for i, g in p.groupby("i")}
    prev = 1.0
    for i in range(len(cal)):
        for c in list(held):
            h = held[c]
            if i < h["out"]:
                continue
            o = op[c].iloc[i]
            gone = not np.isfinite(o) and last[c] < cal[i]
            if not np.isfinite(o) and not gone:
                continue
            got = 0.0 if gone else h["n"] * o * (1 - FEE - SLIP - tax(cal[i]))
            cash += got
            b = bench[h["mkt"]]
            m = b.iloc[i] / b.iloc[h["i"]] - 1
            r = got / h["cost"] - 1
            trades.append({**{k: h[k] for k in ("rcept_no", "code", "kind", "part", "up", "date")}, "in": cal[h["i"]], "outday": cal[i], "ret": r, "bench": m, "excess": r - m, "gone": gone})
            del held[c]
        for s in todo.get(i, []):
            if s["code"] in held or len(held) >= slots or cash <= 0:
                n["보유 중" if s["code"] in held else "자리 없음"] += 1
                continue
            cost = min(prev / slots, cash)
            cash -= cost
            held[s["code"]] = {**s, "cost": cost, "n": cost / (op[s["code"]].iloc[i] * (1 + FEE + SLIP)), "px": op[s["code"]].iloc[i]}
        for c, h in held.items():
            if np.isfinite(cl[c].iloc[i]):
                h["px"] = cl[c].iloc[i]
        prev = cash + sum(h["n"] * h["px"] for h in held.values())
        eq.append(prev)
    assert not held, "끝까지 못 판 것이 있음"
    return pd.DataFrame(trades), pd.Series(eq, index=cal), n


def month_t(t: pd.DataFrame) -> float:
    """같은 달에 산 것은 한 덩이로 묶는다(들고 있는 때가 겹쳐 서로 독립이 아니므로)."""
    m = t.groupby(t["in"].dt.to_period("M"))["excess"].mean()
    return float(m.mean() / m.std(ddof=1) * len(m) ** 0.5) if len(m) > 2 else float("nan")
