"""#39 공모주 첫날 팔기: 표 읽기, 받는 주식 수, 미래를 안 보는 고르기, 돈 계산."""

from __future__ import annotations

import pandas as pd
import pytest

from autotrade import ipo

ROW = "일반투자자 600,000 25.0 178,689 500,838,210 8,814,752,496,000 99.64 178,689 600,000 10,560,000,000 25.0 계 2,400,000 100"


def test_allotment_row_and_equal_shares():
    a = ipo.parse_allotment(f"<p>3. 청약 및 배정현황</p><td>{ROW.replace(' ', '</td><td>')}</td>")
    assert a == {"people": 178689, "asked": 500838210, "given": 600000, "price": 17600}  # 금액÷수량 = 공모가 → 맞는 보고서인지 확인
    a.pop("price")
    assert ipo.equal_shares(**a) == pytest.approx(1.679, abs=0.001)      # 기사: 모두 1주 + 67.9% 가 1주 더
    assert ipo.equal_shares(56990, 16_576_870, 1_250_000) == 10          # 10.97주지만 넣은 10주가 한도
    assert ipo.equal_shares(3160, 177_060, 200_000) == 10                # 미달이면 넣은 만큼 다
    assert ipo.parse_allotment("배정현황 일반투자자 - - -") is None


def test_reports_filled_in_wrongly():
    # 청약 수량 칸에 배정 수량을 적은 보고서(필에너지): 미달이 아니다
    p = ipo.parse_allotment("배정현황 일반투자자 703,125 25 484,729 703,125 23,906,250,000 25 484,729 703,125 23,906,250,000 25 기타 -")
    assert ipo.equal_shares(p["people"], p["asked"], p["given"]) == pytest.approx(0.725, abs=0.001)
    # 사람 수 칸에 주식 수가 들어간 보고서(이지스): 배정받은 건수를 쓴다
    e = ipo.parse_allotment("배정현황 일반투자자 375,000 25 204,801,460 375,000 3,072,021,900,000 25 199,653 375,000 5,625,000,000 25 계 1")
    assert (e["people"], e["asked"]) == (199653, 204801460)
    assert ipo.equal_shares(e["people"], e["asked"], e["given"]) == pytest.approx(0.939, abs=0.001)
    # 사람이 적어서 절반만 나눠도 10주가 넘는 것(윤성에프앤씨)은 그대로 10주
    u = ipo.parse_allotment("배정현황 일반투자자 498,691 25.00 10,626 454,452 22,268,148,000 22.8 10,626 454,452 22,268,148,000 22.8 계 1")
    assert ipo.equal_shares(u["people"], u["asked"], u["given"]) == 10


def test_parse_table_reads_only_the_right_table():
    h = "<tr><td>메뉴</td><td>x</td></tr><tr><th>기업명</th><th>예측일</th><th>값</th></tr><tr><td> 가나 </td><td>2024.01.02</td><td>1,000</td></tr><tr><td>1</td></tr>"
    t = ipo.parse_table(h, ("기업명", "예측일"))
    assert t.values.tolist() == [["가나", "2024.01.02", "1,000"]]


def _raw(n=30, locks=None, offers=None):
    d = pd.date_range("2024-01-01", periods=n, freq="7D")
    names = [f"회사{i}" for i in range(n)]
    offers = offers or [10_000] * n
    r1 = pd.DataFrame({"기업명": names, "예측일": d.strftime("%Y.%m.%d"), "공모희망가(원)": "8,000~10,000", "공모가(원)": [f"{o:,}" for o in offers],
                       "의무보유 확약": [f"{x}%" if x is not None else "-" for x in (locks or list(range(n)))]})
    s, e, li = d + pd.Timedelta(days=7), d + pd.Timedelta(days=8), d + pd.Timedelta(days=17)
    k = pd.DataFrame({"종목명": names, "공모주일정": [f"{a:%Y.%m.%d}~{b:%m.%d}" for a, b in zip(s, e)]})
    nw = pd.DataFrame({"기업명": names, "신규상장일": li.strftime("%Y/%m/%d"), "시초가(원)": "20,000", "첫날종가(원)": "5,000", "공모가(원)": [f"{o:,}" for o in offers]})
    al = pd.DataFrame({"name": names, "people": 100_000.0, "asked": 1e8, "given": 400_000.0})
    return r1, k, nw, al


def test_pick_uses_only_what_was_known_before():
    raw = _raw()
    t = ipo.table(*raw)
    assert not t["pick"].iloc[:20].any() and t["pick"].iloc[20:].all()   # 앞 20개가 쌓이기 전에는 고르지 않음
    assert t["lock_mid"].iloc[20] == 9.5                                 # 0~19 의 가운데 값 (자기 자신 20 은 안 들어감)
    later = _raw(locks=[*range(25), None, None, None, None, None])       # 뒤의 값이 바뀌어도 앞의 고르기는 그대로
    assert ipo.table(*later)["pick"].iloc[:25].tolist() == t["pick"].iloc[:25].tolist()
    assert not ipo.table(*later)["pick"].iloc[25:].any()
    below = _raw(offers=[9_000] * 30)
    assert not ipo.table(*below)["pick"].any()                           # 희망 가격 맨 위보다 낮으면 안 고름
    no_result = (raw[0], raw[1], raw[2].assign(**{"시초가(원)": "1", "첫날종가(원)": "1"}), raw[3])
    assert ipo.table(*no_result)["pick"].tolist() == t["pick"].tolist()  # 결과를 바꿔도 고르기는 그대로


def test_money_and_summary():
    r = ipo.run(ipo.table(*_raw()))
    assert len(r) == 30 and r["shares"].iloc[0] == 2.0
    assert r["won"].iloc[0] == pytest.approx(2 * (20_000 * (1 - ipo.SELL_COST) - 10_000) - 2_000)
    bad = ipo.run(ipo.table(*_raw()), "close")
    assert bad["won"].iloc[0] == pytest.approx(2 * (5_000 * (1 - ipo.SELL_COST) - 10_000) - 2_000)
    s = ipo.summary(r, r["list"].min(), r["list"].max())
    assert s["n"] == 30 and s["loss"] == 0 and s["total"] == pytest.approx(r["won"].sum()) and s["weighted"] == pytest.approx(1.0)


def test_skips_when_deposit_is_too_big():
    assert ipo.run(ipo.table(*_raw(offers=[300_000] * 30))).empty        # 10주 증거금 150만 원 > 100만 원
    assert len(ipo.run(ipo.table(*_raw(offers=[150_000] * 30)))) == 30   # 75만 원씩, 7일 간격이라 겹치지 않음
