"""코인 시세·계좌 모니터 — 로컬 서버 (파이썬 표준 라이브러리만 사용).

    python crypto_live/server.py              # 이 컴퓨터에서만: http://127.0.0.1:8765
    python crypto_live/server.py 8765 --lan   # 같은 와이파이의 폰·패드에서도 접속 (PIN 필요)

- 화면 파일(static/)을 보여 준다.
- 브라우저가 직접 부를 수 없는 거래소 주소(브라우저 보안 정책)를 대신 불러 준다.
  아무 주소나 대신 부르지 않도록 정해 둔 공개 시세 경로만 허용한다.
- 실시간 체결·호가는 브라우저가 업비트 웹소켓에 직접 연결한다(이 서버를 거치지 않음).
- /api/account: 계좌 정보. 지금은 **모의 계좌**(crypto_live/account.json, 없으면 static/mock_account.json).
- --lan 이면 다른 기기는 PIN 을 입력해야 들어올 수 있다. 이 컴퓨터에서 여는 것은 PIN 없이 된다.
- --public 은 인터넷 서버용(HTTPS 터널 뒤): **모든 접속에 접속 코드를 묻는다**(터널을 거치면 모두 이 컴퓨터에서 온 것처럼
  보이므로 "이 컴퓨터면 통과"를 끈다). 코드는 12자리로 길게 만들고, 쿠키는 HTTPS 에서만 보낸다. 127.0.0.1 에서만 듣는다.
  호스팅이 바깥 연결을 직접 넘겨주는 곳(허깅페이스 Spaces 등)에서는 --host=0.0.0.0 으로 듣는 주소를 바꾼다.
  접속 코드는 환경 변수 CRYPTO_LIVE_PIN 으로 정할 수 있다(다시 시작해도 같은 코드).
- /api/paper/*: 모의 투자 기록(data/paper/)을 읽어 보여 준다. --engine 을 붙이면 모의 투자 엔진(src/autotrade/paper)도
  이 창 안에서 함께 돈다. 엔진은 공개 시세만 읽고 주문은 내지 않는다.
- /share: 구경용 성적표(src/autotrade/paper/share.py). **접속 코드 없이 누구나 볼 수 있는 유일한 기록 화면**이라 읽기만 되고, 고른 항목만 나온다.
- 읽기 전용 열쇠(deploy/remote_read.sh 가 만듦): `Authorization: Bearer 열쇠` 를 붙이면 접속 코드 없이 **모의 투자 기록 조회만** 된다(READ_PATHS).
  화면·계좌·시세 중계·'내 판단' 저장·로그인은 열리지 않는다. 서버에는 열쇠가 아니라 되돌릴 수 없는 값만 둔다(.readkey).
- --arb: 국내 거래소 차익 관찰(scripts/obs_arbitrage.py)도 함께 돌리고 /arb 에서 결과를 보여 준다(접속 코드 필요).
  **2026-12-25부터 꺼 둠**: ARB_ON=False 면 --arb 를 붙여도 켜지 않는다(작은 서버가 호가를 못 따라가 밀린 가격을 비교했음).
"""

from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATIC = HERE / "static"
ACCOUNT_FILES = [HERE / "account.json", STATIC / "mock_account.json"]
PIN_FILE = HERE / ".pin"
SESSION_FILE = HERE / ".sessions.json"  # 로그인 유지용(토큰 자체가 아니라 되돌릴 수 없는 값만)
READ_KEY_FILE = HERE / ".readkey"  # 읽기 전용 열쇠의 sha256. 요청마다 읽으므로 바꾸거나 지우면 바로 적용된다

# 실행할 때 main() 에서 정해진다 (불러오기만 할 때는 이 컴퓨터 전용 기본값)
LAN = False
PUBLIC = False
PORT = 8765

