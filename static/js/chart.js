// Market chart for the host screen: best bid and best ask over the round as
// step lines, the spread between them as a faint band, trades as dots, the
// 1:00 hint as a marker, and (after the round) the answer as a reference line.
//
// Plain SVG, no library. Colours come from CSS variables (--chart-bid,
// --chart-ask, --chart-trade) validated for colour-blind separation on the
// dark surface. All text goes through textContent.

import { el, formatClock } from "./ws.js";

const SVG_NS = "http://www.w3.org/2000/svg";
const MARGIN = { top: 26, right: 96, bottom: 30, left: 60 };
const LOG_RATIO = 10; // switch to a log scale when prices span 10x or more

function svg(tag, attrs = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value !== undefined && value !== null) node.setAttribute(key, String(value));
  }
  if (text !== undefined) node.textContent = text;
  return node;
}

const num = (value) => (value === null || value === undefined ? null : Number(value));

export function formatTick(value) {
  const abs = Math.abs(value);
  if (abs >= 1e9) return `${+(value / 1e9).toPrecision(3)}B`;
  if (abs >= 1e6) return `${+(value / 1e6).toPrecision(3)}M`;
  if (abs >= 1e4) return `${+(value / 1e3).toPrecision(3)}K`;
  return value.toLocaleString("en-US", { maximumFractionDigits: 2 });
}

function niceStep(range, count) {
  const raw = range / Math.max(1, count);
  const power = 10 ** Math.floor(Math.log10(raw));
  const unit = raw / power;
  return (unit >= 5 ? 10 : unit >= 2 ? 5 : unit >= 1 ? 2 : 1) * power;
}

/** Y scale (linear or log) with clean ticks. */
export function makeScale(lo, hi, top, bottom) {
  if (lo === hi) {
    const pad = Math.abs(lo) * 0.1 || 1;
    lo -= pad;
    hi += pad;
  }
  const log = lo > 0 && hi / lo >= LOG_RATIO;
  let d0;
  let d1;
  let ticks = [];
  if (log) {
    d0 = lo / 1.4;
    d1 = hi * 1.4;
    const k0 = Math.floor(Math.log10(d0));
    const k1 = Math.ceil(Math.log10(d1));
    const decades = k1 - k0;
    const mults = decades <= 2 ? [1, 2, 5] : decades <= 4 ? [1, 3] : [1];
    for (let k = k0; k <= k1; k++) {
      for (const m of mults) {
        const v = m * 10 ** k;
        if (v >= d0 && v <= d1) ticks.push(v);
      }
    }
  } else {
    const pad = (hi - lo) * 0.1;
    const step = niceStep(hi - lo + 2 * pad, 5);
    d0 = Math.max(0, Math.floor((lo - pad) / step) * step);
    d1 = Math.ceil((hi + pad) / step) * step;
    for (let v = d0; v <= d1 + step / 2; v += step) ticks.push(+v.toFixed(10));
  }
  const f = log ? Math.log10 : (v) => v;
  const f0 = f(d0);
  const f1 = f(d1);
  const y = (v) => bottom - ((f(v) - f0) / (f1 - f0)) * (bottom - top);
  return { y, ticks, log };
}

