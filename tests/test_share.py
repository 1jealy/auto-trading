"""구경용 페이지(/share): 누구나 보므로, 골라 둔 항목 말고는 절대 나오면 안 된다."""

from __future__ import annotations

import gzip

import pytest

from autotrade.paper import share, slow, view
from autotrade.paper.store import Store, write_json
from test_crypto_server import get, public_server, remote_server  # noqa: F401

SECRET = ("비밀회사", "비밀이유", "비밀오류", "비밀뉴스", "비밀이름표")


def _item(key, name, kind="strategy", ret=0.01, controls=(), trades=1, **more):
    return {"key": key, "name": name, "kind": kind, "controls": list(controls), "start": "2026-12-23", "started": True, "capital": 1e7,
            "value": 1e7 * (1 + ret), "ret": ret, "max_drawdown": -0.02, "cash": 0.0, "holdings": [{"name": "비밀회사", "ticker": "x", "value": 1, "weight": 1}],
            "curve": [["2026-12-22", 1e7], ["2026-12-23", 1e7 * (1 + ret)]],
            "trades": [{"date": "2026-12-23", "ticker": "x", "name": "비밀회사", "side": "buy", "price": 1, "amount": 1, "cost": 0}] * trades,
            "explain": {"names": ["비밀회사"]}, "overrides": [{"reason": "비밀이유"}], **more}


@pytest.fixture()
def data(monkeypatch, tmp_path):
    monkeypatch.setattr(share, "SLOW_PATH", tmp_path / "slow.json")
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
    assert "+3.4%" in html and "−1.2%" in html and "비트코인 그냥 보유보다 +4.6%p" in html and "거래 3번" in html
    assert "&lt;b&gt;코인" in html and "<b>코인" not in html
    assert "2027년 1월 4일 시작" in html and "자료를 받지 못했어요" in html and "투자 권유가 아닙니다" in html
    assert "<script" not in html and "<form" not in html and "<button" not in html and "{{" not in html
    assert "비교할 수 있는 전략 1개 중 1개가" in html


def test_real_company_names_never_appear(data):
    html = share.page(data, now=1_798_200_100.0)[0].decode()
    assert not [n for g in ("exempt", "other") for n in slow.exempt_list(g).values() if n in html]
    assert set(share.ABOUT) >= {k for k, s in slow.SPECS.items() if s.kind == "strategy"} - view.HIDE_HOME  # 새 전략이 설명 없이 나오지 않게


def test_public_rows_is_a_whitelist():
    row = {"key": "s31", "name": "n", "group": "slow", "started": True, "ret": 0.1, "trades": 1, "holding": ["비밀회사"], "value": 1, "new": "비밀"}
    assert set(share.public_rows([row])[0]) == {"key", "name", "control", "ok", "started", "start", "ret", "trades", "diff", "against"}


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
    assert "잠시 멈춰" in share.page(data, now=t + 9000)[0].decode()


def test_share_is_the_only_open_record(public_server, data):  # noqa: F811
    mod, base = public_server
    mod.PAPER["store"] = data
    status, headers, body = get(f"{base}/share")
    assert status == 200 and "가짜 돈으로 하는 투자 시험" in body.decode()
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
