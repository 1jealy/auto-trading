"""#42 오르는 흐름에서만 사는 콜옵션: 과거 시험(docs/experiments.md 의 #42).

    python scripts/exp42_trend_call.py load   # 자료만 받아 확인(수익률 계산 안 함)
    python scripts/exp42_trend_call.py run    # 등록한 시험 한 번
"""

from __future__ import annotations

import io
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

from autotrade import trend_call as tc

START, END = "2021-03-24", "2026-11-30"
CACHE = Path(__file__).resolve().parents[1] / "data" / "cache" / "exp42"
DAY = 86_400_000


def _get(name: str, **q) -> dict:
    r = requests.get(f"https://www.deribit.com/api/v2/public/{name}", params=q, timeout=30)
    r.raise_for_status()
    return r.json()["result"]


def _month(a: tuple[str, str]) -> pd.DataFrame:
    s, m = a
    r = requests.get(f"https://data.binance.vision/data/futures/um/monthly/fundingRate/{s}/{s}-fundingRate-{m}.zip", timeout=30)
    r.raise_for_status()
    z = zipfile.ZipFile(io.BytesIO(r.content))
    return pd.read_csv(z.open(z.namelist()[0]))


def load(coin: str) -> pd.DataFrame:
    f = CACHE / f"{coin}.csv"
    if not f.exists():
        a, b = (int(pd.Timestamp(x, tz="UTC").timestamp() * 1000) for x in (START, END))
        rows, end = [], b
        while end:
            r = _get("get_volatility_index_data", currency=coin, start_timestamp=a, end_timestamp=end, resolution="1D")
            rows, end = rows + r["data"], r.get("continuation")
        vol = pd.DataFrame(rows).drop_duplicates(0).set_index(0)[1].rename("vol")  # 1 = 그날 시가
        px = []
        for i in range(a - 100 * DAY, b + DAY, 700 * DAY):
            r = _get("get_tradingview_chart_data", instrument_name=f"{coin}-PERPETUAL", start_timestamp=i, end_timestamp=min(b + DAY - 1, i + 699 * DAY + DAY - 1), resolution="1D")
            px.append(pd.DataFrame({"open": r["open"], "close": r["close"]}, index=r["ticks"]))
        p = pd.concat(px)
        p = p[~p.index.duplicated()].sort_index()
        assert (p.index % DAY == 8 * 3_600_000).all()  # 하루가 08:00(UTC)에 시작. 옵션 만기 시각과 같다
        p.index = p.index // DAY * DAY  # DVOL 은 같은 날 00:00 값이라 사는 때 이미 아는 값이다
        with ThreadPoolExecutor(8) as ex:
            fu = pd.concat(ex.map(_month, [(f"{coin}USDT", str(m)) for m in pd.period_range(START[:7], END[:7], freq="M")]))
        fu = fu.groupby(fu["calc_time"] // DAY * DAY)["last_funding_rate"].sum().rename("funding")
        d = p.join(vol).join(fu)
        d.index = pd.to_datetime(d.index, unit="ms")
        CACHE.mkdir(parents=True, exist_ok=True)
        d.to_csv(f, index_label="day")
    d = pd.read_csv(f, index_col="day", parse_dates=True)
    assert len(d) == (d.index[-1] - d.index[0]).days + 1, "빠진 날이 있음"
    d["go"] = tc.signal(d["close"])
    return d


def window(d: pd.DataFrame) -> pd.DataFrame:
    return d[START:END].copy()


def judge(d: pd.DataFrame, cheap: float = 1.0) -> dict:
    eq, log = tc.calls(d, cheap=cheap)
    rivals = {"㉠ 1배 보유": tc.lever(d, 1, False, False), "㉡ 60일선 1배": tc.lever(d, 1, True, False),
              "㉢ 60일선 2배 선물": tc.lever(d, 2, True, True), "㉣ 콜 계속 사기": tc.calls(d, trend=False, cheap=cheap)[0]}
    s, rs = tc.stats(eq), {k: tc.stats(v) for k, v in rivals.items()}
    best = max(range(len(log)), key=lambda j: (log[j]["got"] - log[j]["paid"]) / log[j]["account"])
    without = tc.calls(d, cheap=cheap, skip=best)[0].iloc[-1]
    shifts = [tc.stats(tc.calls(d, start=k, cheap=cheap)[0])["cagr"] for k in range(30)]
    ok = [s["cagr"] > 0, all(s["cagr"] > r["cagr"] for r in rs.values()), s["mdd"] > rs["㉠ 1배 보유"]["mdd"], without > 1, sum(c > 0 for c in shifts) >= 20]
    return {"eq": eq, "log": log, "s": s, "rivals": rivals, "rs": rs, "best": log[best], "without": without - 1, "shifts": shifts, "ok": ok}


def main(what: str) -> None:
    for coin in ("BTC", "ETH"):
        d = load(coin)
        w = window(d)
        print(f"\n== {coin} {w.index[0].date()} ~ {w.index[-1].date()} {len(w)}일 · 빈칸 DVOL {int(w['vol'].isna().sum())} 펀딩비 {int(w['funding'].isna().sum())} 신호 앞 자료 {(w.index[0] - d.index[0]).days}일")
        if what != "run":
            continue
        r = judge(w)
        for k, x in {"#42 규칙": r["s"], **r["rs"]}.items():
            print(f"{k:<12} 연평균 {x['cagr']:+.1%} 흔들림 {x['vol']:.1%} 수익/흔들림 {x['ratio']:.2f} 최대 하락 {x['mdd']:.1%} 1,000만→{x['end'] * 1000:,.0f}만")
        m = pd.Series([x["mult"] for x in r["log"]])
        print(f"옵션 {len(m)}번, 0원 {(m == 0).mean():.0%}, 산 값보다 번 것 {(m > 1).mean():.0%}, 평균 {m.mean():.2f}배, 최고 {m.max():.1f}배({r['best']['in'].date()})")
        print(f"기준 {['통과' if x else '미달' for x in r['ok']]} · 최고 하나 빼면 누적 {r['without']:+.1%} · 시작일 30가지 중 플러스 {sum(c > 0 for c in r['shifts'])}, 연평균 {min(r['shifts']):+.1%}~{max(r['shifts']):+.1%}, 가운데 {pd.Series(r['shifts']).median():+.1%}")
        y = pd.DataFrame({"#42": r["eq"], **r["rivals"]})
        print((y.groupby(y.index.year).last() / y.groupby(y.index.year).last().shift(1, fill_value=1) - 1).map(lambda v: f"{v:+.0%}").to_string())
        a, c = tc.stats(tc.calls(w, monthly=True)[0]), judge(w, 0.8)
        print(f"참고: 매달 1일만 연평균 {a['cagr']:+.1%}, 최대 하락 {a['mdd']:.1%} / 20% 싸게 연평균 {c['s']['cagr']:+.1%} (㉣ {c['rs']['㉣ 콜 계속 사기']['cagr']:+.1%}) 기준 {['통과' if x else '미달' for x in c['ok']]}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "load")