export class MarketChart {
  constructor(root, { height = 300 } = {}) {
    this.root = root;
    this.height = height;
    this.legend = el("div", { class: "chart-legend" });
    this.svgHost = el("div", { class: "chart-plot" });
    this.tooltip = el("div", { class: "chart-tooltip", role: "status", hidden: true });
    this.tableBox = el(
      "details",
      { class: "chart-table" },
      el("summary", { text: "Data table" }),
      el("div", { class: "table-wrap" }),
    );
    this.tableBox.addEventListener("toggle", () => this.renderTable());
    root.replaceChildren(this.legend, el("div", { class: "chart-frame" }, this.svgHost, this.tooltip), this.tableBox);
    this.reset();
    this.cursorT = null;
    this._layout = null;
    this._cross = null;

    // One persistent <svg>: redraws replace its contents, so hover and
    // keyboard focus survive the 4-per-second updates during a round.
    this.svgEl = svg("svg", { class: "chart-svg", role: "img", tabindex: 0 });
    this.svgHost.append(this.svgEl);
    this.svgEl.addEventListener("pointermove", (event) => {
      const t = this._timeAt(event.clientX);
      if (t === null) this._hideCursor();
      else this._showCursor(t);
    });
    this.svgEl.addEventListener("pointerleave", () => this._hideCursor());
    this.svgEl.addEventListener("focus", () => this._layout && this._showCursor(this.cursorT ?? this._layout.tEnd));
    this.svgEl.addEventListener("blur", () => this._hideCursor());
    this.svgEl.addEventListener("keydown", (event) => {
      if (!this._layout || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
      event.preventDefault();
      const { tEnd } = this._layout;
      const step = event.key === "ArrowLeft" ? -5 : 5;
      this._showCursor(Math.min(Math.max((this.cursorT ?? tEnd) + step, this.startedAt), tEnd));
    });
    if ("ResizeObserver" in window) new ResizeObserver(() => this.render()).observe(this.svgHost);
  }

  _timeAt(clientX) {
    const layout = this._layout;
    if (!layout) return null;
    const box = this.svgEl.getBoundingClientRect();
    const px = ((clientX - box.left) / box.width) * layout.width;
    if (px < layout.left - 4 || px > layout.right + 4) return null;
    const t = this.startedAt + ((px - layout.left) / (layout.right - layout.left)) * layout.span;
    return Math.min(Math.max(t, this.startedAt), layout.tEnd);
  }

  _showCursor(t) {
    const layout = this._layout;
    if (!layout || !this._cross) return;
    this.cursorT = t;
    const xx = layout.x(t);
    this._cross.setAttribute("x1", xx);
    this._cross.setAttribute("x2", xx);
    this._cross.setAttribute("visibility", "visible");
    this._showTooltip(t, xx, layout.width);
  }

  _hideCursor() {
    this.cursorT = null;
    if (this._cross) this._cross.setAttribute("visibility", "hidden");
    this.tooltip.hidden = true;
  }

  reset(round = null) {
    this.roundNo = round?.round_no ?? null;
    this.startedAt = round?.started_at ?? 0;
    this.hintAt = round?.hint_at ?? 0;
    this.endsAt = round?.ends_at ?? 1;
    this.quotes = []; // {t, bid, ask}
    this.trades = []; // {t, price}
    this.tradeKeys = new Set();
    this.answer = null;
    this.hint = null;
    this.now = this.startedAt;
    this.cursorT = null;
  }

  /** A `round` message: start a fresh chart when the round changes. */
  setRound(round) {
    if (round.round_no !== this.roundNo) this.reset(round);
    this.startedAt = round.started_at;
    this.hintAt = round.hint_at;
    this.endsAt = round.ends_at;
  }

  /** A `history` message: the whole round so far (sent on (re)connect). */
  setHistory(history) {
    if (history.round_no !== this.roundNo) this.reset(history);
    this.hint = history.hint ?? null;
    this.quotes = history.quotes.map(([t, bid, ask]) => ({ t, bid: num(bid), ask: num(ask) }));
    this.trades = [];
    this.tradeKeys.clear();
    for (const [t, price] of history.trades) this._addTrade(t, price);
  }

  /** A `book` message: append the new best quotes and any new trades. */
  addBook(book) {
    if (book.round_no !== this.roundNo || typeof book.t !== "number") return;
    const point = { t: book.t, bid: num(book.best_bid), ask: num(book.best_ask) };
    const last = this.quotes[this.quotes.length - 1];
    if (!last || last.bid !== point.bid || last.ask !== point.ask) {
      if (!last || point.t >= last.t) this.quotes.push(point);
    }
    for (const trade of book.tape || []) this._addTrade(trade.t, trade.price);
  }

  setHint(hint) {
    if (hint.round_no === this.roundNo) this.hint = hint.hint;
  }

  setAnswer(answer) {
    this.answer = num(answer);
  }

  setNow(t) {
    this.now = t;
  }

  _addTrade(t, price) {
    const key = `${t}:${price}`;
    if (this.tradeKeys.has(key)) return;
    this.tradeKeys.add(key);
    this.trades.push({ t, price: Number(price) });
    this.trades.sort((a, b) => a.t - b.t);
  }

  /** Quote state (best bid/ask) at time t. */
  _stateAt(t) {
    let state = { bid: null, ask: null };
    for (const q of this.quotes) {
      if (q.t > t) break;
      state = q;
    }
    return state;
  }

  render() {
    const width = Math.max(300, Math.floor(this.svgHost.clientWidth || 600));
    const height = this.height;
    const left = MARGIN.left;
    const right = width - MARGIN.right;
    const top = MARGIN.top;
    const bottom = height - MARGIN.bottom;
    const span = Math.max(1, this.endsAt - this.startedAt);
    const tEnd = Math.min(Math.max(this.now, this.startedAt), this.endsAt);
    const x = (t) => left + ((Math.min(Math.max(t, this.startedAt), this.endsAt) - this.startedAt) / span) * (right - left);
    const xEnd = x(tEnd);

    this.svgEl.setAttribute("viewBox", `0 0 ${width} ${height}`);
    this.svgEl.setAttribute("width", width);
    this.svgEl.setAttribute("height", height);
    this.svgEl.setAttribute("aria-label", this._summary());
    const root = svg("g");
    this._layout = { x, left, right, width, span, tEnd };
    this._cross = null;

    // ---- y scale from everything that will be drawn
    const values = [];
    for (const q of this.quotes) {
      if (q.bid !== null) values.push(q.bid);
      if (q.ask !== null) values.push(q.ask);
    }
    for (const tr of this.trades) values.push(tr.price);
    if (this.answer !== null) values.push(this.answer);

    // ---- x axis (time)
    const xAxis = svg("g", { class: "axis" });
    for (let s = 0; s <= span + 0.01; s += span > 120 ? 30 : 15) {
      const xx = x(this.startedAt + s);
      xAxis.append(
        svg("line", { x1: xx, x2: xx, y1: top, y2: bottom, class: "grid" }),
        svg("text", { x: xx, y: bottom + 18, "text-anchor": "middle" }, formatClock(s)),
      );
    }
    root.append(xAxis);

    if (values.length === 0) {
      root.append(
        svg("line", { x1: left, x2: right, y1: bottom, y2: bottom, class: "baseline" }),
        svg("text", { x: (left + right) / 2, y: (top + bottom) / 2, "text-anchor": "middle", class: "empty" }, "No quotes yet"),
      );
      this._hintMarker(root, x, top, bottom);
      this.svgEl.replaceChildren(root);
      this.tooltip.hidden = true;
      this.renderLegend();
      return;
    }

    const lo = Math.min(...values);
    const hi = Math.max(...values);
    const scale = makeScale(lo, hi, top, bottom);
    const y = scale.y;

    const yAxis = svg("g", { class: "axis" });
    for (const v of scale.ticks) {
      const yy = y(v);
      if (yy < top - 1 || yy > bottom + 1) continue;
      yAxis.append(
        svg("line", { x1: left, x2: right, y1: yy, y2: yy, class: "grid" }),
        svg("text", { x: left - 8, y: yy + 4, "text-anchor": "end" }, formatTick(v)),
      );
    }
    if (scale.log) yAxis.append(svg("text", { x: left - 8, y: top - 10, "text-anchor": "end", class: "note" }, "log scale"));
    root.append(yAxis, svg("line", { x1: left, x2: right, y1: bottom, y2: bottom, class: "baseline" }));

    // ---- spread band and step lines
    const band = svg("g", { class: "spread-band" });
    const paths = { bid: "", ask: "" };
    const prev = { bid: null, ask: null };
    this.quotes.forEach((q, i) => {
      const x0 = x(q.t);
      const x1 = i + 1 < this.quotes.length ? x(this.quotes[i + 1].t) : xEnd;
      if (x1 < x0) return;
      for (const side of ["bid", "ask"]) {
        const v = q[side];
        if (v === null) {
          prev[side] = null;
          continue;
        }
        paths[side] += prev[side] === null ? `M${x0},${y(v)}` : `V${y(v)}`;
        paths[side] += `H${x1}`;
        prev[side] = v;
      }
      if (q.bid !== null && q.ask !== null && x1 > x0) {
        const yTop = y(q.ask);
        band.append(svg("rect", { x: x0, y: yTop, width: x1 - x0, height: Math.max(0, y(q.bid) - yTop) }));
      }
    });
    root.append(band);
    this._hintMarker(root, x, top, bottom);
    for (const side of ["bid", "ask"]) {
      if (paths[side]) root.append(svg("path", { d: paths[side], class: `line ${side}` }));
    }

    // ---- answer reference line
    if (this.answer !== null) {
      const ya = y(this.answer);
      root.append(
        svg("line", { x1: left, x2: right, y1: ya, y2: ya, class: "answer-line" }),
        svg("text", { x: right + 8, y: ya + 4, class: "answer-label" }, `Answer ${formatTick(this.answer)}`),
      );
    }

    // ---- trades
    const tradeLayer = svg("g", { class: "trades" });
    for (const tr of this.trades) tradeLayer.append(svg("circle", { cx: x(tr.t), cy: y(tr.price), r: 4.5 }));
    root.append(tradeLayer);

    // ---- end dots + direct labels (skipped when they would collide)
    const last = this.quotes[this.quotes.length - 1];
    if (last) {
      const ends = ["bid", "ask"].filter((side) => last[side] !== null).map((side) => ({ side, v: last[side], yy: y(last[side]) }));
      const answerY = this.answer !== null ? y(this.answer) : null;
      const collide =
        (ends.length === 2 && Math.abs(ends[0].yy - ends[1].yy) < 16) ||
        ends.some((e) => answerY !== null && Math.abs(e.yy - answerY) < 16);
      for (const e of ends) {
        root.append(svg("circle", { cx: xEnd, cy: e.yy, r: 4, class: `end ${e.side}` }));
        if (!collide) {
          root.append(svg("text", { x: xEnd + 8, y: e.yy + 4, class: "end-label" }, `${e.side === "bid" ? "Bid" : "Ask"} ${formatTick(e.v)}`));
        }
      }
    }

    // ---- crosshair (driven by the persistent svg's pointer/keyboard handlers)
    this._cross = svg("line", { y1: top, y2: bottom, class: "crosshair", visibility: "hidden" });
    root.append(this._cross);

    this.svgEl.replaceChildren(root);
    if (this.cursorT !== null) this._showCursor(Math.min(this.cursorT, tEnd));
    this.renderLegend();
    if (this.tableBox.open) this.renderTable();
  }

  _hintMarker(root, x, top, bottom) {
    const xh = x(this.hintAt);
    const label = this.hint ? `Hint: ${this.hint}` : "Hint";
    root.append(
      svg("line", { x1: xh, x2: xh, y1: top, y2: bottom, class: "hint-line" }),
      svg("text", { x: xh, y: top - 10, "text-anchor": "middle", class: "hint-label" }, label),
    );
  }

  _showTooltip(t, xx, width) {
    const state = this._stateAt(t);
    let lastTrade = null;
    for (const tr of this.trades) {
      if (tr.t > t) break;
      lastTrade = tr;
    }
    const row = (cls, label, value) =>
      el("div", { class: "tt-row" }, el("span", { class: `tt-key ${cls}` }), el("strong", { text: value }), el("span", { class: "tt-label", text: label }));
    this.tooltip.replaceChildren(
      el("div", { class: "tt-time", text: formatClock(t - this.startedAt) }),
      row("bid", "best bid", state.bid === null ? "–" : formatTick(state.bid)),
      row("ask", "best ask", state.ask === null ? "–" : formatTick(state.ask)),
      row("trade", "last trade", lastTrade ? formatTick(lastTrade.price) : "–"),
    );
    this.tooltip.hidden = false;
    const onRight = xx < width * 0.6;
    this.tooltip.style.left = onRight ? `${xx + 12}px` : "";
    this.tooltip.style.right = onRight ? "" : `${width - xx + 12}px`;
  }

  renderLegend() {
    const item = (cls, label) => el("span", { class: "legend-item" }, el("span", { class: `key ${cls}` }), el("span", { text: label }));
    this.legend.replaceChildren(
      item("bid", "Best bid"),
      item("ask", "Best ask"),
      item("trade", "Trade"),
      el("span", { class: "legend-item" }, el("span", { class: "key spread" }), el("span", { text: "Spread" })),
      this.answer !== null ? item("answer", "Answer") : null,
    );
  }

  renderTable() {
    if (!this.tableBox.open) return;
    const events = [
      ...this.quotes.map((q) => ({ t: q.t, bid: q.bid, ask: q.ask, trade: null })),
      ...this.trades.map((tr) => ({ t: tr.t, bid: undefined, ask: undefined, trade: tr.price })),
    ].sort((a, b) => a.t - b.t);
    const cell = (v) => el("td", { class: "num", text: v === undefined ? "" : v === null ? "–" : formatTick(v) });
    const table = el(
      "table",
      {},
      el("thead", {}, el("tr", {}, el("th", { text: "Time" }), el("th", { class: "num", text: "Best bid" }), el("th", { class: "num", text: "Best ask" }), el("th", { class: "num", text: "Trade" }))),
      el(
        "tbody",
        {},
        ...events.map((e) => el("tr", {}, el("td", { text: formatClock(e.t - this.startedAt) }), cell(e.bid), cell(e.ask), cell(e.trade ?? undefined))),
      ),
    );
    if (!events.length) table.append(el("caption", { text: "No quotes yet" }));
    this.tableBox.querySelector(".table-wrap").replaceChildren(table);
  }

  _summary() {
    const last = this.quotes[this.quotes.length - 1];
    const parts = [`Market chart, ${this.trades.length} trades`];
    if (last) parts.push(`best bid ${last.bid ?? "none"}, best ask ${last.ask ?? "none"}`);
    if (this.answer !== null) parts.push(`answer ${this.answer}`);
    return parts.join("; ");
  }
}
