"""Hint, settlement, ranking and the running leaderboard. Pure logic, no I/O.

All money values are integer cents. The true value of a question is also in
cents (question answers have at most 2 decimal places in the traded unit).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from app.orderbook import Trade


class Hint(StrEnum):
    INSIDE = "inside"
    OUTSIDE = "outside"


def compute_hint(best_bid: int | None, best_ask: int | None, true_value: int) -> Hint:
    """Is the true value inside the market (best bid <= value <= best ask)?

    A missing side counts as unbounded, so an empty book is always "inside".
    """
    if best_bid is not None and true_value < best_bid:
        return Hint.OUTSIDE
    if best_ask is not None and true_value > best_ask:
        return Hint.OUTSIDE
    return Hint.INSIDE


def positions(trades: Iterable[Trade]) -> dict[str, int]:
    """Net position per player: +1 per unit bought, -1 per unit sold."""
    pos: dict[str, int] = {}
    for t in trades:
        pos[t.buyer_id] = pos.get(t.buyer_id, 0) + 1
        pos[t.seller_id] = pos.get(t.seller_id, 0) - 1
    return pos


def settle(trades: Iterable[Trade], true_value: int) -> dict[str, int]:
    """P&L per player who traded: bought at p earns (v - p), sold at p earns (p - v)."""
    pnl: dict[str, int] = {}
    for t in trades:
        pnl[t.buyer_id] = pnl.get(t.buyer_id, 0) + (true_value - t.price)
        pnl[t.seller_id] = pnl.get(t.seller_id, 0) + (t.price - true_value)
    return pnl


def rank(scores: dict[str, int]) -> dict[str, int]:
    """Competition ranking, highest score first; ties share the better rank (1, 2, 2, 4)."""
    ordered = sorted(scores.items(), key=lambda kv: -kv[1])
    ranks: dict[str, int] = {}
    prev_score: int | None = None
    prev_rank = 0
    for i, (player_id, score) in enumerate(ordered, start=1):
        if score != prev_score:
            prev_rank, prev_score = i, score
        ranks[player_id] = prev_rank
    return ranks


@dataclass(frozen=True, slots=True)
class RoundScore:
    player_id: str
    pnl: int  # cents
    position: int
    rank: int
    points: int  # points earned this round (== rank)


def score_round(
    participants: Sequence[str], trades: Sequence[Trade], true_value: int
) -> list[RoundScore]:
    """Score one round for everyone who took part, ordered by rank.

    Every participant is ranked, including those who never traded (P&L 0).
    """
    pnl = settle(trades, true_value)
    pos = positions(trades)
    scores = {p: pnl.get(p, 0) for p in participants}
    ranks = rank(scores)
    rows = [RoundScore(p, scores[p], pos.get(p, 0), ranks[p], ranks[p]) for p in participants]
    return sorted(rows, key=lambda r: (r.rank, r.player_id))


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    round_no: int
    pnl: int
    position: int
    rank: int
    points: int


@dataclass(frozen=True, slots=True)
class LeaderboardRow:
    player_id: str
    standing: int  # overall position on the leaderboard (fewest points first)
    total_points: int
    total_pnl: int  # cents, summed over all rounds
    rounds_played: int
    last_round: HistoryEntry | None  # this player's result in the latest round, if they played


@dataclass(slots=True)
class Leaderboard:
    """Running totals across every round played in a lobby."""

    history: dict[str, list[HistoryEntry]] = field(default_factory=dict)
    rounds_played: int = 0

    def record(self, round_scores: Sequence[RoundScore]) -> int:
        """Add one round's results. Returns the round number."""
        self.rounds_played += 1
        for s in round_scores:
            self.history.setdefault(s.player_id, []).append(
                HistoryEntry(self.rounds_played, s.pnl, s.position, s.rank, s.points)
            )
        return self.rounds_played

    def rows(self) -> list[LeaderboardRow]:
        """Leaderboard ordered by fewest total points; ties broken by higher total P&L."""
        totals = {
            p: (sum(e.points for e in h), sum(e.pnl for e in h)) for p, h in self.history.items()
        }
        ordered = sorted(totals, key=lambda p: (totals[p][0], -totals[p][1], p))
        rows: list[LeaderboardRow] = []
        prev_key: tuple[int, int] | None = None
        standing = 0
        for i, p in enumerate(ordered, start=1):
            if totals[p] != prev_key:
                standing, prev_key = i, totals[p]
            hist = self.history[p]
            last = hist[-1] if hist[-1].round_no == self.rounds_played else None
            rows.append(LeaderboardRow(p, standing, totals[p][0], totals[p][1], len(hist), last))
        return rows
