"""Settlement, P&L, ranking, the hint and the round awards.

See docs/RULES.md, sections "Settlement and P&L", "Scoring and leaderboard"
and "The hint". Everything here is a pure function of the trades, the quotes
and the true value.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from mmgame.orderbook import PlayerId, Trade


def to_decimal(value: object) -> Decimal:
    """Convert a true value (int, float, str or Decimal) to Decimal exactly as written."""
    return value if isinstance(value, Decimal) else Decimal(str(value))


def positions(trades: Iterable[Trade]) -> Counter[PlayerId]:
    """Net position per player: units bought minus units sold."""
    pos: Counter[PlayerId] = Counter()
    for t in trades:
        pos[t.buyer_id] += 1
        pos[t.seller_id] -= 1
    return pos


def settle(trades: Iterable[Trade], truth: object, players: Iterable[PlayerId] = ()) -> dict[PlayerId, Decimal]:
    """P&L per player once the true value is known.

    A unit bought at p earns truth - p, a unit sold at p earns p - truth.
    Every id in ``players`` gets an entry, with P&L 0 if they didn't trade.
    """
    truth = to_decimal(truth)
    pnl: dict[PlayerId, Decimal] = {p: Decimal(0) for p in players}
    for t in trades:
        pnl[t.buyer_id] = pnl.get(t.buyer_id, Decimal(0)) + (truth - t.price)
        pnl[t.seller_id] = pnl.get(t.seller_id, Decimal(0)) + (t.price - truth)
    return pnl


def rank_points(pnl: Mapping[PlayerId, Decimal]) -> dict[PlayerId, int]:
    """Points per player for one round: 1 for the highest P&L, 2 for the next, ...

    Ties share the better rank ("1224" ranking): P&Ls of 50, 20, 20, -10 give
    1, 2, 2, 4 points.
    """
    ordered = sorted(pnl.values(), reverse=True)
    # The rank of a value is 1 + the number of strictly better values, which is
    # the position of its first occurrence in the sorted list.
    first_index: dict[Decimal, int] = {}
    for i, value in enumerate(ordered):
        first_index.setdefault(value, i)
    return {player: first_index[value] + 1 for player, value in pnl.items()}


class Hint(str, Enum):
    INSIDE = "inside"
    OUTSIDE = "outside"


def hint(best_bid: Decimal | None, best_ask: Decimal | None, truth: object) -> Hint | None:
    """Is the true value inside the market (best bid <= truth <= best ask)?

    A missing side counts as unbounded. With no bids and no asks there's no
    hint, so this returns None.
    """
    if best_bid is None and best_ask is None:
        return None
    truth = to_decimal(truth)
    above_bid = best_bid is None or truth >= best_bid
    below_ask = best_ask is None or truth <= best_ask
    return Hint.INSIDE if above_bid and below_ask else Hint.OUTSIDE


@dataclass(frozen=True)
class Awards:
    """Fun round awards. They don't affect points."""

    best_trade: Trade | None  # the trade with the biggest profit for one side
    best_trade_winner: PlayerId | None
    best_trade_profit: Decimal
    busiest_traders: list[PlayerId]  # everyone tied for the most trades
    busiest_count: int


def awards(trades: Iterable[Trade], truth: object) -> Awards:
    trades = list(trades)
    truth = to_decimal(truth)

    best_trade, winner, profit = None, None, Decimal(0)
    for t in trades:  # first trade wins a tie, so it's deterministic
        edge = abs(truth - t.price)
        if edge > profit:
            best_trade, profit = t, edge
            winner = t.buyer_id if truth > t.price else t.seller_id

    counts: Counter[PlayerId] = Counter()
    for t in trades:
        counts[t.buyer_id] += 1
        counts[t.seller_id] += 1
    most = max(counts.values(), default=0)
    busiest = sorted(p for p, c in counts.items() if c == most) if most else []

    return Awards(best_trade, winner, profit, busiest, most)
