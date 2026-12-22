/* 작은 선 그래프 (SVG, 라이브러리 없음). 색은 CSS 변수로 받아 밝은/어두운 화면을 따라간다.
 * CHART.line(el, { series: [{ name, color: "--s-a", dash, points: [[x, y], ...] }], xFmt, yFmt, categorical, lines })
 * - categorical: x 를 값이 아니라 순서대로 같은 간격에 놓는다 (0초, 0.2초, 0.5초 … 처럼 간격이 고르지 않을 때)
 * - lines: [{ y, label }] 가로 기준선
 */
"use strict";

const CHART = {
  NS: "http://www.w3.org/2000/svg",
  observers: new WeakMap(),

  line(el, opts) {
    el._chartOpts = opts;
    if (!this.observers.has(el)) {
      const ro = new ResizeObserver(() => el._chartOpts && this.draw(el, el._chartOpts));
      ro.observe(el);
      this.observers.set(el, ro);
    }
    this.draw(el, opts);
  },

  niceStep(raw) {
    const p = 10 ** Math.floor(Math.log10(raw)), m = raw / p;
    return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 5 ? 5 : 10) * p;
  },

  draw(el, o) {
    const series = o.series.filter((s) => s.points.length);
    const W = Math.max(280, el.clientWidth || 600), H = o.height || (el.classList.contains("tall") ? 300 : 220);
    if (!series.length) {
      el.innerHTML = `<p class="empty chart-empty">${o.empty || "아직 기록이 없어요"}</p>`;
      return;
    }
    const xs = [...new Set(series.flatMap((s) => s.points.map((p) => p[0])))].sort((a, b) => a - b);
    const ys = series.flatMap((s) => s.points.map((p) => p[1])).concat((o.lines || []).map((l) => l.y));
    let lo = Math.min(...ys), hi = Math.max(...ys);
    if (hi === lo) { hi += Math.abs(hi) * 0.01 || 1; lo -= Math.abs(lo) * 0.01 || 1; }
    const step = this.niceStep((hi - lo) / 4);
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    const yFmt = o.yFmt || ((v) => v.toLocaleString("ko-KR")), xFmt = o.xFmt || String;
    const labels = [];
    for (let v = lo; v <= hi + step * 1e-6; v += step) labels.push(v);
    const L = Math.min(96, 14 + Math.max(...labels.map((v) => yFmt(v).length)) * 7.2), R = 14, T = 10, B = 26;
    const x0 = xs[0], x1 = xs[xs.length - 1];
    const X = (x) => (o.categorical ? L + (W - L - R) * (xs.length > 1 ? xs.indexOf(x) / (xs.length - 1) : 0.5)
      : L + (W - L - R) * (x1 > x0 ? (x - x0) / (x1 - x0) : 0.5));
    const Y = (y) => T + (H - T - B) * (hi - y) / (hi - lo);

    let g = "";
    for (const v of labels) {
      g += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" class="grid${Math.abs(v) < step * 1e-6 ? " zero" : ""}"/>`;
      g += `<text x="${L - 8}" y="${Y(v) + 4}" text-anchor="end">${yFmt(v)}</text>`;
    }
    const ticks = o.categorical ? xs : (xs.length <= 5 ? xs : [0, 0.25, 0.5, 0.75, 1].map((f) => xs[Math.round(f * (xs.length - 1))]));
    let lastEnd = -1e9;
    for (const x of [...new Set(ticks)]) {
      const label = xFmt(x), half = label.length * 3.6;
      const px = Math.min(Math.max(X(x), L + half), W - R - half);
      if (px - half < lastEnd + 6) continue; // 겹치는 눈금 글자는 건너뜀
      lastEnd = px + half;
      g += `<text x="${px}" y="${H - 8}" text-anchor="middle">${label}</text>`;
    }
    for (const l of o.lines || []) {
      g += `<line x1="${L}" x2="${W - R}" y1="${Y(l.y)}" y2="${Y(l.y)}" class="ref"/>`;
      if (l.label) g += `<text x="${W - R - 4}" y="${Y(l.y) - 5}" text-anchor="end" class="ref-label">${l.label}</text>`;
    }
    for (const s of series) {
      const pts = s.points.map((p) => `${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join(" ");
      g += `<polyline points="${pts}" fill="none" stroke="var(${s.color})" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"${s.dash ? ` stroke-dasharray="${s.dash}"` : ""}/>`;
      if (s.points.length <= 12 || o.categorical) {
        for (const p of s.points) g += `<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="4" fill="var(${s.color})" stroke="var(--surface)" stroke-width="2"/>`;
      } else {
        const p = s.points[s.points.length - 1];
        g += `<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="4" fill="var(${s.color})" stroke="var(--surface)" stroke-width="2"/>`;
      }
    }
    g += `<line class="cross" x1="0" x2="0" y1="${T}" y2="${H - B}" visibility="hidden"/>`;
    g += `<rect class="hit" x="${L}" y="${T}" width="${W - L - R}" height="${H - T - B}" fill="transparent"/>`;
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${g}</svg><div class="tip" hidden></div>`;

    const svg = el.querySelector("svg"), tip = el.querySelector(".tip"), cross = el.querySelector(".cross");
    const show = (ev) => {
      const box = svg.getBoundingClientRect();
      const px = (ev.clientX - box.left) * (W / box.width);
      let best = xs[0];
      for (const x of xs) if (Math.abs(X(x) - px) < Math.abs(X(best) - px)) best = x;
      cross.setAttribute("x1", X(best)); cross.setAttribute("x2", X(best)); cross.setAttribute("visibility", "visible");
      const rows = series.map((s) => {
        let near = null;
        for (const p of s.points) if (p[0] <= best) near = p;
        if (o.categorical) near = s.points.find((p) => p[0] === best) || null;
        return near ? `<div class="tip-row"><span><i style="background:var(${s.color})"></i>${s.name}</span><b>${yFmt(near[1])}</b></div>` : "";
      }).join("");
      tip.innerHTML = `<div class="tip-head">${(o.tipFmt || xFmt)(best)}</div>${rows}`;
      tip.hidden = false;
      const left = X(best) / W * box.width;
      tip.style.left = `${Math.min(Math.max(left + 12, 0), Math.max(0, box.width - tip.offsetWidth))}px`;
    };
    const hide = () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); };
    svg.addEventListener("pointermove", show);
    svg.addEventListener("pointerdown", show);
    svg.addEventListener("pointerleave", hide);
  },

  /** 일봉 그래프: 봉 + 60일 평균(±band 띠) + 거래대금 + 내가 누른 날(핀) + 사고판 날(세모).
   * bars: [날짜, 시가, 고가, 저가, 종가, 거래대금(억), 평균|null]. readout: 가리킨 날의 숫자를 적을 요소. */
  candles(el, o) {
    el._candles = o;
    if (!this.observers.has(el)) {
      const ro = new ResizeObserver(() => el._candles && this.drawCandles(el, el._candles));
      ro.observe(el);
      this.observers.set(el, ro);
    }
    this.drawCandles(el, o);
  },

  drawCandles(el, o) {
    const bars = o.bars, n = bars.length;
    if (!n) { el.innerHTML = `<p class="empty chart-empty">가격 자료가 없어요</p>`; return; }
    const W = Math.max(280, el.clientWidth || 600), H = Math.max(260, el.clientHeight || 380), T = 24, B = 24, VOL = 46, GAP = 10;
    const mas = bars.filter((b) => b[6] != null);
    let lo = Math.min(...bars.map((b) => b[3]), ...mas.map((b) => b[6] * (1 - o.band)));
    let hi = Math.max(...bars.map((b) => b[2]), ...mas.map((b) => b[6] * (1 + o.band)));
    const pad = (hi - lo) * 0.04 || hi * 0.01; lo -= pad; hi += pad;
    const step = this.niceStep((hi - lo) / 5), labels = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) labels.push(v);
    const short = (v) => (v >= 1e6 ? `${(v / 1e4).toLocaleString("ko-KR", { maximumFractionDigits: 0 })}만` : v.toLocaleString("ko-KR", { maximumFractionDigits: step >= 1 ? 0 : 2 }));
    const R = 12 + Math.max(...labels.map((v) => short(v).length)) * 7.4, L = 4, pb = H - B - VOL - GAP;
    const slot = (W - L - R) / n, X = (i) => L + slot * (i + 0.5), Y = (p) => T + (pb - T) * (hi - p) / (hi - lo);
    const vmax = Math.max(...bars.map((b) => b[5])) || 1, bw = Math.max(1.5, Math.min(14, slot * 0.66));
    let g = "";
    for (const v of labels) g += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" class="grid"/><text x="${W - R + 8}" y="${Y(v) + 4}">${short(v)}</text>`;
    const run = bars.map((b, i) => [i, b[6]]).filter((p) => p[1] != null);
    if (run.length > 1) {
      const line = (k) => run.map(([i, m]) => `${X(i).toFixed(1)},${Y(m * k).toFixed(1)}`);
      g += `<polygon class="zone" points="${line(1 + o.band).concat(line(1 - o.band).reverse()).join(" ")}"/>`;
    }
    let lastX = -99, month = "";
    bars.forEach((b, i) => {
      const x = X(i), up = b[4] >= b[1], c = up ? "up" : "down", top = Y(Math.max(b[1], b[4])), h = Math.max(1, Math.abs(Y(b[1]) - Y(b[4])));
      const vh = VOL * b[5] / vmax;
      g += `<g class="bar-${c}${o.openBar && i === n - 1 ? " now" : ""}"><line x1="${x}" x2="${x}" y1="${Y(b[2])}" y2="${Y(b[3])}"/><rect x="${x - bw / 2}" y="${top}" width="${bw}" height="${h}"/><rect class="vol" x="${x - bw / 2}" y="${H - B - vh}" width="${bw}" height="${vh}"/></g>`;
      const m = b[0].slice(0, 7), want = n <= 45 ? i % 7 === 3 : m !== month;
      if (want && i > 0 && x - lastX > 52 && x < W - R - 14) { g += `<text x="${x}" y="${H - 7}" text-anchor="middle">${n <= 45 ? `${+b[0].slice(5, 7)}/${+b[0].slice(8)}` : `${+b[0].slice(5, 7)}월`}</text>`; lastX = x; }
      month = m;
    });
    if (run.length > 1) g += `<polyline class="ma" points="${run.map(([i, m]) => `${X(i).toFixed(1)},${Y(m).toFixed(1)}`).join(" ")}"/>`;
    const at = Object.fromEntries(bars.map((b, i) => [b[0], i]));
    for (const m of o.marks || []) {
      const i = at[m.date];
      if (i != null) g += `<g class="pin" data-a="${m.action}"><line x1="${X(i)}" x2="${X(i)}" y1="${T - 6}" y2="${pb}"/><circle cx="${X(i)}" cy="${T - 10}" r="6"/></g>`;
    }
    for (const t of o.trades || []) {
      const i = at[t.date];
      if (i == null) continue;
      const x = X(i), y = t.side === "buy" ? Y(bars[i][3]) + 6 : Y(bars[i][2]) - 6, s = t.side === "buy" ? 1 : -1;
      g += `<path class="fill-${t.side}" d="M${x} ${y}l6 ${9 * s}h-12z"/>`;
    }
    g += `<line class="cross" x1="0" x2="0" y1="${T}" y2="${H - B}" visibility="hidden"/>`;
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">${g}</svg>`;
    const svg = el.firstChild, cross = svg.querySelector(".cross");
    const say = (i) => {
      const b = bars[i], prev = i ? bars[i - 1][4] : b[1], ch = (b[4] / prev - 1) * 100, mark = (o.marks || []).filter((m) => m.date === b[0]).pop();
      const cell = (k, v) => `<span>${k} <b>${v}</b></span>`;
      o.readout.innerHTML = `<b>${+b[0].slice(5, 7)}월 ${+b[0].slice(8)}일${o.openBar && i === n - 1 ? " (진행 중)" : ""}</b>${cell("종가", o.fmt(b[4]))}<span data-dir="${ch > 0 ? "up" : ch < 0 ? "down" : "flat"}"><b>${ch > 0 ? "+" : ""}${ch.toFixed(1)}%</b></span>${
        cell("60일 평균", b[6] == null ? "—" : o.fmt(b[6]))}${cell("거래대금", `${Math.round(b[5]).toLocaleString("ko-KR")}억`)}`;
      if (mark && mark.reason) { const s = document.createElement("span"); s.className = "mark-why"; s.textContent = `내 이유: ${mark.reason}`; o.readout.append(s); }
    };
    say(n - 1);
    const show = (ev) => {
      const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.floor(((ev.clientX - r.left) * (W / r.width) - L) / slot)));
      cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible"); say(i);
    };
    svg.addEventListener("pointermove", show);
    svg.addEventListener("pointerdown", show);
    svg.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); say(n - 1); });
  },
};
