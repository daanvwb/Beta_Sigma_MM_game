// Host screen: QR code + join link, players (kick), start/next round,
// projector view of the live round, results, and (passive host) the
// custom question queue. Answers stay hidden unless the host reveals them.

import { renderBook, renderTape } from "./book.js";
import { MarketChart } from "./chart.js";
import {
  answerText,
  hintText,
  renderLeaderboard,
  renderRoundHighlight,
  roundLabel,
  sourceText,
  winnerText,
} from "./results.js";
import { $, GameSocket, el, formatClock, questionText, storage, toast } from "./ws.js";

const code = decodeURIComponent(location.pathname.split("/").filter(Boolean).pop() || "").toUpperCase();
const hostToken = storage.hostToken(code);

let pendingQuestion = false;
const state = { me: null, lobby: null, round: null, book: null, hint: null, results: null, queue: null };

const socket = new GameSocket(code, { onMessage: handle, onStatus: showStatus });
const chart = new MarketChart($("#market-chart"), { height: 320 });

$("#lobby-code").textContent = code;
document.title = `Host ${code} · Beta Sigma MM`;

if (!hostToken) {
  showMessage(
    "This device isn't the host",
    `Only the device that created lobby ${code} can open its host screen. Players join at /j/${code}.`,
  );
} else {
  socket.connect({ host_token: hostToken, token: storage.token(code) || undefined });
  loadJoinInfo();
}

