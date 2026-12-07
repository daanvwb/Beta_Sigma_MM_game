// Leaderboard rendering, shared by the player and host screens.

import { el, pnlClass, signed } from "./ws.js";

/**
 * Fill a <tbody> with the leaderboard from a `results` message.
 * Columns: #, Player, Round P&L, Pts, Total pts, Total P&L.
 */
export function renderLeaderboard(tbody, results, myPlayerId = null) {
  tbody.replaceChildren(
    ...results.leaderboard.map((row) =>
      el(
        "tr",
        { class: row.player_id === myPlayerId ? "me" : "" },
        el("td", { text: String(row.standing) }),
        el("td", { text: row.name }),
        el("td", {
          class: `num ${row.missed ? "muted" : pnlClass(row.round_pnl)}`,
          text: row.missed ? "missed" : signed(row.round_pnl ?? "0"),
        }),
        el("td", { class: "num", text: row.round_points ?? "" }),
        el("td", { class: "num strong", text: String(row.total_points) }),
        el("td", { class: `num ${pnlClass(row.total_pnl)}`, text: signed(row.total_pnl) }),
      ),
    ),
  );
}

export function answerText(results) {
  return results.question.unit ? `${results.answer} ${results.question.unit}` : results.answer;
}

export function sourceText(results) {
  return [results.source, results.as_of && `as of ${results.as_of}`].filter(Boolean).join(", ");
}

export function hintText(hint) {
  const lo = hint.best_bid ?? "no bids";
  const hi = hint.best_ask ?? "no asks";
  return `Hint: the answer is ${hint.hint.toUpperCase()} the market (${lo} – ${hi} at 1:00)`;
}

/** "Round 3" or "Round 3 of 10". */
export function roundLabel(roundNo, totalRounds) {
  return totalRounds ? `Round ${roundNo} of ${totalRounds}` : `Round ${roundNo}`;
}

/** "Alice wins!" / "Alice and Bob share first place!" for a final results message. */
export function winnerText(results) {
  const winners = results.leaderboard.filter((row) => row.standing === 1).map((row) => row.name);
  if (winners.length === 0) return "";
  if (winners.length === 1) return `${winners[0]} wins!`;
  return `${winners.slice(0, -1).join(", ")} and ${winners[winners.length - 1]} share first place!`;
}

const toCents = (price) => Math.round(Number(price) * 100);
const fromCents = (cents) => {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const frac = abs % 100;
  return `${sign}${Math.floor(abs / 100)}${frac ? `.${String(frac).padStart(2, "0")}` : ""}`;
};

/** Round highlight: the biggest trade (best for the winner, worst for the loser). */
export function renderRoundHighlight(node, results) {
  const t = results.biggest_trade;
  if (!t) {
    node.replaceChildren(el("p", { class: "muted", text: "No trades this round." }));
    return;
  }
  const count = results.trade_count === 1 ? "the only trade" : `${results.trade_count} trades`;
  if (!t.winner) {
    node.replaceChildren(
      el("p", { text: `${t.buyer} bought from ${t.seller} at ${t.price}, exactly the answer: nobody won or lost (${count}).` }),
    );
    return;
  }
  const winner = t.winner === "buyer" ? t.buyer : t.seller;
  const loser = t.winner === "buyer" ? t.seller : t.buyer;
  const winnerVerb = t.winner === "buyer" ? "bought" : "sold";
  const loserVerb = t.winner === "buyer" ? "sold" : "bought";
  node.replaceChildren(
    el("p", { class: "highlight-title", text: `Biggest trade of the round (out of ${count})` }),
    el(
      "div",
      { class: "highlight-row best" },
      el("span", { class: "tag", text: "Best" }),
      el("span", { text: `${winner} ${winnerVerb} at ${t.price}` }),
      el("strong", { class: "pos", text: signed(t.profit) }),
    ),
    el(
      "div",
      { class: "highlight-row worst" },
      el("span", { class: "tag", text: "Worst" }),
      el("span", { text: `${loser} ${loserVerb} at ${t.price}` }),
      el("strong", { class: "neg", text: signed(`-${t.profit}`) }),
    ),
  );
}

/** A player's own best and worst trade of the round, from their `you` trades. */
export function renderMyTrades(node, trades, answer) {
  if (!trades || trades.length === 0) {
    node.replaceChildren(el("p", { class: "muted", text: "You didn't trade this round." }));
    return;
  }
  const a = toCents(answer);
  const scored = trades.map((t) => ({
    ...t,
    pnl: t.side === "buy" ? a - toCents(t.price) : toCents(t.price) - a,
  }));
  const best = scored.reduce((x, y) => (y.pnl > x.pnl ? y : x));
  const worst = scored.reduce((x, y) => (y.pnl < x.pnl ? y : x));
  const row = (label, t) =>
    el(
      "div",
      { class: "highlight-row" },
      el("span", { class: "tag", text: label }),
      el("span", { text: `${t.side === "buy" ? "Bought" : "Sold"} at ${t.price}` }),
      el("strong", { class: pnlClass(fromCents(t.pnl)), text: signed(fromCents(t.pnl)) }),
    );
  const title = `Your trades (${trades.length})`;
  node.replaceChildren(
    el("p", { class: "highlight-title", text: title }),
    ...(trades.length === 1 ? [row("Only", best)] : [row("Best", best), row("Worst", worst)]),
  );
}
