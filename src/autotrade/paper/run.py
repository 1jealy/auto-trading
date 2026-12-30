"""모의 투자 엔진 실행 루프. 공개 시세만 읽고, 주문은 내지 않는다(가짜 체결을 기록할 뿐).

    python scripts/paper_engine.py            # 엔진만
    python crypto_live/server.py --engine     # 화면 서버와 함께 (코인시세.bat 이 이렇게 실행)

- 단타(#17·#18)와 지연 관측: 약 0.5초마다 해외 가격과 업비트 호가창을 받아 scalp.Scalper 에 넘긴다.
- 호가 비용 기록: 1분마다 업비트·코인원 호가창에서 100만·500만·1,000만 원을 사자마자 팔 때 잃는 비율.
- 느린 전략(#12·#13·#14)과 대조군: 10분마다 시작일 이후 시세로 다시 계산해 slow.json 에 쓴다.
- #39 공모주 달력: 두 시간마다 공개 표를 받아 ipo.json 에 쓴다(ipo_cal).
- #44 상장 기록: 1분마다 업비트에 새 원화 마켓이 생겼는지 보고, 첫 체결 5분 뒤부터 24시간을 따라간다(listing).
- #16 뉴스: 2분마다 RSS 를 받아 LLM 에 묻고(news.NewsWatcher), 10분마다 판정 계산을 news.json 에 쓴다.
"""

from __future__ import annotations

import sys
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone

import pandas as pd

from autotrade.data import Prices, load_prices
from autotrade.paper import ipo_cal, listing, news, slow
from autotrade.paper.book import round_trip_cost
from autotrade.paper.feeds import COINS, SOURCE_NAMES, Feeds, load_universe
from autotrade.paper.scalp import ALWAYS, EXTREME, EXTREME_ON, FORMAL, Scalper
from autotrade.paper.store import COINS_PATH, LIVE_PATH, OFFICIAL_SOURCE, SLOW_PATH, Store, write_json
from autotrade.paper.tape import TAPE
from autotrade.upbit import days_between

KST = timezone(timedelta(hours=9))
UPBIT_GAP = 0.11  # 업비트 요청 사이 최소 간격(초당 10회 한도)


def log(msg: str) -> None:
    line = f"[모의 엔진 {datetime.now(KST):%m-%d %H:%M:%S}] {msg}"
    try:
        print(line, file=sys.stderr, flush=True)
    except UnicodeEncodeError:  # 윈도우 창이 못 찍는 글자가 있어도 엔진은 멈추지 않게
        print(line.encode("ascii", "replace").decode(), file=sys.stderr, flush=True)


# ── 느린 전략 자료 ──
HISTORY_FROM = slow.START_COIN - pd.Timedelta(days=130)  # 시작 전 90일 자료가 필요하다. '최근 며칠'로 받으면 몇 달 뒤 초반 결정이 잘려 나간다
ETF_FROM = slow.START_ETF - pd.Timedelta(days=420)
RISE_FROM = slow.START_41 - pd.Timedelta(days=450)  # #41: 200거래일 평균이 시작 전에 준비되도록(고정 시작일, 다시 계산해도 같게)


def rising_prices(feeds: Feeds) -> Prices:
    """#41 자료: 지수·국내 ETF·QQQ 는 FinanceDataReader, 환율은 야후, 비트코인은 업비트 일봉."""
    import FinanceDataReader as fdr

    start = RISE_FROM.strftime("%Y-%m-%d")
    get = {c: fdr.DataReader(c, start) for c in ("KS200", "KQ11", "^NDX", "069500", "229200", "QQQ", "153130")}
    btc = crypto_prices([slow.BTC], start=RISE_FROM.to_pydatetime(), session=feeds.s)
    b = pd.DataFrame({"Open": btc.open[slow.BTC], "Close": btc.close[slow.BTC]})
    return slow.rising_prices(get["KS200"], get["KQ11"], get["^NDX"], get["069500"], get["229200"], get["QQQ"],
                              get["153130"], feeds.usdkrw_daily(), b)


