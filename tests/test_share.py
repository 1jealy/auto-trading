"""구경용 페이지(/share): 누구나 보므로, 골라 둔 항목 말고는 절대 나오면 안 된다."""

from __future__ import annotations

import gzip
import re
from pathlib import Path

import pytest

from autotrade.paper import share, slow, view
from autotrade.paper.share_text import JUDGE, NUMBERS, PAST, SHORT, TRIES
from autotrade.paper.store import Store, write_json
from test_crypto_server import get, public_server, remote_server  # noqa: F401

SECRET = ("비밀회사", "비밀코인", "비밀이유", "비밀오류", "비밀뉴스", "비밀이름표")


def _item(key, name, kind="strategy", ret=0.01, controls=(), trades=1, **more):
    return {"key": key, "name": name, "kind": kind, "controls": list(controls), "start": "2026-12-23", "started": True, "capital": 1e7,
            "value": 1e7 * (1 + ret), "ret": ret, "max_drawdown": -0.02, "cash": 0.0, "holdings": [{"name": "비밀회사", "ticker": "x", "value": 1, "weight": 1}],
            "curve": [["2026-12-22", 1e7], ["2026-12-23", 1e7 * (1 + ret)]],
            "trades": [{"date": "2026-12-23", "ticker": "x", "name": "비밀회사", "side": "buy", "price": 1, "amount": 1, "cost": 0}] * trades,
            "explain": {"names": ["비밀회사"]}, "overrides": [{"reason": "비밀이유"}], **more}


@pytest.fixture()
def data(monkeypatch, tmp_path):
    monkeypatch.setattr(share, "SLOW_PATH", tmp_path / "slow.json")
    monkeypatch.setattr(share, "IPO_PATH", tmp_path / "ipo.json")
    monkeypatch.setattr(share, "LISTING_PATH", tmp_path / "listing.json")
    write_json(tmp_path / "listing.json", {"rows": [{"market": "KRW-비밀코인", "state": "open"}], "errors": {"KRW-비밀코인": "x"},
                                           "score": {"n": 2, "missed": 1, "mean": 0.031, "win": 0.5, "worst": -0.1, "fund": -0.02, "slip": 0.001, "equity": 0.006}})
    write_json(tmp_path / "ipo.json", {"rows": [{"name": "비밀회사"}], "score": {"all": {"n": 4, "loss": 1, "won": 777_777, "known": 4}}})
    monkeypatch.setattr(share, "_PAGE", {"at": 0.0, "ttl": 0.0, "body": None})
    monkeypatch.setattr(view, "_CACHE", {})
    write_json(tmp_path / "slow.json", {"updated": 1_798_200_000.0, "news": "비밀뉴스", "items": {
        "s31": _item("s31", "#31 <b>코인</b>", ret=0.034, controls=["c_btc2"], trades=3),
        "s36": _item("s36", "#36 비밀이름표"),
        "s34": _item("s34", "#34 테더 김프 주차장", error="비밀오류 /home/ubuntu"),
        "s38": {**_item("s38", "#38 면제된 회사 줍기", trades=0), "started": False, "start": "2027-01-04"},
        "c_btc2": _item("c_btc2", "비트코인 그냥 보유", kind="control", ret=-0.012)}})
    return Store(tmp_path / "t.db")


def test_page_shows_only_chosen_fields(data):
    plain, packed = share.page(data, now=1_798_200_100.0)
    html = plain.decode()
    assert gzip.decompress(packed) == plain
    assert not [s for s in (*SECRET, "/home/ubuntu", "10,340,000") if s in html]
    assert "+3.4%" in html and "−1.2%" in html and ">+4.6%p</td>" in html and "<td>3회</td>" in html
    assert "&lt;b&gt;코인" in html and "<b>코인" not in html
    assert "상장 4개 중 1개가" in html and "777" not in html
    assert "2027년 1월 4일 시작" in html and "자료 수신 실패" in html and "투자 권유가 아닙니다" in html
    assert "<script" not in html and "<form" not in html and "<button" not in html and "{{" not in html


def test_real_company_names_never_appear(data):
    html = share.page(data, now=1_798_200_100.0)[0].decode()
    assert not [n for g in ("exempt", "other") for n in slow.exempt_list(g).values() if n in html]
    assert set(share.ABOUT) >= {k for k, s in slow.SPECS.items() if s.kind == "strategy"} - view.HIDE_HOME  # 새 전략이 설명 없이 나오지 않게


