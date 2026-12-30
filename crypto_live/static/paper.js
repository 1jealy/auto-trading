/* 모의 투자 화면 — 엔진(src/autotrade/paper)이 남긴 기록을 서버(/api/paper/*)에서 읽어 보여 준다.
 * 계산은 전부 엔진이 한다. 이 파일은 그리기만 한다.
 */
"use strict";

const KST = 9 * 3600;
const $ = (id) => document.getElementById(id);
const store = {
  get(k, d) { try { return localStorage.getItem(k) ?? d; } catch { return d; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* 없어도 동작 */ } },
};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const won = (v, sign = false) => (v == null || !isFinite(v) ? "—" : `${sign && v > 0 ? "+" : ""}${Math.round(v).toLocaleString("ko-KR")}원`);
const pct = (v, d = 2, sign = true) => (v == null || !isFinite(v) ? "—" : `${sign && v > 0 ? "+" : ""}${(v * 100).toFixed(d)}%`);
const num = (v, d = 0) => (v == null || !isFinite(v) ? "—" : v.toLocaleString("ko-KR", { maximumFractionDigits: d }));
const dirOf = (v) => (v > 0 ? "up" : v < 0 ? "down" : "flat");
const p2 = (n) => String(n).padStart(2, "0");
function clock(sec, withDate = false) {
  const d = new Date((sec + KST) * 1000);
  const hms = `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}:${p2(d.getUTCSeconds())}`;
  return withDate ? `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${hms}` : hms;
}
function span(sec) {
  if (sec == null || !isFinite(sec)) return "—";
  sec = Math.max(0, Math.round(sec));
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d) return `${d}일 ${h}시간`;
  if (h) return `${h}시간 ${m}분`;
  if (m) return `${m}분 ${sec % 60}초`;
  return `${sec}초`;
}
const icon = (name) => `<svg width="20" height="20" aria-hidden="true"><use href="#i-${name}"/></svg>`;

const S = { data: null, seen: {}, trades: {}, tradeN: {}, failed: 0, view: "home", pick: store.get("pick", "s12"), scalp: store.get("scalp", "s18"),
  coin: store.get("coin", "KRW-BTC"), range: Number(store.get("range", "90")), coins: null, coinsAt: null, ipo: null, ipoAt: null, draft: {}, saved: {},
  tape: { coin: store.get("tape", "BTC"), span: Number(store.get("tapeSpan", "180")), points: [], info: null } };
const SLOW_INFO = {
  s13: { desc: "선물 펀딩비·김치 프리미엄이 과열이 아니고 가격이 20일 평균 위일 때만 비트코인 보유. 매일 오전 9시 판단.", color: "--s-b" },
  s14: { desc: "비트코인·이더리움·리플·솔라나 중 변동성 대비 상승폭이 큰 2개를 50%씩 보유. 모두 하락 중이면 현금. 매주 월요일 오전 9시 판단.", color: "--s-c" },
  s12: { desc: "ETF 5개를 변동성이 낮을수록 많이 편입. 주식 ETF 2개는 120일 평균 아래면 단기채권으로 교체. 매주 마지막 거래일 장 마감 뒤 판단, 다음 거래일 아침 체결.", color: "--s-a" },
  c_btc: { color: "--ink-3", dash: "" },
  c_etf4: { color: "--ink-3", dash: "7 4" },
  c_etf5: { color: "--ink-3", dash: "12 3 2 3" },
  c_kodex: { color: "--ink-3", dash: "2 4" },
  s29: { desc: "선물 펀딩비가 최근 90일 중 하위 10%로 내려간 날(공매도 쏠림) 비트코인 매수, 신호가 끊긴 뒤 3일이 지나면 매도. 매일 오전 9시 판단.", color: "--s-d" },
  s30: { desc: "김치 프리미엄이 최근 90일 중 하위 10%로 내려가면(국내만 투매) 비트코인 매수. 평소 수준(중앙값)을 회복하거나 7일이 지나면 매도.", color: "--s-e" },
  s31: { desc: "대형 코인 10개에 10%씩 배분. 비트코인이 60일 평균 위이고 해당 코인이 60일 평균보다 2% 넘게 높으면 매수, 2% 넘게 낮으면 매도.", color: "--s-f" },
  s32: { desc: "비트코인이 60일 평균 위(±2% 띠)일 때만 보유. 최근 20일 변동성이 클수록 비중 축소(연 50% 기준).", color: "--s-a", dash: "6 3" },
  s33: { desc: "#31과 같은 규칙에 내 판단을 반영. '내 판단' 화면에서 '사지 않기'·'들고 가기'를 고르면 다음 결정부터 적용되며, 선택 시각과 이유를 저장합니다.", color: "--s-c", dash: "6 3" },
  s34: { desc: "테더(1달러 연동 코인)의 웃돈(환율과의 차이)이 평소보다 크게 낮아지면(최근 90일 중 하위 10%이고 중앙값보다 0.6%p 넘게 낮음) 원화를 테더로 교환, 평소 수준을 회복하면 원화로 교환. 매일 오전 9시 판단.", color: "--s-b", dash: "6 3" },
  s36: { desc: "'내 판단'에서 고른 것과 반대로 움직이는 모의 계좌. 판단에 영향을 주지 않도록 성적은 이 화면에만 표시합니다.", color: "--s-d", dash: "6 3" },
  s38: { desc: "시가총액 미달로 상장폐지 위기였으나 이익을 내서 새 규정으로 면제되는 소형 회사 24개를 균등 매수. 규정 시행 다음 거래일 아침 매수, 40거래일 뒤 아침 전량 매도. 한 번만 진행하는 시험입니다.", color: "--s-f", dash: "6 3" },
  c_other38: { color: "--ink-3", dash: "3 3" },
  c_kq150: { color: "--ink-3", dash: "8 2 2 2" },
  c_usdt: { color: "--ink-3", dash: "5 2 1 2" },
  c_btc2: { color: "--ink-3", dash: "1 3" },
  c_coin10: { color: "--ink-3", dash: "9 3" },
  s41: { desc: "코스피200·코스닥·나스닥100·비트코인 4칸에 균등 배분. 칸마다 기준 지수가 200일 평균보다 2% 넘게 높으면 켜고 2% 넘게 낮으면 끔. 켠 칸도 최근 20일 변동성이 연 40%를 넘으면 그만큼 비중 축소. 나머지는 단기채권. 매일 장 마감 뒤 판단, 다음 날 아침 체결. (#40 시험 결과를 본 뒤 고른 규칙이므로 앞으로 12개월 기록으로만 판정)", color: "--s-e", dash: "6 3" },
  c_mix4: { color: "--ink-3", dash: "6 2 1 2" },
};
const SCALP_INFO = {
  s18: "해외가 3초에 0.15% 오르고, 업비트가 뒤처진 폭이 그 순간 비용(호가 차이 + 수수료 0.10%)보다 0.05%p 넘게 클 때만 100만 원 매수. 업비트가 따라잡거나, 해외가 되돌아오거나, 30초가 지나면 매도.",
  s17: "해외가 3초에 0.35% 오르고 업비트가 0.20%p 넘게 뒤처지면 500만 원 매수. +0.25% 익절, −0.30% 손절, 최대 60초 보유.",
};
/** 숫자 한 줄: [이름, 값, 설명] */
const statRow = (rows) => `<dl class="stats">${rows.map(([l, v, sub]) => `<div><dt>${l}</dt><dd>${v}</dd><small>${sub}</small></div>`).join("")}</dl>`;
const SCALP_NAMES = { s17: "#17 틈 단타 (정식)", s18: "#18 비용을 넘는 틈만 자주" };

/** 내용이 바뀐 부분만 다시 그린다 (2초마다 전체를 갈아 끼우면 깜빡이고 가리키던 곳이 풀린다) */
function changed(key, value) {
  const s = JSON.stringify(value);
  if (S.seen[key] === s) return false;
  S.seen[key] = s;
  return true;
}

async function getJSON(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (r.status === 401) { location.href = `/login.html?next=${encodeURIComponent(location.pathname)}`; throw new Error("PIN 필요"); }
  const b = await r.json().catch(() => null);
  if (!r.ok) throw new Error((b && b.error) || `HTTP ${r.status}`);
  return b;
}

/* ── 엔진 상태 (모든 화면 공통) ── */
function renderEngine(d) {
  const e = d.engine, warn = [];
  if (!e.alive) warn.push(e.last ? `기록 엔진이 꺼져 있습니다. 마지막 기록 ${clock(e.last, true)}. 단타는 엔진이 켜져 있는 동안만 기록됩니다.` : "기록 엔진이 켜진 적이 없습니다.");
  if (!e.official) warn.push(`OKX 선물 연결 실패로 <b>${esc(e.source_name)}</b> 가격을 대신 사용 중입니다. 이 기록은 단타 채점에서 제외합니다.`);
  if (e.errors && e.errors.feed) warn.push(`시세 수신 실패: ${esc(e.errors.feed)}`);
  $("eng-warn").hidden = !warn.length;
  if (changed("warn", warn)) $("eng-warn").innerHTML = warn.join("<br>");
  document.querySelectorAll("[data-source]").forEach((el) => { el.textContent = e.source_name; });
  $("status").dataset.state = e.alive ? "live" : "closed";
  $("status-text").textContent = e.alive ? "기록 중" : "엔진 꺼짐";
}