# 허용하는 경로 → 실제 주소. 그 외 요청은 거절한다.
UPBIT_ALLOWED = re.compile(r"^(candles/minutes/(1|3|5|15|30|60|240)|candles/days|market/all|ticker|orderbook)$")
UPBIT_PARAMS = {"market", "markets", "count", "to", "isDetails"}
COINONE_BASE = re.compile(r"^[A-Z0-9]{1,15}$")

SESSION_COOKIE = "cl_session"
SESSION_DAYS = 30
OPEN_PATHS = {"/login", "/login.html", "/styles.css", "/manifest.webmanifest"}
OPEN_PREFIXES = ("/icons/",)
READ_PATHS = {f"/api/paper/{x}" for x in ("summary", "coins", "ipo", "listing", "tape", "trades", "trade", "table", "health")}  # 열쇠로 열리는 전부(GET)


def load_pin(length: int = 6) -> str:
    pin = os.environ.get("CRYPTO_LIVE_PIN", "").strip()
    if pin:
        return pin
    if PIN_FILE.exists():
        saved = PIN_FILE.read_text(encoding="utf-8").strip()
        if len(saved) >= length:
            return saved
    pin = "".join(secrets.choice("0123456789") for _ in range(length))
    PIN_FILE.write_text(pin, encoding="utf-8")
    return pin


PAPER = {"store": None, "summary": None, "at": 0.0}
PAPER_LOCK = threading.Lock()  # 요약은 한 번에 하나만 계산한다(여러 기기가 같이 물어봐도)


def paper_store():
    """모의 투자 기록 저장소. 처음 쓸 때 연다(엔진 꾸러미는 src/ 에 있다)."""
    if PAPER["store"] is None:
        if str(ROOT / "src") not in sys.path:
            sys.path.insert(0, str(ROOT / "src"))
        from autotrade.paper.store import Store

        PAPER["store"] = Store()
    return PAPER["store"]


# 차익 관찰 스위치. 서버의 서비스 설정에 --arb 가 남아 있어도 여기서 끈다. 다시 켜기 전에 docs/experiments.md 의
# '서버 차익 관찰을 끔'(2026-12-25)을 볼 것: 호가가 1초에 1,700건쯤 와서 1GB 무료 서버로는 못 따라간다.
ARB_ON = False


def arb_wanted(argv: list[str]) -> bool:
    return ARB_ON and "--arb" in argv


def start_arb() -> None:
    """차익 관찰을 별도 프로그램으로 띄우고, 죽으면 30초 뒤 다시 띄운다. 이 서버가 꺼지면 stdin 이 끊겨 같이 꺼진다."""
    cmd = [sys.executable, str(ROOT / "scripts" / "obs_arbitrage.py"), "serve"]
    first = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def watch(p) -> None:
        while True:
            code = p.wait()
            print(f"차익 관찰이 멈춤(코드 {code}) — 30초 뒤 다시", flush=True)
            time.sleep(30)
            p = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    threading.Thread(target=watch, args=(first,), daemon=True, name="arb-watch").start()


PIN = ""
SESSIONS: dict[str, float] = {}  # session_key(토큰) → 만료 시각
FAILS = {"count": 0, "until": 0.0}
LOCK = threading.Lock()