def test_listing_record_shows_rates_only(data):
    html = share.page(data, now=1_798_200_100.0)[0].decode()
    assert "+3.10%" in html and "#44 원화 상장날 해외 선물 매도" in html and "비밀코인" not in html
    assert set(share.public_listing({"score": {"n": 1, "why": "x"}, "rows": [1]})) == {"n", "missed", "mean", "win", "worst", "fund", "slip", "equity"}
    assert "#44 원화 상장날 해외 선물 매도" not in share.build({}, None, None, 1_798_200_100.0, public=True)  # 서버에만 있는 기록


def test_public_rows_is_a_whitelist():
    row = {"key": "s31", "name": "n", "group": "slow", "started": True, "ret": 0.1, "trades": 1, "holding": ["비밀회사"], "value": 1, "new": "비밀"}
    assert set(share.public_rows([row])[0]) == {"key", "name", "control", "ok", "started", "start", "ret", "trades", "diff", "against",
                                                  "fast", "mdd", "each"}


CURVE = [["2026-12-22", 1e7], ["2026-12-23", 1.01e7], ["2026-12-24", 1.034e7], ["2026-12-25", 1.02e7]]


def _row(key, against="비트코인 그냥 보유", **more):
    return {"key": key, "name": key, "control": False, "ok": True, "started": True, "against": against, **more}


def test_curve_is_rates_on_shared_days_only():
    items = {"s31": {"name": "#31", "curve": CURVE}, "c": {"name": "비트코인 그냥 보유", "curve": [["2026-12-22", 2e6], ["2026-12-24", 1e6], ["2026-12-25", 3e6]]}}
    pts = share.public_curve(_row("s31"), {}, items)
    assert [p[0] for p in pts] == ["2026-12-22", "2026-12-24", "2026-12-25"]
    assert [round(p[1], 4) for p in pts] == [0, 0.034, 0.02] and [round(p[2], 4) for p in pts] == [0, -0.5, 0.5]
    fast = {"s17": {"capital": 1e7, "curve": [[1_798_200_000, -1e5], [1_798_300_000, -2e5]]}}
    assert [round(p[1], 4) for p in share.public_curve(_row("s17", None), fast, {})] == [-0.01, -0.02]


def test_judgement_and_hidden_strategy_show_no_daily_values(data, tmp_path):
    items = {k: {"name": k, "curve": CURVE} for k in ("s31", "s33", "s36")}
    assert share.public_curve(_row("s31", "s33"), {}, items) and not share.public_curve(_row("s33", "s31"), {}, items) and not share.public_curve(_row("s36", "s31"), {}, items)
    assert set(share.public_daily([_row(k) for k in items], items)) == {"s31"}
    write_json(tmp_path / "slow.json", {"updated": 1_798_200_000.0, "items": {k: {**_item(k, "#" + k, controls=["c_btc2"]), "curve": CURVE} for k in items}
                                        | {"c_btc2": {**_item("c_btc2", "비트코인 그냥 보유", kind="control"), "curve": CURVE}}})
    html = share.page(data, now=1_798_200_100.0)[0].decode()
    assert html.count("<figure>") == 1 and "판정일에 공개" in html and "#s36" not in html
    head = html[html.index('class="daily"'):].split("</thead>")[0]
    assert "#s31" in head and "비트코인" in head and "#s33" not in head
    assert html[html.index('scope="row">#s33'):].split("</tr>")[0].count('class="nil"') == 1  # 사람 판단이 섞인 것은 최대 하락도 안 보인다


def test_same_start_day_shares_one_table_and_idle_strategies_have_no_chart(data, tmp_path):
    write_json(tmp_path / "slow.json", {"updated": 1_798_200_000.0, "items": {
        "s29": {**_item("s29", "#29 바닥", ret=0.0, controls=["c_btc2"], trades=0), "curve": [[d, 1e7] for d, _ in CURVE]},
        "s13": {**_item("s13", "#13 과열", ret=0.02, controls=["c_btc"]), "start": "2026-11-15", "curve": CURVE},
        "c_btc": {**_item("c_btc", "비트코인 그냥 보유", kind="control", ret=0.02), "start": "2026-11-15", "curve": CURVE},
        "c_btc2": {**_item("c_btc2", "비트코인 그냥 보유 (12-23부터)", kind="control", ret=0.02), "curve": CURVE}}})
    html = share.page(data, now=1_798_200_100.0)[0].decode()
    first, second = html.index("2026년 11월 15일 시작"), html.index("2026년 12월 23일 시작")
    assert first < html.index("#13 과열") < second < html.index("#29 바닥") and html.count("<figure>") == 1
    assert "−2.0%p" in html[second:] and "#29</th>" not in html  # 아직 안 산 전략은 날짜별 표에서 뺀다(늘 0)


