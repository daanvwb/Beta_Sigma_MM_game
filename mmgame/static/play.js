// The phone page: trading for players, plus host controls for the host.
// Every server message is a full snapshot of what this player may see; render()
// updates the page to match it.

import {
  $, Countdown, connect, el, fmt, fmtAnswer, fmtPosition, fmtSigned, fmtTime, keepAwake,
  ordinal, params, plural, renderInto, session, setText, toast,
} from "/static/common.js";

const pin = params.get("pin");
const saved = pin && session.get(pin);
if (!saved) location.replace(`/?pin=${encodeURIComponent(pin || "")}`);

const roundTimer = new Countdown();
const hintTimer = new Countdown();
const breakTimer = new Countdown();
let state = null;

const conn = connect(`token=${encodeURIComponent(saved?.token || "")}`, {
  onState: render,
  onStatus: (up) => { $("#conn").className = "dot " + (up ? "on" : "off"); },
  onMessage: (msg) => { if (msg.type === "error") toast(msg.message, "error"); },
  onFatal: (message) => {
    session.clear(pin);
    location.replace(`/?pin=${encodeURIComponent(pin)}&notice=${encodeURIComponent(message)}`);
  },
});
keepAwake();

setText($("#pin"), pin);
$("#screen-link").href = `/screen?pin=${encodeURIComponent(pin)}`;

// ------------------------------------------------------------------ render

function render(s) {
  state = s;
  const phase = s.phase;
  setText($("#me-name"), s.you.name);
  setText($("#round-label"), phase === "round" || phase === "results" ? `Round ${s.round_number}/${s.num_rounds}` : "");
  $("#paused").hidden = !s.paused;

  roundTimer.set(s.round?.time_left, s.paused);
  hintTimer.set(s.round?.hint_in, s.paused);
  breakTimer.set(s.break_left, s.paused);

  $("#lobby").hidden = phase !== "lobby" || s.you.is_host; // the host has its own panel
  $("#round").hidden = phase !== "round";
  $("#results").hidden = phase !== "results";
  $("#finished").hidden = phase !== "finished";

  if (phase === "lobby") renderLobby(s);
  if (phase === "round") renderRound(s);
  if (phase === "results") renderResults(s);
  if (phase === "finished") renderFinished(s);
  renderHost(s);
  tick();
}

function renderLobby(s) {
  const players = s.players.filter((p) => p.plays);
  setText($("#player-count"), `${players.length}`);
  renderInto($("#lobby-players"), JSON.stringify(s.players), () =>
    s.players.map((p) => el("span", { class: `chip${p.connected ? "" : " offline"}${p.is_host ? " host" : ""}` },
      p.name, p.is_host ? " ★" : "")));
}

// Remember which of my trades I've already been told about, so new fills pop up.
let seenTrades = null;
let seenRoundKey = null;
const prevMarket = { bid: undefined, ask: undefined };

