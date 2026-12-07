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
