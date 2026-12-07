from decimal import Decimal

import pytest

from mmgame.orderbook import OrderBook, OrderRejected, Side, parse_price

D = Decimal


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 1.0
        return self.t


@pytest.fixture
def book():
    return OrderBook(clock=FakeClock())


# ------------------------------------------------------------------ prices


@pytest.mark.parametrize(
    "raw, expected",
    [("100", D("100.00")), (100, D("100.00")), (104.5, D("104.50")), ("0.01", D("0.01")),
     (" 7.10 ", D("7.10")), ("101,5", D("101.50")), ("0,25", D("0.25")), ("7.100", D("7.10")), (D("3.14"), D("3.14")), ("1e3", D("1000.00"))],
)
def test_parse_valid_prices(raw, expected):
    assert parse_price(raw) == expected


@pytest.mark.parametrize("raw", ["0", "-5", "1.001", "abc", "", "nan", "inf", True, None, "1e13", 0.1 + 0.2,
                                 "1,500", "1,2,3", "1.000,5", "1,001"])
def test_parse_invalid_prices(raw):
    with pytest.raises(OrderRejected) as exc:
        parse_price(raw)
    assert exc.value.reason == "invalid_price"


# ----------------------------------------------------------------- quoting


def test_quotes_rest_and_show_as_best(book):
    book.place("alice", Side.BID, 95)
    book.place("bob", Side.BID, 97)
    book.place("carol", Side.ASK, 105)
    book.place("dave", Side.ASK, 103)
    assert book.best_bid.player_id == "bob" and book.best_bid.price == D(97)
    assert book.best_ask.player_id == "dave" and book.best_ask.price == D(103)
    assert book.trades == []


def test_time_priority_at_same_price(book):
    book.place("alice", Side.BID, 100)
    book.place("bob", Side.BID, 100)
    assert book.best_bid.player_id == "alice"
    assert [o.player_id for o in book.orders(Side.BID)] == ["alice", "bob"]


def test_new_quote_replaces_old_and_loses_time_priority(book):
    book.place("alice", Side.BID, 100)
    book.place("bob", Side.BID, 100)
    book.place("alice", Side.BID, 100)  # re-quoting puts alice at the back
    assert [o.player_id for o in book.orders(Side.BID)] == ["bob", "alice"]
    assert len(book.orders(Side.BID)) == 2


def test_one_bid_and_one_ask_per_player(book):
    book.place("alice", Side.BID, 90)
    book.place("alice", Side.BID, 92)
    book.place("alice", Side.ASK, 110)
    assert [o.price for o in book.orders(Side.BID)] == [D(92)]
    assert [o.price for o in book.orders(Side.ASK)] == [D(110)]


@pytest.mark.parametrize("bid", [110, 111])
def test_bid_at_or_above_own_ask_is_rejected(book, bid):
    book.place("alice", Side.BID, 90)
    book.place("alice", Side.ASK, 110)
    with pytest.raises(OrderRejected) as exc:
        book.place("alice", Side.BID, bid)
    assert exc.value.reason == "self_cross"
    assert book.order_of("alice", Side.BID).price == D(90)  # old bid untouched


def test_ask_at_or_below_own_bid_is_rejected(book):
    book.place("alice", Side.BID, 100)
    with pytest.raises(OrderRejected) as exc:
        book.place("alice", Side.ASK, 100)
    assert exc.value.reason == "self_cross"


def test_cancel(book):
    book.place("alice", Side.BID, 90)
    book.place("alice", Side.ASK, 110)
    assert [o.side for o in book.cancel("alice", Side.BID)] == [Side.BID]
    assert book.order_of("alice", Side.BID) is None
    assert book.order_of("alice", Side.ASK) is not None
    book.place("alice", Side.BID, 90)
    assert len(book.cancel("alice")) == 2
    assert book.cancel("alice") == []  # nothing left: no error


def test_clear_removes_all_quotes_but_keeps_trades(book):
    book.place("alice", Side.BID, 90)
    book.place("bob", Side.ASK, 110)
    book.buy("carol")
    book.place("dave", Side.ASK, 120)
    assert len(book.clear()) == 2
    assert book.best_bid is None and book.best_ask is None
    assert len(book.trades) == 1


