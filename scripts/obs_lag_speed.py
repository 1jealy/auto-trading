"""관찰: 얼마나 빨리 사야 비용을 넘나 — 해외 신호 뒤 0~1초를 0.1초 단위로. 방법은 docs/experiments.md 에 먼저 적어 둠.

    python scripts/obs_lag_speed.py      # 최근 7일(업비트가 체결 기록을 7일만 줌), 약 2분
"""
from __future__ import annotations

import io
import json
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests

OUT = Path(__file__).resolve().parents[1] / "data" / "cache" / "lag"
COINS, HOLD, FEE = ["BTC", "ETH", "XRP", "SOL"], 10.0, 0.001
DELAYS = (0.0, 0.1, 0.2, 0.3, 0.5, 0.7, 1.0, 1.5)
UA = {"User-Agent": "Mozilla/5.0 (research)"}
S = requests.Session()
S.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=16))
LOCK, LAST = threading.Lock(), [0.0]


def signals(job) -> list[dict]:
    """바이낸스 선물 체결(0.1초 칸)에서 3초 전보다 +0.15% 오른 첫 순간. 같은 코인은 60초에 한 번."""
    coin, day = job
    r = S.get(f"https://data.binance.vision/data/futures/um/daily/aggTrades/{coin}USDT/{coin}USDT-aggTrades-{day}.zip", headers=UA, timeout=180)
    if r.status_code != 200:
        print("해외 자료 없음", coin, day)
        return []
    z = zipfile.ZipFile(io.BytesIO(r.content))
    df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), usecols=["price", "transact_time"])
    k = df["transact_time"].to_numpy("int64") // 100 + 1  # 그 0.1초가 끝난 시각
    last = pd.Series(df["price"].to_numpy(float), index=k).groupby(level=0).last()
    v = last.reindex(np.arange(k[0], k[-1] + 1)).ffill().to_numpy()
    out, prev = [], -10**9
    for i in np.flatnonzero(v[30:] / v[:-30] - 1 >= 0.0015) + 30:
        if i - prev >= 600:
            out.append({"coin": coin, "day": day, "t": (int(k[0]) + int(i)) / 10, "move": float(v[i] / v[i - 30] - 1)})
            prev = i
    return out


def ticks(e: dict) -> dict | None:
    """신호 앞 5초 ~ 뒤 15초의 업비트 체결. b = 사는 쪽이 파는 호가를 친 체결(→ 살 수 있는 값), s = 그 반대(→ 팔 수 있는 값)."""
    end = e["t"] + HOLD + 6
    ago = (pd.Timestamp.now("UTC").normalize().tz_localize(None) - pd.Timestamp(e["day"])).days
    if time.gmtime(end).tm_mday != time.gmtime(e["t"]).tm_mday:
        return None
    for k in range(6):
        with LOCK:
            time.sleep(max(0.0, LAST[0] + 0.115 - time.time()))
            LAST[0] = time.time()
        r = S.get("https://api.upbit.com/v1/trades/ticks", headers=UA, timeout=15,
                  params={"market": f"KRW-{e['coin']}", "to": time.strftime("%H%M%S", time.gmtime(end)), "count": 500, "days_ago": ago})
        if r.status_code == 200:
            break
        time.sleep(1 + k)
    else:
        return None
    rows = sorted((x["timestamp"] / 1000, x["sequential_id"], x["trade_price"], x["ask_bid"]) for x in r.json())
    if not rows or rows[0][0] > e["t"] - 3:
        return None
    side = lambda c: ([x[0] for x in rows if x[3] == c], [x[2] for x in rows if x[3] == c])  # noqa: E731
    return {**e, "b": side("BID"), "s": side("ASK")}


def at(q, t: float, after: bool):
    """t 바로 앞(after=False, 옛 값이라 후함) 또는 t 뒤 첫(after=True, 박함) 체결가."""
    i = int(np.searchsorted(q[0], t, side="right"))
    if after:
        return q[1][i] if i < len(q[0]) else None
    return q[1][i - 1] if i else None


def main() -> None:
    today = pd.Timestamp.now("UTC").normalize()
    days = [(today - pd.Timedelta(days=n)).strftime("%Y-%m-%d") for n in range(7, 0, -1)]
    with ThreadPoolExecutor(4) as ex:
        ev = [e for part in ex.map(signals, [(c, d) for c in COINS for d in days]) for e in part]
    with ThreadPoolExecutor(6) as ex:
        got = [e for e in ex.map(ticks, ev) if e]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "speed.json").write_text(json.dumps(got))
    print(f"{days[0]} ~ {days[-1]} 신호 {len(ev)}번, 쓸 수 있는 것 {len(got)}번", {c: sum(e["coin"] == c for e in got) for c in COINS})
    sp = json.loads((OUT / "spreads.json").read_text())
    for e in got:
        a, b = at(e["b"], e["t"], False), at(e["b"], e["t"] - 3, False)
        e["lag"] = e["move"] - (a / b - 1) if a and b else None
    show("해외 +0.15% 전부", got)
    show("#18 비슷하게", [e for e in got if e["lag"] is not None and e["lag"] >= sp[e["coin"]] + 0.0015])
    show("#17 비슷하게", [e for e in got if e["lag"] is not None and e["move"] >= 0.0035 and e["lag"] >= 0.002])


def show(title: str, rows: list[dict]) -> None:
    print(f"\n## {title} — {len(rows)}번 (10초 보유, 수수료 0.10%와 실제 산 값·판 값 차이 모두 뺌)")
    for d in DELAYS:
        cells = []
        for after in (False, True):
            net = []
            for e in rows:
                buy, sell = at(e["b"], e["t"] + d, after), at(e["s"], e["t"] + d + HOLD, False)
                if buy and sell:
                    net.append(sell / buy - 1 - FEE)
            n = np.array(net)
            cells.append(f"{n.mean() * 100:+.3f}% (t {n.mean() / (n.std(ddof=1) / len(n) ** .5):+.1f}, 이김 {(n > 0).mean():.0%}, {len(n)}번)" if len(n) > 4 else f"{len(n)}번뿐")
        print(f"  {d:.1f}초 뒤: 후하게 {cells[0]} · 박하게 {cells[1]}")


if __name__ == "__main__":
    sys.exit(main())
