// Player screen: join -> wait -> trade -> results, driven by server messages.

import { renderTape } from "./book.js";
import {
  answerText,
  hintText,
  renderLeaderboard,
  renderMyTrades,
  renderRoundHighlight,
  roundLabel,
  sourceText,
  winnerText,
} from "./results.js";
import {
  $,
  GameSocket,
  el,
  formatClock,
  pnlClass,
  questionText,
  signed,
  storage,
  toast,
} from "./ws.js";

const code = decodeURIComponent(location.pathname.split("/").filter(Boolean).pop() || "").toUpperCase();

const state = {
  me: null, // {player_id, name, is_host}
  lobby: null,
  round: null,
  book: null,
  hint: null,
  you: null,
  results: null,
};

const socket = new GameSocket(code, { onMessage: handle, onStatus: showStatus });

// ---------------------------------------------------------------- start-up

$("#lobby-code").textContent = code;
document.title = `${code} · Beta Sigma MM`;

const savedToken = storage.token(code);
const hostToken = storage.hostToken(code);
if (savedToken || hostToken) {
  socket.connect({ token: savedToken || undefined, host_token: hostToken || undefined });
} else {
  showJoin();
}

$("#join-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const name = $("#name").value.trim();
  if (!name) return;
  storage.setName(name);
  $("#join-error").textContent = "";
  socket.connect({ name, host_token: hostToken || undefined });
});

// ---------------------------------------------------------------- messages

function handle(msg) {
  switch (msg.type) {
    case "welcome":
      state.me = msg;
      if (msg.token) storage.setToken(code, msg.token);
      break;
    case "lobby":
      state.lobby = msg;
      if (msg.state === "waiting") {
        // Before the first round, or after the host started a new game.
        state.results = null;
        state.round = null;
        state.hint = null;
        state.book = null;
      }
      break;
    case "round":
      if (!state.round || state.round.round_no !== msg.round_no) {
        state.hint = null;
        state.book = null;
        clearOrderInputs();
      }
      state.round = msg;
      state.results = null;
      break;
    case "book":
      state.book = msg;
      break;
    case "hint":
      state.hint = msg;
      break;
    case "you":
      state.you = msg;
      break;
    case "results":
      state.results = msg;
      break;
    case "kicked":
      storage.clearToken(code);
      showMessage("Removed from the lobby", msg.message);
      return;
    case "skipped":
      toast(`Question skipped. The answer was ${answerText(msg)}.`, "info");
      return;
    case "error":
      onError(msg);
      return;
    default:
      return;
  }
  render();
}

function onError(msg) {
  if (msg.fatal) {
    storage.clearToken(code);
    showMessage("Lobby not found", `There is no lobby with code ${code}. Check the code or scan the QR code again.`);
    return;
  }
  if (!socket.welcomed) {
    // The join was refused (host's name, lobby full, stale token after a restart, ...).
    socket.stop();
    storage.clearToken(code);
    showJoin(msg.message === "Pick a username." ? "" : msg.message);
    return;
  }
  toast(msg.message);
}

// ---------------------------------------------------------------- rendering

function show(id) {
  for (const screen of document.querySelectorAll(".screen")) screen.hidden = screen.id !== id;
}

function showJoin(error = "") {
  show("screen-join");
  const input = $("#name");
  if (!input.value) input.value = storage.name();
  $("#join-error").textContent = error;
  input.focus();
}

function showMessage(title, text) {
  socket.stop();
  $("#message-title").textContent = title;
  $("#message-text").textContent = text;
  show("screen-message");
}

function showStatus(status) {
  const node = $("#status");
  node.className = `status ${status}`;
  node.textContent = { online: "", connecting: "Connecting…", offline: "Reconnecting…", closed: "" }[status] ?? "";
}

