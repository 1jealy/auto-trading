"""#35 강제로 팔리는 아침 — 과거 시험. 규칙·합격 기준은 docs/experiments.md 에 먼저 등록함.

    python scripts/exp35_forced_open.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from autotrade.forced_open import account, stats, trades  # noqa: E402
from autotrade.metrics import compare  # noqa: E402
from autotrade.paper.slow import ETF_COSTS as COSTS  # noqa: E402  (한쪽 수수료 0.015% + 체결 손해 0.05%, 세금 0)

SPLIT, END = "2021-01-01", "2026-10-31"
CASES = {"A": ("KQ11", "229200", "KODEX 코스닥150", "2015-10-01"), "B": ("KS11", "069500", "KODEX 200", "2009-05-01")}
CACHE = ROOT / "data" / "cache" / "exp35"


def cached(name: str, fn) -> pd.DataFrame:
    path = CACHE / f"{name}.pkl"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        fn().to_pickle(path)
    return pd.read_pickle(path)


def fdr_frame(code: str, start: str) -> pd.DataFrame:
    import FinanceDataReader as fdr

    return fdr.DataReader(code, start, END)[["Open", "Close"]].astype(float)


def yahoo_early() -> pd.DataFrame:
    """KODEX 200 의 2014-10 이전(네이버에 없는 구간). 겹치는 구간에서 시가÷종가가 네이버와 0.04% 안에서 같음을 확인했다."""
    r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/069500.KS", headers={"User-Agent": "Mozilla/5.0 (research)"},
                     params={"period1": 1230768000, "period2": 1412121600, "interval": "1d"}, timeout=30).json()["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    idx = (pd.to_datetime(r["timestamp"], unit="s") + pd.Timedelta(hours=9)).normalize()
    return pd.DataFrame({"Open": q["open"], "Close": q["close"]}, index=idx).dropna()


def load(case: str):
    ix, etf, _, start = CASES[case]
    index = cached(ix, lambda: fdr_frame(ix, "2009-04-01"))["Close"]
    e = cached(etf, lambda: fdr_frame(etf, "2014-10-02"))
    if case == "B":
        old = cached("069500_early", yahoo_early)
        e = pd.concat([old[old.index < e.index[0]], e])
    return index[index.index >= pd.Timestamp(start)], e[e.index >= pd.Timestamp(start)]


def pct(v, d=2) -> str:
    return "—" if v is None or pd.isna(v) else f"{v * 100:+.{d}f}%"


def curve_line(name: str, m: pd.Series) -> str:
    return f"| {name} | {pct(m['total_return'], 1)} | {pct(m['cagr'], 1)} | {m['volatility'] * 100:.1f}% | {m['sharpe']:.2f} | {pct(m['max_drawdown'], 1)} |"


def main() -> None:
    for case, (_, _, name, start) in CASES.items():
        index, etf = load(case)
        t = trades(index, etf, COSTS)
        early, late = t[t["day"] < SPLIT], t[t["day"] >= SPLIT]
        day = (etf["Close"] / etf["Open"] - 1).drop(t["day"])
        usual = {"앞": day[day.index < SPLIT].mean(), "뒤": day[day.index >= SPLIT].mean()}
        print(f"\n## {case}. {name} ({start} ~ {END}) — 자료가 없어 뺀 신호 {t.attrs['missing']}번")
        s = {k: stats(v) for k, v in (("전체", t), ("앞", early), ("뒤", late))}
        for k, v in s.items():
            print(f"  {k}: 거래 {v['n']} 사건 {v['events']} · 비용 전 {pct(v['gross'])} · 순 {pct(v['net'])} · 이김 {v['win']:.0%} · t {v['t']:.2f} · 상위 3사건 빼면 {pct(v['ex_top3'])}")
        print("  평소 낮(비용 전):", {k: pct(v, 3) for k, v in usual.items()})
        ok = [s["앞"]["net"] > 0 and s["뒤"]["net"] > 0, s["전체"]["t"] >= 2.5, s["전체"]["ex_top3"] > 0,
              s["앞"]["gross"] > usual["앞"] and s["뒤"]["gross"] > usual["뒤"]]
        print("  합격 기준 ①②③④:", ["✓" if x else "✗" for x in ok], "→", "합격" if all(ok) else "탈락")
        print("  참고 — 다른 날에 했다면(순):", {f"{w}일 뒤": pct(stats(trades(index, etf, COSTS, wait=w))["net"]) for w in (1, 2, 3, 4)})
        print("  연도별 거래:", t.groupby(t["day"].dt.year)["net"].agg(["count", "mean"]).assign(mean=lambda x: (x["mean"] * 100).round(2)).T.to_dict())
        print("  | | 총수익 | 연평균 | 흔들림 | 수익/흔들림 | 가장 크게 떨어졌을 때 |")
        for who, m in compare({"#35": account(t, etf.index), f"{name} 그냥 보유": etf["Close"]}).iterrows():
            print(" ", curve_line(who, m))


if __name__ == "__main__":
    main()