function renderRound(s) {
  const r = s.round;
  const me = r.me;
  setText($("#question"), r.question);

  // Hint
  const hint = $("#hint");
  hint.classList.toggle("given", !!r.hint);
  if (r.hint) {
    renderInto(hint, JSON.stringify(r.hint), () => hintContent(r.hint));
  } else {
    delete hint.dataset.key;
  }

  // Market
  setText($("#best-bid"), fmt(r.best_bid));
  setText($("#best-ask"), fmt(r.best_ask));
  setText($("#best-bid-tag"), me?.best_bid_mine ? "YOURS" : "");
  setText($("#best-ask-tag"), me?.best_ask_mine ? "YOURS" : "");
  flashIfChanged("bid", r.best_bid, $("#bid-box"));
  flashIfChanged("ask", r.best_ask, $("#ask-box"));
  const last = r.trades[r.trades.length - 1];
  setText($("#last-trade"), last ? `Last trade ${fmt(last.price)} · ${plural(r.trade_count, "trade")}` : "No trades yet");

  renderInto($("#tape"), JSON.stringify(r.trades), () =>
    r.trades.length === 0
      ? el("li", { class: "muted" }, "Nothing yet")
      : [...r.trades].reverse().map((t) => el("li", {},
          el("span", { class: t.side === "buy" ? "bid" : "ask" }, t.side === "buy" ? "▲ bought" : "▼ sold"),
          el("span", {}, fmt(t.price)),
          el("span", { class: "muted small" }, fmtTime(t.t)))));

  // My trading panel
  $("#trading").hidden = !me;
  $("#watching").hidden = !!me;
  if (!me) {
    setText($("#watching"), s.you.plays
      ? "You joined during this round. You'll start trading in the next one."
      : "You're the passive host, so you're watching this round.");
    return;
  }

  $("#sell-btn").disabled = me.sell_price === null || s.paused;
  $("#buy-btn").disabled = me.buy_price === null || s.paused;
  setText($("#sell-price"), fmt(me.sell_price));
  setText($("#buy-price"), fmt(me.buy_price));

  setText($("#my-bid"), me.bid === null ? "No bid" : `Bid ${fmt(me.bid)}`);
  setText($("#my-ask"), me.ask === null ? "No ask" : `Ask ${fmt(me.ask)}`);
  $("#pull-bid").disabled = me.bid === null;
  $("#pull-ask").disabled = me.ask === null;
  $("#pull-all").disabled = me.bid === null && me.ask === null;
  $("#bid-input").placeholder = me.bid === null ? "Bid" : `Bid (now ${fmt(me.bid)})`;
  $("#ask-input").placeholder = me.ask === null ? "Ask" : `Ask (now ${fmt(me.ask)})`;

  setText($("#position"), fmtPosition(me.position));
  $("#position").className = "position " + (me.position > 0 ? "bid" : me.position < 0 ? "ask" : "");
  setText($("#trade-count"), me.trades.length);
  renderInto($("#my-trades"), JSON.stringify(me.trades), () =>
    [...me.trades].reverse().map((t) => el("li", {},
      el("span", { class: t.side === "buy" ? "bid" : "ask" }, t.side === "buy" ? "Bought" : "Sold"),
      el("span", {}, "@ " + fmt(t.price)),
      el("span", { class: "muted small" }, t.aggressor ? "you traded" : "you got filled"))));

  // Pop up a message for each new fill.
  const roundKey = `${r.number}|${r.question}`;
  if (roundKey !== seenRoundKey || seenTrades === null) {
    seenRoundKey = roundKey;
    seenTrades = new Set(me.trades.map((t) => t.seq));
  }
  for (const t of me.trades) {
    if (seenTrades.has(t.seq)) continue;
    seenTrades.add(t.seq);
    let text;
    if (t.aggressor) text = `${t.side === "buy" ? "Bought" : "Sold"} 1 @ ${fmt(t.price)}`;
    else text = t.side === "buy" ? `Your bid was hit: bought @ ${fmt(t.price)}` : `Your ask was lifted: sold @ ${fmt(t.price)}`;
    toast(text, "good");
    navigator.vibrate?.(60);
  }
}

function hintContent(h) {
  if (h.result === null) return [el("strong", {}, "No hint"), " — the market was empty at the hint."];
  const market = `${h.bid === null ? "no bid" : fmt(h.bid)} – ${h.ask === null ? "no ask" : fmt(h.ask)}`;
  return [
    "The answer is ", el("strong", {}, h.result === "inside" ? "INSIDE" : "OUTSIDE"),
    " the market at the hint ", el("span", { class: "mono" }, `(${market})`),
  ];
}

function flashIfChanged(key, value, node) {
  if (prevMarket[key] !== undefined && prevMarket[key] !== value) {
    node.classList.remove("flash");
    void node.offsetWidth; // restart the animation
    node.classList.add("flash");
  }
  prevMarket[key] = value;
}

function rankingTable(rows, youId) {
  return [
    el("tr", {}, el("th", {}, "#"), el("th", {}, "Player"), el("th", { class: "r" }, "Pos"),
      el("th", { class: "r" }, "P&L"), el("th", { class: "r" }, "Pts")),
    ...rows.map((row) => el("tr", { class: row.id === youId ? "me" : "" },
      el("td", {}, row.points), el("td", {}, row.name),
      el("td", { class: "r num" }, fmtPosition(row.position)),
      el("td", { class: `r num ${row.pnl > 0 ? "bid" : row.pnl < 0 ? "ask" : ""}` }, fmtSigned(row.pnl)),
      el("td", { class: "r num" }, row.points))),
  ];
}

function leaderboardTable(rows, youId) {
  return [
    el("tr", {}, el("th", {}, "#"), el("th", {}, "Player"), el("th", { class: "r" }, "Points")),
    ...rows.map((row) => el("tr", { class: row.id === youId ? "me" : "" },
      el("td", {}, row.rank), el("td", {}, row.name), el("td", { class: "r num" }, row.total))),
  ];
}

function awardsContent(a) {
  const items = [];
  if (a.best_trade) {
    const t = a.best_trade;
    items.push(el("div", { class: "award" },
      el("div", { class: "title" }, "Best trade"),
      `${t.buyer} bought from ${t.seller} at ${fmt(t.price)}: `,
      el("strong", {}, `+${fmt(t.profit)} for ${t.winner}`)));
  }
  if (a.busiest) {
    items.push(el("div", { class: "award" },
      el("div", { class: "title" }, "Busiest trader"),
      `${a.busiest.names.join(" & ")}, ${plural(a.busiest.count, "trade")}`));
  }
  return items.length ? items : [el("p", { class: "muted center" }, "No trades this round, so no awards.")];
}

