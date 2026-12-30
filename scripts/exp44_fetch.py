"""#44·#45 자료 받기: 업비트 원화 상장 시각, 바이낸스 선물 1분봉·펀딩비, 미국 물가·금리 발표일. 모두 공개 자료(키 없음).

    python scripts/exp44_fetch.py

업비트 상장 시각은 '첫 1분봉'으로 안다(공지 사이트는 자동 접속을 막아 두어 쓰지 않는다). 처음 받을 때 8분쯤 걸린다.
"""

from __future__ import annotations

import io
import re
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

OUT = Path(__file__).resolve().parents[1] / "data" / "cache" / "exp44"
VISION = "https://data.binance.vision/data/futures/um"
S = requests.Session()
S.headers["User-Agent"] = "research"
_lock, _last = threading.Lock(), [0.0]
RENAMED = {"KRW-MEME2": "MEME"}
# 물가 발표일(1~12월): 미국 예산관리국의 연간 일정표 PDF(whitehouse.gov 보관소의 pfei_schedule_release_dates_연도.pdf). 2025년부터는 뉴욕 연준 달력
CPI_DAYS = {2020: (14, 13, 11, 10, 12, 10, 14, 12, 11, 13, 12, 10), 2021: (13, 10, 10, 13, 12, 10, 13, 11, 14, 13, 10, 10),
            2022: (12, 10, 10, 12, 11, 10, 13, 10, 13, 13, 10, 13), 2023: (12, 14, 14, 12, 10, 13, 12, 10, 13, 12, 14, 12),
            2024: (11, 13, 12, 10, 15, 12, 11, 14, 11, 10, 13, 11)}
UNPLANNED = {"2020-03-03", "2020-03-15", "2020-03-23", "2020-03-31", "2020-08-27", "2025-08-22"}  # 정기 회의가 아닌 연준 발표
# 연준 달력은 원래 예정일이라, 정부가 문을 닫아 미뤄지거나 없어진 물가 발표를 고친다(그 시각에 거래량이 튀었는지로 확인)
MOVED = {"2025-10-15": "2025-10-24", "2025-11-13": None, "2026-02-11": "2026-02-13"}
START, END = "2020-01-01", "2026-11-28"  # 펀딩비가 달 단위 파일이라 11월까지만


def upbit(path: str, **q):
    for _ in range(8):
        with _lock:
            time.sleep(max(0.0, 0.13 - (time.time() - _last[0])))
            _last[0] = time.time()
        r = S.get("https://api.upbit.com/v1/" + path, params=q, timeout=20)
        if r.status_code == 200:
            return r.json()
        time.sleep(1)
    raise RuntimeError((path, r.status_code))


def first_minute(market: str) -> pd.Timestamp:
    to, day = {}, None
    while d := upbit("candles/days", market=market, count=200, **to):
        day = d[-1]["candle_date_time_utc"]
        to = {"to": day + "Z"}
        if len(d) < 200:
            break
    end = pd.Timestamp(day) + pd.Timedelta(days=1)
    while d := upbit("candles/minutes/1", market=market, count=200, to=end.strftime("%Y-%m-%dT%H:%M:%SZ")):
        end = pd.Timestamp(d[-1]["candle_date_time_utc"])
        if len(d) < 200:
            break
    return end


def unzip(url: str, f: Path) -> bool:
    if f.exists():
        return True
    r = S.get(url, timeout=60)
    if r.status_code == 404:
        return False
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(z.read(z.namelist()[0]))
    return True


def day_file(sym: str, day: pd.Timestamp) -> bool:
    d = day.strftime("%Y-%m-%d")
    return unzip(f"{VISION}/daily/klines/{sym}/1m/{sym}-1m-{d}.zip", OUT / "k" / f"{sym}-{d}.csv")


