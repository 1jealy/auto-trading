"""#39 공모주 첫날 팔기 (과거 시험). 규칙·합격 기준은 docs/experiments.md 에 먼저 적었다.

    python scripts/exp39_ipo.py --check   # 자료 상태만 (수익률은 안 보여 줌)
    python scripts/exp39_ipo.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from autotrade import ipo  # noqa: E402
from autotrade.data import load_prices  # noqa: E402

D = Path(__file__).resolve().parents[1] / "data" / "cache" / "exp39"
END = pd.Timestamp("2026-12-24")


def main() -> None:
    t = ipo.table(*(pd.read_pickle(D / f"{x}.pkl") for x in ("r1", "k", "nw", "allot")))
    t = t[t["list"] <= END]
    new = t["list"] >= ipo.NEW_RULE
    print(f"공모주 {len(t)}개(지금 규칙 기간 {new.sum()}), 받는 주식 수 모름 {t['shares'].isna().sum()}(지금 기간 {(new & t['shares'].isna()).sum()}), "
          f"고른 것 {t['pick'].sum()}(지금 기간 {(new & t['pick']).sum()}), 공모가가 두 표에서 다름 {(t['offer'] != t['offer2']).sum()}")
    print("한 사람이 받는 주식 수(가운데) 해마다", t.groupby(t["list"].dt.year)["shares"].median().round(2).to_dict())
    if "--check" in sys.argv:
        return
    a = ipo.run(t)
    b = ipo.run(t[t["pick"]])
    old = pd.Timestamp("2021-01-01")
    for title, s, e in (("판정 기간 2023-06-26~", ipo.NEW_RULE, END), ("참고: 옛 가격 범위 2021-01~2023-06-25", old, ipo.NEW_RULE - pd.Timedelta(days=1))):
        print(f"\n== {title}")
        for name, r in (("A 모두", a), ("B 고른 것", b), ("(뺀 것)", ipo.run(t[~t["pick"]])), ("A 첫날 종가", ipo.run(t, "close")), ("B 첫날 종가", ipo.run(t[t["pick"]], "close")),
                        ("확약만", ipo.run(t[t["lock"] >= t["lock_mid"]]))):
            x = ipo.summary(r, s, e)
            print(f"{name:8} {x['n']:3}개 {x['months']}달 | 1년 {x['year_won']:>9,.0f}원 | 하나당 순수익률 평균 {x['mean_net']:+.1%} 가운데 {x['median_net']:+.1%} t {x['t']:.2f} | 손해 비율 {x['loss']:.0%} | "
                  f"상위 5개 빼면 {x['ex5']:,.0f}원 | 받은 주식 가운데 {x['shares']:.2f} | 최악 {x['worst']:,.0f} 최고 {x['best']:,.0f} | 비용 전: 같은 돈 평균 {x['gross']:+.1%} vs 실제 받은 만큼 {x['weighted']:+.1%}\n"
                  f"         해마다 {x['by_year']}")
    p = load_prices(["069500", "229200"], "2023-06-20", None)
    c = p.close.loc[ipo.NEW_RULE:END].ffill()
    print("\n100만 원을 그냥 넣어 두면(판정 기간):", {n: f"{(c[k].iloc[-1] / p.open.loc[ipo.NEW_RULE:, k].iloc[0] - 1):+.1%}" for k, n in (("069500", "KODEX 200"), ("229200", "KODEX 코스닥150"))},
          f"/ A 총 {ipo.summary(a, ipo.NEW_RULE, END)['total']:,.0f}원")
    a.to_pickle(D / "result_a.pkl"), b.to_pickle(D / "result_b.pkl")


if __name__ == "__main__":
    main()
