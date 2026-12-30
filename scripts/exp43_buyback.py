"""#43 회사가 3개월 안에 사야 하는 주식: 과거 시험(docs/experiments.md 의 #43). 먼저 scripts/exp43_fetch.py.

    python scripts/exp43_buyback.py check   # 읽은 값과 건수만(수익률 계산 안 함)
    python scripts/exp43_buyback.py run     # 등록한 시험 한 번
"""

from __future__ import annotations

import pickle
import sys
from pathlib import Path

import pandas as pd

from autotrade import buyback as bb
from autotrade.config import stock_sell_tax
from autotrade.dart import DartClient
from autotrade.data import load_prices
from autotrade.event_swing import ret_over_vol
from autotrade.universe import FUND_LIKE

OUT = Path(__file__).resolve().parents[1] / "data" / "cache" / "exp43"
START, LAST, SPLIT = "2016-01-01", "2026-08-21", "2021-01-01"
P0, P1 = "2015-11-01", "2026-11-23"  # 하루 매수 한도가 풀린 2026-11-24 부터는 보지 않는다


def filings() -> pd.DataFrame:
    l = pd.read_pickle(OUT / "list.pkl")
    l = l[~l["report_nm"].str.startswith("[") & (l["stock_code"].str.strip() != "")]
    d = pd.read_pickle(OUT / "decisions.pkl").set_index("rcept_no")
    rows = []
    for r in l.itertuples():
        if r.rcept_no in d.index:
            x = d.loc[r.rcept_no]
            v = {"amount": x["aqpln_prc_ostk"], "bgn": x["aqexpd_bgd"], "end": x["aqexpd_edd"], "why": x["aq_pp"], "how": x["aq_mth"]}
        else:  # 나중 정정본으로 덮인 것은 처음 원문에서
            v = bb.from_doc(DartClient().document(r.rcept_no))
        mkt = {"Y": "KS11", "K": "KQ11"}.get(r.corp_cls) or ("KQ11" if "코스닥" in v["how"] else "KS11" if any(w in v["how"] for w in ("유가증권", "코스피")) else "KQ11")
        rows.append({"rcept_no": r.rcept_no, "code": r.stock_code.strip(), "name": r.corp_name, "cls": r.corp_cls, "mkt": mkt, "date": pd.Timestamp(r.rcept_dt), **v})
    f = pd.DataFrame(rows)
    f = f[(f["date"] >= START) & (f["date"] <= LAST)].reset_index(drop=True)
    f = bb.clean(f)
    f.loc[(f["drop"] == "") & f["name"].str.contains(FUND_LIKE), "drop"] = "스팩·리츠"
    return f


def prices(codes: list[str]):
    f = OUT / "prices.pkl"
    if not f.exists():
        import FinanceDataReader as fdr

        p = load_prices(sorted(codes) + ["069500"], P0, P1, with_volume=True, drop_no_trade=True, workers=8, skip_errors=True)
        idx = pd.concat({k: fdr.DataReader(k, P0, P1)["Open"] for k in ("KS11", "KQ11")}, axis=1)
        f.write_bytes(pickle.dumps((p.open, p.close, p.volume, idx)))
    op, cl, vol, idx = pickle.loads(f.read_bytes())
    cal = op.index[op["069500"].notna()]
    return op.loc[cal], cl.loc[cal], vol.loc[cal], idx.reindex(cal)


def report(name: str, p: pd.DataFrame, op, cl, idx, slots: int = bb.SLOTS) -> tuple:
    t, eq, n = bb.simulate(p, op, cl, idx, stock_sell_tax, slots)
    a, b = t[t["in"] < SPLIT], t[t["in"] >= SPLIT]
    print(f"{name:<22} {len(t):>4}건 평균 {t['ret'].mean():+.2%} 초과 {t['excess'].mean():+.2%} 가운데 {t['excess'].median():+.2%} 이김 {(t['excess'] > 0).mean():.0%} t {bb.month_t(t):+.2f} | 앞 {len(a)}건 {a['excess'].mean():+.2%} 뒤 {len(b)}건 {b['excess'].mean():+.2%} 0원 {int(t['gone'].sum())}")
    return t, eq, n


def main(what: str) -> None:
    f = filings()
    print("처음 공시", len(f), "거른 것", f["drop"].value_counts().to_dict(), "목적", f[f["drop"] == ""]["kind"].value_counts().to_dict())
    op, cl, vol, idx = prices(sorted(set(f.loc[f["drop"] == "", "code"])))
    print("가격", op.shape, op.index[0].date(), op.index[-1].date(), "지수 빈칸", idx.isna().sum().to_dict(), "가격 못 받은 코드", len(set(f.loc[f["drop"] == "", "code"]) - set(op.columns)))
    p, n = bb.plan(f, op, cl, vol)
    print("살 것", len(p), n, "앞", int((op.index[p["i"]] < SPLIT).sum()), "뒤", int((op.index[p["i"]] >= SPLIT).sum()), p["kind"].value_counts().to_dict(), p["mkt"].value_counts().to_dict())
    if what != "run":
        for how in ("drop", "ok"):
            s = f[(f["drop"] == "장내 직접 아님") if how == "drop" else (f["drop"] == "")]
            print(how, s["how"].str.replace(r"\s", "", regex=True).value_counts().tail(400).sample(14, random_state=1).index.tolist())
        for k in "ABC":
            print(k, f[(f["drop"] == "") & (f["kind"] == k)]["why"].sample(8, random_state=3).str[:70].tolist())
        print(f.groupby(["cls", f["drop"] == ""]).size().to_dict())
        return
    print()
    t, eq, m = report("#43 규칙", p, op, cl, idx)
    print("자리·중복으로 못 산 것", m)
    a, b = t[t["in"] < SPLIT], t[t["in"] >= SPLIT]
    best5 = t.drop(t["excess"].nlargest(5).index)["excess"].mean()
    w = slice(t["in"].min(), t["outday"].max())
    s, k = ret_over_vol(eq.loc[w]), ret_over_vol(cl["069500"].loc[w])
    dd = lambda x: float((x / x.cummax() - 1).min())  # noqa: E731
    print(f"계좌 연평균 {s[0]:+.1%} 흔들림 {s[1]:.1%} 비율 {s[2]:.2f} 최대 하락 {dd(eq.loc[w]):.1%} | KODEX 200 {k[0]:+.1%} {k[1]:.1%} {k[2]:.2f} {dd(cl['069500'].loc[w]):.1%}")
    ok = [len(a) >= 30 and len(b) >= 30 and a["excess"].mean() > 0 and b["excess"].mean() > 0, bb.month_t(t) >= 2.5, t["ret"].mean() > 0, best5 > 0, s[2] > k[2]]
    print("기준", ["통과" if x else "미달" for x in ok], f"최고 5개 빼면 {best5:+.2%}")
    print(t.groupby(t["in"].dt.year)["excess"].agg(["count", "mean"]).round(4).T.to_string())
    print("\n참고(자리 제한 없이 전부)")
    for name, kw in {"규칙 그대로": {}, "A 소각 적힘": {"kinds": "A"}, "B 주주가치": {"kinds": "B"}, "C 임직원용": {"kinds": "C"}, "살 양 5% 미만": {"share": (0, .05)}, "5~20%": {"share": (.05, .2)},
                     "20~50%": {"share": (.2, .5)}, "50% 이상": {"share": (.5, 9e9)}, "이미 오른 것도 삼": {"gap": None}}.items():
        report(name, bb.plan(f, op, cl, vol, **kw)[0], op, cl, idx, 10_000)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "check")