function renderResults(s) {
  const r = s.result;
  if (!r) return;
  setText($("#result-question"), r.question);
  setText($("#answer"), fmtAnswer(r.answer));
  setText($("#answer-source"), [r.source, r.as_of && `as of ${r.as_of}`].filter(Boolean).join(" · "));
  $("#result-hint").replaceChildren(...(r.hint ? hintContent(r.hint) : []));

  const mine = r.ranking.find((row) => row.id === s.you.id);
  renderInto($("#my-result"), JSON.stringify([r.number, mine]), () => mine
    ? [el("div", { class: "muted" }, "You finished"),
       el("div", { class: "big-number" }, ordinal(mine.points)),
       el("div", {}, `P&L `, el("strong", { class: mine.pnl > 0 ? "bid" : mine.pnl < 0 ? "ask" : "" }, fmtSigned(mine.pnl)),
         ` · position ${fmtPosition(mine.position)} · ${plural(mine.points, "point")}`)]
    : [el("div", { class: "muted" }, s.you.plays ? "You didn't trade in this round." : "Round over.")]);
  renderInto($("#awards"), JSON.stringify([r.number, r.awards]), () => awardsContent(r.awards));
  renderInto($("#ranking"), JSON.stringify([r.number, r.ranking]), () => rankingTable(r.ranking, s.you.id));
  renderInto($("#leaderboard"), JSON.stringify(s.leaderboard), () => leaderboardTable(s.leaderboard, s.you.id));
}

function renderFinished(s) {
  setText($("#ended-reason"), s.ended_reason || "");
  const mine = s.leaderboard.find((row) => row.id === s.you.id);
  setText($("#my-final"), mine && s.leaderboard.length
    ? `${ordinal(mine.rank)} · ${plural(mine.total, "point")}` : "");
  renderInto($("#final-leaderboard"), JSON.stringify(s.leaderboard), () => leaderboardTable(s.leaderboard, s.you.id));
}

// ------------------------------------------------------------- host panel

function hostAction(action, extra = {}, confirmText = null) {
  if (confirmText && !confirm(confirmText)) return;
  conn.send({ type: "host", action, ...extra });
}

function renderHost(s) {
  const host = $("#host");
  host.hidden = !s.you.is_host;
  if (!s.you.is_host) return;

  // Host controls go on top, except during a round when trading comes first.
  const main = $("#main");
  const target = s.phase === "round" && s.you.plays ? null : $("#paused");
  if (target ? host.previousElementSibling !== target : main.lastElementChild !== host) {
    if (target) target.after(host); else main.append(host);
  }

  const lastRound = s.round_number >= s.num_rounds;
  renderInto($("#host-buttons"), `${s.phase}|${s.paused}|${lastRound}`, () => {
    const pause = s.paused
      ? el("button", { class: "gold block", onclick: () => hostAction("resume") }, "Resume")
      : el("button", { class: "block", onclick: () => hostAction("pause") }, "Pause");
    const endGame = el("button", { class: "danger block", onclick: () => hostAction("end_game", {}, "End the game now? Finished rounds still count.") }, "End game");
    switch (s.phase) {
      case "lobby":
        return el("button", { class: "gold block", onclick: () => hostAction("start") }, "Start game");
      case "round":
        return [
          pause,
          el("div", { class: "row" },
            el("button", { onclick: () => hostAction("end_round", {}, "Close the market and settle this round now?") }, "End round"),
            el("button", { onclick: () => hostAction("skip_question", {}, "Throw away this question and its trades, and restart the round with a new question?") }, "Skip question")),
          endGame,
        ];
      case "results":
        return [
          el("button", { class: "primary block", onclick: () => hostAction("next") }, lastRound ? "Show final results" : "Next round now"),
          pause,
          endGame,
        ];
      case "finished":
        return el("button", { class: "gold block", onclick: () => hostAction("play_again") }, "Play again (same players)");
    }
    return [];
  });
  setText($("#host-info"), `${s.host.questions_left} questions left in the bank. ` +
    (s.host_type === "passive" ? "You're a passive host." : "You're a playing host."));

  // Passive host sees the answer during the round.
  const answer = $("#host-answer");
  answer.hidden = s.host.answer === null;
  if (s.host.answer !== null) {
    renderInto(answer, `${s.host.answer}|${s.host.source}`, () => [
      el("div", { class: "muted small" }, "Answer (only you see this)"),
      el("div", { class: "big-number gold" }, fmtAnswer(s.host.answer)),
      s.host.source ? el("div", { class: "small muted" }, s.host.source) : null,
    ]);
  }

  // Settings, before the game.
  const settingsForm = $("#settings-form");
  const editable = s.phase === "lobby" || s.phase === "finished";
  if (settingsForm.hidden && editable) fillSettings(s.settings);
  settingsForm.hidden = !editable;

  // Custom questions, passive host only.
  const questions = s.host.custom_questions;
  $("#question-form").hidden = questions === null;
  if (questions !== null) {
    renderInto($("#q-list"), JSON.stringify(questions), () =>
      questions.length === 0
        ? el("li", { class: "muted small" }, "No custom questions yet. Random questions from the bank will be used.")
        : questions.map((q, i) => el("li", {},
            el("span", {}, el("strong", {}, `${i + 1}. `), q.text, el("br"),
              el("span", { class: "gold mono" }, fmtAnswer(q.answer)),
              q.source ? el("span", { class: "muted small" }, ` · ${q.source}`) : null),
            el("button", { class: "small danger", type: "button",
              onclick: () => conn.send({ type: "host", action: "remove_question", id: q.id }) }, "Remove"))));
  }

  // Players, with a remove button.
  renderInto($("#host-players"), JSON.stringify(s.players), () =>
    s.players.map((p) => el("li", {},
      el("span", {}, el("span", { class: `dot ${p.connected ? "on" : "off"}` }), p.name,
        p.is_host ? el("span", { class: "muted small" }, p.plays ? " (host)" : " (passive host)") : null),
      p.is_host ? null : el("button", { class: "small danger",
        onclick: () => hostAction("remove_player", { player_id: p.id }, `Remove ${p.name} from the game?`) }, "Remove"))));
}

