"""#43 자사주 장내 직접 취득: 공시 읽기, 거르기, 체결 시점, 미래 참조 금지."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from autotrade import buyback as bb

CAL = pd.bdate_range("2020-01-01", periods=140)


def market(**paths):
    op = pd.DataFrame({k: np.broadcast_to(np.asarray(v, float), 140) for k, v in paths.items()}, index=CAL)
    return op, op.copy(), pd.DataFrame(1e7, index=CAL, columns=op.columns)  # 100원 × 1천만 주 = 하루 10억


def filing(i=30, amount="20,000,000,000", **kw):
    r = {"rcept_no": f"{i}", "code": "000010", "name": "가", "mkt": "K", "date": CAL[i], "amount": amount, "bgn": str((CAL[i] + pd.Timedelta(days=1)).date()),
         "end": str((CAL[i] + pd.Timedelta(days=90)).date()), "why": "주가안정 및 주주가치 제고", "how": "코스닥시장을 통한 장내 직접취득", **kw}
    return bb.clean(pd.DataFrame([r]))


def test_method_and_purpose():
    assert bb.direct("유가증권시장을 통한 장내매수", "주주가치 제고") and bb.direct("장내직접취득", "이익소각")
    for how in ("장외직접매수", "공개매수", "코넥스시장을 통한 장내직접취득", "K-OTC시장을 통한 직접취득", "신탁계약에 의한 취득", "시간외대량매매", "무상수증"):
        assert not bb.direct(how, "주주가치 제고"), how
    assert not bb.direct("장내매수", "상장폐지")
    assert [bb.purpose(x) for x in ("자기주식 취득 및 소각", "주가 안정", "주가안정 (추후 스톡옵션 등)", "소각 및 임직원 보상")] == ["A", "B", "C", "C"]


def test_reads_the_original_filing_by_tag():
    doc = '<TE ACODE="ACQ_OSTK_PRC">3,990,000,000</TE><TU AUNIT="ACQ_BGN" AUNITVALUE="20221123">2022년 11월 23일</TU><TU AUNIT="ACQ_END" X="1">2023년 02월 21일</TU><TE ACODE="ACQ_PPS">주가\n안정</TE><TE ACODE="ACQ_MTH">장내</TE>'
    d = bb.clean(pd.DataFrame([{"code": "000010", "date": pd.Timestamp("2022-11-22"), **bb.from_doc(doc)}]))
    assert d["amount"][0] == 3.99e9 and d["end"][0] == pd.Timestamp("2023-02-21") and d["drop"][0] == ""


def test_buys_next_open_and_sells_after_forty_days():
    op, cl, vol = market(**{"000010": 100.0})
    p, _ = bb.plan(filing(), op, cl, vol)
    assert p["i"][0] == 31 and p["out"][0] == 71 and p["part"][0] == pytest.approx(20e9 / (1e9 * 64), rel=0.03)
    p, _ = bb.plan(filing(end=str((CAL[30] + pd.Timedelta(days=40)).date())), op, cl, vol)
    assert CAL[p["out"][0]] < CAL[30] + pd.Timedelta(days=40)  # 회사 매수가 끝나기 전에 판다


def test_small_purchase_and_already_risen_are_skipped():
    op, cl, vol = market(**{"000010": 100.0})
    assert bb.plan(filing(amount="1,000,000,000"), op, cl, vol)[1] == {"살 양이 기준 밖": 1}
    path = np.r_[np.full(30, 100.0), np.full(110, 106.0)]  # 접수일(30번째)에 장중 공시로 이미 6% 오름
    op, cl, vol = market(**{"000010": path})
    assert bb.plan(filing(), op, cl, vol)[1] == {"이미 5% 넘게 오름": 1}
    assert len(bb.plan(filing(), op, cl, vol, gap=None)[0]) == 1


def test_choice_does_not_use_later_data():
    op, cl, vol = market(**{"000010": 100.0})
    a = bb.plan(filing(), op, cl, vol)[0]
    for x in (cl, vol):
        x.iloc[31:] *= 7
    op.iloc[32:] *= 7
    cl.iloc[30] *= 7  # 접수일 종가도 거르기에 쓰지 않는다
    pd.testing.assert_frame_equal(a, bb.plan(filing(), op, cl, vol)[0])


def test_excess_costs_and_delisting():
    path = np.r_[np.full(40, 100.0), np.full(100, 110.0)]
    op, cl, vol = market(**{"000010": path})
    idx = pd.DataFrame({"K": np.r_[np.full(40, 50.0), np.full(100, 52.5)]}, index=CAL)
    p, _ = bb.plan(filing(), op, cl, vol)
    t, eq, _ = bb.simulate(p, op, cl, idx, lambda d: 0.002)
    want = 1.1 * (1 - bb.FEE - bb.SLIP - 0.002) / (1 + bb.FEE + bb.SLIP) - 1
    assert t["ret"][0] == pytest.approx(want) and t["excess"][0] == pytest.approx(want - 0.05) and eq.iloc[-1] == pytest.approx(1 + want / 10)
    op.iloc[60:] = np.nan
    cl.iloc[60:] = np.nan
    t, _, _ = bb.simulate(p, op, cl, idx, lambda d: 0.002)
    assert t["ret"][0] == -1 and t["gone"][0]