def match(a: tuple[str, pd.Timestamp]) -> dict:
    """상장 7일 전에 이미 있던 선물의 이름과, 상장 47시간 뒤 업비트 달러값 ÷ 선물값(이름만 같은 다른 코인 거르기)."""
    m, t = a
    c = RENAMED.get(m, m[4:])
    for mult in (1, 1000, 1_000_000):
        for s in (f"{mult}{c}USDT" if mult > 1 else f"{c}USDT", *((f"1M{c}USDT",) if mult == 1_000_000 else ())):
            if not all(day_file(s, t + pd.Timedelta(days=k)) for k in (-7, -6, 0, 1, 2)):
                continue
            for p in sorted({str((t + pd.Timedelta(days=k)).to_period("M")) for k in (-7, 1, 2)}):
                unzip(f"{VISION}/monthly/fundingRate/{s}/{s}-fundingRate-{p}.zip", OUT / "f" / f"{s}-{p}.csv")
            at = t + pd.Timedelta(hours=47)  # 상장 직후에는 업비트만 몇 배 비싸기도 해서, 가라앉은 뒤 값으로 '같은 코인인지'만 본다
            q = {"count": 1, "to": (at + pd.Timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")}
            u, b = (upbit("candles/minutes/1", market=x, **q)[0]["trade_price"] for x in (m, "KRW-BTC"))
            px = lambda sym: klines(sym, at).loc[at, "open"]  # noqa: E731
            day_file("BTCUSDT", at)
            return {"market": m, "t": t, "sym": s, "ratio": u / (b / px("BTCUSDT")) / (px(s) / mult)}
    return {"market": m, "t": t, "sym": None, "ratio": None}


COLS = ["open_time", "open", "high", "low", "close", "volume"]


def read(f: Path) -> pd.DataFrame:
    """1분봉 CSV 읽기. 한 번 읽은 것은 옆에 parquet 으로 두고 다음부터 그것을 읽는다(값은 같고 훨씬 빠름). 원본 CSV 는 지우지 않는다."""
    q = f.with_suffix(".parquet")
    if q.exists() and q.stat().st_mtime_ns >= f.stat().st_mtime_ns:
        return pd.read_parquet(q)
    d = _read_csv(f)
    tmp = q.with_name(f"{q.name}.{threading.get_ident()}.tmp")  # 쓰다 멈춰도 반쪽 파일이 남지 않게
    d.to_parquet(tmp)
    tmp.replace(q)
    return d


def _read_csv(f: Path) -> pd.DataFrame:
    d = pd.read_csv(f, header=None, usecols=range(6), names=COLS, dtype=str)
    d = d[d["open_time"].str.isdigit()].astype(float)
    d.index = pd.to_datetime(d.pop("open_time"), unit="ms")
    return d


def klines(sym: str, *days: pd.Timestamp) -> pd.DataFrame:
    return pd.concat([read(OUT / "k" / f"{sym}-{d}.csv") for d in sorted({x.strftime("%Y-%m-%d") for x in days})])


def funding(sym: str, a: pd.Timestamp, b: pd.Timestamp) -> pd.Series:
    fs = [f for p in sorted({str(a.to_period("M")), str(b.to_period("M"))}) if (f := OUT / "f" / f"{sym}-{p}.csv").exists()]
    if not fs:
        return pd.Series(dtype=float)
    d = pd.concat([pd.read_csv(f) for f in fs])
    s = pd.Series(d["last_funding_rate"].to_numpy(float), index=pd.to_datetime(d["calc_time"] // 60000, unit="m"))
    return s[(s.index > a) & (s.index <= b)]


def macro() -> pd.DataFrame:
    """물가(2024년까지 예산관리국 일정표, 그 뒤는 뉴욕 연준이 보관한 그달 달력, 08:30)와 예정된 금리 발표(연준, 14:00). 시각은 뉴욕 시간 → UTC."""
    def month(p: pd.Period) -> list[tuple[str, str]]:
        r = S.get(f"https://www.newyorkfed.org/research/calendars/i-{p.strftime('%b%y').lower()}.html", timeout=30)
        if r.status_code != 200 or "cpi" not in r.text.lower():
            r = S.get(f"https://www.newyorkfed.org/research/calendars/i-{p.strftime('%b%y').lower()}print.html", timeout=30)
        out = []
        for cell in re.split(r"(?i)<td\b", r.text):
            if re.search(r"(?i)cpi\.(toc|nr0)|>\s*Consumer Price Index", cell):
                m = re.search(r"^[^>]*>\s*(?:<[^>]+>\s*)*(\d{1,2})\b", cell)
                if m:
                    out.append((f"{p}-{int(m[1]):02d}", "CPI"))
        return out
    with ThreadPoolExecutor(6) as ex:
        rows = [x for r in ex.map(month, pd.period_range("2025-01", END[:7], freq="M")) for x in r]
    rows += [(f"{y}-{m:02d}-{d:02d}", "CPI") for y, v in CPI_DAYS.items() for m, d in enumerate(v, 1)]
    text = "".join(S.get(f"https://www.federalreserve.gov/monetarypolicy/{u}.htm", timeout=30).text for u in ("fomchistorical2020", "fomccalendars"))
    rows += [(f"{d[:4]}-{d[4:6]}-{d[6:]}", "FOMC") for d in sorted(set(re.findall(r"monetary(\d{8})a1?\.htm", text)))]
    rows = [(MOVED.get(d, d) if k == "CPI" else d, k) for d, k in rows if d not in UNPLANNED]
    rows = [r for r in rows if r[0]]
    d = pd.DataFrame(rows, columns=["day", "kind"]).drop_duplicates()
    ny = pd.to_datetime(d["day"] + d["kind"].map({"CPI": " 08:30", "FOMC": " 14:00"})).dt.tz_localize("America/New_York")
    d["t"] = ny.dt.tz_convert("UTC").dt.tz_localize(None)
    return d[(d["day"] >= START) & (d["day"] <= END)].sort_values("t").reset_index(drop=True)


def main() -> None:
    f = OUT / "upbit_first.csv"
    if not f.exists():
        ms = [x["market"] for x in upbit("market/all") if x["market"].startswith("KRW-")]
        OUT.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(6) as ex:
            pd.DataFrame({"market": ms, "first": list(ex.map(first_minute, ms))}).to_csv(f, index=False)
    u = pd.read_csv(f, parse_dates=["first"])
    u = u[(u["first"] >= START) & (u["first"] < END)]
    with ThreadPoolExecutor(12) as ex:
        e = pd.DataFrame(ex.map(match, zip(u["market"], u["first"])))
        list(ex.map(lambda p: unzip(f"{VISION}/monthly/klines/BTCUSDT/1m/BTCUSDT-1m-{p}.zip", OUT / "btc" / f"{p}.csv"), pd.period_range(START[:7], END[:7], freq="M")))
        list(ex.map(lambda p: unzip(f"{VISION}/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-{p}.zip", OUT / "f" / f"BTCUSDT-{p}.csv"), pd.period_range(START[:7], END[:7], freq="M")))
    e.to_csv(OUT / "listings.csv", index=False)
    macro().to_csv(OUT / "macro.csv", index=False)


if __name__ == "__main__":
    main()