def crypto_prices(markets=slow.COINS4, start: datetime = HISTORY_FROM.to_pydatetime(), session=None, frames: dict | None = None) -> Prices:
    """업비트 일봉(UTC). 마지막 줄은 아직 진행 중인 오늘 캔들. frames 를 주면 고가·저가·거래대금까지 든 원래 표를 담아 준다(그래프용)."""
    end = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
    frames = {} if frames is None else frames
    frames.update({m: days_between(m, start, end, session) for m in markets})
    open_ = pd.DataFrame({m: f["Open"] for m, f in frames.items()}).sort_index()
    close = pd.DataFrame({m: f["Close"] for m, f in frames.items()}).sort_index()
    return Prices(open_, close)


def etf_prices() -> Prices:
    return load_prices(slow.ETF5 + [slow.ETF_SAFE], ETF_FROM.strftime("%Y-%m-%d"), None, workers=3)


_SMALL: dict = {"t": 0.0, "p": None}
SMALL_EVERY = 3 * 3600.0  # 130여 개라 10분마다 받지 않는다. 결정은 가격과 상관없이 똑같이 나누기라 늦어도 달라지지 않음


def small_prices(now: datetime | None = None) -> Prices:
    """#38 회사들과 KODEX 코스닥150 일봉(거래가 멈춘 날은 비움). 세 시간에 한 번만 새로 받는다.

    못 받은 회사도 빈 열로 남긴다: 빼 버리면 나머지의 비중이 그때그때 달라진다. 시작 전에는 받지 않고 빈 표를 준다.
    """
    codes = [*slow.exempt_list("exempt"), *slow.exempt_list("other"), slow.KQ150]
    today = pd.Timestamp((now or datetime.now(timezone.utc)).astimezone(KST).date())
    if today < slow.START_EXEMPT:
        empty = pd.DataFrame(float("nan"), index=pd.DatetimeIndex([today - pd.Timedelta(days=1), today]), columns=codes)
        return Prices(empty.copy(), empty)
    if _SMALL["p"] is None or time.time() - _SMALL["t"] > SMALL_EVERY:
        p = load_prices(codes, (slow.START_EXEMPT - pd.Timedelta(days=14)).strftime("%Y-%m-%d"), None,
                        with_volume=True, drop_no_trade=True, workers=3, skip_errors=True)
        _SMALL["p"] = Prices(p.open.reindex(columns=codes), p.close.reindex(columns=codes))
        _SMALL["t"] = time.time()
    return _SMALL["p"]


def completed(prices: Prices, market: str, now: datetime | None = None) -> Prices:
    """끝난 봉까지만 남긴다 (판단 근거 표시용)."""
    now = now or datetime.now(timezone.utc)
    last = prices.dates[-1]
    if market == "coin":
        open_bar = last.date() >= now.date()  # UTC 오늘 캔들은 진행 중
    else:
        k = now.astimezone(KST)
        open_bar = last.date() == k.date() and (k.hour, k.minute) < (15, 40)
    return prices.until(prices.dates[-2]) if open_bar and len(prices.dates) > 1 else prices


def next_times(now: datetime | None = None) -> dict[str, float]:
    now = now or datetime.now(timezone.utc)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    monday = day + timedelta(days=(7 - day.weekday()) % 7)
    k = now.astimezone(KST)
    friday = (k + timedelta(days=(4 - k.weekday()) % 7)).replace(hour=15, minute=30, second=0, microsecond=0)
    if friday <= k:
        friday += timedelta(days=7)
    out = {"s13": day.timestamp(), "s14": monday.timestamp(), "s12": friday.timestamp()}
    first = (slow.START_NEW + timedelta(days=1)).tz_localize("UTC")  # 시작일 봉이 끝나는 때가 첫 결정
    out.update({k: max(day, first).timestamp() for k in ("s29", "s30", "s31", "s32", "s33", "s34", "s36")})
    out["s41"] = max(day, (slow.START_41 + timedelta(days=1)).tz_localize("UTC")).timestamp()
    buy = slow.START_EXEMPT.tz_localize(KST) + timedelta(hours=15, minutes=30)
    sell = (slow.START_EXEMPT + pd.offsets.BDay(slow.EXEMPT_HOLD + 3)).tz_localize(KST) + timedelta(hours=15, minutes=30)  # 설 연휴·삼일절 3일
    if k < sell:
        out["s38"] = (buy if k < buy else sell).timestamp()
    return out


