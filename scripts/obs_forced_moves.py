"""관찰: 강제 청산·펀딩 정산·급등 순간의 단타 (docs/experiments.md '단타가 될 만한 순간 찾기'). 연습 기간만 받는다.

    python scripts/obs_forced_moves.py fetch    # 자료 받기(공개, 키 없음). 멈추면 이어 받음
    python scripts/obs_forced_moves.py          # 계산
"""

from __future__ import annotations

import io
import sys
import zipfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from urllib3.util.retry import Retry

from autotrade.new_perps import months, symbols

OUT = Path(__file__).resolve().parents[1] / "data" / "cache" / "forced"
BASE = "https://data.binance.vision/data/futures/um"
START, END, HALF = "2022-01", "2024-12", pd.Timestamp("2023-07-01")
TOP = 40
SKIP = {"USDCUSDT", "BUSDUSDT", "TUSDUSDT", "FDUSDUSDT", "USTUSDT", "BTCDOMUSDT", "DEFIUSDT", "BLUEBIRDUSDT", "FOOTBALLUSDT"}
BAR = pd.Timedelta(minutes=5)
COST, COST_BAD = 0.0030, 0.0050
GAP = 48  # 같은 코인은 4시간(5분봉 48개) 안에 다시 세지 않음


def session(n: int) -> requests.Session:
    s = requests.Session()
    wait = Retry(8, backoff_factor=1.0, status_forcelist=(429, 500, 502, 503, 504))  # 서버가 바쁘다고 하면 점점 길게 쉬었다 다시
    s.mount("https://", requests.adapters.HTTPAdapter(pool_connections=n, pool_maxsize=n, max_retries=wait))
    return s


