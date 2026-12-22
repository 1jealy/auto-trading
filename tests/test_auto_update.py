"""서버 자동 업데이트(deploy/auto_update.sh): 진짜 git 저장소 + 가짜 systemctl 로 확인한다."""

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "auto_update.sh"
pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or not all(map(shutil.which, ("git", "curl", "flock"))), reason="리눅스 서버용 스크립트")

SERVER = """
import http.server, pathlib, sys, threading, time
live = pathlib.Path('data/paper/live.json')
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
    def log_message(self, *a): pass
def write():
    while ENGINE:
        live.write_text('{}'); time.sleep(0.3)
threading.Thread(target=write, daemon=True).start()
print(NOTE, flush=True)
http.server.HTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
"""
GOOD = "ENGINE = True; NOTE = 'ok'\n" + SERVER


class Box:
    def __init__(self, tmp: Path):
        self.src, self.dir, self.state, bin_ = tmp / "src", tmp / "server", tmp / "state", tmp / "bin"
        for d in (self.src, self.state, bin_):
            d.mkdir()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        fakes = {
            "sudo": 'shift\nexec "$@"',
            "journalctl": f'cat "{self.state}/log"',
            "systemctl": f"""
case "$1" in
  restart)
    echo x >> "{self.state}/restarts"
    [ ! -f "{self.state}/pid" ] || kill $(cat "{self.state}/pid") 2>/dev/null
    sleep 0.3; cd "{self.dir}"
    "{sys.executable}" app.py {port} > "{self.state}/log" 2>&1 9>&- &
    echo $! > "{self.state}/pid" ;;
  show) echo 0 ;;
  is-active) kill -0 $(cat "{self.state}/pid") 2>/dev/null ;;
esac""",
        }
        for name, body in fakes.items():
            (bin_ / name).write_text("#!/usr/bin/env bash\n" + body + "\n")
            (bin_ / name).chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "AUTOTRADE_DIR": str(self.dir),
                    "AUTOTRADE_PORT": str(port), "AUTO_UPDATE_WAIT": "4", "AUTO_UPDATE_SETTLE": "0", "no_proxy": "127.0.0.1"}
        self.git(self.src, "init", "-q", "-b", "main")
        self.push("app.py", GOOD)
        subprocess.run(["git", "clone", "-q", self.src, self.dir], check=True)
        (self.dir / "data/paper").mkdir(parents=True)
        (self.dir / "data/paper/paper.db").write_text("기록")

    def git(self, where, *args):
        return subprocess.run(["git", "-C", where, "-c", "user.name=t", "-c", "user.email=t@example.com",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True).stdout.strip()

    def push(self, name, text):
        (self.src / name).parent.mkdir(exist_ok=True)
        (self.src / name).write_text(text)
        self.git(self.src, "add", ".")
        self.git(self.src, "commit", "-qm", name)
        return self.head(self.src)

    def head(self, where=None):
        return self.git(where or self.dir, "rev-parse", "HEAD")

    def update(self):
        return subprocess.run(["bash", SCRIPT], env=self.env, capture_output=True, text=True, timeout=60)

    def restarts(self):
        f = self.state / "restarts"
        return len(f.read_text().split()) if f.exists() else 0

    def close(self):
        f = self.state / "pid"
        if f.exists():
            subprocess.run(["kill", f.read_text().strip()], capture_output=True)


@pytest.fixture
def box(tmp_path):
    b = Box(tmp_path)
    yield b
    b.close()


def test_nothing_new_does_nothing(box):
    r = box.update()
    assert r.returncode == 0 and r.stdout == "" and box.restarts() == 0


def test_new_code_is_applied_and_records_kept(box):
    new = box.push("app.py", GOOD + "# v2\n")
    r = box.update()
    assert r.returncode == 0, r.stdout + r.stderr
    assert box.head() == new and box.restarts() == 1
    assert (box.dir / "data/paper/paper.db").read_text() == "기록"


def test_docs_only_change_does_not_restart(box):
    new = box.push("docs/a.md", "글")
    assert box.update().returncode == 0
    assert box.head() == new and box.restarts() == 0


@pytest.mark.parametrize("bad", [
    "raise SystemExit(1)\n",                                                    # 아예 안 켜짐
    "ENGINE = True; NOTE = '모의 투자 엔진을 켜지 못했습니다: x'\n" + SERVER,      # 화면만 켜지고 엔진 실패
    "ENGINE = False; NOTE = 'ok'\n" + SERVER,                                   # 엔진 기록이 멈춤
])
def test_broken_code_rolls_back_and_is_not_retried(box, bad):
    old = box.head()
    (box.dir / "data/paper/live.json").write_text("{}")  # 업데이트 전에는 기록 중이었다
    box.push("app.py", bad)
    r = box.update()
    assert r.returncode == 1 and "이전 코드로 다시 켜짐" in r.stdout, r.stdout + r.stderr
    assert box.head() == old and box.restarts() == 2
    assert box.update().returncode == 0 and box.restarts() == 2  # 같은 커밋은 다시 시도하지 않음
    fixed = box.push("app.py", GOOD + "# fixed\n")
    assert box.update().returncode == 0 and box.head() == fixed


def test_exchange_outage_is_not_blamed_on_new_code(box):
    live = box.dir / "data/paper/live.json"
    live.write_text("{}")
    os.utime(live, (time.time() - 600,) * 2)  # 업데이트 전부터 기록이 멈춰 있었다
    new = box.push("app.py", "ENGINE = False; NOTE = 'ok'\n" + SERVER)
    assert box.update().returncode == 0 and box.head() == new