FUNDING_SOURCE = "okx_swap"


def compute_slow(feeds: Feeds, store: Store | None = None) -> dict:
    """느린 전략·대조군을 시작일 이후 시세로 다시 계산한다. 자료를 못 받은 것은 error 로 표시.

    store 가 있으면 결정을 처음 본 값으로 저장하고(어긋나면 frozen.changed 에 표시), 받은 펀딩비를 쌓아 둔다.
    """
    out: dict = {"updated": time.time(), "items": {}, "next": next_times()}

    def finish(key: str, res, p: Prices, names=None) -> dict:
        d = slow.summarize(key, res, p, names)
        if store is not None:
            d["frozen"] = store.freeze_decisions(key, slow.decisions(key, res))
        return d

    def guard(key: str, fn) -> None:
        try:
            out["items"][key] = fn()
        except Exception as e:  # noqa: BLE001
            out["items"][key] = {"key": key, "name": slow.SPECS[key].name, "kind": slow.SPECS[key].kind,
                                 "controls": list(slow.SPECS[key].controls), "error": f"{type(e).__name__}: {str(e)[:140]}"}

    coins: Prices | None = None
    try:
        coins = crypto_prices(session=feeds.s)
    except Exception as e:  # noqa: BLE001
        coin_err = e

    def need_coins() -> Prices:
        if coins is None:
            raise RuntimeError(f"업비트 일봉을 받지 못함: {coin_err}")
        return coins

    def s14() -> dict:
        p = need_coins()
        d = finish("s14", slow.replay("s14", p), p)
        d["explain"] = {"as_of": completed(p, "coin").dates[-1].strftime("%Y-%m-%d"),
                        "rows": slow.WeeklySharpeRotation().table(completed(p, "coin"))}
        return d

    def c_btc() -> dict:
        p = need_coins().select([slow.BTC])
        return finish("c_btc", slow.replay("c_btc", p), p)

    def s13() -> dict:
        funding = feeds.funding()
        if store is not None:
            store.add_funding(funding, FUNDING_SOURCE)
            funding = store.funding(FUNDING_SOURCE)
        p = slow.with_funding_kimchi(need_coins().select([slow.BTC]), funding, feeds.usdt_daily(), feeds.usdkrw_daily())
        d = finish("s13", slow.replay("s13", p), p)
        _, last = slow.FundingKimchi(slow.START_COIN).walk(completed(p, "coin"))
        if last:
            last["date"] = last["date"].strftime("%Y-%m-%d")
        d["explain"] = last
        return d

    # ── #29 ~ #33 ──
    fk: dict = {}

    def need_fk() -> Prices:
        """#29·#30: 비트코인 일봉 + 펀딩 평균 + 김프 (#13과 같은 자료)."""
        if "p" not in fk:
            funding = feeds.funding()
            if store is not None:
                store.add_funding(funding, FUNDING_SOURCE)
                funding = store.funding(FUNDING_SOURCE)
            fk["p"] = slow.with_funding_kimchi(need_coins().select([slow.BTC]), funding, feeds.usdt_daily(),
                                               feeds.usdkrw_daily())
        return fk["p"]

    def pv(p: Prices) -> pd.Timestamp:
        """시작 전에도 '지금 계산하면'을 보여 주려고, 시작일과 마지막 끝난 봉 중 이른 날부터 따라간다(표시용, 결정·판정과 무관)."""
        return min(slow.START_NEW, completed(p, "coin").dates[-1])

    def explain_of(last: dict | None) -> dict | None:
        if not last:
            return None
        return {k: (v.strftime("%Y-%m-%d") if hasattr(v, "strftime") else v) for k, v in last.items()}

    def s29() -> dict:
        p = need_fk()
        d = finish("s29", slow.replay("s29", p), p)
        d["explain"] = explain_of(slow.FundingDip(pv(p)).walk(completed(p, "coin"))[1])
        return d

    def s30() -> dict:
        p = need_fk()
        d = finish("s30", slow.replay("s30", p), p)
        d["explain"] = explain_of(slow.KimchiDip(pv(p)).walk(completed(p, "coin"))[1])
        return d

    c10: dict = {"frames": {}}

    def need_coins10() -> Prices:
        if "p" not in c10:
            c10["p"] = crypto_prices(slow.COINS10, session=feeds.s, frames=c10["frames"])
        return c10["p"]

    def basket(key: str, use_overrides: bool, flip: bool = False) -> dict:
        p = need_coins10()
        events = []
        if use_overrides and store is not None:
            ov = store.overrides("s33")  # #36 도 #33 에서 누른 것을 쓰고, 부호만 뒤집는다
            events = [(o["t"], o["coin"], -int(o["action"]) if flip else int(o["action"])) for o in ov]
            p = slow.with_overrides(p, events)
        d = finish(key, slow.replay(key, p), p)
        _, rows = slow.TrendBasket(pv(p), use_overrides=use_overrides).walk(completed(p, "coin"))
        btc = next((r for r in rows if r["ticker"] == "_btc"), None)
        d["explain"] = {"as_of": btc["date"].strftime("%Y-%m-%d") if btc else None,
                        "btc_in": btc["btc_in"] if btc else None, "btc_out": btc["btc_out"] if btc else None,
                        "rows": [r for r in rows if r["ticker"] != "_btc"]}
        if key == "s33" and store is not None:
            d["overrides"] = slow.judge_overrides(ov, p)[-20:]
            try:  # 그래프 자료는 커서 따로 저장한다. 못 만들어도 기록·판정은 그대로
                write_json(COINS_PATH, {"updated": time.time(), "next": out["next"][key],
                                        "coins": slow.coin_charts(c10["frames"], ov, done=completed(p, "coin").dates[-1])})
            except Exception:  # noqa: BLE001
                log("코인 그래프 자료를 만들지 못함:\n" + traceback.format_exc(limit=3))
        return d

    def s32() -> dict:
        p = need_coins().select([slow.BTC])
        d = finish("s32", slow.replay("s32", p), p)
        d["explain"] = explain_of(slow.VolTargetTrend(pv(p)).walk(completed(p, "coin"))[1])
        return d

    td: dict = {}

    def need_usdt() -> Prices:
        if "p" not in td:
            td["p"] = slow.with_tether(crypto_prices([slow.USDT], session=feeds.s), feeds.usdkrw_daily())
        return td["p"]

    def s34() -> dict:
        p = need_usdt()
        res = slow.replay("s34", p)
        d = finish("s34", res, p)
        x = explain_of(slow.TetherPark(pv(p)).walk(completed(p, "coin"))[1])
        if x:
            done = slow.premium_only(res.trades, p, slow.COIN_COSTS)
            x.update(rounds=len(done), premium_mean=sum(done) / len(done) if done else None)
        d["explain"] = x
        return d

    def c_usdt() -> dict:
        p = need_usdt().select([slow.USDT])
        return finish("c_usdt", slow.replay("c_usdt", p), p)

    def c_btc2() -> dict:
        p = need_coins().select([slow.BTC])
        return finish("c_btc2", slow.replay("c_btc2", p), p)

    def c_coin10() -> dict:
        p = need_coins10()
        return finish("c_coin10", slow.replay("c_coin10", p), p)

    etfs: Prices | None = None
    try:
        etfs = etf_prices()
    except Exception as e:  # noqa: BLE001
        etf_err = e

    def need_etfs() -> Prices:
        if etfs is None:
            raise RuntimeError(f"ETF 시세를 받지 못함: {etf_err}")
        return etfs

    def s12() -> dict:
        p = need_etfs()
        d = finish("s12", slow.replay("s12", p), p, slow.ETF_NAMES)
        done = completed(p, "etf")
        rows = slow.InverseVolTrend().table(done)
        for r in rows or []:
            r["name"] = slow.ETF_NAMES[r["ticker"]]
        d["explain"] = {"as_of": done.dates[-1].strftime("%Y-%m-%d"), "rows": rows}
        return d

    def c_etf4() -> dict:
        p = need_etfs().select(slow.ETF4)
        return finish("c_etf4", slow.replay("c_etf4", p), p, slow.ETF_NAMES)

    def c_etf5() -> dict:
        p = need_etfs().select(slow.ETF5)
        return finish("c_etf5", slow.replay("c_etf5", p), p, slow.ETF_NAMES)

    def c_kodex() -> dict:
        p = need_etfs().select(["069500"])
        return finish("c_kodex", slow.replay("c_kodex", p), p, slow.ETF_NAMES)

    def once(key: str, codes: dict[str, str]) -> dict:
        p = small_prices()
        p = p.select(codes)
        res = slow.replay(key, p)
        d = finish(key, res, p, codes)
        opened = {tr["ticker"]: tr["price"] for tr in d["trades"] if tr["side"] == "buy"}
        last, sold = p.close.ffill().iloc[-1], {tr["ticker"]: tr["price"] for tr in d["trades"] if tr["side"] == "sell"}
        rows = sorted(({"name": codes[c], "ret": float(sold.get(c, last[c]) / px - 1)} for c, px in opened.items()), key=lambda r: -r["ret"])
        rest = [r["ret"] for r in rows[3:]]
        d["explain"] = {"n": len(codes), "missing": int(p.close.isna().all().sum()) if d["started"] else 0, "rows": rows if key == "s38" else [],
                        "ex_top3": sum(rest) / len(rest) if rest else None, "names": list(codes.values()) if key == "s38" else []}
        if key != "s38":  # 대조군은 종목이 100개 넘어 화면 자료가 커진다 → 보유·거래 목록은 줄여서 보낸다
            d["holdings"], d["trades"] = [], d["trades"][-3:]
        return d

    rp: dict = {}

    def need_rise() -> Prices:
        if "p" not in rp:
            rp["p"] = rising_prices(feeds)
        return rp["p"]

    def s41() -> dict:
        p = need_rise()
        d = finish("s41", slow.replay("s41", p), p, slow.RISE_NAMES)
        done = completed(p, "coin")
        d["explain"] = {"as_of": done.dates[-1].strftime("%Y-%m-%d"), "rows": slow.rising_table(done)}
        return d

    def c_mix4() -> dict:
        p = need_rise()
        return finish("c_mix4", slow.replay("c_mix4", p), p, slow.RISE_NAMES)

    for key, fn in (("s41", s41), ("c_mix4", c_mix4), ("s14", s14), ("c_btc", c_btc), ("s13", s13), ("s12", s12), ("c_etf4", c_etf4), ("c_etf5", c_etf5),
                    ("c_kodex", c_kodex), ("s29", s29), ("s30", s30), ("s31", lambda: basket("s31", False)),
                    ("s32", s32), ("s33", lambda: basket("s33", True)), ("s34", s34),
                    ("s36", lambda: basket("s36", True, flip=True)), ("c_usdt", c_usdt),
                    ("s38", lambda: once("s38", slow.exempt_list("exempt"))), ("c_other38", lambda: once("c_other38", slow.exempt_list("other"))),
                    ("c_kq150", lambda: once("c_kq150", {slow.KQ150: "KODEX 코스닥150"})), ("c_btc2", c_btc2), ("c_coin10", c_coin10)):
        guard(key, fn)
    return out


