// The big screen: QR code in the lobby, the live market during a round,
// results and the leaderboard between rounds, and a podium at the end.

import {
  $, Countdown, api, connect, el, fmt, fmtAnswer, fmtPosition, fmtSigned, fmtTime, keepAwake,
  params, plural, renderInto, setText,
} from "/static/common.js";

const pin = params.get("pin");
const MAX_ROWS = 12;

const roundTimer = new Countdown();
const hintTimer = new Countdown();
const breakTimer = new Countdown();
let state = null;

// The join link: the public address if the server knows it (tunnel or LAN),
// otherwise whatever address this page was opened on.
const config = await api("/api/config").catch(() => ({}));
const base = (config.public_url || location.origin).replace(/\/$/, "");
const joinUrl = `${base}/?pin=${encodeURIComponent(pin)}`;
$("#qr").src = `/api/qr.svg?text=${encodeURIComponent(joinUrl)}`;
setText($("#join-url"), base.replace(/^https?:\/\//, ""));
setText($("#pin"), pin);
setText($("#big-pin"), pin);
if (/localhost|127\.0\.0\.1/.test(base)) {
  $("#url-warning").hidden = false;
  setText($("#url-warning"), "This link points to localhost, which phones can't reach. Restart the server with --tunnel, or open the big screen through the network address.");
}

connect("screen=1", {
  onState: render,
  onStatus: (up) => { $("#conn").className = "dot " + (up ? "on" : "off"); },
  onFatal: (message) => {
    document.body.replaceChildren(el("div", { class: "overlay" }, el("div", { class: "center" }, message, el("br"),
      el("a", { href: "/", style: "font-size:3vh" }, "Back to the start page"))));
  },
});
keepAwake();

// ------------------------------------------------------------------ render

function render(s) {
  const previousPhase = state?.phase;
  state = s;
  const phase = s.phase;
  setText($("#round-label"), phase === "round" || phase === "results" ? `Round ${s.round_number} of ${s.num_rounds}` : "");
  $("#paused").hidden = !s.paused;

  roundTimer.set(s.round?.time_left, s.paused);
  hintTimer.set(s.round?.hint_in, s.paused);
  breakTimer.set(s.break_left, s.paused);

  $("#lobby").hidden = phase !== "lobby";
  $("#round-head").hidden = phase !== "round";
  $("#round").hidden = phase !== "round";
  $("#results").hidden = phase !== "results";
  $("#finished").hidden = phase !== "finished";

  if (phase === "lobby") renderLobby(s);
  if (phase === "round") renderRound(s);
  if (phase === "results") renderResults(s, previousPhase !== "results");
  if (phase === "finished") renderFinished(s);
  tick();
}

function renderLobby(s) {
  const players = s.players.filter((p) => p.plays);
  setText($("#lobby-status"), players.length === 0
    ? `Waiting for players… (host: ${s.host_name})`
    : `${players.length} player${players.length === 1 ? "" : "s"} in · waiting for ${s.host_name} to start`);
  renderInto($("#lobby-players"), JSON.stringify(players), () =>
    players.map((p) => el("span", { class: `chip reveal${p.connected ? "" : " offline"}` }, p.name)));
}

const prevMarket = {};
function flashIfChanged(key, value, node) {
  if (prevMarket[key] !== undefined && prevMarket[key] !== value) {
    node.classList.remove("flash");
    void node.offsetWidth;
    node.classList.add("flash");
  }
  prevMarket[key] = value;
}

function renderRound(s) {
  const r = s.round;
  setText($("#question"), r.question);
  setText($("#best-bid"), fmt(r.best_bid));
  setText($("#best-ask"), fmt(r.best_ask));
  flashIfChanged("bid", r.best_bid, $("#bid-box"));
  flashIfChanged("ask", r.best_ask, $("#ask-box"));
  const last = r.trades[r.trades.length - 1];
  setText($("#last-trade"), last ? fmt(last.price) : "–");
  setText($("#trade-stats"), `${plural(r.trade_count, "trade")} · ${plural(r.num_traders, "trader")}`);

  const hint = $("#hint");
  hint.classList.toggle("given", !!r.hint);
  if (r.hint) renderInto(hint, JSON.stringify(r.hint), () => hintContent(r.hint));
  else delete hint.dataset.key;

  renderInto($("#tape"), JSON.stringify(r.trades.slice(-8)), () =>
    r.trades.length === 0
      ? el("li", { class: "muted" }, "No trades yet. Make a market!")
      : r.trades.slice(-8).reverse().map((t) => el("li", {},
          el("span", { class: t.side === "buy" ? "bid" : "ask" }, t.side === "buy" ? "▲ lifted" : "▼ hit"),
          el("span", {}, fmt(t.price)),
          el("span", { class: "muted" }, fmtTime(t.t)))));

  drawChart($("#chart"), {
    trades: r.trades, roundSeconds: r.round_seconds, hintAt: s.settings.hint_seconds,
    bid: r.best_bid, ask: r.best_ask, truth: null,
  });
}

function hintContent(h) {
  if (h.result === null) return [el("strong", {}, "No hint:"), " the market was empty at the hint."];
  const market = `${h.bid === null ? "no bid" : fmt(h.bid)} – ${h.ask === null ? "no ask" : fmt(h.ask)}`;
  return ["The answer is ", el("strong", {}, h.result === "inside" ? "INSIDE" : "OUTSIDE"),
    " the market ", el("span", { class: "mono" }, `(${market})`)];
}

function renderResults(s, justStarted) {
  const r = s.result;
  if (!r) return;
  setText($("#result-question"), `Round ${r.number}: ${r.question}`);
  setText($("#answer"), fmtAnswer(r.answer));
  if (justStarted) { // replay the reveal animation
    const answer = $("#answer");
    answer.classList.remove("reveal");
    void answer.offsetWidth;
    answer.classList.add("reveal");
  }
  setText($("#answer-source"), [r.source, r.as_of && `as of ${r.as_of}`].filter(Boolean).join(" · "));
  renderInto($("#awards"), JSON.stringify([r.number, r.awards]), () => awardsContent(r.awards));
  drawChart($("#result-chart"), {
    trades: r.trades, roundSeconds: s.settings.round_seconds, hintAt: r.hint ? s.settings.hint_seconds : null,
    bid: null, ask: null, truth: r.answer,
  });
}

function awardsContent(a) {
  const items = [];
  if (a.best_trade) {
    const t = a.best_trade;
    items.push(el("div", { class: "award" }, el("div", { class: "title" }, "Best trade"),
      `${t.buyer} bought from ${t.seller} at ${fmt(t.price)}`, el("br"),
      el("strong", {}, `+${fmt(t.profit)} for ${t.winner}`)));
  }
  if (a.busiest) {
    items.push(el("div", { class: "award" }, el("div", { class: "title" }, "Busiest trader"),
      a.busiest.names.join(" & "), el("br"),
      el("strong", {}, plural(a.busiest.count, "trade"))));
  }
  return items;
}

function rankingRows(ranking) {
  const shown = ranking.slice(0, MAX_ROWS);
  return [
    el("tr", {}, el("th", {}, "#"), el("th", {}, "Player"), el("th", { class: "r" }, "Position"),
      el("th", { class: "r" }, "P&L"), el("th", { class: "r" }, "Points")),
    ...shown.map((row) => el("tr", {},
      el("td", {}, row.points), el("td", {}, row.name),
      el("td", { class: "r num" }, fmtPosition(row.position)),
      el("td", { class: `r num ${row.pnl > 0 ? "bid" : row.pnl < 0 ? "ask" : ""}` }, fmtSigned(row.pnl)),
      el("td", { class: "r num" }, row.points))),
    ranking.length > shown.length ? el("tr", {}, el("td", { colspan: 5, class: "muted" }, `+ ${ranking.length - shown.length} more`)) : null,
  ];
}

function leaderboardRows(board, withRounds, maxRows = MAX_ROWS) {
  const shown = board.slice(0, maxRows);
  const rounds = withRounds && shown.length ? shown[0].rounds.length : 0;
  const roundHeads = rounds <= 12 ? Array.from({ length: rounds }, (_, i) => el("th", { class: "r" }, `R${i + 1}`)) : [];
  return [
    el("tr", {}, el("th", {}, "#"), el("th", {}, "Player"), ...roundHeads, el("th", { class: "r" }, "Points")),
    ...shown.map((row) => el("tr", {},
      el("td", {}, row.rank), el("td", {}, row.name),
      ...(roundHeads.length ? row.rounds.map((p) => el("td", { class: "r num muted" }, p)) : []),
      el("td", { class: "r num" }, el("strong", {}, row.total)))),
    board.length > shown.length ? el("tr", {}, el("td", { colspan: 3 + roundHeads.length, class: "muted" }, `+ ${board.length - shown.length} more`)) : null,
  ];
}

function renderFinished(s) {
  setText($("#ended-reason"), s.ended_reason || "");
  const board = s.leaderboard;
  renderInto($("#podium"), JSON.stringify(board.slice(0, 3)), () => {
    const steps = [[1, "second"], [0, "first"], [2, "third"]];
    return steps.filter(([i]) => board[i]).map(([i, cls]) => el("div", { class: `step ${cls} reveal` },
      el("div", { class: "place" }, ["🥇", "🥈", "🥉"][board[i].rank - 1] || board[i].rank),
      el("div", { class: "name" }, board[i].name),
      el("div", { class: "pts" }, plural(board[i].total, "point"))));
  });
  renderInto($("#final-table"), JSON.stringify(board), () => leaderboardRows(board, true, 10));
}

// ------------------------------------------------------------------ chart

const SVG = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs = {}, text) => {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== undefined) node.textContent = text;
  return node;
};

