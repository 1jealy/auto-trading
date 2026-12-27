"""서버가 버티고 있는지 보는 숫자: 지금 코드, 메모리, 디스크, 기록 엔진이 마지막으로 쓴 때.

가볍게 /proc 만 읽는다(새 꾸러미 없음). 리눅스가 아니면 못 읽는 값은 None. 경로·주소·키는 담지 않는다.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

from .store import LIVE_PATH, ROOT, SLOW_PATH, Store

STARTED = time.time()
PROGRAMS = ("tailscaled", "cloudflared")  # 메모리를 얼마나 쓰는지 따로 본다


def _kb(path: str | Path) -> dict[str, int]:
    """'이름:  123 kB' 꼴 파일을 읽는다."""
    out = {}
    try:
        for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
            k, _, v = line.partition(":")
            if v.strip().endswith("kB"):
                out[k] = int(v.split()[0])
    except OSError:
        pass
    return out


def _mb(kb: int | None) -> int | None:
    return None if kb is None else round(kb / 1024)


def _programs() -> dict[str, int]:
    found = {}
    for p in Path("/proc").glob("[0-9]*/comm"):
        try:
            name = p.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if name in PROGRAMS:
            found[name] = found.get(name, 0) + (_mb(_kb(p.with_name("status")).get("VmRSS")) or 0)
    return found


def _age(path: Path, now: float) -> float | None:
    try:
        return round(now - path.stat().st_mtime, 1)
    except OSError:
        return None


def _code() -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "log", "-1", "--format=%h %cI"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None


def health(store: Store, now: float | None = None) -> dict:
    now = now or time.time()
    mem = _kb("/proc/meminfo")
    swap = mem["SwapTotal"] - mem["SwapFree"] if "SwapTotal" in mem and "SwapFree" in mem else None
    db = sum(p.stat().st_size for p in store.path.parent.glob(store.path.name + "*"))  # 아직 합치지 않은 -wal 도 같이
    return {
        "t": now, "code": _code(), "up_seconds": round(now - STARTED), "cpus": os.cpu_count(),
        "load": [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else None,
        "memory_mb": {"total": _mb(mem.get("MemTotal")), "available": _mb(mem.get("MemAvailable")), "swap_used": _mb(swap),
                      "server": _mb(_kb("/proc/self/status").get("VmRSS")), **_programs()},
        "disk_free_gb": round(shutil.disk_usage(ROOT).free / 1e9, 1), "db_mb": round(db / 1e6, 1),
        "live_age": _age(LIVE_PATH, now), "slow_age": _age(SLOW_PATH, now),  # 마지막으로 쓴 뒤 지난 초
    }