def test_market_numbers_say_whether_the_rule_is_met_but_not_what_is_held():
    items = {"s13": {"explain": {"date": "2026-12-25", "holding": True, "close": 110.0, "ma": 100.0, "funding": 0.0004, "kimchi": 0.01, "k_buy": 0.02}},
             "s32": {"explain": {"date": "2026-12-25", "holding": False, "close": 101.0, "ma": 100.0}},
             "s29": {"explain": {"funding": 0.0004, "line": None}}, "s30": {"error": "비밀오류"},
             "s34": {"explain": {"premium": 0.004, "low": 0.005, "gap_line": 0.003}},
             "s31": {"explain": {"btc_in": False, "rows": [{"ticker": "KRW-비밀", "close": 200.0, "ma": 100.0, "hold": True}]}}}
    m = share.public_market(items)
    assert [(r["key"], r["ok"]) for r in m["rows"]] == [("s13", True), ("s32", False), ("s13", False), ("s13", True), ("s34", False), ("s31", False)]
    assert m["as_of"] == "2026-12-25" and set(m["rows"][0]) == {"name", "key", "now", "line", "ok"} and "비밀" not in str(m) and "hold" not in str(m)
    assert share.public_market({}) == {"rows": [], "as_of": None}


def test_chart_scale_keeps_start_line_and_does_not_exaggerate():
    lo, hi, ticks = share._scale([0.0, 0.001, -0.002])
    assert lo < 0 < hi and hi - lo >= 0.02 and 0 in ticks  # 0.2% 움직임이 화면 가득 커 보이지 않게
    for v in ([-0.34, 0.03], [0.0, 0.055], [3.2, -0.5]):
        lo, hi, ticks = share._scale(v)
        assert lo < min(v) and hi > max(v) and 2 <= len(ticks) <= 5 and any(abs(t) < 1e-9 for t in ticks)


def test_numbers_of_past_tests_are_in_the_record():
    doc = (Path(__file__).parents[1] / "docs" / "experiments.md").read_text(encoding="utf-8").replace("−", "-").replace(",", "")
    assert set(NUMBERS) == {p[0] for p in PAST}
    for n, (_, ret, against, theirs, mdd, their_mdd) in NUMBERS.items():
        head = "#24~#27" if 24 <= n <= 27 else f"#{n} "
        parts = re.split(r"^(?=#{2,3} )", doc, flags=re.M)
        text = "".join(p for p in parts if re.match(rf"#+ {re.escape(head)}", p))
        assert text and (theirs is None) == (against is None), n
        for v in (ret, theirs, mdd, their_mdd):
            assert v is None or isinstance(v, str) or re.search(rf"(?<![\d.]){'-' if v < 0 else ''}{abs(v):.1f}%", text), (n, v)


def test_fixed_text_matches_the_record():
    doc = (Path(__file__).parents[1] / "docs" / "experiments.md").read_text(encoding="utf-8")
    numbers = [p[0] for p in PAST]
    assert numbers == sorted(set(numbers)) and {p[3] for p in PAST} <= set(share.VERDICT)
    for n in numbers:
        assert re.search(rf"^#+ #{n} ", doc, re.M) or (24 <= n <= 27 and "### #24~#27" in doc), n
    assert f"{TRIES}번째" in doc and f"{TRIES + 1}번째" not in doc, "새 시도를 등록했으면 share_text.TRIES(와 판정이 났으면 PAST)도 고칠 것"
    assert not set(numbers) & {int(k[1:]) for k in slow.SPECS if k[1:].isdigit()}  # 아직 도는 것은 지난 시험이 아니다


def test_every_benchmark_has_a_short_name_and_every_dated_judgement_a_strategy():
    assert set(SHORT) == {k for k, v in slow.SPECS.items() if v.kind == "control"} and set(JUDGE) <= set(slow.SPECS)


def test_page_is_rebuilt_only_every_ten_minutes(data, monkeypatch):
    n = []
    real = share.scoreboard
    monkeypatch.setattr(share, "scoreboard", lambda *a: n.append(1) or real(*a))
    t = 1_798_200_100.0
    for dt in (0, 1, 300, 599):
        share.page(data, now=t + dt)
    assert len(n) == 1
    share.page(data, now=t + 601)
    assert len(n) == 2
    assert "갱신 지연" in share.page(data, now=t + 9000)[0].decode()