// Trade prices over the round, with the hint time, the current best bid/ask
// and (in the results) the answer as reference lines.
function drawChart(svg, { trades, roundSeconds, hintAt, bid, ask, truth }) {
  const { width: w, height: h } = svg.getBoundingClientRect();
  if (!w || !h) return;
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  const pad = { l: 80, r: 24, t: 20, b: 30 };
  const nodes = [];

  const values = [...trades.map((t) => t.price), bid, ask, truth].filter((v) => v !== null && v !== undefined);
  if (values.length === 0) {
    nodes.push(svgEl("text", { x: w / 2, y: h / 2, "text-anchor": "middle" }, "The chart starts with the first quote"));
    svg.replaceChildren(...nodes);
    return;
  }
  let lo = Math.min(...values), hi = Math.max(...values);
  if (lo === hi) { const d = Math.abs(lo) * 0.05 || 1; lo -= d; hi += d; }
  const margin = (hi - lo) * 0.1;
  lo -= margin; hi += margin;

  const x = (t) => pad.l + (Math.min(t, roundSeconds) / roundSeconds) * (w - pad.l - pad.r);
  const y = (p) => pad.t + (1 - (p - lo) / (hi - lo)) * (h - pad.t - pad.b);

  for (let i = 0; i <= 4; i++) {
    const p = lo + ((hi - lo) * i) / 4;
    nodes.push(svgEl("line", { x1: pad.l, x2: w - pad.r, y1: y(p), y2: y(p), stroke: "#2a3242" }));
    nodes.push(svgEl("text", { x: pad.l - 8, y: y(p) + 4, "text-anchor": "end" }, fmt(p)));
  }
  for (let t = 0; t <= roundSeconds; t += 30) {
    nodes.push(svgEl("text", { x: x(t), y: h - 8, "text-anchor": "middle" }, fmtTime(t)));
  }
  if (hintAt) {
    nodes.push(svgEl("line", { x1: x(hintAt), x2: x(hintAt), y1: pad.t, y2: h - pad.b, stroke: "#f5b301", "stroke-dasharray": "4 6" }));
    nodes.push(svgEl("text", { x: x(hintAt) + 6, y: pad.t + 12, fill: "#f5b301", style: "fill:#f5b301" }, "hint"));
  }
  const level = (value, color, label) => {
    if (value === null || value === undefined) return;
    nodes.push(svgEl("line", { x1: pad.l, x2: w - pad.r, y1: y(value), y2: y(value), stroke: color, "stroke-dasharray": "6 6", "stroke-width": 2 }));
    nodes.push(svgEl("text", { x: w - pad.r - 4, y: y(value) - 6, "text-anchor": "end", style: `fill:${color}` }, `${label} ${fmt(value)}`));
  };
  level(bid, "#22c55e", "bid");
  level(ask, "#ef4444", "ask");
  if (truth !== null && truth !== undefined) {
    nodes.push(svgEl("line", { x1: pad.l, x2: w - pad.r, y1: y(truth), y2: y(truth), stroke: "#f5b301", "stroke-width": 3 }));
    nodes.push(svgEl("text", { x: pad.l + 6, y: y(truth) - 8, style: "fill:#f5b301; font-weight:700" }, `answer ${fmtAnswer(truth)}`));
  }
  if (trades.length) {
    const points = trades.map((t) => `${x(t.t)},${y(t.price)}`).join(" ");
    nodes.push(svgEl("polyline", { points, fill: "none", stroke: "#60a5fa", "stroke-width": 2.5, "stroke-linejoin": "round" }));
    for (const t of trades) {
      nodes.push(svgEl("circle", { cx: x(t.t), cy: y(t.price), r: 5, fill: t.side === "buy" ? "#22c55e" : "#ef4444" }));
    }
  }
  svg.replaceChildren(...nodes);
}

