"""읽기 전용 열쇠(crypto_live/server.py 의 READ_PATHS)와 서버 준비 스크립트(deploy/remote_read.sh), 밖에서 읽는 도구(scripts/server_view.py)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from autotrade.paper.store import TABLES, Store

ROOT = Path(__file__).resolve().parents[1]
KEY = "k" * 43


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def call(url: str, auth: str | None = None, data: bytes | None = None, **headers):
    h = {k.replace("_", "-"): v for k, v in headers.items()} | ({"Authorization": auth} if auth else {})
    try:
        with OPENER.open(urllib.request.Request(url, data=data, headers=h)) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@pytest.fixture()
def server(monkeypatch, tmp_path):
    mod = load("cl_server_read", ROOT / "crypto_live" / "server.py")
    for k, v in {"LAN": True, "PUBLIC": True, "PIN": "135792468024", "SESSION_FILE": tmp_path / ".s.json", "READ_KEY_FILE": tmp_path / ".readkey"}.items():
        monkeypatch.setattr(mod, k, v)
    store = Store(tmp_path / "paper.db")
    monkeypatch.setitem(mod.PAPER, "store", store)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield mod, store, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def set_key(mod, key: str = KEY) -> None:
    mod.READ_KEY_FILE.write_text(hashlib.sha256(key.encode()).hexdigest() + "\n", encoding="utf-8")


def test_key_opens_only_the_records(server):
    mod, store, base = server
    set_key(mod)
    good = f"Bearer {KEY}"
    for path in ("summary", "health", "coins", "ipo", "listing", "tape", "trades", "table?name=decisions", "table?name=listing44"):
        assert call(f"{base}/api/paper/{path}", good)[0] == 200, path
    for path in ("/api/account", "/api/server", "/api/upbit/ticker?markets=KRW-BTC", "/api/coinone/orderbook/BTC", "/api/arb", "/api/paper/", "/api/paper/../account"):
        assert call(f"{base}{path}", good)[0] == 401, path
    for path in ("/", "/paper.html", "/account.html", "/arb"):
        assert call(f"{base}{path}", good)[0] == 303, path
    body = json.dumps({"key": "s33", "coin": "KRW-BTC", "action": -1, "reason": "x"}).encode()
    assert call(f"{base}/api/override", good, body, X_Requested_With="paper")[0] == 401  # 읽기만: '내 판단'을 바꿀 수 없다
    assert store.overrides("s33") == []


def test_missing_wrong_or_removed_key_is_refused(server):
    mod, _, base = server
    url = f"{base}/api/paper/summary"
    assert call(url, f"Bearer {KEY}")[0] == 401  # 열쇠를 만든 적이 없음
    set_key(mod)
    digest = mod.READ_KEY_FILE.read_text().strip()
    for bad in (None, "Bearer ", "Bearer wrong", f"Basic {KEY}", KEY, f"Bearer {digest}", "Bearer \xe9"):
        assert call(url, bad)[0] == 401, bad
    assert call(url, f"Bearer {KEY}")[0] == 200
    set_key(mod, "new" * 15)  # 바꾸면 다시 켜지 않아도 예전 열쇠는 바로 막힌다
    assert call(url, f"Bearer {KEY}")[0] == 401
    for broken in ("", "abc"):
        mod.READ_KEY_FILE.write_text(broken)
        assert call(url, f"Bearer {KEY}")[0] == 401
    mod.READ_KEY_FILE.unlink()
    assert call(url, "Bearer " + "new" * 15)[0] == 401


def test_tables_are_paged_and_limited_to_the_list(server):
    mod, store, base = server
    set_key(mod)
    for i in range(5):
        store.add_override("s33", "KRW-ETH", -1, f"이유 {i}", t=1_798_000_000.0 + i)
    get = lambda q: call(f"{base}/api/paper/table?{q}", f"Bearer {KEY}")  # noqa: E731
    seen, after = [], 0
    while after is not None:
        page = json.loads(get(f"name=overrides&limit=2&after={after}")[1])
        seen += [r["reason"] for r in page["rows"]]
        after = page["next"]
    assert seen == [f"이유 {i}" for i in range(5)]
    for name in ("sqlite_master", "news", "overrides;drop", "", "trades"):
        assert get(f"name={urllib.request.quote(name)}")[0] == 404, name
    for name in TABLES:  # 칸 이름이 실제 표와 맞는지
        assert get(f"name={name}")[0] == 200, name


def test_health_tells_load_without_paths_or_addresses(server):
    mod, _, base = server
    set_key(mod)
    text = call(f"{base}/api/paper/health", f"Bearer {KEY}")[1].decode()
    h = json.loads(text)
    assert {"code", "memory_mb", "load", "disk_free_gb", "db_mb", "live_age"} <= set(h)
    assert str(ROOT) not in text and "ts.net" not in text and "/" not in text


def test_overview_reads_the_real_summary(server, monkeypatch, capsys):
    mod, store, base = server
    set_key(mod)
    store.add_override("s33", "KRW-ETH", -1, "거래대금 감소", t=1_798_000_000.0)
    view = load("server_view", ROOT / "scripts" / "server_view.py")
    monkeypatch.setenv("COIN_SERVER_URL", base)
    monkeypatch.setenv("COIN_READ_KEY", KEY)
    view.main([])
    out = capsys.readouterr().out
    assert "[서버]" in out and "[엔진]" in out and "#36" not in out
    view.main(["table", "overrides"])
    assert json.loads(capsys.readouterr().out)["reason"] == "거래대금 감소"
    store.db.executemany("INSERT INTO trades(key, coin, source, exit_t, net_pct) VALUES('s18', 'BTC', 'okx_swap', ?, 0.001)", [(float(i),) for i in range(1203)])
    view.main(["trades", "s18"])  # 500개씩 세 번에 나눠 끝까지
    ids = [json.loads(x)["id"] for x in capsys.readouterr().out.splitlines()]
    assert len(ids) == len(set(ids)) == 1203
    monkeypatch.setenv("COIN_SERVER_URL", "http://example.com")
    with pytest.raises(SystemExit):
        view.main([])


def test_no_server_address_or_key_is_committed():
    """공개 저장소이므로 진짜 주소·열쇠가 코드나 문서에 들어가면 막는다."""
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
    assert "crypto_live/.readkey" not in files
    for f in files:
        if f.endswith((".py", ".md", ".sh", ".js", ".html", ".yml", ".json", ".java", ".kts", ".xml", ".properties")) and (ROOT / f).exists():
            t = (ROOT / f).read_text(encoding="utf-8")
            assert not re.search(r"[a-z0-9-]+\.tail[0-9a-f]{4,}\.ts\.net|[a-z]+(?:-[a-z]+){2,}\.trycloudflare\.com", t), f


@pytest.mark.skipif(sys.platform != "linux" or not all(map(shutil.which, ("curl", "sha256sum"))), reason="리눅스 서버용 스크립트")
def test_setup_script_makes_a_working_key(server, tmp_path):
    mod, _, base = server
    box, bin_, log = tmp_path / "server", tmp_path / "bin", tmp_path / "calls"
    (box / "crypto_live").mkdir(parents=True)
    bin_.mkdir()
    mod.READ_KEY_FILE = box / "crypto_live" / ".readkey"
    curl = shutil.which("curl")
    fakes = {
        "sudo": 'exec "$@"',
        "tailscale": f'echo "$@" >> "{log}"\ncase "$1" in\n  status) [ -f "{tmp_path}/up" ] && s=Running || s=NeedsLogin; echo "{{\\"BackendState\\":\\"$s\\",\\"Self\\":{{\\"DNSName\\":\\"box-1.example.ts.net.\\"}}}}" ;;\n'
                     f'  up) touch "{tmp_path}/up" ;;\nesac',
        # 밖의 주소는 이 시험 서버로 돌린다
        "curl": f'args=()\nfor a in "$@"; do args+=("${{a/https:\\/\\/box-1.example.ts.net/{base.replace("/", chr(92) + "/")}}}"); done\nexec {curl} "${{args[@]}}"',
    }
    for name, body in fakes.items():
        (bin_ / name).write_text("#!/usr/bin/env bash\n" + body + "\n")
        (bin_ / name).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "AUTOTRADE_DIR": str(box), "AUTOTRADE_PORT": base.rsplit(":", 1)[1], "REMOTE_READ_WAIT": "0", "REMOTE_READ_TRIES": "2"}
    run = lambda *a: subprocess.run(["bash", str(ROOT / "deploy" / "remote_read.sh"), *a], env=env, capture_output=True, text=True, timeout=60)  # noqa: E731

    r = run()
    assert r.returncode == 0, r.stdout + r.stderr
    key = re.search(r"읽기 열쇠 : (\S+)", r.stdout).group(1)
    assert "https://box-1.example.ts.net/paper.html" in r.stdout and "열림" in r.stdout
    calls = log.read_text()
    assert "funnel --bg" in calls and "--accept-dns=false" in calls and "--ssh" not in calls
    assert key not in mod.READ_KEY_FILE.read_text() and mod.READ_KEY_FILE.stat().st_mode & 0o077 == 0
    assert call(f"{base}/api/paper/summary", f"Bearer {key}")[0] == 200

    r = run("key")  # 새 열쇠: 예전 것은 바로 막힘, 로그인은 다시 하지 않음
    new = re.search(r"읽기 열쇠 : (\S+)", r.stdout).group(1)
    assert new != key and call(f"{base}/api/paper/summary", f"Bearer {key}")[0] == 401 and call(f"{base}/api/paper/summary", f"Bearer {new}")[0] == 200
    assert log.read_text() == calls
    assert run("off").returncode == 0 and call(f"{base}/api/paper/summary", f"Bearer {new}")[0] == 401
    assert [p.name for p in (box / "crypto_live").iterdir()] == []  # 임시 파일도 남기지 않는다