# ── 엔진 ──
class Engine:
    def __init__(self, store: Store | None = None, feeds: Feeds | None = None, poll: float = 0.5,
                 slow_every: float = 600.0, cost_every: float = 60.0, force: bool = False) -> None:
        self.store = store or Store()
        self.feeds = feeds or Feeds(coins=load_universe() if EXTREME_ON else COINS)
        self.poll, self.slow_every, self.cost_every = poll, slow_every, cost_every
        self.stop = threading.Event()
        self.scalper: Scalper | None = None
        self.started = time.time()
        self.errors: dict[str, str] = {}
        self.loop_ms: list[float] = []
        up = self.store.uptime()
        if not force and up["last"] and time.time() - up["last"] < 20:
            raise RuntimeError("다른 엔진이 이미 돌고 있는 것 같습니다(20초 안에 기록이 있음). 하나만 실행해야 합니다.")

    # 느린 전략: 별도 스레드
    def slow_loop(self) -> None:
        while not self.stop.is_set():
            try:
                write_json(SLOW_PATH, compute_slow(Feeds(getattr(self.feeds, 'base', self.feeds.coins)), self.store))
            except Exception:  # noqa: BLE001
                log("느린 전략 계산 실패:\n" + traceback.format_exc(limit=3))
            self.stop.wait(self.slow_every)

    # #16 뉴스: 별도 스레드 (LLM 답을 기다리는 동안 단타가 멈추지 않게)
    def news_loop(self) -> None:
        if news.START is None:
            return
        watcher = news.NewsWatcher(self.store)
        n = 0
        while not self.stop.is_set():
            done: dict = {}
            try:
                done = watcher.step()
                if done.get("signals"):
                    log(f"#16 뉴스 신호 {done['signals']}건")
                self.errors.pop("news", None)
                if watcher.last_errors:
                    self.errors["news_rss"] = "; ".join(f"{k}: {v}" for k, v in watcher.last_errors.items())[:200]
                else:
                    self.errors.pop("news_rss", None)
            except Exception as e:  # noqa: BLE001
                self.errors["news"] = f"{type(e).__name__}: {str(e)[:150]}"
                log("#16 뉴스 처리 실패:\n" + traceback.format_exc(limit=3))
            if n % 5 == 0 or done.get("signals"):
                try:
                    write_json(news.NEWS_PATH, news.compute_summary(self.store))
                except Exception:  # noqa: BLE001
                    log("#16 판정 계산 실패:\n" + traceback.format_exc(limit=3))
            n += 1
            self.stop.wait(news.POLL)

    # #39 공모주 달력: 별도 스레드
    def ipo_loop(self) -> None:
        self.stop.wait(20)  # 켜질 때 몰리지 않게
        while not self.stop.is_set():
            wait = ipo_cal.EVERY
            try:
                write_json(ipo_cal.IPO_PATH, ipo_cal.refresh(self.store))
                self.errors.pop("ipo", None)
            except Exception as e:  # noqa: BLE001
                wait = ipo_cal.RETRY
                self.errors["ipo"] = f"{type(e).__name__}: {str(e)[:100]}"
                log("#39 공모주 달력 받기 실패:\n" + traceback.format_exc(limit=3))
            self.stop.wait(wait)

    # #44 상장 기록: 별도 스레드. 새 상장이 없으면 1분에 한 번 목록만 본다
    def listing_loop(self) -> None:
        self.stop.wait(15)
        w, last, wrote = listing.ListingShort(self.store), None, 0.0
        while not self.stop.is_set():
            wait = 10.0
            try:
                wait = w.step()
                if w.errors:
                    self.errors["listing"] = "; ".join(f"{k}: {v}" for k, v in w.errors.items())[:200]
                else:
                    self.errors.pop("listing", None)
                rows = self.store.listing_rows()
                now, stamp = time.time(), [(r["market"], r["state"], r["final"]) for r in rows]
                if stamp != last:
                    log("#44 상장 기록: " + ", ".join(f"{r['market']} {r['state']}" for r in rows[-3:]) if rows else "#44 상장 기록 시작")
                if stamp != last or now - wrote >= 60:
                    write_json(listing.LISTING_PATH, listing.summary(self.store, w.live, w.errors, now))
                    last, wrote = stamp, now
            except Exception as e:  # noqa: BLE001
                self.errors["listing"] = f"{type(e).__name__}: {str(e)[:100]}"
                log("#44 상장 기록 실패:\n" + traceback.format_exc(limit=3))
            self.stop.wait(wait)

    def run(self) -> None:
        source = self.feeds.pick_source()
        log(f"해외 가격 출처: {SOURCE_NAMES[source]}" + ("" if source == OFFICIAL_SOURCE else
                                                    " — OKX 선물에 연결되지 않아 대신 씀(정식 판정에서 제외되는 기록)"))
        params = (FORMAL, ALWAYS, EXTREME) if EXTREME_ON else (FORMAL, ALWAYS)
        cash = {p.key: p.capital + self.store.realized(p.key) for p in params}
        self.scalper = Scalper(params=params, source=source, cash=cash)
        split = hasattr(self.feeds, "base")  # 코인이 많으면 기본 코인 호가창은 따로, 매번 받는다(#17·#18 의 0.2초 지연을 지키려고)
        if split:
            self.feeds.refresh_active()
            if EXTREME_ON:
                log(f"#21 코인 {len(self.feeds.active)}개 중 기본 {len(self.feeds.base)}개는 매번, 나머지는 0.5초마다")
        last_refresh = time.time()
        threading.Thread(target=self.slow_loop, daemon=True, name="paper-slow").start()
        threading.Thread(target=self.news_loop, daemon=True, name="paper-news").start()
        threading.Thread(target=self.ipo_loop, daemon=True, name="paper-ipo").start()
        threading.Thread(target=self.listing_loop, daemon=True, name="paper-listing").start()

        next_poll = time.time()
        last_upbit = last_beat = last_live = last_cost = 0.0
        fails = 0
        while not self.stop.is_set():
            now = time.time()
            due = self.scalper.next_due()
            wake = max(min(next_poll, due) if due is not None else next_poll, last_upbit + UPBIT_GAP)
            if wake > now:
                self.stop.wait(min(wake - now, 0.25))
                continue
            is_poll = now >= next_poll
            t_req = last_upbit = time.time()
            want_alt = self.scalper.alt_wanted(t_req)
            f_ext = None
            try:
                if split:
                    if t_req - last_refresh > 1800:
                        last_refresh = t_req
                        self.feeds.pool.submit(self.feeds.refresh_active)
                    base = self.feeds.base
                    extra = [c for c in self.feeds.active if c not in base] if is_poll else \
                        sorted(self.scalper.due_coins(t_req) - set(base))
                    f_books = self.feeds.pool.submit(self.feeds.upbit_books, base)
                    f_ext = self.feeds.pool.submit(self.feeds.upbit_books, extra) if extra else None
                else:
                    f_books = self.feeds.pool.submit(self.feeds.upbit_books)
                f_g = self.feeds.pool.submit(self.feeds.global_mids) if is_poll else None
                f_alt = self.feeds.pool.submit(self.feeds.coinone_books, want_alt) if want_alt else None
                books = f_books.result()
                g = f_g.result() if f_g else None
                alt = f_alt.result() if f_alt else {}
                fails = 0
                self.errors.pop("feed", None)
            except Exception as e:  # noqa: BLE001
                fails += 1
                self.errors["feed"] = f"{type(e).__name__}: {str(e)[:120]}"
                if fails in (1, 20) or fails % 200 == 0:
                    log(f"시세 받기 실패({fails}번째): {self.errors['feed']}")
                if is_poll:
                    next_poll = time.time() + min(5.0, 0.5 * fails)
                else:
                    self.stop.wait(0.3)
                self._write_live(time.time())
                continue
            self.loop_ms = (self.loop_ms + [(time.time() - t_req) * 1000])[-40:]
            ext: dict = {}
            if f_ext is not None:
                try:
                    ext = f_ext.result()
                    self.errors.pop("feed_extra", None)
                except Exception as e:  # noqa: BLE001  (나머지 코인이 실패해도 기본 코인 기록은 계속)
                    self.errors["feed_extra"] = f"{type(e).__name__}: {str(e)[:100]}"
            for coin in self.feeds.coins:
                bk = books.get(coin) or ext.get(coin)
                if bk is None:
                    continue
                if g is not None and coin in g:
                    self.scalper.on_tick(t_req, coin, g[coin], bk, alt.get(coin))
                    if bk.ok and coin in COINS:
                        TAPE.add(coin, t_req, g[coin], bk.ask, bk.bid)  # 실시간 그래프용
                else:
                    self.scalper.on_book(t_req, coin, bk, alt.get(coin))
            if is_poll:
                next_poll = max(next_poll + self.poll, time.time())
            for ev in self.scalper.drain():
                if ev["type"] == "trade":  # 나중에 그 순간을 그래프로 다시 볼 수 있게 앞뒤 시세를 같이 남긴다(판정에는 안 씀)
                    ev["detail"]["tape"] = TAPE.clip(ev["coin"], ev["signal_t"] - 20, ev["exit_t"])
                self.store.add_event(ev)

            now = time.time()
            if now - last_beat >= 10:
                last_beat = now
                self.store.heartbeat(now, source)
            if now - last_cost >= self.cost_every:
                last_cost = now
                self._log_costs(now, books)
            if now - last_live >= 1.0:
                last_live = now
                self._write_live(now)
        self.store.heartbeat(time.time(), source)  # 멈춘 시각까지 켜져 있던 것으로 기록
        self._write_live(time.time(), stopped=True)

    def _log_costs(self, t: float, books: dict) -> None:
        base = getattr(self.feeds, "base", self.feeds.coins)  # 호가 비용 기록은 기본 코인만

        def record(exchange: str, bs: dict) -> None:
            for coin, b in bs.items():
                if coin in base and b is not None and b.ok:
                    self.store.add_cost(t, coin, exchange, b.spread, round_trip_cost(b, 1_000_000),
                                        round_trip_cost(b, 5_000_000), round_trip_cost(b, 10_000_000))
        record("upbit", books)
        try:
            record("coinone", self.feeds.coinone_books(base))
        except Exception as e:  # noqa: BLE001
            self.errors["coinone"] = str(e)[:100]

    def _write_live(self, t: float, stopped: bool = False) -> None:
        snap = self.scalper.snapshot() if self.scalper else {}
        source = snap.get("source")
        write_json(LIVE_PATH, {
            "t": t, "started": self.started, "stopped": stopped, "source": source,
            "source_name": SOURCE_NAMES.get(source, source), "official": source == OFFICIAL_SOURCE,
            "loop_ms": sum(self.loop_ms) / len(self.loop_ms) if self.loop_ms else None,
            "errors": self.errors, "scalp": snap,
        })


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    engine = Engine(force="--force" in argv)
    log("시작 — 실제 주문은 내지 않습니다. 끄려면 Ctrl+C")
    try:
        engine.run()
    except KeyboardInterrupt:
        engine.stop.set()
        log("멈춤")


def start_in_thread() -> threading.Thread:
    """화면 서버 안에서 함께 돌릴 때. 엔진이 죽으면 10초 뒤 다시 시작한다.

    방금 꺼진 엔진의 기록(20초 안)이 남아 있으면 '이미 돌고 있음'으로 거절되므로, 그때는 잠깐 기다렸다 다시 만든다.
    """
    def forever() -> None:
        engine, told = None, False
        while engine is None:
            try:
                engine = Engine()
            except RuntimeError as e:
                if not told:
                    log(f"{e} — 비는 대로 시작")
                    told = True
                time.sleep(2)  # 다시 켰을 때 기록이 비는 시간을 줄인다(20초가 지나면 바로 시작)
        while not engine.stop.is_set():
            try:
                engine.run()
            except Exception:  # noqa: BLE001
                log("엔진 오류 — 10초 뒤 다시 시작:\n" + traceback.format_exc(limit=4))
                engine.stop.wait(10)

    th = threading.Thread(target=forever, daemon=True, name="paper-engine")
    th.start()
    return th


if __name__ == "__main__":
    main()
