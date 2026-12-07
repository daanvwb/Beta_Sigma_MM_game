"""The central limit order book and matching engine.

Rules implemented here (see docs/RULES.md, "Trading"):

- Every quote and every trade is for exactly 1 unit.
- Each player has at most one bid and one ask. A new quote replaces the old
  one on the same side.
- A player can never cross or trade with their own quotes.
- Price-time priority: best price first, then earliest quote.
- Trades happen at the price of the resting quote.

The book is always kept in full (every player's quote), even though the first
version of the frontend only shows the best bid and ask. The deeper view is
then purely a frontend change.

Prices are ``decimal.Decimal`` rounded to 0.01, never floats, so comparisons
are exact (no 0.1 + 0.2 != 0.3 surprises). With at most ~30 players there are
at most ~30 quotes per side, so finding the best quote is a simple scan rather
than a heap or sorted structure.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum

PlayerId = str

TICK = Decimal("0.01")
MAX_PRICE = Decimal("1e12")


class Side(str, Enum):
    """The side of a quote. For an aggressive order: BID means buy, ASK means sell."""

    BID = "bid"
    ASK = "ask"

    @property
    def opposite(self) -> Side:
        return Side.ASK if self is Side.BID else Side.BID


class OrderRejected(Exception):
    """An order the book refuses. ``reason`` is a stable code for the frontend."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


class AmbiguousNumber(ValueError):
    pass


def normalize_number_text(text: str) -> str:
    """Accept a decimal comma, as typed on phones with a Belgian/European keypad.

    "101,5" becomes "101.5". "1,500" is rejected as ambiguous (1.5 or 1500?),
    as is anything with more than one comma or both a comma and a dot.
    """
    text = text.strip()
    if "," not in text:
        return text
    head, _, tail = text.partition(",")
    if "," in tail or "." in text or (len(tail) == 3 and tail.isdigit()):
        raise AmbiguousNumber(text)
    return f"{head}.{tail}"


def parse_price(value: object) -> Decimal:
    """Turn user input into a valid price, or raise ``OrderRejected``.

    Accepts strings, ints, floats and Decimals. A valid price is positive,
    finite, at most ``MAX_PRICE`` and has at most 2 decimal places.
    """
    if isinstance(value, bool):  # bool is a subclass of int; never a price
        raise OrderRejected("invalid_price", "Price must be a number.")
    try:
        # str() first so a float like 104.1 becomes Decimal("104.1"), not
        # Decimal("104.099999999999994315658113919198513031005859375").
        price = Decimal(normalize_number_text(str(value)))
    except AmbiguousNumber:
        raise OrderRejected("invalid_price", "Use a dot for decimals, without thousands separators.") from None
    except (InvalidOperation, ValueError):
        raise OrderRejected("invalid_price", "Price must be a number.") from None
    if not price.is_finite():
        raise OrderRejected("invalid_price", "Price must be a number.")
    if price <= 0:
        raise OrderRejected("invalid_price", "Price must be positive.")
    if price > MAX_PRICE:
        raise OrderRejected("invalid_price", "Price is too large.")
    if price != price.quantize(TICK):
        raise OrderRejected("invalid_price", "Price can have at most 2 decimals.")
    return price.quantize(TICK)


def _crosses(side: Side, price: Decimal, resting_price: Decimal) -> bool:
    """Would an order on ``side`` at ``price`` trade with a resting quote at ``resting_price``?"""
    return price >= resting_price if side is Side.BID else price <= resting_price


@dataclass(frozen=True)
class Order:
    """A resting quote for 1 unit."""

    seq: int  # global sequence number: unique id and time priority
    player_id: PlayerId
    side: Side
    price: Decimal
    time: float


@dataclass(frozen=True)
class Trade:
    """One unit changing hands."""

    seq: int
    buyer_id: PlayerId
    seller_id: PlayerId
    price: Decimal
    aggressor_id: PlayerId  # the player whose order caused the trade
    time: float


@dataclass(frozen=True)
class PlaceResult:
    """Outcome of placing a quote: it either traded immediately or now rests in the book."""

    trade: Trade | None
    resting: Order | None


