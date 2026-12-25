"""#39 공모주 달력: 과거 시험과 같은 고르기, 한 번 굳히면 안 바뀜, 늦게 본 것은 성적에서 뺌."""

from __future__ import annotations

import pandas as pd
import pytest

from autotrade import ipo
from autotrade.paper import ipo_cal as cal
from autotrade.paper.store import Store


def at(s: str) -> float:
    """한국 시각 → 유닉스 초"""
    return pd.Timestamp(s).timestamp() - 9 * 3600


def tables(offer="10,000", lock="5.00%", listed=None, opened="20,000", rate="", name="새회사", in_r1=True):
    """앞서 나온 공모주 25개(확약 3%)와 새 공모주 하나(청약 2027-01-13~14)."""
    d = pd.date_range("2026-07-01", periods=25, freq="5D")
    r1 = [["앞" + str(i), f"{x:%Y.%m.%d}", "8,000~10,000", "10,000", "1", "100:1", "3.00%", "증권"] for i, x in enumerate(d)]
    k = [["앞" + str(i), f"{x + pd.Timedelta(days=7):%Y.%m.%d}~{x + pd.Timedelta(days=8):%m.%d}", "10,000", "8,000~10,000", "100:1", "증권", ""] for i, x in enumerate(d)]
    nw = [["앞" + str(i), f"{x + pd.Timedelta(days=15):%Y/%m/%d}", "1", "", "10,000", "", "11,000", "", "12,000", ""] for i, x in enumerate(d)]
    if in_r1:
        r1.append([name, "2027.01.05", "8,000~10,000", offer, "1", "900:1", lock, "증권"])
    k.append([name, "2027.01.13~01.14", offer, "8,000~10,000", rate, "가증권,나증권", ""])
    k.append(["어떤스팩9호", "2027.01.13~01.14", "2,000", "2,000~2,000", "", "가증권", ""])
    if listed:
        nw.append([name, listed, "1", "", offer, "", opened, "", "15,000", ""])
    return (pd.DataFrame(k, columns=["종목명", "공모주일정", "확정공모가", "희망공모가", "청약경쟁률", "주간사", "분석"]),
            pd.DataFrame(r1, columns=["기업명", "예측일", "공모희망가(원)", "공모가(원)", "공모금액 (백만원)", "기관 경쟁률", "의무보유 확약", "주간사"]),
            pd.DataFrame(nw, columns=["기업명", "신규상장일", "현재가(원)", "전일비(%)", "공모가(원)", "공모가대비 등락률(%)", "시초가(원)", "시초/공모(%)", "첫날종가(원)", ""]))


def refresh(store, now, dart=None, **kw):
    k, r1, nw = tables(**kw)
    r1 = pd.concat([r1.iloc[:25].assign(기업명="옛" + r1["기업명"].iloc[:25], 예측일="2026.01.02"), r1], ignore_index=True)
    return cal.refresh(store, at(now), fetch=lambda kind, pages, workers: {"k": k, "r1": r1, "nw": nw}[kind], dart=dart)


def one(d, name="새회사"):
    return next(r for r in d["rows"] if name in r["name"])


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    return Store(tmp_path / "t.db")


def test_judge_needs_both_numbers_but_low_price_is_enough_to_skip():
    assert cal.judge(None, 100, 5, 3) == "wait" and cal.judge(100, 100, None, 3) == "wait"
    assert cal.judge(90, 100, None, None) == "skip" and cal.judge(100, 100, 3, 3) == "buy" and cal.judge(100, 100, 2.9, 3) == "skip"


def test_same_choice_as_backtest(store):
    k, r1, nw = tables(listed="2027/01/22")
    allot = pd.DataFrame({"name": r1["기업명"], "people": 1000.0, "asked": 1e6, "given": 4000.0})
    past = ipo.table(r1, k, nw, allot).set_index("name")
    for r in cal.build(k, r1, nw, at("2027-01-22 12:00")):
        if r["mid"] is not None:
            assert (r["verdict"] == "buy") == bool(past["pick"][r["name"]]) and r["mid"] == past["lock_mid"][r["name"]]
    assert not [r for r in cal.build(k, r1, nw, at("2027-01-05 12:00")) if "스팩" in r["name"]]


def test_waits_then_freezes_and_never_changes(store):
    d = refresh(store, "2027-01-04 09:00", offer="-", lock="-", in_r1=False)
    assert one(d)["verdict"] == "wait" and one(d)["deposit"] == 50_000 and not store.ipo_rows()  # 희망 가격 맨 위 기준
    d = refresh(store, "2027-01-11 09:00", lock="-")          # 공모가만 나옴: '-' 는 0 이 아니라 아직 모름
    assert one(d)["verdict"] == "wait" and one(d)["frozen"] is None
    d = refresh(store, "2027-01-12 09:00", lock="5.00%")
    assert one(d)["verdict"] == "buy" and one(d)["frozen"] == at("2027-01-12 09:00") and one(d)["mid"] == 3.0
    d = refresh(store, "2027-01-13 09:00", lock="1.00%")      # 자료가 고쳐져도 그대로
    assert one(d)["verdict"] == "buy" and one(d)["lock"] == 5.0
    assert len(store.ipo_rows()) == 1 and not store.ipo_rows()[0]["late"]


