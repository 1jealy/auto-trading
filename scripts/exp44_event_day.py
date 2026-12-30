"""#44 원화 상장날 팔기 · #45 큰 발표 따라가기 과거 시험. 규칙은 docs/experiments.md (결과를 보기 전에 등록, 한 번만 실행).

    python scripts/exp44_fetch.py            # 자료 받기
    python scripts/exp44_event_day.py run    # 계산
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exp44_fetch as f  # noqa: E402

from autotrade.config import BTC_PERP, COIN, COIN_RUSH, CostModel  # noqa: E402
from autotrade.event_day import HOLD44, HOLD45, MOVE, BUSY, STOP, WAIT, WATCH, M, account, follow, month_t, trade  # noqa: E402

STABLE = {"USDC", "USDT", "USDS", "USD1", "USDE", "TUSD", "DAI"}
MIN_VALUE = 500_000  # 상장 6일 전 하루 선물 거래대금(달러). 거래가 죽은 옛 선물을 거른다
SPLIT44, SPLIT45, END = pd.Timestamp("2025-07-01"), pd.Timestamp("2023-01-01"), "2026-11-30"
TWICE = lambda c: CostModel(commission=c.commission * 2, sell_tax=0.0, slippage=c.slippage * 2)  # noqa: E731


def btc() -> tuple[pd.DataFrame, pd.Series]:
    k = pd.concat([f.read(x) for x in sorted((f.OUT / "btc").glob("*.csv"))]).sort_index()
    fs = pd.concat([pd.read_csv(x) for x in sorted((f.OUT / "f").glob("BTCUSDT-*.csv"))])
    return k, pd.Series(fs["last_funding_rate"].to_numpy(float), index=pd.to_datetime(fs["calc_time"] // 60000, unit="m")).sort_index()


def coins() -> list[dict]:
    out = []
    e = pd.read_csv(f.OUT / "listings.csv", parse_dates=["t"])
    for r in e[e["sym"].notna()].sort_values("t").itertuples():
        k6 = f.klines(r.sym, r.t - pd.Timedelta(days=6))
        if r.market[4:] in STABLE or (k6["volume"] * k6["close"]).sum() < MIN_VALUE:
            continue
        days = [r.t + pd.Timedelta(days=d) for d in (0, 1, 2)]
        out.append({"market": r.market, "t": r.t, "k": f.klines(r.sym, *days), "fund": f.funding(r.sym, days[0], days[-1])})
    return out


def short(ev: list[dict], bk: pd.DataFrame, wait: int = WAIT, hold: int = HOLD44, stop: float | None = STOP, cost: CostModel = COIN_RUSH) -> pd.DataFrame:
    rows = []
    for e in ev:
        r = trade(e["k"], -1, e["t"] + wait * M, hold, cost, e["fund"], stop)
        if r:
            b = -(bk["open"].loc[r["out"]] / bk["open"].loc[r["in"]] - 1)
            rows.append({"market": e["market"], **r, "excess": r["ret"] - b})
    return pd.DataFrame(rows)


def news(mac: pd.DataFrame, bk: pd.DataFrame, fund: pd.Series, shift: int = 0, **q) -> pd.DataFrame:
    rows = [{"kind": m.kind, **r} for m in mac.itertuples() if (r := follow(bk, m.t - pd.Timedelta(days=shift), WATCH[m.kind], q.get("cost", BTC_PERP), fund, **{k: v for k, v in q.items() if k != "cost"}))]
    return pd.DataFrame(rows)


def line(name: str, t: pd.DataFrame, col: str = "ret") -> None:
    x = t[col]
    print(f"{name:<34}{len(t):>5}건 평균 {x.mean():+.2%} 가운데 {x.median():+.2%} 이긴 {(x > 0).mean():.0%} 최악 {x.min():+.1%} t(달) {month_t(x, t['in']):+.2f}")


def curve(name: str, eq: pd.Series) -> float:
    r = eq.pct_change().fillna(eq.iloc[0] - 1)
    y, v = eq.iloc[-1] ** (365 / len(eq)) - 1, r.std() * 365 ** 0.5
    print(f"{name:<24} 연평균 {y:+.1%} 흔들림 {v:.1%} 수익/흔들림 {y / v:.2f} 최대낙폭 {(eq / eq.cummax().clip(lower=1.0) - 1).min():.1%}")
    return y / v


def judge(name: str, t: pd.DataFrame, split: pd.Timestamp, need: int, fourth: bool, text: str, part: float, bk: pd.DataFrame) -> None:
    a, b = t[t["in"] < split]["ret"], t[t["in"] >= split]["ret"]
    days = pd.date_range(t["in"].min().normalize(), END, freq="D")
    line(name, t)
    hold = bk["open"].reindex(days + pd.Timedelta(hours=23, minutes=59))
    s = curve("  계좌", account(t, days, part))
    h = curve("  비트코인 보유", hold / bk["open"].loc[days[0]])
    rest = t["ret"].sort_values().iloc[:-5].mean()
    for i, (what, ok) in enumerate(((f"앞 {len(a)}건 {a.mean():+.2%} / 뒤 {len(b)}건 {b.mean():+.2%}", a.mean() > 0 and b.mean() > 0 and min(len(a), len(b)) >= need),
                                    (f"t {month_t(t['ret'], t['in']):+.2f}", month_t(t["ret"], t["in"]) >= 2.5), (f"상위 5건 빼면 {rest:+.2%}", rest > 0),
                                    (text, fourth), (f"수익/흔들림 {s:.2f} vs {h:.2f}", s > h)), 1):
        print(f"  기준 {i}: {what} → {'통과' if ok else '미달'}")


def main() -> None:
    bk, bf = btc()
    ev, mac = coins(), pd.read_csv(f.OUT / "macro.csv", parse_dates=["t"])
    t = short(ev, bk)
    t.to_csv(f.OUT / "trades44.csv", index=False)
    judge("#44 원화 상장날 팔기", t, SPLIT44, 30, t["excess"].mean() > 0, f"비트코인 팔기보다 {t['excess'].mean():+.2%}", 0.1, bk)
    print("  비용 전", f"{t['gross'].mean():+.2%}", "펀딩비", f"{t['fund'].mean():+.2%}", "손절", int(t["stopped"].sum()))
    for n, q in (("1분 뒤 팔기", {"wait": 1}), ("60분 뒤 팔기", {"wait": 60}), ("1시간만", {"hold": 60}), ("4시간만", {"hold": 240}), ("손절 없음", {"stop": None}), ("비용 왕복 0.3%", {"cost": COIN}), ("비용 두 배", {"cost": TWICE(COIN_RUSH)})):
        line("  참고 " + n, short(ev, bk, **q))
    for y, g in t.groupby(t["in"].dt.year):
        line(f"  {y}년", g)
    n = news(mac, bk, bf)
    n.to_csv(f.OUT / "trades45.csv", index=False)
    up, dn = n[n["side"] > 0]["ret"], n[n["side"] < 0]["ret"]
    judge("#45 큰 발표 따라가기", n, SPLIT45, 20, up.mean() > 0 and dn.mean() > 0, f"사기 {len(up)}건 {up.mean():+.2%} / 팔기 {len(dn)}건 {dn.mean():+.2%}", 1.0, bk)
    print("  비용 전", f"{n['gross'].mean():+.2%}")
    for x, q in (("1시간만", {"hold": 60}), ("12시간", {"hold": 720}), ("24시간", {"hold": 1440}), ("조건 없이 모두", {"move": 0.0, "busy": 0.0}), ("1% 넘게 움직인 것", {"move": 0.01}), ("일주일 전 같은 시각(발표 없음)", {"shift": 7}), ("비용 두 배", {"cost": TWICE(BTC_PERP)})):
        line("  참고 " + x, news(mac, bk, bf, **q))
    for y, g in [*n.groupby("kind"), *n.groupby(n["in"].dt.year)]:
        line(f"  {y}", g)


def counts() -> None:
    """결과 없이 건수만."""
    bk, _ = btc()
    t = pd.Series([e["t"] for e in coins()])
    print("#44", len(t), "앞", int((t < SPLIT44).sum()), "뒤", int((t >= SPLIT44).sum()))
    from autotrade.event_day import signal
    mac = pd.read_csv(f.OUT / "macro.csv", parse_dates=["t"])
    ok = pd.Series([abs(s[0]) >= MOVE and s[1] >= BUSY for m in mac.itertuples() if (s := signal(bk, m.t, WATCH[m.kind]))])
    print("#45", int(ok.sum()), "/", len(mac), "앞", int(ok[mac["t"] < SPLIT45].sum()), "뒤", int(ok[mac["t"] >= SPLIT45].sum()), "보유", HOLD45)


if __name__ == "__main__":
    main() if sys.argv[1:] == ["run"] else counts()
