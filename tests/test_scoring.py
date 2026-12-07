from decimal import Decimal

import pytest

from mmgame.orderbook import OrderBook, Side
from mmgame.scoring import Hint, awards, hint, positions, rank_points, settle

D = Decimal


@pytest.fixture
def traded_book():
    """alice buys 2 (at 100 and 104), bob sells 1 at 100, carol sells 1 at 104."""
    book = OrderBook()
    book.place("bob", Side.ASK, 100)
    book.buy("alice")
    book.place("carol", Side.ASK, 104)
    book.buy("alice")
    return book


def test_positions(traded_book):
    assert positions(traded_book.trades) == {"alice": 2, "bob": -1, "carol": -1}


def test_settle(traded_book):
    pnl = settle(traded_book.trades, truth=110, players=["alice", "bob", "carol", "dave"])
    assert pnl == {"alice": D(16), "bob": D(-10), "carol": D(-6), "dave": D(0)}


def test_settle_is_zero_sum(traded_book):
    pnl = settle(traded_book.trades, truth="87.123")
    assert sum(pnl.values()) == 0


def test_settle_with_fractional_truth_is_exact():
    book = OrderBook()
    book.place("bob", Side.ASK, "0.10")
    book.buy("alice")
    pnl = settle(book.trades, truth=0.3)
    assert pnl["alice"] == D("0.20")


def test_rank_points_simple():
    assert rank_points({"a": D(5), "b": D(-1), "c": D(3)}) == {"a": 1, "c": 2, "b": 3}


def test_rank_points_ties_share_better_rank():
    pnl = {"a": D(50), "b": D(20), "c": D(20), "d": D(-10)}
    assert rank_points(pnl) == {"a": 1, "b": 2, "c": 2, "d": 4}


def test_rank_points_everyone_zero():
    assert rank_points({"a": D(0), "b": D(0)}) == {"a": 1, "b": 1}


def test_rank_points_empty():
    assert rank_points({}) == {}


@pytest.mark.parametrize(
    "bid, ask, truth, expected",
    [
        (D(90), D(110), 100, Hint.INSIDE),
        (D(90), D(110), 90, Hint.INSIDE),  # bounds count as inside
        (D(90), D(110), 110, Hint.INSIDE),
        (D(90), D(110), 89.99, Hint.OUTSIDE),
        (D(90), D(110), 200, Hint.OUTSIDE),
        (D(90), None, 1e9, Hint.INSIDE),  # no asks: unbounded above
        (D(90), None, 50, Hint.OUTSIDE),
        (None, D(110), 1, Hint.INSIDE),  # no bids: unbounded below
        (None, D(110), 111, Hint.OUTSIDE),
        (None, None, 100, None),  # no market, no hint
    ],
)
def test_hint(bid, ask, truth, expected):
    assert hint(bid, ask, truth) == expected


def test_awards(traded_book):
    a = awards(traded_book.trades, truth=110)
    assert a.best_trade.price == D(100)
    assert a.best_trade_winner == "alice"
    assert a.best_trade_profit == D(10)
    assert a.busiest_traders == ["alice"]
    assert a.busiest_count == 2


def test_awards_seller_wins():
    book = OrderBook()
    book.place("bob", Side.BID, 100)
    book.sell("alice")
    a = awards(book.trades, truth=60)
    assert a.best_trade_winner == "alice" and a.best_trade_profit == D(40)
    assert a.busiest_traders == ["alice", "bob"]


def test_awards_no_trades():
    a = awards([], truth=10)
    assert a.best_trade is None and a.best_trade_winner is None
    assert a.busiest_traders == [] and a.busiest_count == 0