def test_blank_lock_counts_as_zero_from_ten_on_last_day(store):
    assert one(refresh(store, "2027-01-14 09:59", lock="-"))["verdict"] == "wait"
    d = one(refresh(store, "2027-01-14 10:00", lock="-"))
    assert d["verdict"] == "skip" and d["lock"] == 0 and d["counted"]


def test_result_score_and_rename(store):
    refresh(store, "2027-01-12 09:00", name="새회사")
    d = refresh(store, "2027-01-22 08:00", listed="2027/01/22", opened="-", name="바뀐이름(구.새회사)")
    assert one(d)["open"] is None and d["score"]["all"]["n"] == 0
    d = refresh(store, "2027-01-22 10:00", listed="2027/01/22", opened="20,000", name="바뀐이름(구.새회사)")
    r = one(d)
    assert len(store.ipo_rows()) == 1 and r["ret"] == pytest.approx(1.0) and r["each"] == pytest.approx(20_000 * (1 - ipo.SELL_COST) - 10_000)
    assert r["won"] is None and d["score"]["pick"] == {"n": 1, "loss": 0, "each": pytest.approx(r["each"]), "won": None, "known": 0}
    d = refresh(store, "2027-01-22 12:00", listed="2027/01/22", opened="9,000", name="바뀐이름(구.새회사)")
    assert one(d)["open"] == 20_000                           # 처음 본 시초가를 지킨다


def test_seen_too_late_is_not_counted(store):
    d = refresh(store, "2027-01-25 09:00", listed="2027/01/22")
    assert one(d)["late"] and not one(d)["counted"] and d["score"]["all"]["n"] == 0
    old = one(refresh(store, "2027-01-12 09:00"), "앞24")
    assert old["frozen"] is None and not old["counted"]       # 기록 시작 전 것은 저장하지 않고 참고로만
    assert [r["name"] for r in store.ipo_rows()] == ["새회사"]


def test_shares_come_from_official_report_with_matching_price(store):
    class Dart:
        def _get(self, what, q):
            assert what == "list.json" and q["bgn_de"] == "20270113"
            return ('{"list":[{"report_nm":"증권발행실적보고서","corp_name":"다른회사","rcept_no":"1"},'
                    '{"report_nm":"증권발행실적보고서","corp_name":"새회사","rcept_no":"2"}]}').encode()

        def document(self, no):
            assert no == "2"
            return "배정현황 일반투자자 400,000 25 100,000 90,000,000 900,000,000,000 99 100,000 400,000 4,000,000,000 25 계 1"
    refresh(store, "2027-01-12 09:00")
    d = refresh(store, "2027-01-22 10:00", listed="2027/01/22", dart=Dart())
    assert one(d)["shares"] == 2.0 and one(d)["won"] == pytest.approx(ipo.profit(2.0, 10_000, 20_000)) and d["score"]["all"]["known"] == 1


def test_dart_failure_does_not_stop_calendar(store):
    class Broken:
        def _get(self, *a):
            raise RuntimeError("x")
    refresh(store, "2027-01-12 09:00")
    d = refresh(store, "2027-01-22 10:00", listed="2027/01/22", dart=Broken())
    assert one(d)["open"] == 20_000 and d["note"] == "DART: RuntimeError"


def test_phase_and_brief_follow_the_clock(store):
    d = refresh(store, "2027-01-12 09:00")
    ph = lambda s: next(r["phase"] for r in cal.with_phase(d, at(s))["rows"] if r["name"] == "새회사")  # noqa: E731
    assert [ph(s) for s in ("2027-01-12 23:59", "2027-01-13 00:00", "2027-01-14 15:59", "2027-01-14 16:00")] == ["soon", "open", "open", "wait"]
    b = cal.brief(d, at("2027-01-13 10:00"))
    assert b["open"] == 1 and b["next"][0]["name"] == "새회사" and b["stamp"] != cal.brief(d, at("2027-01-12 10:00"))["stamp"]
    two = {**d, "rows": [{**one(d), "name": "낮은것", "sub": "2027-01-12", "verdict": "skip"}, *d["rows"]]}
    assert cal.brief(two, at("2027-01-13 10:00"))["next"][0]["name"] == "새회사"  # 청약할 것을 먼저
    assert cal.brief(None) is None and cal.brief(d, at("2027-01-15 10:00"))["next"] == []


def test_withdrawn_offering_disappears(store):
    d = refresh(store, "2027-01-15 09:00", offer="-", lock="-", in_r1=False)
    assert not [r for r in d["rows"] if r["name"] == "새회사"]


def test_empty_tables_raise_instead_of_wiping(store):
    with pytest.raises(RuntimeError):
        cal.refresh(store, at("2027-01-12 09:00"), fetch=lambda *a: pd.DataFrame())