def table(s: requests.Session, path: str, cols: list[int], names: list[str]) -> pd.DataFrame | None:
    r = s.get(f"{BASE}/{path}", timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        raw = z.read(z.namelist()[0])
    head = 0 if raw[:1].isalpha() else None
    return pd.read_csv(io.BytesIO(raw), header=head, usecols=cols).set_axis(names, axis=1)


def keep(s: requests.Session, f: Path, path: str, cols: list[int], names: list[str]) -> None:
    """없는 자료는 빈 표로 남겨 다시 묻지 않는다."""
    if f.exists():
        return
    d = table(s, path, cols, names)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    (pd.DataFrame(columns=names, dtype=float) if d is None else d).to_parquet(tmp)
    tmp.replace(f)


def universe() -> list[tuple[str, str]]:
    """(달, 코인): 앞달 거래대금 상위 TOP."""
    v = pd.concat([pd.read_parquet(f).assign(sym=f.name.split("_")[0], m=f.stem.split("_")[1]) for f in (OUT / "d").glob("*.parquet")])
    v = v.groupby(["m", "sym"])["qv"].sum().reset_index()
    out = []
    for m in pd.period_range(START, END, freq="M"):
        x = v[(v["m"] == str(m - 1)) & ~v["sym"].isin(SKIP) & (v["qv"] > 0)]
        out += [(str(m), c) for c in x.nlargest(TOP, "qv")["sym"]]
    return out


def fetch() -> None:
    n = 12
    s = session(n)
    ms = {str(p) for p in pd.period_range(pd.Period(START) - 1, pd.Period(END) - 1, freq="M")}
    with ThreadPoolExecutor(n) as ex:
        names = symbols(s)
        jobs = [(c, m) for c, have in zip(names, ex.map(lambda c: months(s, c), names)) for m in have if m in ms]  # 있는 달만 묻는다
        print("코인", len(names), "일봉 파일", len(jobs), flush=True)
        list(ex.map(lambda a: keep(s, OUT / "d" / f"{a[0]}_{a[1]}.parquet", f"monthly/klines/{a[0]}/1d/{a[0]}-1d-{a[1]}.zip", [0, 7], ["t", "qv"]), jobs))
        u = universe()
        print("코인·달", len(u), flush=True)
        list(ex.map(lambda a: keep(s, OUT / "k" / f"{a[1]}_{a[0]}.parquet", f"monthly/klines/{a[1]}/5m/{a[1]}-5m-{a[0]}.zip", [0, 1, 4, 7], ["t", "open", "close", "qv"]), u))
        list(ex.map(lambda a: keep(s, OUT / "f" / f"{a[1]}_{a[0]}.parquet", f"monthly/fundingRate/{a[1]}/{a[1]}-fundingRate-{a[0]}.zip", [0, 2], ["t", "rate"]), u))
    with ProcessPoolExecutor() as ex:  # 미결제약정은 T1 후보가 있는 날만
        days = {(c, t.strftime("%Y-%m-%d")) for (_, c), ts in zip(u, ex.map(drops, u, chunksize=20)) for t in ts for t in (t, t - pd.Timedelta(minutes=20))}
    print("미결제약정 받을 코인·날", len(days), flush=True)
    with ThreadPoolExecutor(n) as ex:
        list(ex.map(lambda a: keep(s, OUT / "oi" / f"{a[0]}_{a[1]}.parquet", f"daily/metrics/{a[0]}/{a[0]}-metrics-{a[1]}.zip", [0, 2], ["t", "oi"]), sorted(days)))


def bars(m: str, c: str) -> pd.DataFrame:
    d = pd.read_parquet(OUT / "k" / f"{c}_{m}.parquet")
    d.index = pd.to_datetime(d.pop("t").astype("int64"), unit="ms")
    d = d[~d.index.duplicated()].astype(float)
    return d.reindex(pd.date_range(m, periods=pd.Period(m).days_in_month * 288, freq=BAR))  # 빈 봉은 비워 둠


def usable(d: pd.DataFrame) -> np.ndarray:
    ok = np.zeros(len(d), bool)
    ok[288:-60] = True
    return ok


def drop_mask(d: pd.DataFrame) -> pd.Series:
    r = d["close"].pct_change(fill_method=None)
    sd = r.shift(3).rolling(288, min_periods=250).std() * 3**0.5
    r15 = d["close"] / d["close"].shift(3) - 1
    return (r15 <= -0.03) & (r15 <= -5 * sd) & usable(d)


def drops(a: tuple[str, str]) -> list[pd.Timestamp]:
    d = bars(*a)
    return list(d.index[drop_mask(d)] + BAR)  # 봉이 끝난 때


def oi_at(c: str, t: pd.Timestamp) -> float:
    f = OUT / "oi" / f"{c}_{t:%Y-%m-%d}.parquet"
    if not f.exists():
        return np.nan
    d = pd.read_parquet(f)
    x = d["oi"][pd.to_datetime(d["t"]).dt.floor("5min").eq(t)] if len(d) else []
    return float(x.iloc[0]) if len(x) and float(x.iloc[0]) > 0 else np.nan


def trades(a: tuple[str, str]) -> list[dict]:
    m, c = a
    d = bars(m, c)
    o, ok = d["open"].to_numpy(), usable(d)
    f = pd.read_parquet(OUT / "f" / f"{c}_{m}.parquet")
    f = pd.Series(f["rate"].to_numpy(float), index=pd.to_datetime(f["t"].astype("int64") // 60000, unit="m") if len(f) else pd.DatetimeIndex([]))
    out = []

    def add(kind: str, i: int, side: int, holds: tuple[int, int], **more) -> None:
        """i = 진입하는 봉(그 봉 시가). side +1 사기, −1 팔기."""
        for h, name in zip(holds, ("short", "long")):
            if not (o[i] > 0 and o[i + h] > 0):
                continue
            pay = f[(f.index > d.index[i]) & (f.index <= d.index[i + h])].sum()
            out.append({"kind": kind, "sym": c, "t": d.index[i], "hold": name, "gross": side * (o[i + h] / o[i] - 1) - side * pay, **more})

    def spaced(idx) -> list[int]:
        got: list[int] = []
        for i in idx:
            if not got or i - got[-1] >= GAP:
                got.append(int(i))
        return got

    seen = {"T1": -GAP, "T1_no": -GAP}
    for i in np.flatnonzero(drop_mask(d)):
        t = d.index[i] + BAR
        chg = oi_at(c, t) / oi_at(c, t - 3 * BAR) - 1
        kind = "T1" if chg <= -0.03 else "T1_no" if chg > -0.01 else None
        if kind and i - seen[kind] >= GAP:
            seen[kind] = i
            add(kind, i + 1, 1, (12, 48), oi=chg)
    for t, r in f.items():
        i = d.index.get_indexer([t.floor("5min") + BAR])[0]
        if abs(r) >= 0.002 and i >= 0 and ok[i]:
            add("T2", i, 1 if r > 0 else -1, (10, 46), rate=r)
    q = d["qv"].rolling(12).sum()
    up = (d["close"] / d["close"].shift(12) - 1 >= 0.05) & (q >= 8 * d["qv"].shift(12).rolling(288 - 12, min_periods=250).mean() * 12) & ok
    for i in spaced(np.flatnonzero(up)):
        add("T3_buy", i + 1, 1, (12, 48))
        add("T3_sell", i + 1, -1, (12, 48))
    return out


def t_day(x: pd.DataFrame, col: str) -> tuple[float, int]:
    g = x.groupby(x["t"].dt.normalize())[col].mean()
    return (g.mean() / (g.std(ddof=1) / len(g) ** 0.5) if len(g) > 2 else np.nan), len(g)


def report(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (kind, hold), x in d.groupby(["kind", "hold"]):
        x = x.assign(net=x["gross"] - COST)
        t, days = t_day(x, "net")
        by_day = x.groupby(x["t"].dt.normalize())["net"].sum()
        rest = x[~x["t"].dt.normalize().isin(by_day.nlargest(5).index)]
        a, b = x[x["t"] < HALF]["net"].mean(), x[x["t"] >= HALF]["net"].mean()
        r = {"n": len(x), "days": days, "gross%": x["gross"].mean() * 100, "net%": x["net"].mean() * 100, "median%": x["net"].median() * 100, "win": (x["net"] > 0).mean(), "t": t,
             "net50%": (x["gross"].mean() - COST_BAD) * 100, "first%": a * 100, "second%": b * 100, "no_top5%": rest["net"].mean() * 100, "worst%": x["net"].min() * 100}
        r["pass"] = bool(kind != "T1_no" and r["net%"] > 0 and t >= 3 and r["net50%"] > 0 and a > 0 and b > 0 and r["no_top5%"] > 0 and days >= 100)
        rows.append({"kind": kind, "hold": hold, **r})
    return pd.DataFrame(rows)


def main() -> None:
    if sys.argv[1:] == ["fetch"]:
        return fetch()
    u = universe()
    with ProcessPoolExecutor() as ex:
        d = pd.DataFrame([r for x in ex.map(trades, u, chunksize=20) for r in x])
    d.to_parquet(OUT / "trades.parquet")
    pd.set_option("display.width", 250, "display.max_columns", 30)
    print(f"코인·달 {len(u)}, 코인 {len({c for _, c in u})}개")
    print(report(d).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