/* ── 한눈에 ── */
const viewOf = (r) => (r.group === "scalp" ? `#scalp/${r.key}` : r.key === "s33" ? "#judge" : `#slow/${r.key}`);
const shortName = (n) => n.replace(/^#\d+ /, "");
const numOf = (n) => (n.match(/^#\d+/) || [""])[0];
function boardRows(rows, control) {
  return `<tbody>${control ? '<tr class="grp"><th colspan="5" scope="colgroup">비교 기준 <small>매매 없이 보유했을 때</small></th></tr>' : ""}${rows.map((r) => {
    const name = control ? `<span class="b-name">${esc(r.name)}</span>`
      : `<a class="b-name" href="${viewOf(r)}"><i>${numOf(r.name)}</i>${esc(shortName(r.name))}</a>`;
    if (r.error) return `<tr><th scope="row">${name}<small>자료 수신 실패</small></th><td class="c-spark"></td><td>—</td><td class="c-diff"></td><td class="c-mdd"></td></tr>`;
    const note = r.group === "scalp" ? `거래 ${num(r.trades)}건 · 건당 ${pct(r.mean_net, 3)}` : control ? "" : r.holding.length ? `${r.holding.map(esc).join(", ")} 보유` : "현금 대기 중";
    return `<tr><th scope="row">${name}${note ? `<small>${note}</small>` : ""}</th><td class="c-spark">${spark(r.spark, dirOf(r.ret))}</td>
      <td><b data-dir="${dirOf(r.ret)}">${pct(r.ret)}</b><small>${won(r.value)}</small></td>
      <td class="c-diff">${r.diff == null ? "" : `<b data-dir="${dirOf(r.diff)}">${r.diff > 0 ? "+" : ""}${(r.diff * 100).toFixed(1)}%p</b><small>${esc(r.against)}</small>`}</td>
      <td class="c-mdd">${pct(r.mdd, 1)}</td></tr>`;
  }).join("")}</tbody>`;
}
function spark(vals, dir) {
  if (!vals || vals.length < 2) return "";
  const lo = Math.min(...vals), hi = Math.max(...vals), W = 88, H = 26, y = (v) => (hi > lo ? 2 + (H - 4) * (hi - v) / (hi - lo) : H / 2);
  return `<svg class="spark" data-dir="${dir}" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true"><polyline points="${
    vals.map((v, i) => `${(i * W / (vals.length - 1)).toFixed(1)},${y(v).toFixed(1)}`).join(" ")}"/></svg>`;
}
function renderHome(d) {
  const all = (d.board || []).filter((r) => r.home !== false), mine = all.filter((r) => r.group !== "control"), on = mine.filter((r) => r.started || r.error), soon = mine.filter((r) => !r.started && !r.error);
  if (changed("board", all)) {
    const judged = on.filter((r) => r.diff != null), ahead = judged.filter((r) => r.diff > 0), idle = ahead.filter((r) => !r.trades).length;
    $("lead-line").textContent = !judged.length ? "비교할 기록이 아직 부족합니다" : !ahead.length ? "비교 기준을 상회한 전략이 없습니다"
      : idle === ahead.length ? `기준을 상회한 ${idle}개는 모두 매수 없이 현금 대기 중입니다` : `전략 ${judged.length}개 중 ${ahead.length}개가 비교 기준 상회`;
    const controls = all.filter((r) => r.group === "control" && r.started);
    $("board").innerHTML = (on.length ? `<table class="board"><thead><tr><th scope="col">전략</th><th scope="col" class="c-spark">흐름</th><th scope="col">수익률</th>
      <th scope="col" class="c-diff">기준 대비</th><th scope="col" class="c-mdd">최대<br>낙폭</th></tr></thead>${boardRows(on, false)}${controls.length ? boardRows(controls, true) : ""}</table>` : `<p class="empty">엔진 계산 후 표시</p>`)
      + (soon.length ? `<h4 class="mini-title">첫 거래 대기 중인 전략</h4><ul class="soon">${soon.map((r) =>
        `<li><a href="${viewOf(r)}"><i>${numOf(r.name)}</i>${esc(shortName(r.name))}</a><span>${r.start ? `${Number(r.start.slice(5, 7))}월 ${Number(r.start.slice(8))}일 시작` : ""}</span></li>`).join("")}</ul>` : "");
  }
  const s33 = d.slow && d.slow.items && d.slow.items.s33, x = s33 && s33.explain;
  if (changed("call", [x, s33 && s33.overrides])) {
    const n = x && x.rows ? x.rows.filter((r) => r.hold).length : null, m = x && x.rows ? x.rows.filter((r) => r.override).length : 0;
    $("judge-call").innerHTML = `<h3 class="card-title">내 판단</h3><p>${n == null ? "자료 준비 중입니다." : `${btcLine(x)} 코인 10개 중 <b>${n}개</b> 보유, 내가 바꾼 판단 <b>${m}개</b>.`}</p><span class="go">그래프 보고 판단하기</span>`;
  }
  const ip = d.ipo && d.ipo.next[0];
  if (changed("ipo-call", [ip, d.ipo && d.ipo.open])) {
    $("ipo-call").hidden = !ip;
    if (ip) $("ipo-call").innerHTML = `<h3 class="card-title">공모주</h3><p>${ip.phase === "open" ? "청약 중" : "다음 청약"} <b>${esc(ip.name)}</b></p><p>${ipoDays(ip)} ${ipoChip(ip)}</p>`;
  }
  const ls = d.listing;
  if (changed("listing-call", ls && [ls.active, ls.n])) {
    $("listing-call").hidden = !ls;
    if (ls) $("listing-call").innerHTML = `<h3 class="card-title">상장 #44</h3><p>${ls.active.length ? ls.active.map((r) => `<b>${esc(r.market.slice(4))}</b> ${LIST_SAY[r.state]}`).join(", ") : "새 상장 대기 중"}</p><p>끝난 거래 <b>${ls.n}건</b>${ls.n ? ` · 평균 <b data-dir="${dirOf(ls.mean)}">${pct(ls.mean, 1)}</b>` : ""}</p>`;
  }
  const nx = d.slow && d.slow.next;
  if (nx && changed("next", nx)) {
    const groups = {};
    for (const [k, t] of Object.entries(nx)) (groups[t] ||= []).push(`#${k.slice(1)}`);
    $("next-list").innerHTML = Object.entries(groups).sort((a, b) => a[0] - b[0]).map(([t, ks]) =>
      `<li><b data-until="${t}">—</b><span>${clock(+t, true).slice(0, -3)}</span><small>${ks.join(" ")}</small></li>`).join("");
    tick();
  }
  const e = d.engine;
  $("eng-facts").innerHTML = [["해외 가격", e.source_name], ["가동 시간", span(d.uptime.seconds)], ["시세 확인 1회", e.loop_ms ? `${(e.loop_ms / 1000).toFixed(2)}초` : "—"],
    ["전략 계산", d.slow ? clock(d.slow.updated, true).slice(0, -3) : "계산 전"]].map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("");
  renderEquity(d);
  renderRecent(d);
}

/* ── 지금 해외와 국내 ── */
function renderLive(d) {
  const live = d.live, body = $("live-rows");
  if (!live || !live.coins || !Object.keys(live.coins).length) {
    if (changed("live", null)) body.innerHTML = `<tr><td colspan="6" class="empty">엔진 실행 시 표시</td></tr>`;
    return;
  }
  const now = d.now;
  body.innerHTML = Object.entries(live.coins).map(([coin, c]) => {
    const held = live.positions.filter((p) => p.coin === coin)
      .map((p) => `<span class="chip chip-hold">#${p.key.slice(1)} 보유 · ${Math.max(0, Math.round(p.exit_due - now))}초 안에 매도</span>`).join(" ");
    const lagCls = c.lag >= 0.002 ? "hot" : c.lag >= 0.0005 ? "warm" : "";
    return `<tr${coin === S.tape.coin ? ' class="on"' : ""}>
      <th scope="row"><button type="button" class="coin-pick" data-coin="${coin}" aria-pressed="${coin === S.tape.coin}"><span class="coin-cell" data-coin="${coin}"></span>${coin}</button></th>
      <td data-dir="${dirOf(c.move)}">${pct(c.move, 3)}</td>
      <td data-dir="${dirOf(c.u_move)}">${pct(c.u_move, 3)}</td>
      <td class="lag ${lagCls}">${c.lag == null ? "—" : `${(c.lag * 100).toFixed(3)}%p`}</td>
      <td>${pct(c.spread, 3, false)}${c.one_tick ? " <small>한 칸</small>" : ""}</td>
      <td>${held || '<span class="muted">대기 중</span>'}</td></tr>`;
  }).join("");
  body.querySelectorAll(".coin-cell").forEach((el) => el.replaceWith(COIN_LOGO.el(el.dataset.coin, 20)));
}

/* ── 실시간 그래프: 1초마다 새로 생긴 점만 받는다. 이 화면을 보고 있을 때만 돈다 ── */
async function pollTape() {
  const T = S.tape;
  if (S.view === "scalp" && !document.hidden && S.data) {
    try {
      const coin = T.coin, last = T.points.length ? T.points[T.points.length - 1][0] : 0;
      const r = await getJSON(`/api/paper/tape?coin=${coin}&since=${last}`);
      if (coin === T.coin) {
        T.points = T.points.concat(r.points).filter((p) => p[0] > r.now - 602);
        T.info = r;
        drawTape();
      }
    } catch { /* 다음 번에 다시 */ }
  }
  setTimeout(pollTape, 1000);
}
function drawTape() {
  const T = S.tape, r = T.info;
  if (!r) return;
  CHART.live($("tape"), { points: T.points, ratio: r.ratio, from: r.now - T.span, to: r.now, trades: r.trades, open: r.open, jumps: r.jumps,
    tFmt: (t) => clock(t),
    empty: S.data.engine.alive ? "시세 수집 중 · 몇 초 뒤 표시" : "엔진 실행 시 표시" });
  const other = ((S.data.live && S.data.live.positions) || []).find((p) => p.coin !== T.coin);
  $("trade-now").innerHTML = r.open.length ? `<b data-dir="up">${T.coin} 매수</b> ${r.open.map((p) => `#${p.key.slice(1)} ${num(p.price, 4)}원`).join(", ")} · 곧 매도`
    : other ? `<b data-dir="up">${esc(other.coin)} 보유 중</b> <button type="button" class="link-btn" data-coin="${esc(other.coin)}">해당 코인 보기</button>`
      : `<b>${T.coin}</b> 해외 3초 변화 <b data-dir="${dirOf(r.move)}">${pct(r.move, 3)}</b> · #18은 ${pct(r.need.s18, 2)}, #17은 ${pct(r.need.s17, 2)} 넘게 오르고 업비트가 뒤처지면 매수`;
}
function pickTape(coin) {
  if (!coin || coin === S.tape.coin) return;
  Object.assign(S.tape, { coin, points: [], info: null });
  store.set("tape", coin);
  $("tape").innerHTML = `<p class="empty chart-empty">불러오는 중…</p>`;
  if (S.data) renderLive(S.data);
}

/* ── 방금 사고판 기록 (모든 전략) ── */
function renderRecent(d) {
  const open = (d.live && d.live.positions) || [], rows = d.recent || [];
  if (!changed("recent", [open.map((p) => [p.key, p.coin]), rows])) return;
  const line = (key, coin, what, right, when) => `<li><a href="${key === "s17" || key === "s18" ? `#scalp/${key}` : key === "s33" ? "#judge" : `#slow/${key}`}"><b>${esc(coin)}</b> ${what}<small>#${key.slice(1)} · ${when}</small></a>${right}</li>`;
  $("recent").innerHTML = open.map((p) => line(p.key, p.coin, "매수", '<span class="chip chip-hold">보유 중</span>', "지금")).concat(rows.map((r) =>
    (r.kind === "scalp" ? line(r.key, r.coin, `${Math.round(r.held)}초 보유 후 매도`, `<b data-dir="${dirOf(r.net)}">${pct(r.net, 2)}</b>`, clock(r.t, true).slice(0, -3))
      : line(r.key, r.coin, r.kind === "buy" ? "매수" : "매도", `<span>${won(r.amount)}</span>`, clock(r.t, true).slice(0, -3))))).slice(0, 7).join("")
    || `<li class="empty">거래 기록 없음</li>`;
}

/* ── 지연 관측 ── */
function renderRadar(d) {
  const r = d.radar;
  if (!changed("radar", r)) return;
  if (!r || !r.n) {
    CHART.line($("radar-chart"), { series: [], empty: "해외가 3초에 +0.15% 넘게 오른 기록 없음" });
    $("radar-keys").innerHTML = ""; $("radar-table").innerHTML = ""; $("radar-note").textContent = "";
    return;
  }
  const series = [
    { name: "평균", color: "--s-c", points: r.curve.map((c) => [c.offset, c.catch * 100]) },
    { name: "중앙값", color: "--s-b", points: r.curve.map((c) => [c.offset, c.catch_median * 100]) },
  ];
  if (r.days > 1) series.push({ name: "관찰이 가장 많았던 하루 제외", color: "--ink-3", dash: "6 4",
    points: r.curve.filter((c) => c.catch_ex_top_day != null).map((c) => [c.offset, c.catch_ex_top_day * 100]) });
  $("radar-keys").innerHTML = series.map((s) => `<li><span class="key key-line" style="background:var(${s.color})"></span>${s.name}</li>`).join("");
  const xf = (x) => (x === 0 ? "신호 시점" : `${x}초 뒤`);
  CHART.line($("radar-chart"), { series, categorical: true, xFmt: xf, yFmt: (v) => `${Math.round(v)}%`, lines: [{ y: 100, label: "100% 반영" }] });
  $("radar-table").innerHTML = `<table class="cost"><thead><tr><th scope="col">시점</th><th scope="col">평균</th><th scope="col">중앙값</th><th scope="col">실제 측정 시점</th><th scope="col">횟수</th></tr></thead><tbody>${
    r.curve.map((c) => `<tr><th scope="row">${xf(c.offset)}</th><td>${Math.round(c.catch * 100)}%</td><td>${Math.round(c.catch_median * 100)}%</td><td>${c.actual.toFixed(2)}초</td><td>${num(c.n)}</td></tr>`).join("")}</tbody></table>`;
  $("radar-note").textContent = `관찰 ${num(r.n)}회 · ${r.days}일 · 가장 많았던 날 ${r.top_day} (${num(r.top_day_n)}회) · 해외 상승폭 평균 ${pct(r.mean_move, 2)}. `
    + "100%에 빨리 닿을수록 틈이 빨리 사라진다는 뜻입니다. '실제 측정 시점'이 목표보다 많이 늦으면 통신이 느린 곳에서 측정한 기록입니다.";
}

/* ── 단타 카드 ── */
function criteria(s, official) {
  const need = s.rules.min_events, enough = s.n_events >= need;
  const mark = (ok, ready = true) => (!ready ? "wait" : ok ? "ok" : "no");
  const rows = [
    ["건당 평균 플러스 (업비트 비용 차감 후)", s.n ? pct(s.mean_net, 3) : "거래 없음", mark(s.mean_net > 0, s.n > 0)],
    ["우연이 아닐 것 (사건 단위 t값 2.5 이상)", s.t == null ? "거래 수 부족" : `t값 ${s.t.toFixed(2)} (거래 단위로 계산하면 ${s.t_trades == null ? "—" : s.t_trades.toFixed(2)})`, mark(s.t >= 2.5, s.t != null)],
    ["수익 상위 3일을 제외해도 플러스", s.mean_ex_top3 == null ? "4일 이상 필요" : pct(s.mean_ex_top3, 3), mark(s.mean_ex_top3 > 0, s.mean_ex_top3 != null)],
    ["전반·후반 모두 플러스", s.first_half == null ? "거래 수 부족" : `${pct(s.first_half, 3)} / ${pct(s.second_half, 3)}`, mark(s.first_half > 0 && s.second_half > 0, s.first_half != null)],
  ];
  const head = !official ? "시험 기록으로 채점 제외 (참고용)"
    : enough ? `사건 ${num(s.n_events)}회 · 채점 가능` : `사건 ${num(s.n_events)} / ${num(need)}회 · 채점 전 (현재 값은 참고용)`;
  return `<h3 class="mini-title">채점 <small>${head}</small></h3>
    <p class="fine-note">60초 안에 이어진 신호(여러 코인이 함께 움직인 경우 등)는 한 사건으로 묶어 집계합니다. 거래 ${num(s.n)}건 = 사건 ${num(s.n_events || 0)}회.</p><ul class="check-list crit">${rows.map(([t, v, m]) => `
    <li class="check ${m}">${icon(m)}<div><p class="check-title">${t}</p><p class="check-detail">${v}</p></div></li>`).join("")}</ul>`;
}
function groupTable(title, groups) {
  const all = Object.keys(groups || {});
  if (!all.length) return "";
  const keys = all.sort((a, b) => groups[b].n - groups[a].n).slice(0, 15);
  const more = all.length > keys.length ? `<p class="fine-note">거래가 많은 ${keys.length}개만 표시 (전체 ${all.length}개)</p>` : "";
  return `${more}<div class="table-scroll"><table class="cost tbl-s"><thead><tr><th scope="col">${title}</th><th scope="col">횟수</th><th scope="col">건당 평균</th></tr></thead><tbody>${
    keys.map((k) => `<tr><th scope="row">${esc(k)}</th><td>${num(groups[k].n)}</td><td data-dir="${dirOf(groups[k].mean)}">${pct(groups[k].mean, 3)}</td></tr>`).join("")}</tbody></table></div>`;
}
function renderScalp(d, key) {
  const s = d.scalp[key], box = $("scalp-box");
  if (!s || !changed("scalp", [key, s, d.engine.official])) return;
  const pnl = s.value - s.capital;
  const tiles = [
    ["계좌 가치", won(s.value), `<span class="pnl-inline" data-dir="${dirOf(pnl)}">${won(pnl, true)} (${pct(pnl / s.capital)})</span>`],
    ["거래", `${num(s.n)}건`, s.n ? `오늘 ${num(s.today)}건 · ${s.days}일${s.refills ? ` · 모의 자금 충전 ${num(s.refills)}회` : ""}` : "기록 없음"],
    ["건당 평균", `<span data-dir="${dirOf(s.mean_net)}">${pct(s.mean_net, 3)}</span>`, `비용 차감 전 ${pct(s.mean_gross, 3)}`],
    ["승률", s.n ? pct(s.win_rate, 0, false) : "—", "수수료 차감 후 이익 거래"],
    ["코인원 적용 시", `<span data-dir="${dirOf(s.mean_alt)}">${pct(s.mean_alt, 3)}</span>`, s.n_alt ? `수수료 0% 가정 · ${num(s.n_alt)}건 비교` : "수수료 0% 가정"],
  ];
  box.innerHTML = `
    <h2 class="card-title">${esc(SCALP_NAMES[key])}</h2><p class="card-sub">${SCALP_INFO[key]}</p>
    ${statRow(tiles)}
    <h3 class="mini-title">누적 손익 <small>거래 종료 시점 기준</small></h3>
    <div class="svg-chart" id="curve-${key}" role="img" aria-label="${SCALP_NAMES[key]} 누적 손익. 아래 거래 목록에 같은 내용이 있습니다."></div>
    ${criteria(s, d.engine.official)}
    <div class="two">${groupTable("매도 사유", s.reasons)}${groupTable("코인", s.coins)}</div>
    <h3 class="mini-title">최근 거래 <small>누르면 당시 호가창 표시</small></h3>
    <ol class="trade-list" id="trades-${key}"><li class="empty">거래 없음</li></ol>
    <button type="button" class="link-btn" id="more-${key}" hidden>더 보기</button>`;
  const width = s.n > 0 ? s.last_t - s.first_t : 0;
  CHART.line($(`curve-${key}`), {
    series: [{ name: "누적 손익", color: "--eq", points: s.curve || [] }], empty: "첫 거래 종료 후 표시",
    xFmt: (t) => (width < 1800 ? clock(t) : width < 172800 ? clock(t).slice(0, 5) : dayLabel(t + KST)), tipFmt: (t) => clock(t, true), yFmt: (v) => won(v, true), lines: [{ y: 0 }],
  });
  $(`more-${key}`).addEventListener("click", () => loadTrades(key, true));
  drawTrades(key);
  if (S.tradeN[key] !== s.n) { S.tradeN[key] = s.n; loadTrades(key, false); }
}
async function loadTrades(key, more) {
  const cur = S.trades[key] || [];
  const q = new URLSearchParams({ key, limit: more ? "50" : "12", source: S.data.engine.source });
  if (more && cur.length) q.set("before", cur[cur.length - 1].id);
  try {
    const { trades } = await getJSON(`/api/paper/trades?${q}`);
    S.trades[key] = more ? cur.concat(trades) : trades.concat(cur.filter((t) => !trades.length || t.id < trades[trades.length - 1].id));
    drawTrades(key);
  } catch { /* 다음 번에 다시 */ }
}
function drawTrades(key) {
  const list = S.trades[key] || [], el = $(`trades-${key}`);
  if (!el || !list.length) return;
  el.innerHTML = list.map((t) => `
    <li><button type="button" class="trade" data-id="${t.id}">
      <span class="when">${clock(t.entry_t, true)}</span>
      <span class="what"><b>${t.coin}</b> ${esc(t.reason)} · ${(t.exit_t - t.entry_t).toFixed(1)}초</span>
      <span class="net" data-dir="${dirOf(t.net_pct)}">${pct(t.net_pct, 3)} <small>${won(t.net_krw, true)}</small></span>
    </button></li>`).join("");
  el.querySelectorAll(".trade").forEach((b) => b.addEventListener("click", () => openAudit(b.dataset.id)));
  $(`more-${key}`).hidden = list.length >= (S.data.scalp[key].n || 0);
}

/* ── 감사 기록 (거래 하나를 원자료와 대조) ── */
function bookTable(book, title) {
  if (!book) return "";
  const rows = [...book.asks].reverse().map((a) => `<tr class="ask"><td>${num(a[0], 4)}</td><td>${num(a[0] * a[1])}원</td></tr>`)
    .concat(book.bids.map((b) => `<tr class="bid"><td>${num(b[0], 4)}</td><td>${num(b[0] * b[1])}원</td></tr>`)).join("");
  return `<div><h3 class="mini-title">${title}</h3><table class="cost book-snap"><thead><tr><th scope="col">가격</th><th scope="col">잔량(금액)</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
async function openAudit(id) {
  const dlg = $("audit");
  $("audit-body").innerHTML = `<p class="empty">불러오는 중…</p>`;
  dlg.showModal();
  try {
    const t = await getJSON(`/api/paper/trade?id=${id}`), x = t.detail;
    const fee = t.amount * 0.0005 * 2 + (t.gross_pct * t.amount) * 0.0005;
    const steps = [
      [clock(t.signal_t, true), "신호", `해외 3초 변화 ${pct(t.move, 3)}, 업비트 뒤처짐 ${(t.lag * 100).toFixed(3)}%p. 당시 호가 차이 ${pct(x.spread_signal, 3, false)}.`],
      [clock(t.entry_t, true), "매수", `신호 ${(x.latency_in * 1000).toFixed(0)}ms 뒤 새로 받은 호가창에서 ${won(t.amount)}을 평균 ${num(t.entry_price, 4)}원에 체결 (호가 ${x.entry_levels}칸 사용, 중간 가격 대비 ${pct(t.entry_price / x.entry_mid - 1, 3)}).`],
      [clock(t.exit_t, true), `매도 — ${esc(t.reason)}`, `조건 충족 ${(x.latency_out * 1000).toFixed(0)}ms 뒤 호가창에서 평균 ${num(t.exit_price, 4)}원에 체결 (중간 가격 대비 ${pct(t.exit_price / x.exit_mid - 1, 3)}).`],
    ];
    $("audit-title").textContent = `${SCALP_NAMES[t.key]} · ${t.coin} · 기록 ${t.id}번`;
    $("audit-body").innerHTML = `
      <ol class="timeline">${steps.map(([w, h, b]) => `<li class="tl"><span class="when">${w}</span><span class="what"><b>${h}</b><br>${b}</span></li>`).join("")}</ol>
      ${x.tape && x.tape.length > 3 ? '<div class="live-chart small" id="replay" role="img" aria-label="거래 앞뒤의 해외 가격과 업비트 가격"></div><p class="fine-note">보라색: 해외(원화 환산) · 굵은 선: 업비트</p>' : ""}
      <div class="tiles">
        <div class="tile"><span class="tile-label">비용 차감 전</span><b data-dir="${dirOf(t.gross_pct)}">${pct(t.gross_pct, 3)}</b><small>호가 체결만 반영</small></div>
        <div class="tile"><span class="tile-label">업비트 수수료</span><b>${won(-fee)}</b><small>0.05% × 2</small></div>
        <div class="tile"><span class="tile-label">순손익</span><b data-dir="${dirOf(t.net_krw)}">${won(t.net_krw, true)}</b><small>${pct(t.net_pct, 3)}</small></div>
        <div class="tile"><span class="tile-label">코인원 적용 시</span><b data-dir="${dirOf(t.alt_net_pct)}">${pct(t.alt_net_pct, 3)}</b><small>수수료 0% 가정</small></div>
      </div>
      <p class="fine-note">해외 가격(${esc(t.source)}): 신호 3초 전 ${num(x.g_ref, 6)} → 신호 시점 ${num(x.g_signal, 6)}. 신호 3초 전 업비트 매도 호가 ${num(x.u_ref, 4)}원.</p>
      <div class="two">${bookTable(x.signal_book, "신호 시점 호가창")}${bookTable(x.entry_book, "매수 시점 호가창")}${bookTable(x.exit_book, "매도 시점 호가창")}</div>`;
    if ($("replay")) {
      const p = x.tape, a = p[0];
      CHART.live($("replay"), { points: p, ratio: (a[2] + a[3]) / 2 / a[1], from: a[0], to: t.exit_t + 2, trades: [t], open: [], tFmt: (s) => clock(s) });
    }
  } catch (e) {
    $("audit-body").innerHTML = `<p class="empty">기록 읽기 실패: ${esc(e.message)}</p>`;
  }
}

/* ── 느린 전략 ── */
function holdingsLine(it) {
  if (!it.holdings.length) return `<span class="chip">현금 100%</span>`;
  const cash = it.cash / it.value;
  return it.holdings.map((h) => `<span class="chip chip-hold">${esc(h.name)} ${pct(h.weight, 0, false)}</span>`).join(" ")
    + (cash > 0.005 ? ` <span class="chip">현금 ${pct(cash, 0, false)}</span>` : "");
}
function explain13(x) {
  if (!x) return `<p class="empty">판단 기록 없음</p>`;
  if (!x.complete) return `<p class="fine-note">${x.date} 자료 누락으로 기존 상태를 유지했습니다.</p>`;
  const f = `${(x.funding * 100).toFixed(4)}%`, k = pct(x.kimchi, 2);
  const rows = x.holding
    ? [["펀딩비가 과열이 아님", `최근 9회 평균 ${f} · 0.06% 초과 시 매도`, !x.sell.funding],
      ["김치 프리미엄이 과열이 아님", `${k} · 3개월 중 상위 5% 선 ${pct(x.k_sell, 2)} 초과 시 매도`, !x.sell.kimchi],
      ["20일 평균 근처 위", `종가 ${num(x.close)}원 · 평균의 98.5%인 ${num(x.ma * 0.985)}원 미만이면 매도`, !x.sell.trend]]
    : [["펀딩비가 식어 있음", `최근 9회 평균 ${f} · 0.03% 이하여야 매수`, x.buy.funding],
      ["김치 프리미엄이 높지 않음", `${k} · 3개월 중 상위 20% 선 ${pct(x.k_buy, 2)} 이하여야 매수`, x.buy.kimchi],
      ["20일 평균 위", `종가 ${num(x.close)}원 · 20일 평균 ${num(x.ma)}원`, x.buy.trend]];
  return `<p class="fine-note">${x.date} 캔들 마감 기준 · ${x.holding ? "보유 중 · 아래 조건 중 하나라도 깨지면 매도" : "현금 대기 중 · 아래 3개 조건 모두 충족 시 매수"}</p>
    <ul class="check-list crit">${rows.map(([t, v, ok]) => `<li class="check ${ok ? "ok" : "no"}">${icon(ok ? "ok" : "no")}<div><p class="check-title">${t}</p><p class="check-detail">${v}</p></div></li>`).join("")}</ul>`;
}
function explain14(x) {
  if (!x || !x.rows.length) return `<p class="empty">자료 부족</p>`;
  return `<p class="fine-note">${x.as_of} 마감 기준 점수 (실제 판단은 일요일 캔들이 끝난 월요일 오전)</p>
    <div class="table-scroll"><table class="cost tbl-s"><thead><tr><th scope="col">코인</th><th scope="col">21일 수익률</th><th scope="col">점수</th><th scope="col">현재 기준</th></tr></thead><tbody>${
    x.rows.map((r) => `<tr><th scope="row">${r.ticker.replace("KRW-", "")}</th><td data-dir="${dirOf(r.ret)}">${pct(r.ret, 1)}</td><td>${r.score.toFixed(1)}</td><td>${r.pick ? "<b>편입</b>" : r.ret > 0 ? "순위 밖" : "하락 중"}</td></tr>`).join("")}</tbody></table></div>`;
}
function explain12(x) {
  if (!x || !x.rows) return `<p class="empty">120거래일치 자료가 부족한 자산이 있어 전액 단기채권 보유</p>`;
  return `<p class="fine-note">${x.as_of} 마감 기준 (실제 판단은 주 마지막 거래일)</p>
    <div class="table-scroll"><table class="cost tbl-s"><thead><tr><th scope="col">자산</th><th scope="col">일간 변동성</th><th scope="col">기본 비중</th><th scope="col">120일 평균 대비</th><th scope="col">현재 기준</th></tr></thead><tbody>${
    x.rows.map((r) => `<tr><th scope="row">${esc(r.name)}</th><td>${pct(r.vol, 2, false)}</td><td>${pct(r.base, 0, false)}</td><td data-dir="${dirOf(r.close / r.ma - 1)}">${pct(r.close / r.ma - 1, 1)}</td><td>${r.hold ? "편입" : "<b>단기채권</b>"}</td></tr>`).join("")}</tbody></table></div>`;
}
function explain29(x) {
  if (!x) return `<p class="empty">자료 부족 (펀딩비 90일치가 쌓인 뒤 판단)</p>`;
  return `<p class="fine-note">${x.date} 캔들 마감 기준 · ${x.holding ? `보유 중 (신호 없이 ${x.left}일 더 지나면 매도)` : "현금 대기 중"}</p>
    <ul class="check-list crit"><li class="check ${x.signal ? "ok" : "no"}">${icon(x.signal ? "ok" : "no")}<div><p class="check-title">펀딩비가 90일 중 하위 10% 이하</p><p class="check-detail">최근 9회 평균 ${pct(x.funding, 4)} · 하위 10% 선 ${pct(x.line, 4)}</p></div></li></ul>`;
}
function explain30(x) {
  if (!x) return `<p class="empty">자료 부족</p>`;
  const buy = x.kimchi != null && x.low != null && x.kimchi <= x.low;
  return `<p class="fine-note">${x.date} 캔들 마감 기준 · ${x.holding ? `보유 중 (${x.since} 결정으로 매수. 김프가 ${pct(x.mid, 2)} 이상이 되거나 7일이 지나면 매도)` : "현금 대기 중"}</p>
    <ul class="check-list crit"><li class="check ${buy ? "ok" : "no"}">${icon(buy ? "ok" : "no")}<div><p class="check-title">김치 프리미엄이 90일 중 하위 10% 이하</p><p class="check-detail">현재 ${pct(x.kimchi, 2)} · 하위 10% 선 ${pct(x.low, 2)} · 중앙값 ${pct(x.mid, 2)}</p></div></li></ul>`;
}
function explain32(x) {
  if (!x) return `<p class="empty">자료 부족</p>`;
  return `<p class="fine-note">${x.date} 캔들 마감 기준 · ${x.holding ? `보유 비중 <b>${pct(x.weight, 0, false)}</b>` : "현금 대기 중"}</p>
    <ul class="check-list crit"><li class="check ${x.holding ? "ok" : "no"}">${icon(x.holding ? "ok" : "no")}<div><p class="check-title">60일 평균 띠 위</p><p class="check-detail">종가 ${num(x.close)}원 · 60일 평균 ${num(x.ma)}원 (매수 +2% 위 · 매도 −2% 아래)</p></div></li>
    <li class="check ok">${icon("ok")}<div><p class="check-title">최근 20일 변동성(연환산)</p><p class="check-detail">${pct(x.vol, 0, false)} → 목표 비중 ${pct(Math.min(1, 0.5 / (x.vol || 1)), 0, false)}</p></div></li></ul>`;
}
function explain41(x) {
  if (!x || !x.rows) return `<p class="empty">자료 부족</p>`;
  return `<p class="fine-note">${x.as_of} 마감 기준 (현재 값으로 계산)</p>
    <div class="table-scroll"><table class="cost tbl-s"><thead><tr><th scope="col">칸</th><th scope="col">200일 평균 대비</th><th scope="col">흐름</th><th scope="col">변동성(연)</th><th scope="col">목표 비중</th></tr></thead><tbody>${
    x.rows.map((r) => !r.ready ? `<tr><th scope="row">${esc(r.name)}</th><td colspan="4">200일치 자료 부족</td></tr>`
      : `<tr><th scope="row">${esc(r.name)}</th><td data-dir="${dirOf(r.close / r.ma - 1)}">${pct(r.close / r.ma - 1, 1)}</td><td>${r.rising ? "<b>켜짐</b>" : "꺼짐"}</td><td>${pct(r.vol, 0, false)}</td><td>${r.rising ? pct(r.weight, 1, false) : "0% (단기채권)"}</td></tr>`).join("")}</tbody></table></div>
    <p class="fine-note">켜짐: 평균보다 +2% 위 · 꺼짐: −2% 아래. 칸마다 최대 25%, 나머지는 단기채권.</p>`;
}
function explain34(x) {
  if (!x) return `<p class="empty">자료 부족</p>`;
  const low = x.premium != null && x.low != null && x.premium <= x.low, gap = x.premium != null && x.gap_line != null && x.premium < x.gap_line;
  const row = (ok, title, detail) => `<li class="check ${ok ? "ok" : "no"}">${icon(ok ? "ok" : "no")}<div><p class="check-title">${title}</p><p class="check-detail">${detail}</p></div></li>`;
  return `<p class="fine-note">${x.date} 캔들 마감 기준 · ${x.holding ? `테더 보유 중 (${x.since} 결정으로 매수. ${pct(x.mid, 2)} 이상 회복 시 원화로 교환)` : "원화 대기 중"}</p>
    <ul class="check-list crit">${row(low, "테더 웃돈이 90일 중 하위 10% 이하", `현재 ${pct(x.premium, 2)} · 하위 10% 선 ${pct(x.low, 2)}`)}
    ${row(gap, "평소(중앙값)보다 0.6%p 넘게 낮음", `중앙값 ${pct(x.mid, 2)} · 매수선 ${pct(x.gap_line, 2)}`)}</ul>
    <p class="fine-note">거래 ${num(x.rounds || 0)}회 · 환율 변화를 제외한 수익 평균 ${pct(x.premium_mean, 2)}</p>`;
}
function explain38(x) {
  if (!x) return `<p class="empty">자료 부족</p>`;
  if (!x.rows.length) return `<p class="fine-note">매수 대상 회사 ${num(x.n)}개는 2026년 12월 22일 값으로 확정했습니다. 새 규정이 실제로 시행돼야 시작합니다.</p><p class="chips">${x.names.map((n) => `<span class="chip">${esc(n)}</span>`).join("")}</p>`;
  return `<p class="fine-note">상승 상위 3개 제외 평균 ${pct(x.ex_top3, 1)}${x.missing ? ` · 자료 수신 실패 ${num(x.missing)}개` : ""} (비용 전)</p>
    <div class="table-scroll"><table class="cost tbl-s"><thead><tr><th scope="col">회사</th><th scope="col">매수 후</th></tr></thead><tbody>${x.rows.map((r) =>
    `<tr><th scope="row">${esc(r.name)}</th><td data-dir="${dirOf(r.ret)}">${pct(r.ret, 1)}</td></tr>`).join("")}</tbody></table></div>`;
}
const OVR_NAME = { 1: "들고 가기", "-1": "사지 않기", 0: "규칙대로" };
const coinSym = (m) => m.replace("KRW-", "");
const COIN_KO = { BTC: "비트코인", ETH: "이더리움", XRP: "리플", SOL: "솔라나", NEAR: "니어", ONDO: "온도", ENA: "에테나", CFG: "센트리퓨즈", MMT: "모멘텀" };
const krw = (v) => (v == null ? "—" : `${v.toLocaleString("ko-KR", { maximumFractionDigits: v >= 1000 ? 0 : v >= 100 ? 1 : v >= 1 ? 2 : 4 })}원`);
function btcLine(x) {
  return x.btc_in ? "비트코인이 60일 평균 위, 다른 코인도 매수 가능." : x.btc_out ? "비트코인이 60일 평균보다 2% 넘게 아래, 규칙은 전부 현금 대기." : "비트코인이 60일 평균 근처, 규칙은 신규 매수 없음.";
}
function explainBasket(x) {
  if (!x || !x.rows) return `<p class="empty">자료 부족</p>`;
  const rows = x.rows.map((r) => {
    const gap = r.close && r.ma ? r.close / r.ma - 1 : null;
    return `<tr><th scope="row">${coinSym(r.ticker)}</th><td data-dir="${dirOf(gap)}">${pct(gap, 1)}</td><td>${r.hold ? "<b>보유</b>" : "현금"}</td></tr>`;
  }).join("");
  return `<p class="fine-note">${x.as_of} 마감 기준 · ${btcLine(x)}</p>
    <div class="table-scroll"><table class="cost tbl-s"><thead><tr><th scope="col">코인</th><th scope="col">60일 평균 대비</th><th scope="col">결과</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

/* ── 내 판단 (#33) ── */
async function loadCoins(d) {
  const at = d.slow && d.slow.updated;
  if (!at || S.coinsAt === at || S.coinsBusy) return;
  S.coinsBusy = true;
  try { S.coins = await getJSON("/api/paper/coins"); S.coinsAt = at; renderJudge(S.data); } catch { /* 다음 번에 다시 */ } finally { S.coinsBusy = false; }
}
/** 화면에 보일 내 판단: 방금 눌러서 아직 엔진이 계산하지 않은 것이 있으면 그것 */
function overrideOf(d, row) {
  const s = S.saved[row.ticker], logs = d.slow.items.s33.overrides || [];
  if (s && !logs.some((o) => o.coin === row.ticker && o.t >= s.t - 5)) return { action: s.action, pending: true };
  return { action: row.override, pending: false, next: (logs.filter((o) => o.coin === row.ticker).pop() || {}).action ?? 0 };
}
function renderJudge(d) {
  const it = d.slow && d.slow.items && d.slow.items.s33, items = (d.slow && d.slow.items) || {};
  loadCoins(d);
  if (!it || it.error || !it.explain || !it.explain.rows) {
    if (changed("judge", it)) $("coin-head").innerHTML = `<p class="empty">${it && it.error ? esc(it.error) : "엔진 계산 후 표시 (실행 후 약 1분)"}</p>`;
    return;
  }
  const x = it.explain, rows = x.rows, row = rows.find((r) => r.ticker === S.coin) || rows[0];
  const vs = [["내 판단 (#33)", it], ["규칙만 (#31)", items.s31], ["10개 그냥 보유", items.c_coin10], ["비트코인 그냥 보유", items.c_btc2]].filter(([, v]) => v && !v.error);
  if (changed("versus", vs.map(([n, v]) => [n, v.ret, v.max_drawdown, v.started]))) {
    $("versus").innerHTML = vs.map(([n, v], i) => `<div${i ? "" : ' class="me"'}><dt>${n}</dt><dd data-dir="${dirOf(v.ret)}">${pct(v.ret)}</dd><small>${v.trades.length ? `최대 낙폭 ${pct(v.max_drawdown, 1)}` : "첫 결정 전"}</small></div>`).join("");
  }
  const charts = (S.coins && S.coins.coins) || {}, ov = rows.map((r) => overrideOf(d, r));
  if (changed("coin-list", [rows, ov, row.ticker, S.coinsAt])) {
    const keep = $("coin-list").scrollLeft;
    $("coin-list").innerHTML = rows.map((r, i) => {
      const gap = r.close && r.ma ? r.close / r.ma - 1 : null, c = charts[r.ticker], sym = coinSym(r.ticker), a = ov[i].pending ? ov[i].action : ov[i].next;
      return `<button type="button" role="option" class="coin-row" data-coin="${r.ticker}" aria-selected="${r.ticker === row.ticker}">
        <span class="logo" data-coin="${sym}"></span><span class="nm"><b>${sym}</b><small>${r.hold ? "보유" : "현금"}${a ? ` · <em>${OVR_NAME[a]}</em>` : ""}</small></span>
        ${c ? spark(c.bars.slice(-60).map((b) => b[4]), dirOf(c.facts.chg30)) : "<span></span>"}<span class="gap" data-dir="${dirOf(gap)}">${pct(gap, 1)}</span></button>`;
    }).join("");
    $("coin-list").querySelectorAll(".logo").forEach((el) => el.replaceWith(COIN_LOGO.el(el.dataset.coin, 26)));
    $("coin-list").scrollLeft = keep;
  }
  const c = charts[row.ticker], sym = coinSym(row.ticker), o = ov[rows.indexOf(row)];
  if (changed("coin", [row, x.btc_in, x.btc_out, c && c.price, S.range, it.trades.length, o])) {
    $("coin-head").innerHTML = `<span class="logo"></span><div><h2>${COIN_KO[sym] || sym} <small>${sym}</small></h2><p>${ruleLine(row, x)}</p></div>
      <div class="px"><b>${c ? krw(c.price) : krw(row.close)}</b>${c ? `<span data-dir="${dirOf(c.facts.chg7)}">7일 ${pct(c.facts.chg7, 1)}</span>` : ""}</div>`;
    $("coin-head").querySelector(".logo").replaceWith(COIN_LOGO.el(sym, 40));
    if (c) {
      const trades = it.trades.filter((t) => t.ticker === row.ticker);
      CHART.candles($("candles"), { bars: c.bars.slice(-S.range), band: 0.02, marks: c.marks, trades, openBar: c.open_bar, readout: $("readout"), fmt: krw });
      $("facts").innerHTML = factList(c.facts);
    } else {
      $("candles").innerHTML = `<p class="empty chart-empty">그래프 자료 수신 중</p>`;
      $("facts").innerHTML = ""; $("readout").textContent = "";
    }
  }
  if (changed("decide", [row.ticker, row.rule, o, S.draft[row.ticker] && S.draft[row.ticker].action])) drawDecide(row, o, d.slow.next.s33);
  if (changed("judge-log", it.overrides)) {
    const log = (it.overrides || []).slice().reverse();
    $("judge-log").innerHTML = log.length ? `<div class="table-scroll"><table class="log"><thead><tr><th scope="col">시각</th><th scope="col">코인</th><th scope="col">판단</th><th scope="col">이유</th><th scope="col">이후 가격 변동</th></tr></thead><tbody>${log.map((l) =>
      `<tr><td>${clock(l.t, true).slice(0, -3)}</td><th scope="row">${coinSym(l.coin)}</th><td>${OVR_NAME[l.action]}</td><td class="why">${esc(l.reason || "")}</td><td data-dir="${dirOf(l.move)}">${l.move == null ? "대기 중" : pct(l.move, 1)}</td></tr>`).join("")}</tbody></table></div>
      <p class="fine-note">'이후 가격 변동'은 판단이 적용된 아침부터 다음 변경 시점(또는 현재)까지의 변동폭입니다. '사지 않기'를 고른 뒤 하락했다면 손실을 피한 판단입니다.</p>`
      : `<p class="empty">기록 없음. 규칙과 생각이 다를 때만 변경하면 됩니다.</p>`;
  }
}
function ruleLine(r, x) {
  if (r.close == null || r.ma == null) return "규칙: <b>현금 대기</b> · 60일치 자료 부족";
  const gap = r.close / r.ma - 1, where = `60일 평균보다 ${Math.abs(gap * 100).toFixed(1)}% ${gap >= 0 ? "위" : "아래"}`;
  if (r.rule) return `규칙: <b>보유</b> · ${where}`;
  if (r.ticker !== "KRW-BTC" && !x.btc_in) return `규칙: <b>현금 대기</b> · 비트코인이 60일 평균을 넘지 못함 · 이 코인은 ${where}`;
  return `규칙: <b>현금 대기</b> · ${where}`;
}
function factList(f) {
  const li = (k, v, dir, note) => `<div><dt>${k}</dt><dd${dir == null ? "" : ` data-dir="${dirOf(dir)}"`}>${v}</dd><small>${note}</small></div>`;
  const toBuy = f.buy_line ? f.buy_line / f.close - 1 : null;
  return `<p class="fine-note">${f.date} 마감 기준</p><dl class="facts2">${[
    li("60일 평균 대비", pct(f.gap, 1), f.gap, toBuy == null ? "" : toBuy > 0 ? `규칙 매수선 ${krw(f.buy_line)}까지 ${pct(toBuy, 1)}` : `규칙 매도선 ${krw(f.sell_line)}`),
    li("60일 평균 방향", pct(f.ma_slope, 1), f.ma_slope, f.ma_slope > 0 ? "10일 전보다 상승" : "10일 전보다 하락"),
    li("최근 30일", pct(f.chg30, 1), f.chg30, `최근 7일 ${pct(f.chg7, 1)}`),
    li("3개월 최고가 대비", pct(f.from_high, 0), f.from_high, `3개월 최저가 대비 ${pct(f.from_low, 0)}`),
    li("변동성", pct(f.vol20, 0, false), null, "최근 20일, 연환산"),
    li("거래대금", f.value_ratio == null ? "—" : `${f.value_ratio.toFixed(1)}배`, null, "최근 7일 ÷ 그 전 30일"),
  ].join("")}</dl>`;
}
function drawDecide(row, o, next) {
  const sym = coinSym(row.ticker), cur = o.pending ? o.action : (o.next ?? row.override), dr = (S.draft[row.ticker] ||= { action: null, reason: "" });
  const pick = dr.action ?? cur, opts = [[0, row.rule ? "현재 규칙은 보유" : "현재 규칙은 현금 대기"], [-1, "규칙이 매수여도 현금 유지"], [1, "규칙이 매도여도 10% 보유"]];
  $("decide").innerHTML = `<h3 class="card-title" id="decide-h">${sym} 판단 선택</h3>
    <div class="choices" role="radiogroup" aria-label="${sym} 판단">${opts.map(([a, t]) => `<label class="choice"><input type="radio" name="act" value="${a}"${a === pick ? " checked" : ""}><span><b>${OVR_NAME[a]}${a === cur ? " <em>현재</em>" : ""}</b><small>${t}</small></span></label>`).join("")}</div>
    <label class="reason"${pick === 0 || pick === cur ? " hidden" : ""}>판단 이유<textarea id="why" rows="2" maxlength="300" placeholder="예: 거래대금이 늘면서 60일 평균을 막 넘음">${esc(dr.reason)}</textarea></label>
    <button type="submit" class="btn-primary"${pick === cur ? " disabled" : ""}>판단 저장</button>
    <p class="fine-note" id="decide-note">${o.pending ? "저장 완료. 10분 안에 표에 반영됩니다. " : ""}다음 결정(${clock(next, true).slice(0, -3)}, <span data-until="${next}">—</span> 뒤)부터 적용됩니다.</p>`;
  tick();
}
async function saveDecision(e) {
  e.preventDefault();
  const coin = S.coin, dr = S.draft[coin] || {}, note = $("decide-note"), btn = $("decide").querySelector("button"), reason = (dr.reason || "").trim();
  if (dr.action == null) return;
  if (dr.action !== 0 && !reason) { note.textContent = "이유 한 줄 입력이 필요합니다. 나중에 판단을 되짚을 때 사용합니다."; note.classList.add("bad"); $("why").focus(); return; }
  btn.disabled = true;
  try {
    const r = await fetch("/api/override", { method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "paper" },
      body: JSON.stringify({ key: "s33", coin, action: dr.action, reason: dr.action === 0 ? "" : reason }) });
    const b = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(b.error || `HTTP ${r.status}`);
    S.saved[coin] = { action: dr.action, t: Date.now() / 1000 };
    delete S.draft[coin];
    renderJudge(S.data);
  } catch (err) { note.textContent = `저장 실패: ${err.message}`; note.classList.add("bad"); btn.disabled = false; }
}

/* ── 전략별 ── */
const PICKS = ["s12", "s13", "s14", "s29", "s30", "s31", "s32", "s34", "s36", "s38", "s41"];
function renderPicks(d) {
  const by = Object.fromEntries((d.board || []).map((r) => [r.key, r]));
  if (!PICKS.includes(S.pick)) S.pick = PICKS[0];
  if (changed("picks", [S.pick, PICKS.map((k) => by[k])])) {
    $("pick-list").innerHTML = PICKS.filter((k) => by[k]).map((k) => `<a href="#slow/${k}"${k === S.pick ? ' aria-current="true"' : ""}><span><i>${numOf(by[k].name)}</i>${esc(shortName(by[k].name))}</span>
      <b data-dir="${dirOf(by[k].ret)}">${by[k].started ? pct(by[k].ret, 1) : "대기"}</b></a>`).join("");
  }
  renderSlowCard(d, S.pick);
}
function renderSlowCard(d, key) {
  const box = $("detail"), items = (d.slow && d.slow.items) || {}, it = items[key];
  if (!changed("detail", [key, it, d.slow && d.slow.next])) return;
  if (!it) { box.innerHTML = `<p class="empty">엔진 계산 후 표시 (실행 후 약 1분)</p>`; return; }
  const head = `<h2 class="card-title big">${esc(it.name)}</h2><p class="card-sub">${SLOW_INFO[key].desc}</p>`;
  if (it.error) { box.innerHTML = `${head}<p class="warn-line">자료 수신 실패: ${esc(it.error)}</p>`; return; }
  const until = d.slow.next[key];
  const tiles = [
    ["수익률", `<span data-dir="${dirOf(it.ret)}">${pct(it.ret)}</span>`, `${won(it.value)} · 최대 낙폭 ${pct(it.max_drawdown, 1)}`],
  ];
  for (const c of (it.controls || []).map((k) => items[k])) {
    tiles.push([c && !c.error ? c.name : "비교 기준", c && !c.error ? `<span data-dir="${dirOf(c.ret)}">${pct(c.ret)}</span>` : "—",
      c && !c.error ? `비교 기준 · 최대 낙폭 ${pct(c.max_drawdown, 1)}` : "비교 기준"]);
  }
  const fz = it.frozen;
  const frozenLine = !fz ? "" : !fz.n ? `<p class="fine-note">첫 결정부터 결정 시점의 값으로 저장하며, 판정도 저장한 결정 기준입니다.</p>` : fz.changed.length
    ? `<p class="warn-line">처음 저장한 결정과 다시 계산한 결정이 다른 날: ${fz.changed.map(esc).join(", ")}. 판정은 처음 저장한 결정 기준입니다(자료가 나중에 정정됐을 수 있음).</p>`
    : `<p class="fine-note">결정 ${num(fz.n)}회를 결정 시점의 값으로 저장 · 다시 계산한 결과와 모두 일치</p>`;
  const explain = { s13: explain13, s14: explain14, s12: explain12, s29: explain29, s30: explain30, s32: explain32, s31: explainBasket, s34: explain34, s36: explainBasket, s38: explain38, s41: explain41 }[key](it.explain);
  const trades = it.trades.slice(-8).reverse();
  const draw = [it, ...(it.controls || []).map((k) => items[k])].filter((v) => v && !v.error && v.curve.length > 1)
    .map((v) => ({ name: v.name, color: v === it ? "--accent" : "--ink-3", dash: v === it ? "" : SLOW_INFO[v.key].dash || "4 4", points: dayPoints(v.curve) }));
  box.innerHTML = `${head}${statRow(tiles)}
    ${draw.length ? `<div class="svg-chart" id="detail-chart" role="img" aria-label="${esc(it.name)}과 비교 기준의 계좌 가치"></div><ul class="keys">${draw.map(keyItem).join("")}</ul>` : ""}
    <div class="two-col"><div>
      <h3 class="mini-title">현재 보유</h3><p class="chips">${holdingsLine(it)}</p>
      <h3 class="mini-title">다음 판단</h3><p class="next-one"><b data-until="${until}">—</b> 뒤 · ${clock(until, true).slice(0, -3)}${key === "s38" ? " 무렵" : key === "s12" ? " 무렵 (휴장이면 그 전 거래일)" : ""}</p>
      <h3 class="mini-title">거래 기록 <small>비용 합계 ${won(it.total_cost)}</small></h3>
      ${trades.length ? `<ol class="timeline short">${trades.map((t) => `<li class="tl ${t.side === "buy" ? "buy" : "sell"}"><span class="when">${t.date} 아침</span><span class="what">${esc(t.name)} ${t.side === "buy" ? "매수" : "매도"} · ${won(t.amount)} · 체결가 ${num(t.price, t.price >= 100 ? 0 : 2)}원</span></li>`).join("")}</ol>`
    : `<p class="empty">체결된 거래 없음</p>`}
    </div><div><h3 class="mini-title">판단 근거</h3>${explain}${frozenLine}</div></div>`;
  if (draw.length) CHART.line($("detail-chart"), { series: draw, xFmt: dayLabel, yFmt: (v) => `${num(v / 10000)}만` });
  tick();
}
const dayPoints = (curve) => curve.map(([date, v]) => [Date.parse(`${date}T00:00:00Z`) / 1000, v]);
const dayLabel = (t) => { const x = new Date(t * 1000); return `${x.getUTCMonth() + 1}/${x.getUTCDate()}`; };
const keyItem = (s) => `<li><svg width="24" height="8" aria-hidden="true"><line x1="0" x2="24" y1="4" y2="4" stroke="var(${s.color})" stroke-width="2" stroke-dasharray="${s.dash || ""}"/></svg>${esc(s.name)}</li>`;
function renderEquity(d) {
  const items = (d.slow && d.slow.items) || {};
  const hidden = new Set((d.board || []).filter((r) => r.home === false).map((r) => r.key));
  const series = Object.values(items).filter((it) => !it.error && !hidden.has(it.key) && it.curve && it.curve.length > 1 && it.trades.length)
    .map((it) => ({ name: it.name, color: SLOW_INFO[it.key].color, dash: SLOW_INFO[it.key].dash, points: dayPoints(it.curve) }));
  if (!changed("equity", series)) return;
  $("eq-keys").innerHTML = series.map(keyItem).join("");
  CHART.line($("eq-chart"), { series, xFmt: dayLabel, yFmt: (v) => `${num(v / 10000)}만`, lines: [{ y: 10000000 }],
    empty: "첫 거래 체결 후 표시" });
}

/* ── 호가 비용 ── */
function renderCosts(d) {
  if (!changed("costs", d.costs)) return;
  if (!d.costs.length) return;
  const by = {};
  for (const c of d.costs) (by[c.coin] ||= {})[c.exchange] = c;
  const cell = (v) => `<td class="${v != null && v > 0.002 ? "over" : ""}">${v == null ? "잔량 부족" : pct(v, 3, false)}</td>`;
  const side = (c) => (c ? `${cell(c.spread)}${cell(c.rt1)}${cell(c.rt5)}${cell(c.rt10)}` : "<td>—</td>".repeat(4));
  $("cost-table").innerHTML = `<table class="cost"><thead>
    <tr><th rowspan="2" scope="col">코인</th><th colspan="4" scope="colgroup">업비트</th><th colspan="4" scope="colgroup">코인원</th></tr>
    <tr>${"<th scope=\"col\">호가 차이</th><th scope=\"col\">100만 원</th><th scope=\"col\">500만 원</th><th scope=\"col\">1,000만 원</th>".repeat(2)}</tr></thead><tbody>${
    Object.keys(by).sort().map((coin) => `<tr><th scope="row">${coin}</th>${side(by[coin].upbit)}${side(by[coin].coinone)}</tr>`).join("")}</tbody></table>
    <p class="fine-note">측정 ${num(Math.max(...d.costs.map((c) => c.n)))}회의 중앙값. 가정(0.20%)보다 큰 칸은 강조 표시. 업비트 수수료(왕복 0.10%)는 별도로 더해집니다.</p>`;
}

/* ── #16 뉴스 ── */
const NEWS_SRC = { yna_economy: "연합 경제", yna_market: "연합 마켓", hk_finance: "한경 증권" };
function renderNews(d) {
  const n = d.news;
  if (!changed("news", n)) return;
  const box = $("news-body");
  if (!n) { box.innerHTML = `<p class="empty">시작 전 (규칙 등록일부터 기록)</p>`; return; }
  const c = n.counts || {}, total = Object.values(c).reduce((a, b) => a + b, 0);
  const asked = c.asked || 0, failed = c.failed || 0, cand = asked + failed + (c.candidate || 0);
  const sim = n.sim;
  const tiles = [
    ["받은 기사", num(total), `회사 이름 포함 ${num(cand)}`],
    ["LLM 판독", num(asked), failed ? `실패 ${num(failed)} (한도·오류)` : "실패 0"],
    ["매수 신호", num(n.n_signals), `세기 ${4} 이상 · 새 소식`],
    ["거래당 KODEX 200 대비", sim && sim.trades ? `<span data-dir="${dirOf(sim.mean_excess)}">${pct(sim.mean_excess)}</span>` : "—",
      sim && sim.trades ? `거래 ${num(sim.trades)}회${sim.open ? ` (보유 중 ${sim.open})` : ""} · t ${sim.t == null ? "—" : sim.t.toFixed(2)}` : "판정: 6개월 뒤"],
  ];
  const a = n.asks || {};
  const errLine = a.last_error && a.last_error.t_ask > n.t - 3600
    ? `<p class="warn-line">최근 LLM 오류: ${esc(a.last_error.error || "")} (${clock(a.last_error.t_ask, true)})</p>` : "";
  const rows = (n.recent || []).slice(0, 15).map((r) => {
    const tag = r.signal ? `<b class="sig">신호</b>` : `<span class="muted">${esc(r.why_not || "")}</span>`;
    return `<li class="tl ${r.signal ? "buy" : ""}"><span class="when">${clock(r.t_answer, true).slice(0, -3)} · ${esc(NEWS_SRC[r.source] || r.source)}</span>
      <span class="what"><a href="${esc(r.link)}" target="_blank" rel="noopener">${esc(r.title)}</a></span>
      <span class="what">세기 ${r.strength} · ${tag}${r.reason ? ` · ${esc(r.reason)}` : ""}</span></li>`;
  }).join("");
  box.innerHTML = `${statRow(tiles)}
    <p class="fine-note">모델 ${esc(n.model || "—")} · 최근 24시간 LLM 호출 ${num(a.calls)}회(기사 ${num(a.items)}건) · 계산 ${clock(n.t, true).slice(0, -3)}</p>${errLine}
    <h3 class="mini-title">최근 LLM 판단</h3>
    ${rows ? `<ol class="timeline short">${rows}</ol>` : `<p class="empty">회사 이름이 포함된 새 기사 없음</p>`}`;
}

/* ── #39 공모주 달력 ── */
const WEEK = ["일", "월", "화", "수", "목", "금", "토"];
const md = (s) => { const d = new Date(`${s}T00:00:00Z`); return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일(${WEEK[d.getUTCDay()]})`; };
const ipoDays = (r) => (r.sub === r.end ? md(r.sub) : `${md(r.sub)} ~ ${md(r.end)}`);
const IPO_SAY = { buy: ["청약", "chip-go"], skip: ["건너뛰기", "chip-skip"], wait: ["판단 대기", ""] };
const ipoChip = (r) => `<span class="chip ${IPO_SAY[r.verdict][1]}">${IPO_SAY[r.verdict][0]}</span>`;
const inDays = (day, now) => Math.round((Date.parse(`${day}T00:00:00Z`) - Math.floor((now + KST) / 86400) * 86400000) / 86400000);
const lockPct = (v) => `${num(v * 1, 2)}%`;
/** 왜 그런지 두 줄: 가격, 확약 */
function ipoWhy(r) {
  const li = (ok, text) => `<li data-ok="${ok}">${icon(ok === true ? "ok" : ok === false ? "no" : "wait")}<span>${text}</span></li>`;
  const price = r.offer == null ? li(null, `공모가 미확정 · ${num(r.top)}원 이상이면 통과`)
    : r.offer >= r.top ? li(true, `공모가 ${num(r.offer)}원, 희망 가격 상단(${num(r.top)}원) 이상`) : li(false, `공모가 ${num(r.offer)}원, 희망 가격 상단(${num(r.top)}원) 미만`);
  const lock = r.lock == null || r.mid == null ? li(null, "기관 확약 비율 미발표")
    : r.lock >= r.mid ? li(true, `기관 확약 비율 ${lockPct(r.lock)}, 최근 20개 중앙값(${lockPct(r.mid)}) 이상`) : li(false, `기관 확약 비율 ${lockPct(r.lock)}, 최근 20개 중앙값(${lockPct(r.mid)}) 미만`);
  return `<ul class="ipo-why">${price}${lock}</ul>`;
}
function ipoItem(r, now) {
  const left = r.phase === "open" ? (inDays(r.end, now) <= 0 ? "오늘 오후 4시 마감" : "청약 중") : r.phase === "soon" ? (inDays(r.sub, now) <= 1 ? "내일 시작" : `${inDays(r.sub, now)}일 뒤`) : r.list ? `${md(r.list)} 상장` : "상장일 미정";
  const blank = r.offer == null && r.lock == null;  // 아직 아무것도 안 나옴 → 한 줄로
  const act = blank ? "" : r.phase === "wait" ? (r.verdict === "buy" ? "배정받은 경우 상장일 아침 첫 가격에 전량 매도" : "") : r.deposit && r.verdict !== "skip" ? `10주 청약 시 ${won(r.deposit)} 필요` : "";
  return `<li class="ipo-item" data-phase="${r.phase}"><p class="ipo-when"><b>${r.phase === "wait" ? left : ipoDays(r)}</b>${r.phase === "wait" ? "" : `<small>${left}</small>`}</p>
    <div class="ipo-what"><h4>${esc(r.name)}</h4><p>${r.lead.map(esc).join(", ")}</p>${blank ? `<p class="ipo-blank">공모가 ${num(r.top)}원 이상 확정 시 통과 · 10주 청약 시 최대 ${won(r.deposit)} 필요</p>` : ipoWhy(r)}${act ? `<p class="ipo-act">${act}</p>` : ""}</div>${ipoChip(r)}</li>`;
}
async function loadIpo(d) {
  const at = d.ipo && d.ipo.stamp;
  if (!at || S.ipoAt === at || S.ipoBusy) return;
  S.ipoBusy = true;
  try { S.ipo = await getJSON("/api/paper/ipo"); S.ipoAt = at; if (S.view === "ipo") renderIpo(S.data); } catch { /* 다음 번에 다시 */ } finally { S.ipoBusy = false; }
}
function renderIpo(d) {
  loadIpo(d);
  const x = S.ipo, err = (d.engine.errors || {}).ipo;
  if (!x || !x.t) { if (!d.ipo) $("ipo-line").textContent = err ? "공모주 일정 수신 실패 · 15분마다 재시도" : "공모주 일정 수신 중 · 약 1분 소요"; return; }
  const old = d.now - x.t > 6 * 3600;
  $("ipo-warn").hidden = !old;
  if (old) $("ipo-warn").textContent = `새 일정 수신 실패. 아래는 ${clock(x.t, true).slice(0, -3)}에 받은 내용으로, 변경됐을 수 있습니다.`;
  if (!changed("ipo", [S.ipoAt, Math.floor((d.now + KST) / 86400)])) return;
  const by = (p) => x.rows.filter((r) => r.phase === p), open = by("open"), soon = by("soon"), wait = by("wait"), done = by("done").sort((a, b) => (a.list < b.list ? 1 : -1));
  const go = open.filter((r) => r.verdict === "buy");
  $("ipo-line").textContent = go.length ? `현재 청약 대상: ${go.map((r) => r.name).join(", ")}` : open.length ? `청약 중인 ${open.length}개: ${open.some((r) => r.verdict === "wait") ? "판단 자료 대기 중" : "규칙상 건너뛰기"}`
    : soon.length ? `다음 청약: ${md(soon[0].sub)} ${soon[0].name}` : "예정된 청약 일정 없음";
  $("ipo-next").innerHTML = [...open, ...soon].map((r) => ipoItem(r, d.now)).join("") || `<li class="empty">예정된 일정 없음</li>`;
  $("ipo-wait-box").hidden = !wait.length;
  $("ipo-wait").innerHTML = wait.map((r) => ipoItem(r, d.now)).join("");
  const P = x.past, C = x.score, man = (v) => `약 ${num(v / 10000)}만 원`;
  const now = (s) => (s.n ? `${s.n}개 · 손실 ${s.loss}개` : "없음"), each = (s) => (s.n ? `<b data-dir="${dirOf(s.each)}">${won(s.each, true)}</b>` : "—"), got = (s) => (s.known ? `<b data-dir="${dirOf(s.won)}">${won(s.won, true)}</b>${s.known < s.n ? `<small>${s.known}개만</small>` : ""}` : "—");
  $("ipo-score").innerHTML = `<div class="table-scroll"><table class="cost tbl-s ipo-score"><thead><tr><th scope="col"></th><th scope="col">과거 시험<br>연간 이익</th><th scope="col">과거 시험<br>손실 비율</th><th scope="col">${md(x.start)}부터<br>상장 건수</th><th scope="col">1주씩<br>이익 합계</th><th scope="col">1인당<br>이익 합계</th></tr></thead><tbody>
    ${[["규칙 선정분", P.pick, C.pick], ["전부 청약", P.all, C.all], ["건너뛴 공모주", P.rest, C.rest]].map(([n, p, c]) => `<tr><th scope="row">${n}</th><td>${man(p.year)}</td><td>${pct(p.loss, 0, false)}</td><td>${now(c)}</td><td>${each(c)}</td><td>${got(c)}</td></tr>`).join("")}</tbody></table></div>
    <p class="fine-note">전부 청약하면 이익도 늘지만 손실 횟수도 늘어납니다. 균등 배정이므로 청약금을 늘려도 이익은 거의 커지지 않습니다. 과거 시험은 ${P.from.slice(0, 4)}년 ${+P.from.slice(5, 7)}월부터 3년 6개월이며, 앞으로의 성과를 보장하지 않습니다.${x.dart ? "" : " '1인당 이익 합계'는 배정 주식 수가 필요해 서버에 DART 키가 있을 때만 표시합니다."}</p>`;
  $("ipo-done").innerHTML = done.length ? `<table class="cost tbl-s"><thead><tr><th scope="col">공모주</th><th scope="col">규칙</th><th scope="col">공모가<br>대비</th><th scope="col">1주당<br>순이익</th><th scope="col">공모가</th><th scope="col">첫 가격</th></tr></thead><tbody>${done.slice(0, 15).map((r) =>
    `<tr><th scope="row">${esc(r.name)}<small>${md(r.list)}${r.late ? " · 성적 제외(뒤늦게 확인)" : ""}</small></th><td>${ipoChip(r)}</td><td data-dir="${dirOf(r.ret)}">${r.open ? pct(r.ret, 1) : "확인 중"}</td><td data-dir="${dirOf(r.each)}">${won(r.each, true)}</td><td>${won(r.offer)}</td><td>${won(r.open)}</td></tr>`).join("")}</tbody></table>
    <p class="fine-note">${md(x.start)} 이전 청약분은 참고용이며 성적에서 제외합니다. 1주당 순이익은 세금·수수료·체결 손실을 뺀 값입니다. 청약 수수료(증권사마다 다름, 시험에서는 2,000원)는 빼지 않은 값입니다.</p>` : `<p class="empty">상장 결과 없음</p>`;
  $("ipo-how").innerHTML = `<ol class="ipo-how">
    <li><b>선정.</b> 두 조건을 모두 충족할 때만 '청약'입니다. ① 공모가가 회사가 제시한 희망 가격의 상단 이상 ② 기관 확약 비율(일정 기간 팔지 않겠다고 약속한 비율)이 최근 공모주 20개의 중앙값 이상(현재 ${lockPct(x.bar)}). 두 값 모두 청약 며칠 전에 발표되며, 그 전에는 '판단 대기'로 표시합니다.</li>
    <li><b>청약.</b> 이름 아래에 적힌 증권사 중 한 곳에서, 청약 기간 오전에 최소 수량만 신청합니다. 과거 시험은 10주 기준이며, 필요한 금액은 공모가 × 10주의 절반입니다. 최소 수량은 공모주마다 다를 수 있어 증권사 앱에서 확인해야 합니다.</li>
    <li><b>배정.</b> 며칠 뒤 배정 주식 수가 확정되고 남은 금액은 환불됩니다. 한 주도 배정되지 않는 경우가 많습니다.</li>
    <li><b>매도.</b> 상장일 오전 9시 첫 가격에 전량 매도합니다. 과거 시험에서는 당일 장 마감까지 보유하는 것보다 첫 가격 매도가 나았습니다.</li></ol>
    <p class="fine-note">'청약/건너뛰기'는 두 값이 모두 나온 시점에 확정하며 이후 고치지 않습니다. 일정은 바뀔 수 있으므로 청약 전에 증권사 앱에서 날짜와 공모가를 확인해야 합니다. 투자 권유가 아닙니다. 마지막 수신 ${clock(x.t, true).slice(0, -3)}</p>`;
}

/* ── #44 상장 기록 ── */
const LIST_SAY = { wait: "첫 체결 대기", ready: "매도 대기", open: "매도 보유 중" };
const listDay = (t) => clock(t, true).slice(0, -3);
async function loadListing(d) {
  const at = d.listing && d.listing.stamp;
  if (!at || S.listingAt === at || S.listingBusy) return;
  S.listingBusy = true;
  try { S.listing = await getJSON("/api/paper/listing"); S.listingAt = at; if (S.view === "listing") renderListing(S.data); } catch { /* 다음 번에 다시 */ } finally { S.listingBusy = false; }
}
function renderListing(d) {
  loadListing(d);
  const x = S.listing;
  if (!x || !x.t) { $("listing-line").textContent = "상장 기록 준비 중 · 약 1분 소요"; return; }
  if (!changed("listing", S.listingAt)) return;
  const now = x.rows.filter((r) => LIST_SAY[r.state]), done = x.rows.filter((r) => !LIST_SAY[r.state]), s = x.score, dir = (v, n = 1) => `<b data-dir="${dirOf(v)}">${pct(v, n)}</b>`;
  $("listing-line").textContent = now.length ? now.map((r) => `${r.market.slice(4)} ${LIST_SAY[r.state]}`).join(", ") : "새 원화 상장 대기 중";
  $("listing-now").innerHTML = now.map((r) => `<li class="ipo-item"><p class="ipo-when"><b>${r.state === "open" ? "정리까지" : r.state === "ready" ? "매도까지" : "발견"}</b><small ${r.t0 ? `data-until="${r.t0 + 300 + (r.state === "open" ? 86400 : 0)}"` : ""}>${listDay(r.t0 || r.seen)}</small></p>
    <div class="ipo-what"><h4>${esc(r.market.slice(4))}</h4><p>${r.state === "wait" ? "업비트 목록에 등록됨. 첫 체결이 생기면 5분 뒤 매도" : `첫 체결 ${listDay(r.t0)}`}${r.state === "open" ? ` · 매도가 ${r.in_px} · 펀딩비 ${pct(r.fund || 0, 2)} (${r.fund_n || 0}회)` : ""}</p></div><span class="chip">${r.now_ret == null ? LIST_SAY[r.state] : dir(r.now_ret)}</span></li>`).join("") || `<li class="empty">진행 중인 상장 없음</li>`;
  const names = ["평균 수익 0 초과", "상위 3건 제외 평균 0 초과", "비트코인 매도보다 우수", "체결 손해 한쪽 0.2% 이하", "과거 130건과 합친 t값 2.5 이상"];
  const vals = s.n ? [pct(s.mean, 2), pct(s.rest, 2), pct(s.excess, 2), pct(s.slip, 2, false), s.t_all == null ? "—" : num(s.t_all, 2)] : [];
  $("listing-score").innerHTML = `<div class="table-scroll"><table class="cost tbl-s"><thead><tr><th scope="col">판정 기준</th><th scope="col">과거 시험</th><th scope="col">모의 기록</th><th scope="col">지금</th></tr></thead><tbody>${names.map((n, i) =>
    `<tr><th scope="row">${n}</th><td>${["+3.59%", "—", "+3.71%", "0.2% 가정", "2.77"][i]}</td><td>${s.n ? vals[i] : "—"}</td><td>${s.n && vals[i] !== "—" ? (s.checks[i] ? "충족" : "미달") : "—"}</td></tr>`).join("")}</tbody></table></div>
    <p class="fine-note">확정된 거래 ${s.n}건, 놓침 ${s.missed}건${s.n ? `, 이긴 비율 ${pct(s.win, 0, false)}, 최악 ${pct(s.worst, 1)}, 평균 펀딩비 ${pct(s.fund, 2)}, 계좌 ${pct(s.equity, 1)}` : ""}. 판정은 ${+s.judge.slice(0, 4)}년 ${+s.judge.slice(5, 7)}월 ${+s.judge.slice(8)}일이며 ${s.need}건이 안 되면 ${s.need}건이 되는 날입니다. 통과해도 실제 투자를 권하는 뜻이 아닙니다.</p>`;
  $("listing-done").innerHTML = done.length ? `<table class="cost tbl-s"><thead><tr><th scope="col">코인</th><th scope="col">수익률</th><th scope="col">펀딩비</th><th scope="col">매도가</th><th scope="col">정리가</th><th scope="col">비고</th></tr></thead><tbody>${done.slice(0, 40).map((r) =>
    `<tr><th scope="row">${esc(r.market.slice(4))}<br><small>${listDay(r.t0 || r.seen)}</small></th><td>${r.ret == null ? "—" : dir(r.ret)}</td><td>${r.fund == null ? "—" : `${pct(r.fund, 2)}<br><small>${r.fund_n}회</small>`}</td><td>${r.in_px == null ? "—" : +r.in_px.toPrecision(5)}</td><td>${r.out_px == null ? "—" : +r.out_px.toPrecision(5)}</td><td>${r.state === "skip" ? `대상 아님: ${esc(r.why)}` : r.state === "missed" ? `놓침: ${esc(r.why || "")}` : `${esc(r.reason)}${r.final ? "" : " · 펀딩비 확인 중"}${r.book ? "" : " · 호가 없음"}`}</td></tr>`).join("")}</tbody></table>` : `<p class="empty">기록 없음. 2026년 12월 31일 오전 9시 이후 첫 체결된 상장부터 기록합니다.</p>`;
  tick();
}

/* ── 돌리기 ── */
function tick() {
  const now = Date.now() / 1000;
  document.querySelectorAll("[data-until]").forEach((el) => { el.textContent = span(+el.dataset.until - now); });
}
const VIEWS = {
  home: renderHome,
  judge: renderJudge,
  slow: renderPicks,
  scalp(d) {
    const keys = ["s18", "s17"].filter((k) => d.scalp[k]);
    if (!keys.includes(S.scalp)) S.scalp = keys[0];
    if (changed("scalp-seg", [keys, S.scalp])) $("scalp-seg").innerHTML = keys.map((k) => `<button type="button" role="radio" data-key="${k}" aria-checked="${k === S.scalp}">${esc(SCALP_NAMES[k])}</button>`).join("");
    renderLive(d); renderScalp(d, S.scalp); renderRadar(d); renderCosts(d);
  },
  ipo: renderIpo,
  listing: renderListing,
  news: renderNews,
};
/* ── 하단 탭바 ── */
function openMore(on) {
  $("more").toggleAttribute("data-open", on);
  $("more-btn").setAttribute("aria-expanded", String(on));
  if (on) $("views").removeAttribute("data-min");
}
/** 고른 탭 뒤의 둥근 판을 옮긴다. 고른 탭이 '더보기' 안에 있으면 '더보기' 뒤로. */
function movePill(still = false) {
  const wide = getComputedStyle($("more-btn")).display === "none";
  const cur = $("views").querySelector("[aria-current]"), el = !wide && $("more").contains(cur) ? $("more-btn") : cur;
  const nav = $("views"), l = el.offsetLeft, was = parseFloat(nav.style.getPropertyValue("--l"));
  nav.toggleAttribute("data-still", still || Number.isNaN(was));
  if (l !== was) nav.dataset.dir = l < was ? "left" : "right";
  nav.style.setProperty("--l", `${l}px`);
  nav.style.setProperty("--r", `${nav.clientWidth - l - el.offsetWidth}px`);
}
/** 폰: 내려 읽으면 탭바를 줄이고, 올리거나 맨 위·맨 아래면 다시 키운다. */
let lastY = 0;
function onScroll() {
  const y = Math.max(0, scrollY), end = innerHeight + y >= document.documentElement.scrollHeight - 40;
  if (Math.abs(y - lastY) < 8 && y > 80 && !end) return;
  $("views").toggleAttribute("data-min", y > lastY && y > 80 && !end && !$("more").hasAttribute("data-open"));
  lastY = y;
}
let lensTimer = 0;
/** 크기가 바뀌는 동안은 굴절을 끄고, 멈추면 새 크기로 다시 만든다. */
function onDockResize() {
  movePill(true);
  $("views").removeAttribute("data-lens");
  clearTimeout(lensTimer);
  lensTimer = setTimeout(makeLens, 160);
}
/** 유리 가장자리 굴절. backdrop-filter 에 SVG 필터를 쓸 수 있는 크롬 계열에서만 켜고, 나머지는 흐림 효과만 쓴다. */
function makeLens() {
  const nav = $("views"), w = nav.offsetWidth, h = nav.offsetHeight;
  if (!navigator.userAgentData || !w) return;
  const map = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><defs>
    <linearGradient id="x"><stop stop-color="#f00"/><stop offset="1" stop-color="#000"/></linearGradient>
    <linearGradient id="y" x2="0" y2="1"><stop stop-color="#0f0"/><stop offset="1" stop-color="#000"/></linearGradient>
    <filter id="b"><feGaussianBlur stdDeviation="7"/></filter></defs>
    <rect width="${w}" height="${h}" fill="url(#x)"/><rect width="${w}" height="${h}" fill="url(#y)" style="mix-blend-mode:screen"/>
    <rect x="9" y="9" width="${w - 18}" height="${h - 18}" rx="${h / 2 - 9}" fill="#808000" filter="url(#b)"/></svg>`;
  let box = $("lens-box");
  if (!box) {
    box = document.createElement("div");
    box.id = "lens-box";
    box.style.cssText = "position:absolute;width:0;height:0;overflow:hidden";
    document.body.append(box);
  }
  box.innerHTML = `<svg width="0" height="0" aria-hidden="true"><filter id="lens" x="0" y="0" width="${w}" height="${h}" filterUnits="userSpaceOnUse" color-interpolation-filters="sRGB">
    <feImage href="data:image/svg+xml,${encodeURIComponent(map)}" x="0" y="0" width="${w}" height="${h}" result="m"/>
    <feDisplacementMap in="SourceGraphic" in2="m" scale="46" xChannelSelector="R" yChannelSelector="G"/></filter></svg>`;
  nav.setAttribute("data-lens", "");
}
/** 주소의 # 뒤를 읽어 화면을 고른다. 예: #slow/s12, #scalp/s17 */
function route() {
  const [v, arg] = location.hash.slice(1).split("/");
  S.view = VIEWS[v] ? v : "home";
  if (v === "slow" && arg) { S.pick = arg; store.set("pick", arg); }
  if (v === "scalp" && arg) { S.scalp = arg; store.set("scalp", arg); }
  document.querySelectorAll(".view").forEach((el) => { el.hidden = el.dataset.view !== S.view; });
  document.querySelectorAll("#views a").forEach((a) => (a.dataset.view === S.view ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  $("more-btn").toggleAttribute("data-on", !!$("more").querySelector("[aria-current]"));
  openMore(false);
  movePill();
  if (S.data) render(S.data);
}
function render(d) {
  S.data = d;
  renderEngine(d);
  VIEWS[S.view](d);  // 보이는 화면만 그린다
}
async function poll() {
  try {
    render(await getJSON("/api/paper/summary"));
    S.failed = 0;
  } catch (e) {
    S.failed += 1;
    if (S.failed >= 2) { $("status").dataset.state = "closed"; $("status-text").textContent = "연결 끊김"; }
  }
  setTimeout(poll, document.hidden ? 10000 : 2000);
}
function setTheme(t) {
  document.documentElement.dataset.theme = t;
  store.set("theme", t);
  $("theme").querySelector("use").setAttribute("href", t === "dark" ? "#i-sun" : "#i-moon");
}
async function init() {
  setTheme(store.get("theme", null) || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  $("theme").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
  window.addEventListener("hashchange", () => { route(); scrollTo(0, 0); });
  route();
  $("more-btn").addEventListener("click", () => openMore(!$("more").hasAttribute("data-open")));
  $("more").addEventListener("click", (e) => { if (e.target.closest("a")) openMore(false); });
  document.addEventListener("click", (e) => { if (!$("views").contains(e.target)) openMore(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("more").hasAttribute("data-open")) { openMore(false); $("more-btn").focus(); } });
  new ResizeObserver(onDockResize).observe($("views"));
  addEventListener("scroll", onScroll, { passive: true });
  const nav = $("views"), lift = () => nav.removeAttribute("data-press");
  nav.addEventListener("pointerdown", (e) => {
    const r = nav.getBoundingClientRect();
    nav.style.setProperty("--gx", `${e.clientX - r.left}px`);
    nav.style.setProperty("--gy", `${e.clientY - r.top}px`);
    nav.setAttribute("data-press", "");
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach((t) => addEventListener(t, lift));
  $("scalp-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) location.hash = `#scalp/${b.dataset.key}`; });
  $("coin-list").addEventListener("click", (e) => { const b = e.target.closest(".coin-row"); if (b) { S.coin = b.dataset.coin; store.set("coin", S.coin); renderJudge(S.data); } });
  const setRange = () => $("range").querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(+b.dataset.n === S.range)));
  setRange();
  $("range").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.range = +b.dataset.n; store.set("range", b.dataset.n); setRange(); renderJudge(S.data); } });
  const setSpan = () => $("tape-range").querySelectorAll("button").forEach((b) => b.setAttribute("aria-checked", String(+b.dataset.n === S.tape.span)));
  setSpan();
  $("tape-range").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { S.tape.span = +b.dataset.n; store.set("tapeSpan", b.dataset.n); setSpan(); drawTape(); } });
  $("live-rows").addEventListener("click", (e) => { const tr = e.target.closest("tr"), b = tr && tr.querySelector(".coin-pick"); if (b) pickTape(b.dataset.coin); });
  $("trade-now").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) pickTape(b.dataset.coin); });
  $("decide").addEventListener("submit", saveDecision);
  $("decide").addEventListener("change", (e) => { if (e.target.name === "act") { S.draft[S.coin].action = +e.target.value; renderJudge(S.data); $("decide").querySelector("input:checked").focus(); } });
  $("decide").addEventListener("input", (e) => { if (e.target.id === "why") S.draft[S.coin].reason = e.target.value; });
  $("audit-close").addEventListener("click", () => $("audit").close());
  $("audit").addEventListener("click", (e) => { if (e.target === $("audit")) $("audit").close(); });
  if (!(await NET.hasServer())) {
    const note = $("offline-note");
    note.hidden = false;
    note.textContent = "모의 투자 기록은 기록 엔진이 실행 중인 서버나 컴퓨터(코인시세.bat)에서만 표시됩니다.";
    $("main").hidden = true;
    $("views").hidden = true;
    $("status").dataset.state = "closed"; $("status-text").textContent = "기록 없음";
    return;
  }
  setInterval(tick, 1000);
  poll();
  pollTape();
}
init();