function render() {
  if (!state.me || !state.lobby) return;
  const isHost = state.me.is_host;
  for (const node of document.querySelectorAll(".host-controls")) node.hidden = !isHost;
  for (const link of document.querySelectorAll(".host-link")) link.href = `/host/${encodeURIComponent(code)}`;

  if (state.results && state.lobby.state === "results") {
    renderResults();
    show("screen-results");
  } else if (state.round && state.lobby.state === "round" && state.round.round_no === state.lobby.round_no) {
    renderGame();
    show("screen-game");
  } else {
    renderWait();
    show("screen-wait");
  }
}

function renderWait() {
  const players = state.lobby.players;
  $("#player-count").textContent = `(${players.length})`;
  $("#players").replaceChildren(
    ...players.map((p) =>
      el(
        "li",
        { class: `${p.connected ? "" : "away"}${p.id === state.me.player_id ? " me" : ""}` },
        el("span", { class: "dot", "aria-hidden": "true" }),
        el("span", { text: p.name }),
        p.is_host ? el("span", { class: "badge", text: "host" }) : null,
        p.id === state.me.player_id ? el("span", { class: "badge", text: "you" }) : null,
      ),
    ),
  );
  const total = state.lobby.total_rounds;
  const length = total ? ` This game has ${total} round${total === 1 ? "" : "s"}.` : "";
  $("#wait-text").textContent =
    (state.me.is_host ? "Start the first round when everyone has joined." : "Waiting for the host to start the game…") + length;
}

function renderGame() {
  const round = state.round;
  const you = state.you || {};
  const participant = round.participant && you.participant !== false;

  $("#round-no").textContent = roundLabel(round.round_no, round.total_rounds);
  $("#question").textContent = questionText(round.question);
  $("#spectating").hidden = participant;
  $("#order-panel").classList.toggle("disabled", !participant);
  for (const input of document.querySelectorAll("#order-panel input, #order-panel button")) {
    input.disabled = !participant;
  }

  const hint = $("#hint");
  if (state.hint && state.hint.round_no === round.round_no) {
    hint.className = `hint ${state.hint.hint}`;
    hint.textContent = hintText(state.hint);
  } else {
    hint.className = "hint pending";
  }

  // No order book on phones: it jumps around as orders come and go. The
  // Buy/Sell buttons below show the best prices instead.
  const mine = { bid: you.bid ?? null, ask: you.ask ?? null };
  renderTape($("#tape"), state.book?.tape);

  const bestBid = state.book?.best_bid;
  const bestAsk = state.book?.best_ask;
  $("#hit-bid-price").textContent = bestBid ? ` @ ${bestBid}` : "";
  $("#lift-ask-price").textContent = bestAsk ? ` @ ${bestAsk}` : "";
  $("#hit-bid").disabled = !participant || !bestBid || bestBid === mine.bid;
  $("#lift-ask").disabled = !participant || !bestAsk || bestAsk === mine.ask;

  $("#position").textContent = String(you.position ?? 0);
  $("#position").className = you.position > 0 ? "pos" : you.position < 0 ? "neg" : "";
  $("#my-bid").textContent = mine.bid ?? "–";
  $("#my-ask").textContent = mine.ask ?? "–";
  $("#bid-form .cancel").hidden = !mine.bid;
  $("#ask-form .cancel").hidden = !mine.ask;

  const trades = you.trades || [];
  $("#my-trades").replaceChildren(
    ...(trades.length
      ? trades.slice().reverse().map((t) =>
          el("li", { class: t.side }, el("span", { text: t.side === "buy" ? "Bought" : "Sold" }), el("span", { text: t.price })),
        )
      : [el("li", { class: "muted", text: "None yet" })]),
  );
  tick();
}