function fillSettings(settings) {
  $("#s-rounds").value = settings.num_rounds;
  $("#s-round").value = settings.round_seconds;
  $("#s-hint").value = settings.hint_seconds;
  $("#s-break").value = settings.break_seconds;
}

// --------------------------------------------------------------- actions

$("#buy-btn").addEventListener("click", () => {
  const price = state?.round?.me?.buy_price;
  if (price !== null && price !== undefined) conn.send({ type: "buy", price });
});

$("#sell-btn").addEventListener("click", () => {
  const price = state?.round?.me?.sell_price;
  if (price !== null && price !== undefined) conn.send({ type: "sell", price });
});

$("#quote-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const bid = $("#bid-input").value.trim();
  const ask = $("#ask-input").value.trim();
  if (!bid && !ask) { toast("Type a bid and/or an ask first.", "error"); return; }
  const reply = await conn.send({ type: "quote", bid: bid || null, ask: ask || null });
  if (reply.ok) {
    $("#bid-input").value = "";
    $("#ask-input").value = "";
    document.activeElement?.blur?.();
  }
});

$("#pull-bid").addEventListener("click", () => conn.send({ type: "pull", side: "bid" }));
$("#pull-ask").addEventListener("click", () => conn.send({ type: "pull", side: "ask" }));
$("#pull-all").addEventListener("click", () => conn.send({ type: "pull" }));

$("#settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const reply = await conn.send({ type: "host", action: "settings", settings: {
    num_rounds: $("#s-rounds").value,
    round_seconds: $("#s-round").value,
    hint_seconds: $("#s-hint").value,
    break_seconds: $("#s-break").value,
  } });
  if (reply.ok) toast("Settings saved.", "good");
});

$("#question-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const reply = await conn.send({
    type: "host", action: "add_question",
    text: $("#q-text").value, answer: $("#q-answer").value.trim(), source: $("#q-source").value,
  });
  if (reply.ok) {
    $("#q-text").value = "";
    $("#q-answer").value = "";
    $("#q-source").value = "";
    toast("Question added.", "good");
  }
});

// ----------------------------------------------------------------- clock

function tick() {
  if (!state) return;
  const timer = $("#timer");
  let left = null;
  if (state.phase === "round") left = roundTimer.left;
  else if (state.phase === "results") left = breakTimer.left;
  setText(timer, left === null ? "" : fmtTime(left));
  timer.classList.toggle("low", state.phase === "round" && left !== null && left <= 10);

  if (state.phase === "round" && state.round && !state.round.hint) {
    const hintLeft = hintTimer.left;
    setText($("#hint"), hintLeft === null ? "" : `Hint in ${fmtTime(hintLeft)}: is the answer inside the market?`);
  }
  if (state.phase === "results") {
    const lastRound = state.round_number >= state.num_rounds;
    setText($("#next-in"), state.paused ? "Paused" : `${lastRound ? "Final results" : "Next round"} in ${fmtTime(breakTimer.left)}`);
  }
}
setInterval(tick, 200);
