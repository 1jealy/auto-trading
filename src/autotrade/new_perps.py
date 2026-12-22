"""바이낸스 USDT 선물에 새로 올라온 계약의 첫 석 달 자료(#37). 공개 자료 보관소라 사라진 계약까지 들어 있다(생존 편향 없음)."""

from __future__ import annotations

import io
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests

LIST = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
FILES = "https://data.binance.vision"
UM = "data/futures/um/monthly"
KCOLS = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume"]


def symbols(session: requests.Session) -> list[str]:
    out, mark = [], ""
    while True:
        t = session.get(LIST, params={"delimiter": "/", "prefix": f"{UM}/klines/", "marker": mark}, timeout=30).text
        page = re.findall(rf"<Prefix>{UM}/klines/([^/<]+)/</Prefix>", t)
        out += page
        if "<IsTruncated>true" not in t or not page:
            return sorted({s for s in out if s.endswith("USDT")})
        mark = f"{UM}/klines/{page[-1]}/"


def months(session: requests.Session, symbol: str) -> list[str]:
    t = session.get(LIST, params={"prefix": f"{UM}/klines/{symbol}/1d/"}, timeout=30).text
    return sorted(set(re.findall(r"-1d-(\d{4}-\d\d)\.zip<", t)))


def _csv(session: requests.Session, path: str) -> pd.DataFrame | None:
    for _ in range(4):
        r = session.get(f"{FILES}/{quote(path)}", timeout=30)
        if r.status_code == 404:
            return None
        if r.ok:
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                raw = z.read(z.namelist()[0])
            head = 0 if raw[:1].isalpha() else None  # 예전 파일에는 제목 줄이 없다
            return pd.read_csv(io.BytesIO(raw), header=head)
    raise RuntimeError(f"자료를 받지 못함: {path}")


def klines(session: requests.Session, symbol: str, months_: list[str]) -> pd.DataFrame:
    parts = [_csv(session, f"{UM}/klines/{symbol}/1d/{symbol}-1d-{m}.zip") for m in months_]
    d = pd.concat([p.iloc[:, :8].set_axis(KCOLS, axis=1) for p in parts if p is not None])
    d["date"] = pd.to_datetime(d["open_time"].astype("int64"), unit="ms").dt.normalize()
    d.insert(0, "symbol", symbol)
    return d[["symbol", "date", "open", "high", "low", "close", "quote_volume"]].drop_duplicates("date")


def funding(session: requests.Session, symbol: str, months_: list[str]) -> pd.DataFrame:
    parts = [_csv(session, f"{UM}/fundingRate/{symbol}/{symbol}-fundingRate-{m}.zip") for m in months_]
    parts = [p.iloc[:, [0, 2]].set_axis(["t", "rate"], axis=1) for p in parts if p is not None]
    if not parts:
        return pd.DataFrame(columns=["symbol", "t", "rate"])
    f = pd.concat(parts)
    f["t"] = pd.to_datetime(f["t"].astype("int64"), unit="ms")
    f.insert(0, "symbol", symbol)
    return f


def download(folder: Path, first: int = 3, workers: int = 24) -> None:
    """계약마다 처음 first 달(비트코인은 전부)의 일봉과 펀딩비를 표 두 개로 저장. 이미 있으면 그대로 둔다."""
    if (folder / "klines.pkl").exists() and (folder / "funding.pkl").exists():
        return
    folder.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.mount("https://", requests.adapters.HTTPAdapter(pool_connections=workers, pool_maxsize=workers))
    with ThreadPoolExecutor(workers) as ex:
        ms = dict(zip(names := symbols(s), ex.map(lambda x: months(s, x), names)))
        want = {k: (v if k == "BTCUSDT" else v[:first]) for k, v in ms.items() if v}
        k = list(ex.map(lambda x: klines(s, x, want[x]), want))
        f = list(ex.map(lambda x: funding(s, x, want[x]), want))
    pd.concat(k, ignore_index=True).to_pickle(folder / "klines.pkl")
    pd.concat([x for x in f if len(x)], ignore_index=True).to_pickle(folder / "funding.pkl")


# ---------------------------------------------------------------- 코인만 고르기
STOCK_ERA = pd.Timestamp("2025-10-01")  # 이때부터 주식·지수·원자재 선물이 섞여 올라왔다
WEEKEND_MIN = 0.45  # 주말 거래대금이 평일의 45% 이하면 코인이 아님(주식·원자재는 주말에 거의 안 함)
# 위 기준으로 안 걸러지는 주식·지수·환율·상장 전 회사와, 값이 고정됐거나 지수인 계약 (결과를 보기 전에 고정)
NOT_COINS = {f"{x}USDT" for x in ("ANTHROPIC IWM XLE XBI TZA USDBRL MOONSHOT EIDO IBIT JNJ OURA ZCSH XAUT PAXG USDC BTCDOM DEFI "
                                  "FOOTBALL BLUEBIRD BTC").split()}


def new_coins(k: pd.DataFrame) -> pd.Series:
    """새로 올라온 코인 → 첫 거래일. 자료 보관소가 시작한 달(2020-01)에 이미 있던 것은 언제 올라왔는지 몰라서 뺀다."""
    first = k.groupby("symbol")["date"].min()
    weekend = k["date"].dt.dayofweek >= 5
    med = k.groupby(["symbol", weekend])["quote_volume"].median().unstack()
    stock = (first >= STOCK_ERA) & ~(med[True] / med[False] > WEEKEND_MIN)
    old = first < pd.Timestamp("2020-02-01")
    return first[~stock & ~old & ~first.index.isin(NOT_COINS)].sort_values(kind="stable")


def download_old(folder: Path, workers: int = 24) -> None:
    """참고용: 2020-01 에 이미 있던 오래된 코인들의 전체 일봉(new_coins 에서 뺀 것)."""
    if (folder / "old.pkl").exists():
        return
    s = requests.Session()
    s.mount("https://", requests.adapters.HTTPAdapter(pool_connections=workers, pool_maxsize=workers))
    k = pd.read_pickle(folder / "klines.pkl")
    first = k.groupby("symbol")["date"].min()
    names = [x for x in first.index[first < pd.Timestamp("2020-02-01")] if x != "BTCUSDT"]
    jobs = [(x, m) for x in names for m in months(s, x)]
    with ThreadPoolExecutor(workers) as ex:
        parts = list(ex.map(lambda j: klines(s, j[0], [j[1]]), jobs))
    pd.concat(parts, ignore_index=True).to_pickle(folder / "old.pkl")
