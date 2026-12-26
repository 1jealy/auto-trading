"""코인 모니터 서버의 PIN 잠금과 주소 제한 테스트 (거래소에는 접속하지 않음).

다른 기기에서 접속한 것처럼 보이게 _is_local 을 바꿔서, 실제로 와이파이에 열지 않고 확인한다.
"""

from __future__ import annotations

import importlib.util
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def remote_server(monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("cl_server", ROOT / "crypto_live" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # 인자 없이 불러오면 LAN=False 라 PIN 파일을 만들지 않음
    monkeypatch.setattr(mod, "LAN", True)
    monkeypatch.setattr(mod, "SESSION_FILE", tmp_path / ".sessions.json")
    monkeypatch.setattr(mod, "PIN", "246810")
    monkeypatch.setattr(mod.Handler, "_is_local", lambda self: False)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield mod, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def get(url, cookie=None):
    req = urllib.request.Request(url, headers={"Cookie": cookie} if cookie else {})
    try:
        with OPENER.open(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def login(base, pin):
    data = urllib.parse.urlencode({"pin": pin, "next": "/account.html"}).encode()
    try:
        with OPENER.open(urllib.request.Request(f"{base}/login", data=data)) as r:
            return r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers)


def test_pages_and_api_locked_without_pin(remote_server):
    _, base = remote_server
    status, headers, _ = get(f"{base}/account.html")
    assert status == 303 and headers["Location"].startswith("/login.html")
    assert get(f"{base}/api/account")[0] == 401
    assert get(f"{base}/login.html")[0] == 200  # PIN 화면은 열려 있어야 함
    assert get(f"{base}/styles.css")[0] == 200


def test_wrong_pin_rejected_and_lockout(remote_server):
    mod, base = remote_server
    status, headers = login(base, "000000")
    assert status == 303 and "err=wrong" in headers["Location"] and "Set-Cookie" not in headers
    for _ in range(8):
        login(base, "000000")
    status, headers = login(base, "246810")  # 맞는 PIN 이어도 잠긴 동안은 거절
    assert "err=locked" in headers["Location"]


def test_correct_pin_gives_session(remote_server):
    _, base = remote_server
    status, headers = login(base, "246810")
    assert status == 303 and headers["Location"] == "/account.html"
    cookie = headers["Set-Cookie"].split(";")[0]
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    status, _, body = get(f"{base}/api/account", cookie)
    assert status == 200 and b"events" in body
    assert get(f"{base}/api/account", "cl_session=guessed-token")[0] == 401


def test_only_public_quote_paths_are_relayed(remote_server):
    _, base = remote_server
    _, headers = login(base, "246810")
    cookie = headers["Set-Cookie"].split(";")[0]
    for path in ["/api/upbit/accounts", "/api/upbit/orders", "/api/upbit/withdraws", "/api/coinone/orderbook/btc%3Brm"]:
        assert get(f"{base}{path}", cookie)[0] == 403, path


def test_open_redirect_blocked(remote_server):
    _, base = remote_server
    data = urllib.parse.urlencode({"pin": "246810", "next": "//evil.example.com"}).encode()
    try:
        with OPENER.open(urllib.request.Request(f"{base}/login", data=data)) as r:
            loc = r.headers["Location"]
    except urllib.error.HTTPError as e:
        loc = e.headers["Location"]
    assert loc == "/account.html"


@pytest.fixture()
def public_server(monkeypatch, tmp_path):
    """--public: 터널 뒤라 모든 접속이 127.0.0.1 로 보이는 상황."""
    spec = importlib.util.spec_from_file_location("cl_server_pub", ROOT / "crypto_live" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "LAN", True)
    monkeypatch.setattr(mod, "SESSION_FILE", tmp_path / ".sessions.json")
    monkeypatch.setattr(mod, "PUBLIC", True)
    monkeypatch.setattr(mod, "PIN", "135792468024")
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)  # _is_local 은 그대로 True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield mod, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_public_mode_asks_code_even_from_localhost(public_server):
    _, base = public_server
    for path in ("/api/paper/summary", "/api/paper/coins", "/api/paper/tape"):
        assert get(f"{base}{path}")[0] == 401
    status, headers = login(base, "135792468024")
    assert status == 303
    assert "Secure" in headers["Set-Cookie"] and "HttpOnly" in headers["Set-Cookie"]
    cookie = headers["Set-Cookie"].split(";")[0]
    assert get(f"{base}/api/server", cookie)[0] == 200


def test_public_code_is_long(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("cl_server_pin", ROOT / "crypto_live" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "PIN_FILE", tmp_path / ".pin")
    monkeypatch.delenv("CRYPTO_LIVE_PIN", raising=False)
    (tmp_path / ".pin").write_text("123456")  # 예전 6자리는 공개 모드에서 다시 만든다
    pin = mod.load_pin(12)
    assert len(pin) == 12 and pin.isdigit() and (tmp_path / ".pin").read_text() == pin


def test_login_survives_restart_but_not_new_code(public_server, monkeypatch):
    mod, base = public_server
    _, headers = login(base, "135792468024")
    cookie = headers["Set-Cookie"].split(";")[0]
    saved = mod.SESSION_FILE.read_text()
    assert cookie.split("=", 1)[1] not in saved and "135792468024" not in saved  # 파일을 봐도 로그인할 수 없다
    if mod.os.name == "posix":
        assert mod.SESSION_FILE.stat().st_mode & 0o077 == 0

    mod.SESSIONS.clear()  # 다시 켜진 상황
    assert get(f"{base}/api/server", cookie)[0] == 401
    mod.load_sessions()
    assert get(f"{base}/api/server", cookie)[0] == 200

    monkeypatch.setattr(mod, "PIN", "999999999999")  # 접속 코드를 바꾸면 예전 로그인은 풀린다
    assert get(f"{base}/api/server", cookie)[0] == 401


def test_expired_or_broken_session_file_is_ignored(public_server):
    mod, base = public_server
    mod.SESSION_FILE.write_text(mod.json.dumps({mod.session_key("old"): mod.time.time() - 1}))
    mod.load_sessions()
    assert get(f"{base}/api/server", "cl_session=old")[0] == 401
    for broken in ("{깨짐", "[]", '{"a": null}'):
        mod.SESSION_FILE.write_text(broken, encoding="utf-8")
        mod.load_sessions()
    assert mod.SESSIONS == {}


def test_arb_is_off_even_with_flag_and_page_does_not_read_records(remote_server, monkeypatch):
    mod, base = remote_server
    assert not mod.arb_wanted(["server.py", "--public", "--engine", "--arb"])  # 서버 설정에 --arb 가 남아 있어도
    import autotrade.arb_view as av

    monkeypatch.setattr(av, "read_rows", lambda p: pytest.fail("꺼 두었는데 기록 파일을 읽음"))
    monkeypatch.setitem(mod.PAPER, "store", object())
    assert get(f"{base}/api/arb")[0] == 401  # 잠금은 그대로
    cookie = login(base, "246810")[1]["Set-Cookie"].split(";")[0]
    status, _, body = get(f"{base}/arb", cookie)
    assert status == 200 and "차익 관찰 중지" in body.decode()
    assert get(f"{base}/api/arb", cookie)[2] == b'{"off": true, "empty": true}'


def test_screens_are_written_in_a_plain_formal_tone():
    """안쪽 화면도 공개 화면과 같은 말투(명사형 종결·합쇼체)로 쓴다. 서버가 보내는 안내 문장도 같이 본다."""
    files = [*(ROOT / "crypto_live" / "static").glob("*.js"), *(ROOT / "crypto_live" / "static").glob("*.html"),
             ROOT / "crypto_live" / "server.py", ROOT / "src" / "autotrade" / "arb_view.py"]
    assert len(files) > 8
    for f in files:
        found = [w for w in re.findall(r"[가-힣]+(?:요|죠)(?![가-힣])", f.read_text(encoding="utf-8")) if not w.endswith(("필요", "중요", "주요", "수요", "개요", "소요"))]
        assert not found, (f.name, found)