def test_share_is_the_only_open_record(public_server, data):  # noqa: F811
    mod, base = public_server
    mod.PAPER["store"] = data
    status, headers, body = get(f"{base}/share")
    assert status == 200 and "자동매매 모의 투자 기록" in body.decode()
    assert headers["Content-Security-Policy"].startswith("default-src 'none'") and "Set-Cookie" not in headers
    assert headers["Cache-Control"] == "public, max-age=300"
    for path in ("/api/paper/summary", "/api/paper/coins", "/api/paper/trades", "/api/account", "/api/arb", "/share/../api/account", "/api/share"):
        assert get(f"{base}{path}")[0] == 401 or get(f"{base}{path}")[0] == 303, path
    for path in ("/paper.html", "/arb", "/", "/share/", "/share/paper.html", "/mock_account.json"):
        status, headers, _ = get(f"{base}{path}")
        assert status == 303 and headers["Location"].startswith("/login.html") and headers["Cache-Control"] == "no-store", path


def test_error_detail_is_not_shown(public_server, data, monkeypatch):  # noqa: F811
    mod, base = public_server
    mod.PAPER["store"] = data
    monkeypatch.setattr(share, "page", lambda s: (_ for _ in ()).throw(RuntimeError("비밀오류")))
    status, _, body = get(f"{base}/share")
    assert status == 503 and "비밀오류" not in body.decode()


def test_readme_matches_the_visitor_page():
    text = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    n = {v: sum(p[3] == v for p in PAST) for v in share.VERDICT}
    assert f"누적 시도 {TRIES}회" in text and f"방법 {len(PAST)}개 중 통과 {n['pass']}개, 겨우 통과 {n['weak']}개, 탈락 {n['fail']}개" in text
    assert not [p[0] for p in PAST if f"| #{p[0]} | {p[1]} |" not in text or p[2] not in text]  # 이름도 설명도 화면과 같게


def test_market_shows_s41_line_but_not_weights():
    row = {"slot": "S_KOSPI", "name": "코스피200", "ready": True, "close": 103.0, "ma": 100.0, "rising": True, "vol": 0.2, "exposure": 1.0, "weight": 0.25}
    items = {"s41": {"explain": {"as_of": "2026-12-28", "rows": [row, dict(row, name="코스닥", close=101.0), {"slot": "S_BTC", "name": "비트코인", "ready": False}]}}}
    rows = share.public_market(items)["rows"]
    assert [(r["name"], r["now"], r["line"], r["ok"]) for r in rows] == [("코스피200 (200일 평균 대비)", "+3.0%", "+2.0% 초과", True), ("코스닥 (200일 평균 대비)", "+1.0%", "+2.0% 초과", False)]
    assert all(set(r) == {"name", "key", "now", "line", "ok"} for r in rows)  # 비중·켜짐 상태는 내보내지 않는다


def test_cumulative_return_in_text_covers_the_same_period_as_the_numbers():
    """설명의 '누적 N%'와 옆 칸의 연평균은 같은 기간이어야 한다(#20 이 연습 기간 누적을 검증 기간 숫자 옆에 적은 적이 있다)."""
    checked = 0
    for n, _, text, _ in PAST:
        m, (when, ret, *_rest) = re.search(r"누적 ([−+][\d.]+)%", text), NUMBERS[n]
        if not m or isinstance(ret, str):
            continue
        total, (a, b) = float(m[1].replace("−", "-")), map(int, when.split("~"))
        ends = sorted(((1 + ret / 100) ** y - 1) * 100 for y in (b - a, b - a + 1))  # 해의 처음·끝을 모르므로 1년 폭으로 본다
        assert ends[0] - 0.5 <= total <= ends[1] + 0.5, (n, total, ends)
        checked += 1
    assert checked >= 6


def test_public_text_is_written_in_a_plain_formal_tone(data):
    root = Path(__file__).parents[1]
    texts = {"README": (root / "README.md").read_text(encoding="utf-8"), "/share": share.page(data, now=1_798_200_100.0)[0].decode(),
             "공개": share.build({}, None, None, 1_798_200_100.0, public=True), "고정": str((share.ABOUT, PAST, share.JUDGE_NOTE))}
    for where, t in texts.items():
        found = [w for w in re.findall(r"[가-힣]+(?:요|죠)(?![가-힣])", t) if not w.endswith(("필요", "중요", "주요", "수요", "개요", "소요"))]
        assert not found, (where, found)