async function loadJoinInfo() {
  $("#join-code").textContent = code;
  $("#qr").src = `/qr/${encodeURIComponent(code)}.svg`;
  try {
    const response = await fetch(`/api/lobbies/${encodeURIComponent(code)}`);
    if (response.ok) {
      const info = await response.json();
      $("#join-url").textContent = info.join_url.replace(/^https?:\/\//, "");
    }
  } catch {
    // The join code is still shown; the URL is a convenience.
  }
}

// ---------------------------------------------------------------- messages

function handle(msg) {
  switch (msg.type) {
    case "welcome":
      if (!msg.is_host) {
        socket.stop();
        showMessage("Not the host", "This device's host key isn't valid for this lobby.");
        return;
      }
      state.me = msg;
      break;
    case "lobby":
      state.lobby = msg;
      if (msg.state === "waiting") {
        // Before the first round, or after a new game was started.
        state.results = null;
        state.round = null;
        state.hint = null;
        state.book = null;
        chart.reset();
      }
      break;
    case "round":
      if (!state.round || state.round.round_no !== msg.round_no) {
        state.hint = null;
        state.book = null;
        hideAnswer();
      }
      state.round = msg;
      state.results = null;
      chart.setRound(msg);
      chart.setAnswer(null);
      break;
    case "history":
      chart.setHistory(msg);
      break;
    case "book":
      state.book = msg;
      chart.addBook(msg);
      break;
    case "hint":
      state.hint = msg;
      chart.setHint(msg);
      break;
    case "results":
      state.results = msg;
      if (msg.round_no === chart.roundNo) chart.setAnswer(msg.answer);
      break;
    case "queue":
      // Clear the form only once the server has accepted the new question.
      if (pendingQuestion && msg.questions.length > (state.queue?.questions.length ?? 0)) {
        pendingQuestion = false;
        for (const id of ["#q-text", "#q-unit", "#q-answer"]) $(id).value = "";
        $("#q-text").focus();
      }
      state.queue = msg;
      break;
    case "skipped":
      toast(`Question skipped. The answer was ${answerText(msg)}.`, "info");
      return;
    case "error":
      if (msg.fatal) {
        socket.stop();
        showMessage("Lobby not found", `Lobby ${code} doesn't exist any more. The server may have restarted.`);
        return;
      }
      if (!socket.welcomed) {
        socket.stop();
        showMessage("Can't open the host screen", msg.message);
        return;
      }
      pendingQuestion = false;
      toast(msg.message);
      return;
    default:
      return;
  }
  render();
}

// ---------------------------------------------------------------- rendering

function showMessage(title, text) {
  $("#message-title").textContent = title;
  $("#message-text").textContent = text;
  $("#host-main").hidden = true;
  $("#screen-message").hidden = false;
}

function showStatus(status) {
  const node = $("#status");
  node.className = `status ${status}`;
  node.textContent = { online: "", connecting: "Connecting…", offline: "Reconnecting…", closed: "" }[status] ?? "";
}

function render() {
  if (!state.me || !state.lobby) return;
  $("#host-main").hidden = false;
  const passive = state.lobby.host_type === "passive";
  $("#host-type").textContent = passive ? "passive host" : "playing host";
  $("#play-link").hidden = passive;
  $("#play-link").href = `/j/${encodeURIComponent(code)}`;

  const inRound =
    state.lobby.state === "round" && state.round && state.round.round_no === state.lobby.round_no;
  const showResults = state.lobby.state === "results" && state.results;

  $("#view-round").hidden = !inRound;
  $("#view-results").hidden = !showResults || inRound;
  $("#view-lobby").hidden = inRound || showResults;
  // During a round the QR code shrinks into a corner so late joiners can still scan it.
  $("#join-panel").classList.toggle("compact", Boolean(inRound || showResults));

  if (inRound) renderRound();
  else if (showResults) renderResults();
  else renderLobby();

  // One chart, shown under the live round or the results.
  const chartBox = $("#market-chart");
  const slot = inRound ? $("#round-chart-slot") : showResults ? $("#results-chart-slot") : null;
  const hasChart = Boolean(slot) && chart.roundNo === (inRound ? state.round.round_no : state.results.round_no);
  chartBox.hidden = !hasChart;
  if (hasChart) {
    if (chartBox.parentElement !== slot) slot.append(chartBox);
    chart.setNow(inRound ? socket.serverNow() : chart.endsAt);
    chart.render();
  }

  $("#players-section").hidden = inRound;
  if (!inRound) renderPlayers();

  $("#queue-panel").hidden = !passive;
  if (passive && state.queue) renderQueue();
}

function renderLobby() {
  const players = state.lobby.players;
  $("#lobby-title").textContent = players.length ? "Scan to join" : "Scan the QR code to join";
  $("#start-round").disabled = players.length === 0;
  const total = state.lobby.total_rounds;
  $("#game-length").textContent = total
    ? `${total} round${total === 1 ? "" : "s"} · lowest total points wins`
    : "Unlimited rounds · lowest total points wins";
  $("#start-hint").textContent = players.length ? "" : "Waiting for the first player…";
}

function renderPlayers() {
  const players = state.lobby.players;
  $("#player-count").textContent = `(${players.length})`;
  $("#players").replaceChildren(...players.map(playerItem));
}

function playerItem(p) {
  const canKick = !p.is_host;
  return el(
    "li",
    { class: p.connected ? "" : "away" },
    el("span", { class: "dot", "aria-hidden": "true" }),
    el("span", { class: "name", text: p.name }),
    p.is_host ? el("span", { class: "badge", text: "host" }) : null,
    !p.participant && state.lobby.state === "round" ? el("span", { class: "badge", text: "watching" }) : null,
    canKick
      ? el("button", {
          type: "button",
          class: "kick",
          title: `Remove ${p.name}`,
          "aria-label": `Remove ${p.name}`,
          text: "✕",
          onclick: () => {
            if (confirm(`Remove ${p.name} from the lobby?`)) socket.send({ type: "kick", player_id: p.id });
          },
        })
      : null,
  );
}

function renderRound() {
  const round = state.round;
  $("#round-no").textContent = roundLabel(round.round_no, round.total_rounds);
  $("#question").textContent = questionText(round.question);

  const hint = $("#hint");
  if (state.hint && state.hint.round_no === round.round_no) {
    hint.className = `hint ${state.hint.hint}`;
    hint.textContent = hintText(state.hint);
  } else {
    hint.className = "hint pending";
  }

  // A passive host is sent the answer; keep it hidden unless deliberately revealed.
  $("#answer-box").hidden = !round.answer;
  $("#round-answer").textContent = round.answer
    ? `Answer: ${round.question.unit ? `${round.answer} ${round.question.unit}` : round.answer}`
    : "";

  renderBook($("#book"), state.book);
  renderTape($("#tape"), state.book?.tape);
  $("#trade-count").textContent = state.book ? `(${state.book.trade_count})` : "";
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
  $("#results-question").textContent = questionText(r.question);
  $("#results-answer").textContent = answerText(r);
  $("#results-source").textContent = sourceText(r);
  renderLeaderboard($("#leaderboard"), r, state.me.player_id);
  renderRoundHighlight($("#round-highlight"), r);
}

function renderQueue() {
  const q = state.queue;
  const show = $("#show-answers").checked;
  $("#queue-count").textContent = `(${q.questions.length})`;
  $("#bank-remaining").textContent = String(q.bank_remaining);
  $("#queue").replaceChildren(
    ...q.questions.map((item) =>
      el(
        "li",
        {},
        el("span", { class: "q-text", text: questionText(item) }),
        el("span", { class: "q-answer", text: show ? `= ${item.answer}` : "= ••••" }),
        el("button", {
          type: "button",
          class: "kick",
          title: "Remove question",
          "aria-label": "Remove question",
          text: "✕",
          onclick: () => socket.send({ type: "remove_question", id: item.id }),
        }),
      ),
    ),
  );
  if (!q.questions.length) {
    $("#queue").replaceChildren(el("li", { class: "muted", text: "No custom questions: random ones will be used." }));
  }
}

function hideAnswer() {
  $("#round-answer").hidden = true;
  $("#reveal-answer").textContent = "Show answer (host only)";
}

// ---------------------------------------------------------------- timer

function tick() {
  const round = state.round;
  if (!round || state.lobby?.state !== "round") return;
  const now = socket.serverNow();
  const left = round.ends_at - now;
  $("#timer").textContent = formatClock(left);
  if (!$("#market-chart").hidden) {
    chart.setNow(now);
    chart.render();
  }
  $("#timer").classList.toggle("urgent", left <= 15);
  if (!state.hint || state.hint.round_no !== round.round_no) {
    const toHint = round.hint_at - now;
    $("#hint").textContent = toHint > 0 ? `Hint in ${formatClock(toHint)}` : "Hint coming…";
  }
}
setInterval(tick, 250);

// ---------------------------------------------------------------- actions

$("#new-game").addEventListener("click", () => {
  if (confirm("Start a new game? The leaderboard goes back to zero; players stay.")) {
    socket.send({ type: "new_game" });
  }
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

$("#reveal-answer").addEventListener("click", () => {
  const node = $("#round-answer");
  node.hidden = !node.hidden;
  $("#reveal-answer").textContent = node.hidden ? "Show answer (host only)" : "Hide answer";
});

$("#show-answers").addEventListener("change", () => state.queue && renderQueue());

$("#queue-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("#q-text").value.trim();
  const unit = $("#q-unit").value.trim();
  const answer = $("#q-answer").value.trim().replace(",", ".");
  if (!text || !answer) return;
  pendingQuestion = socket.send({ type: "add_question", text, unit, answer });
  if (!pendingQuestion) toast("Not connected. Reconnecting…");
});
