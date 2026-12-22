"""#37 새 코인 미끄럼틀 — 과거 시험. 규칙·합격 기준은 docs/experiments.md 에 먼저 등록함.

    python scripts/exp37_new_coin_slide.py          # 결과까지
    python scripts/exp37_new_coin_slide.py --count  # 자료와 대상 수만 (수익률은 계산하지 않음)
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from autotrade.metrics import summarize  # noqa: E402
from autotrade.new_coin_slide import Rule, account, monthly_t, trades  # noqa: E402
from autotrade.new_perps import download, download_old, new_coins  # noqa: E402

FOLDER = ROOT / "data" / "cache" / "exp37"
SPLIT = pd.Timestamp("2024-01-01")
RULE = Rule()


def pct(v: float, d: int = 1) -> str:
    return "—" if pd.isna(v) else f"{v * 100:+.{d}f}%"


def main() -> None:
    download(FOLDER)
    k, f = pd.read_pickle(FOLDER / "klines.pkl"), pd.read_pickle(FOLDER / "funding.pkl")
    first = new_coins(k)
    print("새 코인", len(first), first.dt.year.value_counts().sort_index().to_dict())
    if "--count" in sys.argv:
        return
    t = trades(first, k, f, RULE)
    btc = k[k["symbol"] == "BTCUSDT"].set_index("date")
    days = btc.index[btc.index >= t["enter"].min()]
    eq, taken = account(t, days, RULE)
    print(f"거래 {len(t)} (자리가 없어 못 한 것 {len(t) - len(taken)}) · 끝난 까닭 {t['why'].value_counts().to_dict()} · 펀딩비 자료 없음 {int(t['no_funding'].sum())}")

    parts = {"전체": t, "앞": t[t["enter"] < SPLIT], "뒤": t[t["enter"] >= SPLIT]}
    st = {n: monthly_t(x) for n, x in parts.items()}
    for n, s in st.items():
        x = parts[n]
        print(f"  {n}: 거래 {s['n']} 달 {s['months']} · 평균 {pct(s['mean'], 2)} 가운데 {pct(s['median'], 2)} 이김 {s['win']:.0%} · t {s['t']:.2f} · 상위 3달 빼면 {pct(s['ex_top3'], 2)}"
              f" | 코인 {pct(x['coin'].mean(), 2)} 비트코인 {pct(x['hedge'].mean(), 2)} 펀딩 {pct(x['funding'].mean(), 2)} 비용 {pct(-x['cost'].mean(), 2)} | 가장 나쁜 거래 {pct(x['ret'].min(), 0)}")
    ok = {}
    print("  | | 총수익 | 연평균 | 흔들림 | 수익/흔들림 | 가장 크게 떨어졌을 때 |")
    for n, lo, hi in (("전체", days[0], days[-1]), ("앞", days[0], SPLIT - pd.Timedelta(days=1)), ("뒤", SPLIT - pd.Timedelta(days=1), days[-1])):
        a, b = summarize(eq[lo:hi], 365), summarize(btc["close"][lo:hi], 365)
        ok[n] = (a["cagr"] > 0, a["sharpe"] > b["sharpe"], a["max_drawdown"] > b["max_drawdown"])
        for who, m in (("#37", a), ("비트코인 그냥 보유", b)):
            print(f"  | {n} {who} | {pct(m['total_return'])} | {pct(m['cagr'])} | {m['volatility'] * 100:.1f}% | {m['sharpe']:.2f} | {pct(m['max_drawdown'])} |")
    crit = [ok["앞"][0] and ok["뒤"][0], st["전체"]["t"] >= 2.5, st["전체"]["ex_top3"] > 0, ok["앞"][1] and ok["뒤"][1], ok["앞"][2] and ok["뒤"][2]]
    print("  합격 기준 ①②③④⑤:", ["✓" if c else "✗" for c in crit], "→", "합격" if all(crit) else "탈락")

    print("참고(판정에 안 씀)")
    print("  해마다:", {int(y): f"{len(x)}번 {pct(x['ret'].mean())}" for y, x in t.groupby(t["enter"].dt.year)})
    print("  계좌 해마다:", {int(y): pct(v) for y, v in (eq.groupby(eq.index.year).last() / eq.groupby(eq.index.year).last().shift(1).fillna(eq.iloc[0]) - 1).items()})
    for n, r in {"비트코인 안 사기": replace(RULE, hedge=False), "10일 들기": replace(RULE, hold=10), "50일 들기": replace(RULE, hold=50),
                 "손절 없음": replace(RULE, stop=float("inf"))}.items():
        x = trades(first, k, f, r)
        s = monthly_t(x)
        print(f"  {n}: 거래 {s['n']} 평균 {pct(s['mean'], 2)} t {s['t']:.2f} 앞 {pct(x[x['enter'] < SPLIT]['ret'].mean(), 2)} 뒤 {pct(x[x['enter'] >= SPLIT]['ret'].mean(), 2)}")
    download_old(FOLDER)
    o = pd.read_pickle(FOLDER / "old.pkl").pivot(index="date", columns="symbol", values="open")
    keep = t[t["enter"] >= pd.Timestamp("2021-01-01")]
    end = keep["enter"] + pd.Timedelta(days=RULE.hold)
    old = (1 - o.reindex(end).to_numpy() / o.reindex(keep["enter"]).to_numpy())
    b = btc["open"].reindex(end).to_numpy() / btc["open"].reindex(keep["enter"]).to_numpy() - 1
    ctrl = pd.DataFrame(old).mean(axis=1).to_numpy() + b
    print(f"  2021년부터 같은 날 오래된 코인 {o.shape[1]}개로 했다면(비용·펀딩 전, 손절 없이): {pct(pd.Series(ctrl).mean(), 2)} / 새 코인은 같은 기준(코인+비트코인)으로 {pct((keep['coin'] + keep['hedge']).mean(), 2)}")


if __name__ == "__main__":
    main()