def session_key(token: str) -> str:
    """저장용 값. 접속 코드를 섞으므로 코드를 바꾸면 예전 로그인은 모두 풀린다."""
    return hmac.new(PIN.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


def load_sessions() -> None:
    """서버를 다시 켜도 로그인이 유지되게 읽어 온다. 파일이 없거나 깨졌으면 다시 로그인하면 된다."""
    try:
        saved = {str(k): float(v) for k, v in json.loads(SESSION_FILE.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return
    now = time.time()
    with LOCK:
        SESSIONS.update({k: v for k, v in saved.items() if v > now})


def add_session(token: str) -> None:
    now = time.time()
    with LOCK:
        for k in [k for k, exp in SESSIONS.items() if exp <= now]:
            del SESSIONS[k]
        SESSIONS[session_key(token)] = now + SESSION_DAYS * 86400
        try:
            tmp = SESSION_FILE.with_suffix(".tmp")
            tmp.unlink(missing_ok=True)
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
                json.dump(SESSIONS, f)
            os.replace(tmp, SESSION_FILE)
        except OSError as e:  # 저장이 안 돼도 이번 로그인은 된다
            print(f"로그인 유지 파일을 저장하지 못했습니다: {e}", flush=True)


def lan_addresses() -> list[str]:
    addrs = set()
    try:  # 실제로 데이터를 보내지 않고, 밖으로 나갈 때 쓰는 내 주소만 알아낸다
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            addrs.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addrs.add(info[4][0])
    except OSError:
        pass
    return sorted(a for a in addrs if not a.startswith("127."))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,
                      ".webmanifest": "application/manifest+json", ".js": "text/javascript"}

    def log_message(self, fmt, *args):  # 요청마다 찍히는 기본 로그는 끈다
        pass

    cache = "no-store"

    def end_headers(self):
        self.send_header("Cache-Control", self.cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()

    # ── 잠금 ──
    def _is_local(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _authed(self) -> bool:
        if not LAN or (self._is_local() and not PUBLIC):
            return True
        token = SimpleCookie(self.headers.get("Cookie", "")).get(SESSION_COOKIE)
        if not token:
            return False
        with LOCK:
            exp = SESSIONS.get(session_key(token.value), 0)
        return exp > time.time()

    def _read_key_ok(self) -> bool:
        kind, _, key = (self.headers.get("Authorization") or "").partition(" ")
        if kind.lower() != "bearer" or not key.strip():
            return False
        try:
            saved = READ_KEY_FILE.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            return False
        return len(saved) == 64 and hmac.compare_digest(hashlib.sha256(key.strip().encode("utf-8", "replace")).hexdigest(), saved)

    def _guard(self, path: str) -> bool:
        """잠금 통과면 True. 아니면 로그인으로 보내고 False."""
        if self._authed() or path in OPEN_PATHS or path.startswith(OPEN_PREFIXES) or (path in READ_PATHS and self._read_key_ok()):
            return True
        if path.startswith("/api/"):
            self._json(HTTPStatus.UNAUTHORIZED, {"error": "PIN 입력이 필요합니다"})
        else:
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", "/login.html?next=" + urllib.parse.quote(path))
            self.end_headers()
        return False

    def do_POST(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path == "/api/override":
            return self._override()
        if url.path != "/login":
            return self._json(HTTPStatus.NOT_FOUND, {"error": "알 수 없는 요청입니다"})
        length = min(int(self.headers.get("Content-Length", 0) or 0), 2048)
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        pin = (form.get("pin") or [""])[0].strip()
        nxt = (form.get("next") or ["/account.html"])[0]
        if not nxt.startswith("/") or nxt.startswith("//"):
            nxt = "/account.html"
        with LOCK:
            locked = FAILS["until"] > time.time()
        if locked:
            return self._redirect(f"/login.html?err=locked&next={urllib.parse.quote(nxt)}")
        if LAN and hmac.compare_digest(pin, PIN):
            token = secrets.token_urlsafe(32)
            add_session(token)
            with LOCK:
                FAILS["count"] = 0
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Set-Cookie", f"{SESSION_COOKIE}={token}; Max-Age={SESSION_DAYS * 86400}; "
                                           "Path=/; HttpOnly; SameSite=Strict" + ("; Secure" if PUBLIC else ""))
            self.send_header("Location", nxt)
            self.end_headers()
            return
        time.sleep(1.0)  # 마구 맞혀 보기 늦추기
        with LOCK:
            FAILS["count"] += 1
            if FAILS["count"] >= 8:
                FAILS["until"], FAILS["count"] = time.time() + 300, 0
        self._redirect(f"/login.html?err=wrong&next={urllib.parse.quote(nxt)}")

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path
        if path == "/share":  # 잠금 앞에 둔 유일한 기록 화면
            return self._share()
        if not self._guard(path):
            return
        if path == "/":
            return self._redirect("/paper.html")
        if path in ("/arb", "/arb.html"):
            return self._arb()
        if path == "/api/arb":
            return self._arb(data=True)
        if path == "/api/account":
            return self._account()
        if path == "/api/server":
            return self._json(HTTPStatus.OK, {"lan": LAN, "local": self._is_local() and not PUBLIC})
        if path.startswith("/api/paper/"):
            return self._paper(path[len("/api/paper/"):], dict(urllib.parse.parse_qsl(url.query)))
        if path.startswith("/api/upbit/"):
            return self._upbit(path[len("/api/upbit/"):], url.query)
        if path.startswith("/api/coinone/orderbook/"):
            return self._coinone(path[len("/api/coinone/orderbook/"):])
        if path.startswith("/api/"):
            return self._json(HTTPStatus.NOT_FOUND, {"error": "알 수 없는 요청입니다"})
        return super().do_GET()

    # ── 계좌 (지금은 모의) ──
    def _account(self):
        for f in ACCOUNT_FILES:
            if f.exists():
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except json.JSONDecodeError as e:
                    return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{f.name} 형식 오류: {e}"})
                data["source"] = f.name
                return self._json(HTTPStatus.OK, data)
        return self._json(HTTPStatus.NOT_FOUND, {"error": "계좌 파일이 없습니다"})

    # ── #33 사람 판단 (모의 투자 기록에 남길 뿐, 주문 아님) ──
    def _override(self):
        if not self._authed():
            return self._json(HTTPStatus.UNAUTHORIZED, {"error": "PIN 입력이 필요합니다"})
        if self.headers.get("X-Requested-With") != "paper":  # 다른 사이트에서 몰래 보내는 요청 막기
            return self._json(HTTPStatus.FORBIDDEN, {"error": "허용되지 않은 요청입니다"})
        try:
            length = min(int(self.headers.get("Content-Length", 0) or 0), 4096)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            store = paper_store()
            from autotrade.paper import slow

            key, coin, action = body.get("key"), body.get("coin"), int(body.get("action"))
            if key != "s33" or coin not in slow.COINS10 or action not in (1, -1, 0):
                return self._json(HTTPStatus.BAD_REQUEST, {"error": "잘못된 값입니다"})
            store.add_override(key, coin, action, str(body.get("reason") or "")[:300])
            return self._json(HTTPStatus.OK, {"ok": True, "note": "다음 계산(10분 안) 뒤 첫 결정부터 반영됩니다"})
        except (ValueError, TypeError) as e:
            return self._json(HTTPStatus.BAD_REQUEST, {"error": f"잘못된 요청: {e}"})

    # ── 구경용 성적표 (누구나) ──
    def _share(self):
        try:
            store = paper_store()
            from autotrade.paper.share import page

            plain, packed = page(store)
        except Exception as e:  # noqa: BLE001 — 자세한 오류는 밖에 보이지 않고 서버 기록에만 남긴다
            print(f"공개 화면을 만들지 못함: {type(e).__name__}: {e}", flush=True)
            return self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "잠시 뒤 다시 열 수 있습니다"})
        zipped = "gzip" in self.headers.get("Accept-Encoding", "")
        body = packed if zipped else plain
        self.cache = "public, max-age=300"
        self.send_response(HTTPStatus.OK)
        if zipped:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; "
                                                    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ── 모의 투자 기록 (읽기 전용) ──
    def _arb(self, data: bool = False):
        """국내 거래소 차익 모의 체결(시험 가동) 화면과 숫자(/api/arb). 접속 코드 뒤에 있다(_guard)."""
        try:
            paper_store()  # src 경로 준비
            from autotrade.arb_view import off_page, page, summary_json

            if ARB_ON:
                body, code = (summary_json() if data else page().encode()), HTTPStatus.OK
            else:  # 기록 파일(몇 GB)은 열지 않는다
                body, code = (b'{"off": true, "empty": true}' if data else off_page().encode()), HTTPStatus.OK
        except Exception as e:  # noqa: BLE001
            body, code = f"차익 기록을 읽지 못했습니다: {e}".encode(), HTTPStatus.INTERNAL_SERVER_ERROR
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8" if data else "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _paper(self, what: str, q: dict):
        try:
            store = paper_store()
            if what == "summary":
                with PAPER_LOCK:
                    if PAPER["summary"] is None or time.time() - PAPER["at"] >= 1.5:
                        from autotrade.paper.view import build_summary

                        PAPER["summary"], PAPER["at"] = build_summary(store), time.time()
                    data = PAPER["summary"]
                return self._json(HTTPStatus.OK, data)
            if what == "coins":  # #33 판단용 그래프 자료(10분마다 엔진이 새로 만든다)
                from autotrade.paper.store import COINS_PATH, read_json

                return self._json(HTTPStatus.OK, read_json(COINS_PATH) or {"updated": None, "coins": {}})
            if what == "ipo":  # #39 공모주 달력(두 시간마다 엔진이 새로 만든다)
                from autotrade.paper import ipo_cal
                from autotrade.paper.store import read_json

                return self._json(HTTPStatus.OK, ipo_cal.with_phase(read_json(ipo_cal.IPO_PATH)) or {"t": None, "rows": []})
            if what == "listing":  # #44 상장 기록(1분마다 엔진이 새로 쓴다)
                from autotrade.paper.listing import LISTING_PATH
                from autotrade.paper.store import read_json

                return self._json(HTTPStatus.OK, read_json(LISTING_PATH) or {"t": None, "rows": []})
            if what == "tape":  # 실시간 그래프: 새로 생긴 점만 (엔진이 메모리에 들고 있는 것)
                from autotrade.paper.feeds import COINS
                from autotrade.paper.view import live_tape

                coin = q.get("coin") if q.get("coin") in COINS else COINS[0]
                since = float(q["since"]) if re.fullmatch(r"\d{1,12}(\.\d{1,3})?", q.get("since", "")) else 0.0
                return self._json(HTTPStatus.OK, live_tape(store, coin, since))
            if what == "trades":
                key = q.get("key") if q.get("key") in ("s17", "s18", "s21") else None
                before = int(q["before"]) if q.get("before", "").isdigit() else None
                limit = int(q["limit"]) if q.get("limit", "").isdigit() else 50
                source = q.get("source") if re.fullmatch(r"[a-z_]{1,20}", q.get("source", "")) else None
                return self._json(HTTPStatus.OK, {"trades": store.trades(key, source, limit, before)})
            if what == "table":  # 기록 표를 그대로, 오래된 것부터 (정해 둔 표와 칸만)
                after = int(q["after"]) if re.fullmatch(r"\d{1,15}", q.get("after", "")) else 0
                limit = int(q["limit"]) if re.fullmatch(r"\d{1,6}", q.get("limit", "")) else 200
                rows = store.table(q.get("name", ""), after, limit)
                if rows is None:
                    return self._json(HTTPStatus.NOT_FOUND, {"error": "그런 표가 없습니다"})
                return self._json(HTTPStatus.OK, {"rows": rows, "next": rows[-1]["rid"] if rows else None})
            if what == "health":
                from autotrade.paper.health import health

                return self._json(HTTPStatus.OK, health(store))
            if what == "trade" and q.get("id", "").isdigit():
                tr = store.trade(int(q["id"]))
                if tr is None:
                    return self._json(HTTPStatus.NOT_FOUND, {"error": "그런 거래 기록이 없습니다"})
                return self._json(HTTPStatus.OK, tr)
        except Exception as e:  # noqa: BLE001
            return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"모의 투자 기록을 읽지 못했습니다: {e}"})
        return self._json(HTTPStatus.NOT_FOUND, {"error": "알 수 없는 요청입니다"})

    # ── 공개 시세 대신 불러오기 ──
    def _upbit(self, path: str, query: str):
        if not UPBIT_ALLOWED.match(path):
            return self._json(HTTPStatus.FORBIDDEN, {"error": "허용되지 않은 경로입니다"})
        params = {k: v for k, v in urllib.parse.parse_qsl(query) if k in UPBIT_PARAMS}
        self._relay(f"https://api.upbit.com/v1/{path}?{urllib.parse.urlencode(params)}")

    def _coinone(self, base: str):
        if not COINONE_BASE.match(base):
            return self._json(HTTPStatus.FORBIDDEN, {"error": "허용되지 않은 코인 이름입니다"})
        self._relay(f"https://api.coinone.co.kr/public/v2/orderbook/KRW/{base}?size=5")

    def _relay(self, target: str):
        req = urllib.request.Request(target, headers={"Accept": "application/json", "User-Agent": "crypto-live-local"})
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                body, status = resp.read(), resp.status
        except urllib.error.HTTPError as e:
            body, status = e.read(), e.code
        except (urllib.error.URLError, TimeoutError) as e:
            return self._json(HTTPStatus.BAD_GATEWAY, {"error": f"거래소에 연결하지 못했습니다: {e}"})
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str):
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        self.end_headers()

    def _json(self, status: HTTPStatus, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        if len(body) > 2000 and "gzip" in self.headers.get("Accept-Encoding", ""):
            body = gzip.compress(body, 4)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    global LAN, PUBLIC, PORT, PIN
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    host_arg = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--host=")), None)
    PUBLIC = "--public" in sys.argv
    LAN = "--lan" in sys.argv or PUBLIC
    PORT = int(args[0]) if args else 8765
    PIN = load_pin(12 if PUBLIC else 6) if LAN else ""
    load_sessions()
    host = host_arg or ("0.0.0.0" if LAN and not PUBLIC else "127.0.0.1")  # 공개 서버는 기본적으로 터널만 들어올 수 있게
    server = ThreadingHTTPServer((host, PORT), Handler)
    if "--engine" in sys.argv:
        try:
            paper_store()
            from autotrade.paper.run import start_in_thread

            start_in_thread()
            print("모의 투자 엔진: 켜짐 (모의 자금, 주문 없음). 이 창을 닫으면 단타 기록도 멈춥니다.", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"모의 투자 엔진을 켜지 못했습니다: {e}", flush=True)
    if arb_wanted(sys.argv):
        try:
            start_arb()
            print("차익 관찰: 켜짐 (국내 거래소 4곳 호가, 주문 없음). 화면은 /arb", flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"차익 관찰을 켜지 못했습니다: {e}", flush=True)
    elif "--arb" in sys.argv:
        print("차익 관찰: 꺼 둠 (server.py 의 ARB_ON=False)", flush=True)
    print(f"이 컴퓨터에서: http://127.0.0.1:{PORT}", flush=True)
    if PUBLIC:
        print(f"접속 코드: {PIN}   (crypto_live/.pin 에 저장됨. 모든 접속에 필요)", flush=True)
        print(f"듣는 주소: {host}:{PORT}. 밖에서는 HTTPS 주소로만 접속합니다(docs/server_setup.md).", flush=True)
    elif LAN:
        for a in lan_addresses():
            print(f"폰·패드에서 (같은 와이파이): http://{a}:{PORT}", flush=True)
        print(f"접속 PIN: {PIN}   (crypto_live/.pin 에 저장됨, 바꾸려면 파일을 지우고 다시 실행)", flush=True)
        print("처음 실행 때 윈도우 방화벽 창이 뜨면 '개인 네트워크'만 허용하면 됩니다.", flush=True)
    print("끄려면 이 창을 닫거나 Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
