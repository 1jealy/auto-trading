"""관찰: 해외가 3초에 크게 오른 뒤 업비트에서 샀다면 비용을 넘었나 (과거 1초 자료). 방법은 docs/experiments.md 에 먼저 적어 둠.

    python scripts/obs_lag_study.py fetch     # 신호를 찾고 그 앞뒤 업비트 1초봉을 받음 (data/cache/lag/)
    python scripts/obs_lag_study.py report    # 표를 만듦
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
START, MID, END = "2026-10-01", "2026-11-10", "2026-12-20"
BASE = ["BTC", "ETH", "XRP", "SOL"]  # #17·#18 이 보는 코인
MORE = ["DOGE", "ADA", "TRX", "LINK", "AVAX", "DOT", "SUI", "HBAR", "BCH", "ETC", "XLM", "NEAR"]  # 결과를 보기 전에 정함
FLOOR = {**{c: 0.0015 for c in BASE}, **{c: 0.0025 for c in MORE}}
BEFORE, AFTER = 10, 65
UA = {"User-Agent": "Mozilla/5.0 (research)"}
S = requests.Session()
S.mount("https://", requests.adapters.HTTPAdapter(pool_maxsize=16))


def signals(coin: str, day: str) -> list[dict]:
    """바이낸스 현물 1초 종가로 3초 상승 신호를 찾는다. t = 신호를 알 수 있는 시각(그 초가 끝난 때)."""
    for k in range(4):
        try:
            r = S.get(f"https://data.binance.vision/data/spot/daily/klines/{coin}USDT/1s/{coin}USDT-1s-{day}.zip", headers=UA, timeout=120)
            break
        except requests.RequestException:
            time.sleep(2 ** k)
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    df = pd.read_csv(io.BytesIO(z.read(z.namelist()[0])), header=None, usecols=[0, 4], names=["t", "c"])
    t = df["t"].to_numpy(dtype="int64")
    sec = t // (10**6 if t.max() > 10**14 else 10**3)
    p = pd.Series(df["c"].to_numpy(float), index=sec)
    p = p[~p.index.duplicated()].reindex(np.arange(sec[0], sec[-1] + 1)).ffill()
    v, s0 = p.to_numpy(), int(p.index[0])
    r3 = v[3:] / v[:-3] - 1
    out, last = [], -10**9
    for i in np.flatnonzero(r3 >= FLOOR[coin]) + 3:
        if i - last >= 60 and i - BEFORE >= 0 and i + AFTER < len(v):  # 같은 코인은 60초에 한 번(첫 신호)
            out.append({"coin": coin, "t": s0 + int(i) + 1, "move": float(v[i] / v[i - 3] - 1),
                        "g": [float(x) for x in v[i - BEFORE:i + AFTER]]})
            last = i
    return out


LOCK, LAST = threading.Lock(), [0.0]


def upbit(coin: str, t: int) -> list | None:
    """[t-BEFORE-1, t+AFTER-1) 초의 업비트 종가. 거래 없는 초는 직전 값."""
    to = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t + AFTER - 1))
    for k in range(6):
        with LOCK:
            time.sleep(max(0.0, LAST[0] + 0.115 - time.time()))
            LAST[0] = time.time()
        try:
            r = S.get("https://api.upbit.com/v1/candles/seconds", params={"market": f"KRW-{coin}", "to": to, "count": 200}, headers=UA, timeout=15)
        except requests.RequestException:
            continue
        if r.status_code == 200:
            break
        time.sleep(1 + k)
    else:
        return None
    rows = {int(pd.Timestamp(x["candle_date_time_utc"]).timestamp()): x["trade_price"] for x in r.json()}
    s = pd.Series(rows).sort_index()
    want = np.arange(t - 1 - BEFORE, t - 1 + AFTER)
    s = s.reindex(np.union1d(s.index, want)).ffill().reindex(want)
    return None if s.isna().any() else [float(x) for x in s]


def fetch() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    days = [d.strftime("%Y-%m-%d") for d in pd.date_range(START, END)]
    for coin in BASE + MORE:
        path = OUT / f"{coin}.json"
        if path.exists():
            continue
        with ThreadPoolExecutor(6) as ex:
            ev = [e for part in ex.map(lambda d: signals(coin, d), days) for e in part]
            for e, u in zip(ev, ex.map(lambda e: upbit(coin, e["t"]), ev)):
                e["u"] = u
        path.write_text(json.dumps(ev))
        print(time.strftime("%H:%M:%S"), coin, len(ev), "못 받음", sum(e["u"] is None for e in ev), flush=True)


def spreads() -> dict[str, float]:
    """호가 차이(가운데 값 대비)의 가운데 값 — 지금 업비트에서 5분 동안 잰다. 과거 호가 기록은 없다."""
    path = OUT / "spreads.json"
    if path.exists():
        return json.loads(path.read_text())
    got: dict[str, list] = {}
    for _ in range(60):
        for x in S.get("https://api.upbit.com/v1/orderbook", params={"markets": ",".join(f"KRW-{c}" for c in BASE + MORE)}, timeout=15).json():
            u = x["orderbook_units"][0]
            got.setdefault(x["market"][4:], []).append((u["ask_price"] - u["bid_price"]) / ((u["ask_price"] + u["bid_price"]) / 2))
        time.sleep(5)
    out = {c: float(np.median(v)) for c, v in got.items()}
    path.write_text(json.dumps(out))
    return out


def report() -> None:
    sp = spreads()
    ev = [e for c in BASE + MORE if (OUT / f"{c}.json").exists() for e in json.loads((OUT / f"{c}.json").read_text()) if e["u"]]
    for e in ev:
        e["u"], e["g"] = np.array(e["u"]), np.array(e["g"])
        e["lag"] = e["move"] - (e["u"][BEFORE] / e["u"][BEFORE - 3] - 1)
        e["spread"] = sp[e["coin"]]
    mid = pd.Timestamp(MID).timestamp()

    def stat(rows, delay: int, hold: int, fee: float = 0.001, spread: float = 1.0):
        if len(rows) < 20:
            return None
        rows = sorted(rows, key=lambda e: e["t"])
        net = np.array([e["u"][BEFORE + delay + hold] / e["u"][BEFORE + delay] - 1 - fee - spread * e["spread"] for e in rows])
        t = np.array([e["t"] for e in rows])
        grp = np.cumsum(np.r_[True, np.diff(t) > 60])  # 60초 안에 이어진 신호는 한 사건
        m = pd.Series(net).groupby(grp).mean()
        half = t < mid
        return {"n": len(rows), "events": len(m), "net": net.mean(), "t": m.mean() / (m.std() / np.sqrt(len(m))), "win": (net > 0).mean(),
                "h1": net[half].mean() if half.any() else np.nan, "h2": net[~half].mean() if (~half).any() else np.nan}

    def show(title, rows):
        print(f"\n## {title} — 신호 {len(rows)}번")
        if not rows:
            return
        catch = {k: np.mean([(e["u"][BEFORE + k] / e["u"][BEFORE - 3] - 1) / e["move"] for e in rows]) for k in (0, 1, 2, 3, 5, 10, 30, 60)}
        print("  해외 오름폭 중 업비트가 따라온 몫:", " ".join(f"{k}초 {v:.0%}" for k, v in catch.items()))
        for delay in (0, 1):
            for hold in (5, 10, 30, 60):
                if delay + hold >= AFTER:
                    continue
                a, z = stat(rows, delay, hold), stat(rows, delay, hold, fee=0.0)
                if a:
                    print(f"  {'즉시(상한)' if delay == 0 else '1초 뒤'} 사서 {hold:2d}초: 순 {a['net'] * 100:+.3f}% t {a['t']:+.1f} 이김 {a['win']:.0%} "
                          f"앞/뒤 {a['h1'] * 100:+.3f}/{a['h2'] * 100:+.3f} · 수수료 0이면 {z['net'] * 100:+.3f}% t {z['t']:+.1f} (사건 {a['events']})")

    print("호가 차이:", {c: f"{v * 100:.3f}%" for c, v in sp.items()})
    base, more = [e for e in ev if e["coin"] in BASE], [e for e in ev if e["coin"] in MORE]
    show("#17 비슷하게 (해외 +0.35%, 뒤처짐 0.20%p)", [e for e in base if e["move"] >= .0035 and e["lag"] >= .002])
    show("#18 비슷하게 (해외 +0.15%, 뒤처짐 ≥ 호가 차이+0.15%p)", [e for e in base if e["lag"] >= e["spread"] + .0015])
    for th in (.0015, .0025, .0035, .005):
        show(f"코인 4개, 해외 +{th * 100:.2f}% 전부", [e for e in base if e["move"] >= th])
    for th in (.0025, .005):
        show(f"다른 코인 12개, 해외 +{th * 100:.2f}% 전부", [e for e in more if e["move"] >= th])
    show("다른 코인 12개, 뒤처짐 ≥ 호가 차이+0.15%p", [e for e in more if e["lag"] >= e["spread"] + .0015])


if __name__ == "__main__":
    {"fetch": fetch, "report": report}[sys.argv[1]]()