class OrderBook:
    """The order book for one round."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._seq = itertools.count(1)
        self._orders: dict[Side, dict[PlayerId, Order]] = {Side.BID: {}, Side.ASK: {}}
        self.trades: list[Trade] = []

    # ----------------------------------------------------------------- reading

    def order_of(self, player_id: PlayerId, side: Side) -> Order | None:
        """The player's current quote on ``side``, if any."""
        return self._orders[side].get(player_id)

    def orders(self, side: Side) -> list[Order]:
        """All quotes on ``side``, best first (price-time priority)."""
        if side is Side.BID:
            key = lambda o: (-o.price, o.seq)  # noqa: E731
        else:
            key = lambda o: (o.price, o.seq)  # noqa: E731
        return sorted(self._orders[side].values(), key=key)

    def best(self, side: Side, exclude_player: PlayerId | None = None) -> Order | None:
        """The best quote on ``side``, optionally ignoring one player's own quote."""
        for order in self.orders(side):
            if order.player_id != exclude_player:
                return order
        return None

    @property
    def best_bid(self) -> Order | None:
        return self.best(Side.BID)

    @property
    def best_ask(self) -> Order | None:
        return self.best(Side.ASK)

    # ----------------------------------------------------------------- actions

    def place(self, player_id: PlayerId, side: Side, price: object) -> PlaceResult:
        """Post a bid or ask for 1 unit, replacing the player's quote on that side.

        If it crosses another player's quote, it trades immediately at that
        quote's price and doesn't rest. Raises ``OrderRejected`` if the price
        is invalid or would cross the player's own quote on the other side.
        In that case the book is left unchanged.
        """
        price = parse_price(price)
        own_opposite = self.order_of(player_id, side.opposite)
        if own_opposite is not None and _crosses(side, price, own_opposite.price):
            word = "below your ask" if side is Side.BID else "above your bid"
            raise OrderRejected("self_cross", f"Your {side.value} must be {word}.")

        self._orders[side].pop(player_id, None)  # replace the old quote

        match = self.best(side.opposite, exclude_player=player_id)
        if match is not None and _crosses(side, price, match.price):
            return PlaceResult(trade=self._execute(player_id, match), resting=None)

        order = Order(next(self._seq), player_id, side, price, self._clock())
        self._orders[side][player_id] = order
        return PlaceResult(trade=None, resting=order)

    def take(self, player_id: PlayerId, side: Side, limit: object | None = None) -> Trade:
        """Trade 1 unit immediately against the best quote of another player.

        ``side`` is BID to buy (lift the best ask) or ASK to sell (hit the best
        bid). ``limit`` is the price the player saw: if the best price is now
        worse than that, the order is rejected with ``price_moved``. The
        player's own resting quotes are not touched.
        """
        limit_price = None if limit is None else parse_price(limit)
        match = self.best(side.opposite, exclude_player=player_id)
        if match is None:
            other = "asks" if side is Side.BID else "bids"
            raise OrderRejected("no_liquidity", f"There are no {other} to trade with.")
        if limit_price is not None and not _crosses(side, limit_price, match.price):
            raise OrderRejected("price_moved", "The market moved. Check the new price.")
        return self._execute(player_id, match)

    def buy(self, player_id: PlayerId, max_price: object | None = None) -> Trade:
        return self.take(player_id, Side.BID, max_price)

    def sell(self, player_id: PlayerId, min_price: object | None = None) -> Trade:
        return self.take(player_id, Side.ASK, min_price)

    def cancel(self, player_id: PlayerId, side: Side | None = None) -> list[Order]:
        """Pull the player's quote on ``side``, or both if ``side`` is None."""
        sides = [Side.BID, Side.ASK] if side is None else [side]
        pulled = [self._orders[s].pop(player_id) for s in sides if player_id in self._orders[s]]
        return pulled

    def clear(self) -> list[Order]:
        """Cancel every quote, e.g. when the market closes. Trades are kept."""
        pulled = [o for s in Side for o in self._orders[s].values()]
        for s in Side:
            self._orders[s].clear()
        return pulled

    # ---------------------------------------------------------------- internal

    def _execute(self, aggressor_id: PlayerId, resting: Order) -> Trade:
        del self._orders[resting.side][resting.player_id]
        if resting.side is Side.ASK:  # aggressor buys from the resting ask
            buyer, seller = aggressor_id, resting.player_id
        else:  # aggressor sells into the resting bid
            buyer, seller = resting.player_id, aggressor_id
        trade = Trade(next(self._seq), buyer, seller, resting.price, aggressor_id, self._clock())
        self.trades.append(trade)
        return trade