window.addEventListener("resize", () => state && render(state));

// ------------------------------------------------------------------ clock

function tick() {
  if (!state) return;
  let left = null;
  if (state.phase === "round") left = roundTimer.left;
  else if (state.phase === "results") left = breakTimer.left;
  const timer = $("#timer");
  setText(timer, left === null ? "" : fmtTime(left));
  timer.classList.toggle("low", state.phase === "round" && left !== null && left <= 10);

  if (state.phase === "round" && state.round) {
    const total = state.round.round_seconds;
    $("#progress").style.width = `${100 * (1 - (left ?? total) / total)}%`;
    if (!state.round.hint) {
      setText($("#hint"), `Hint in ${fmtTime(hintTimer.left)}: is the answer inside the market?`);
    }
  }

  if (state.phase === "results" && state.result) {
    // First half of the break: this round's ranking. Second half: the leaderboard.
    const showBoard = breakTimer.left !== null && breakTimer.left < state.settings.break_seconds / 2;
    const lastRound = state.round_number >= state.num_rounds;
    setText($("#table-title"), showBoard ? "Leaderboard" : "Round ranking");
    setText($("#next-in"), state.paused ? "" : `${lastRound ? "Final results" : "Next round"} in ${fmtTime(breakTimer.left)}`);
    renderInto($("#table"), JSON.stringify([showBoard, state.result.number, showBoard ? state.leaderboard : state.result.ranking]),
      () => showBoard ? leaderboardRows(state.leaderboard, false) : rankingRows(state.result.ranking));
  }
}
setInterval(tick, 200);