# ---------------------------------------------------------- crossing quotes


def test_crossing_bid_trades_at_resting_price(book):
    book.place("alice", Side.ASK, 103)
    result = book.place("bob", Side.BID, 105)
    t = result.trade
    assert result.resting is None
    assert (t.buyer_id, t.seller_id, t.price, t.aggressor_id) == ("bob", "alice", D(103), "bob")
    assert book.best_ask is None and book.best_bid is None


def test_crossing_bid_replaces_old_bid(book):
    book.place("bob", Side.BID, 95)
    book.place("alice", Side.ASK, 103)
    book.place("bob", Side.BID, 103)
    assert book.order_of("bob", Side.BID) is None


def test_crossing_takes_the_best_price_then_earliest(book):
    book.place("alice", Side.ASK, 104)
    book.place("bob", Side.ASK, 103)
    book.place("carol", Side.ASK, 103)
    t = book.place("dave", Side.BID, 110).trade
    assert (t.seller_id, t.price) == ("bob", D(103))
    t = book.place("dave", Side.BID, 110).trade
    assert (t.seller_id, t.price) == ("carol", D(103))


def test_crossing_ask_trades_against_best_bid(book):
    book.place("alice", Side.BID, 98)
    book.place("bob", Side.BID, 99)
    t = book.place("carol", Side.ASK, 50).trade
    assert (t.buyer_id, t.seller_id, t.price) == ("bob", "carol", D(99))


def test_crossing_skips_own_quote(book):
    # alice's own ask is the best ask; her bid can't reach it (that would be a
    # self-cross), but it can cross carol's ask behind it.
    book.place("alice", Side.ASK, 105)
    book.place("carol", Side.ASK, 101)
    t = book.place("alice", Side.BID, 102).trade
    assert (t.buyer_id, t.seller_id, t.price) == ("alice", "carol", D(101))
    assert book.order_of("alice", Side.ASK).price == D(105)


# ------------------------------------------------------- aggressive orders


def test_buy_lifts_best_ask(book):
    book.place("alice", Side.ASK, 104)
    book.place("bob", Side.ASK, 103)
    t = book.buy("carol", 103)
    assert (t.buyer_id, t.seller_id, t.price, t.aggressor_id) == ("carol", "bob", D(103), "carol")
    assert book.best_ask.player_id == "alice"


def test_sell_hits_best_bid(book):
    book.place("alice", Side.BID, 97)
    t = book.sell("carol", 97)
    assert (t.buyer_id, t.seller_id, t.price) == ("alice", "carol", D(97))


def test_buy_rejected_when_market_moved(book):
    book.place("alice", Side.ASK, 103)
    book.place("alice", Side.ASK, 150)  # alice moves her ask up
    with pytest.raises(OrderRejected) as exc:
        book.buy("carol", 103)
    assert exc.value.reason == "price_moved"
    assert book.trades == []


def test_buy_fills_when_market_improved(book):
    book.place("alice", Side.ASK, 101)
    assert book.buy("carol", 103).price == D(101)


def test_take_with_empty_book(book):
    with pytest.raises(OrderRejected) as exc:
        book.buy("carol")
    assert exc.value.reason == "no_liquidity"


def test_cannot_take_own_quote(book):
    book.place("alice", Side.ASK, 103)
    with pytest.raises(OrderRejected) as exc:
        book.buy("alice")
    assert exc.value.reason == "no_liquidity"


def test_take_ignores_own_best_quote_and_keeps_own_quotes(book):
    book.place("alice", Side.BID, 99)
    book.place("alice", Side.ASK, 101)
    book.place("bob", Side.ASK, 102)
    t = book.buy("alice")
    assert (t.seller_id, t.price) == ("bob", D(102))
    assert book.order_of("alice", Side.BID).price == D(99)
    assert book.order_of("alice", Side.ASK).price == D(101)


def test_sequence_numbers_increase(book):
    book.place("alice", Side.ASK, 101)
    book.place("bob", Side.ASK, 102)
    t1 = book.buy("carol")
    t2 = book.buy("carol")
    assert t1.seq < t2.seq
    assert t1.time < t2.time
