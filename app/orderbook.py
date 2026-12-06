"""Central limit order book for one round. Pure logic, no I/O.

Rules (see docs/RULES.md):
- Every order and trade is for exactly 1 unit.
- A player has at most one bid and one ask; a new order replaces the old one
  on the same side (and loses its time priority).
- Matching is price-time priority; a trade happens at the resting order's price.
- An order that would cross the player's own resting order on the other side
  is rejected (self-trade prevention), and the player's old order stays.

Prices are integer cents everywhere in here. Use `parse_price` to turn user
input into cents and `format_price` to turn cents back into a string.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum

# Upper bound on any price, in cents. Big enough for every question unit we use.
MAX_PRICE_CENTS = 1_000_000_000_00


class Side(StrEnum):
    BID = "bid"
    ASK = "ask"


class OrderError(ValueError):
    """An order was rejected. The message is safe to show to the player."""


class SelfCrossError(OrderError):
    pass


def parse_price(raw: str | int | float | Decimal) -> int:
    """Parse a user-supplied price into integer cents.

    Accepts positive numbers with at most 2 decimal places.
    """
    if isinstance(raw, bool):
        raise OrderError("Price must be a number.")
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        raise OrderError("Price must be a number.") from None
    if not value.is_finite():
        raise OrderError("Price must be a number.")
    if value <= 0:
        raise OrderError("Price must be positive.")
    cents = value * 100
    if cents != cents.to_integral_value():
        raise OrderError("Price can have at most 2 decimal places.")
    cents_int = int(cents)
    if cents_int > MAX_PRICE_CENTS:
        raise OrderError("Price is too large.")
    return cents_int


def format_price(cents: int) -> str:
    """Format integer cents as a plain decimal string, e.g. 12345 -> '123.45'."""
    sign = "-" if cents < 0 else ""
    whole, frac = divmod(abs(cents), 100)
    return f"{sign}{whole}.{frac:02d}" if frac else f"{sign}{whole}"


@dataclass(frozen=True, slots=True)
class Order:
    order_id: int
    player_id: str
    side: Side
    price: int  # cents
    seq: int  # time priority: lower is earlier


@dataclass(frozen=True, slots=True)
class Trade:
    trade_id: int
    buyer_id: str
    seller_id: str
    price: int  # cents
    aggressor_side: Side  # side of the incoming order that caused the trade


@dataclass(slots=True)
class SubmitResult:
    trade: Trade | None  # set if the order filled immediately
    resting: Order | None  # set if the order now rests in the book
    replaced: Order | None  # the player's previous order on this side, if any


@dataclass(slots=True)
class OrderBook:
    _bids: dict[str, Order] = field(default_factory=dict)  # player_id -> order
    _asks: dict[str, Order] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    _next_seq: int = 1
    _next_trade_id: int = 1

    # ---- queries -------------------------------------------------------

    def best_bid(self) -> Order | None:
        return min(self._bids.values(), key=lambda o: (-o.price, o.seq), default=None)

    def best_ask(self) -> Order | None:
        return min(self._asks.values(), key=lambda o: (o.price, o.seq), default=None)

    def order_of(self, player_id: str, side: Side) -> Order | None:
        return self._side(side).get(player_id)

    def bids(self) -> list[Order]:
        """Bids, best first."""
        return sorted(self._bids.values(), key=lambda o: (-o.price, o.seq))

    def asks(self) -> list[Order]:
        """Asks, best first."""
        return sorted(self._asks.values(), key=lambda o: (o.price, o.seq))

    def depth(self) -> dict[str, list[tuple[int, int]]]:
        """Aggregated price levels: {'bids': [(price, size), ...], 'asks': [...]}, best first."""
        return {"bids": _aggregate(self.bids()), "asks": _aggregate(self.asks())}

    # ---- commands ------------------------------------------------------

    def submit(self, player_id: str, side: Side, price: int) -> SubmitResult:
        """Place a 1-lot limit order, replacing the player's order on that side."""
        side = Side(side)
        if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
            raise OrderError("Price must be positive.")
        if price > MAX_PRICE_CENTS:
            raise OrderError("Price is too large.")

        own_opposite = self._opposite(side).get(player_id)
        if own_opposite is not None and _crosses(side, price, own_opposite.price):
            other = "ask" if side is Side.BID else "bid"
            raise SelfCrossError(
                f"That would trade against your own {other} at "
                f"{format_price(own_opposite.price)}. Cancel or move it first."
            )

        replaced = self._side(side).pop(player_id, None)

        # Own opposite order can't cross (checked above), so the best opposite
        # order that crosses always belongs to someone else.
        best = self.best_ask() if side is Side.BID else self.best_bid()
        if best is not None and _crosses(side, price, best.price):
            del self._opposite(side)[best.player_id]
            buyer, seller = (
                (player_id, best.player_id) if side is Side.BID else (best.player_id, player_id)
            )
            trade = Trade(self._next_trade_id, buyer, seller, best.price, side)
            self._next_trade_id += 1
            self.trades.append(trade)
            return SubmitResult(trade=trade, resting=None, replaced=replaced)

        order = Order(self._next_seq, player_id, side, price, self._next_seq)
        self._next_seq += 1
        self._side(side)[player_id] = order
        return SubmitResult(trade=None, resting=order, replaced=replaced)

    def cancel(self, player_id: str, side: Side) -> Order | None:
        """Cancel the player's order on one side. Returns the cancelled order, if any."""
        return self._side(Side(side)).pop(player_id, None)

    def cancel_player(self, player_id: str) -> None:
        self._bids.pop(player_id, None)
        self._asks.pop(player_id, None)

    def cancel_all(self) -> None:
        self._bids.clear()
        self._asks.clear()

    # ---- helpers -------------------------------------------------------

    def _side(self, side: Side) -> dict[str, Order]:
        return self._bids if side is Side.BID else self._asks

    def _opposite(self, side: Side) -> dict[str, Order]:
        return self._asks if side is Side.BID else self._bids


def _crosses(side: Side, price: int, opposite_price: int) -> bool:
    return price >= opposite_price if side is Side.BID else price <= opposite_price


def _aggregate(orders: list[Order]) -> list[tuple[int, int]]:
    levels: list[tuple[int, int]] = []
    for order in orders:
        if levels and levels[-1][0] == order.price:
            levels[-1] = (order.price, levels[-1][1] + 1)
        else:
            levels.append((order.price, 1))
    return levels