function renderResults() {
  const r = state.results;
  $("#results-round").textContent = `${roundLabel(r.round_no, r.total_rounds)} results`;
  $("#final-banner").hidden = !r.final;
  $("#final-banner").textContent = r.final ? `Game over. ${winnerText(r)}` : "";
  $("#results-heading").textContent = r.final ? "Final standings" : "Leaderboard";
  $("#next-round").hidden = r.final;
  $("#new-game").hidden = !r.final;
  $("#next-text").textContent = r.final
    ? "Game over. The host can start a new game."
    : "Waiting for the host to start the next round…";
  $("#results-question").textContent = questionText(r.question);
  $("#results-answer").textContent = answerText(r);
  $("#results-source").textContent = sourceText(r);

  const myRow = r.rows.find((row) => row.player_id === state.me.player_id);
  const you = $("#you-result");
  if (myRow) {
    you.textContent = `You finished #${myRow.rank} with P&L ${signed(myRow.pnl)} (position ${myRow.position}) → ${myRow.points} pt${myRow.points === 1 ? "" : "s"}`;
    you.className = `you-result ${pnlClass(myRow.pnl)}`;
  } else {
    you.textContent = state.me.player_id ? "You didn't play this round, so it counts as last place." : "";
    you.className = "you-result";
  }

  renderLeaderboard($("#leaderboard"), r, state.me.player_id);
  renderRoundHighlight($("#round-highlight"), r);
  const myTrades = state.you && state.you.round_no === r.round_no ? state.you.trades : [];
  $("#my-highlight").hidden = !state.me.player_id || !myRow;
  if (state.me.player_id && myRow) renderMyTrades($("#my-highlight"), myTrades, r.answer);
  $("#next-text").hidden = state.me.is_host;
}

// ---------------------------------------------------------------- timer

function tick() {
  const round = state.round;
  if (!round || state.lobby?.state !== "round") return;
  const now = socket.serverNow();
  const left = round.ends_at - now;
  const timer = $("#timer");
  timer.textContent = formatClock(left);
  timer.classList.toggle("urgent", left <= 15);
  if (!state.hint || state.hint.round_no !== round.round_no) {
    const toHint = round.hint_at - now;
    $("#hint").textContent = toHint > 0 ? `Hint in ${formatClock(toHint)}` : "Hint coming…";
  }
}
setInterval(tick, 250);

// ---------------------------------------------------------------- actions

function sendOrder(side, price) {
  const value = String(price).trim().replace(",", ".");
  if (!value) return;
  if (!/^(\d+(\.\d{0,2})?|\.\d{1,2})$/.test(value) || Number(value) <= 0) {
    toast("Enter a positive price with at most 2 decimals.");
    return;
  }
  if (!socket.send({ type: "order", side, price: value })) toast("Not connected. Reconnecting…");
}

function clearOrderInputs() {
  $("#bid-price").value = "";
  $("#ask-price").value = "";
}

$("#bid-form").addEventListener("submit", (event) => {
  event.preventDefault();
  sendOrder("bid", $("#bid-price").value);
});
$("#ask-form").addEventListener("submit", (event) => {
  event.preventDefault();
  sendOrder("ask", $("#ask-price").value);
});
$("#lift-ask").addEventListener("click", () => state.book?.best_ask && sendOrder("bid", state.book.best_ask));
$("#hit-bid").addEventListener("click", () => state.book?.best_bid && sendOrder("ask", state.book.best_bid));
for (const button of document.querySelectorAll(".order-row .cancel")) {
  button.addEventListener("click", () => socket.send({ type: "cancel", side: button.dataset.side }));
}
$("#new-game").addEventListener("click", () => {
  if (confirm("Start a new game? The leaderboard goes back to zero.")) socket.send({ type: "new_game" });
});
for (const button of document.querySelectorAll(".skip-round")) {
  button.addEventListener("click", () => {
    if (confirm("Skip this question? Its trades are cancelled, nobody scores, and it doesn't count as a round.")) {
      socket.send({ type: "skip_round" });
    }
  });
}
for (const button of document.querySelectorAll(".start-round")) {
  button.addEventListener("click", () => socket.send({ type: "start_round" }));
}
