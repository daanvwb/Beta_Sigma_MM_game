import pytest

from app.orderbook import (
    MAX_PRICE_CENTS,
    OrderBook,
    OrderError,
    SelfCrossError,
    Side,
    format_price,
    parse_price,
)

BID, ASK = Side.BID, Side.ASK


# ---- price parsing --------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "cents"),
    [("1", 100), ("12.5", 1250), ("12.34", 1234), (" 0.01 ", 1), (7, 700), ("8100", 810000)],
)
def test_parse_price_valid(raw, cents):
    assert parse_price(raw) == cents


@pytest.mark.parametrize("raw", ["0", "-1", "1.234", "abc", "", "nan", "inf", True, "1e999"])
def test_parse_price_invalid(raw):
    with pytest.raises(OrderError):
        parse_price(raw)


def test_parse_price_too_large():
    with pytest.raises(OrderError):
        parse_price(str(MAX_PRICE_CENTS))  # MAX_PRICE_CENTS units is far above the cap


@pytest.mark.parametrize(
    ("cents", "text"), [(100, "1"), (1250, "12.50"), (1, "0.01"), (-250, "-2.50")]
)
def test_format_price(cents, text):
    assert format_price(cents) == text


# ---- resting and replacing ------------------------------------------------


def test_orders_rest_when_not_crossing():
    book = OrderBook()
    assert book.submit("a", BID, 100).resting is not None
    assert book.submit("b", ASK, 110).resting is not None
    assert book.best_bid().price == 100
    assert book.best_ask().price == 110
    assert book.trades == []


def test_new_order_replaces_old_on_same_side():
    book = OrderBook()
    book.submit("a", BID, 100)
    result = book.submit("a", BID, 105)
    assert result.replaced is not None and result.replaced.price == 100
    assert [o.price for o in book.bids()] == [105]


def test_replace_loses_time_priority():
    book = OrderBook()
    book.submit("a", BID, 100)
    book.submit("b", BID, 100)
    book.submit("a", BID, 100)  # re-submit: now behind b
    assert [o.player_id for o in book.bids()] == ["b", "a"]


def test_bid_and_ask_from_same_player_coexist():
    book = OrderBook()
    book.submit("a", BID, 100)
    book.submit("a", ASK, 110)
    assert book.order_of("a", BID).price == 100
    assert book.order_of("a", ASK).price == 110


# ---- matching -------------------------------------------------------------


def test_bid_lifts_best_ask_at_resting_price():
    book = OrderBook()
    book.submit("s", ASK, 110)
    result = book.submit("b", BID, 120)
    assert result.trade is not None and result.resting is None
    t = result.trade
    assert (t.buyer_id, t.seller_id, t.price, t.aggressor_side) == ("b", "s", 110, BID)
    assert book.best_ask() is None and book.best_bid() is None


def test_ask_hits_best_bid_at_resting_price():
    book = OrderBook()
    book.submit("b", BID, 100)
    t = book.submit("s", ASK, 90).trade
    assert (t.buyer_id, t.seller_id, t.price, t.aggressor_side) == ("b", "s", 100, ASK)


def test_equal_price_crosses():
    book = OrderBook()
    book.submit("s", ASK, 100)
    assert book.submit("b", BID, 100).trade is not None


def test_price_priority():
    book = OrderBook()
    book.submit("s1", ASK, 120)
    book.submit("s2", ASK, 110)
    t = book.submit("b", BID, 130).trade
    assert t.seller_id == "s2" and t.price == 110
    assert book.best_ask().player_id == "s1"


def test_time_priority():
    book = OrderBook()
    book.submit("s1", ASK, 110)
    book.submit("s2", ASK, 110)
    assert book.submit("b", BID, 110).trade.seller_id == "s1"
    assert book.submit("b2", BID, 110).trade.seller_id == "s2"


def test_only_one_unit_trades():
    book = OrderBook()
    book.submit("s1", ASK, 100)
    book.submit("s2", ASK, 100)
    book.submit("b", BID, 200)
    assert len(book.trades) == 1
    assert book.best_ask().player_id == "s2"
    assert book.best_bid() is None  # the filled bid does not rest


def test_filled_order_replaces_old_order_on_same_side():
    book = OrderBook()
    book.submit("b", BID, 90)
    book.submit("s", ASK, 100)
    book.submit("b", BID, 100)  # fills; old bid at 90 is gone too
    assert book.order_of("b", BID) is None


# ---- self-trade prevention ------------------------------------------------


def test_self_cross_rejected_and_old_order_kept():
    book = OrderBook()
    book.submit("a", ASK, 110)
    book.submit("a", BID, 100)
    with pytest.raises(SelfCrossError):
        book.submit("a", BID, 110)
    assert book.order_of("a", BID).price == 100
    assert book.order_of("a", ASK).price == 110
    assert book.trades == []


def test_self_cross_rejected_even_if_someone_else_is_better():
    book = OrderBook()
    book.submit("a", ASK, 110)
    book.submit("x", ASK, 105)
    with pytest.raises(SelfCrossError):
        book.submit("a", BID, 115)


def test_ask_self_cross_rejected():
    book = OrderBook()
    book.submit("a", BID, 100)
    with pytest.raises(SelfCrossError):
        book.submit("a", ASK, 100)


def test_own_orders_not_matched_when_behind_others():
    book = OrderBook()
    book.submit("a", ASK, 120)
    book.submit("x", ASK, 110)
    t = book.submit("a", BID, 115).trade
    assert t.seller_id == "x"


# ---- cancel ---------------------------------------------------------------


def test_cancel():
    book = OrderBook()
    book.submit("a", BID, 100)
    assert book.cancel("a", BID).price == 100
    assert book.cancel("a", BID) is None
    assert book.best_bid() is None


def test_cancel_all_and_player():
    book = OrderBook()
    book.submit("a", BID, 100)
    book.submit("a", ASK, 110)
    book.submit("b", BID, 99)
    book.cancel_player("a")
    assert book.order_of("a", BID) is None and book.order_of("a", ASK) is None
    book.cancel_all()
    assert book.best_bid() is None and book.best_ask() is None


# ---- validation and depth -------------------------------------------------


@pytest.mark.parametrize("price", [0, -5, 1.5, True, MAX_PRICE_CENTS + 1])
def test_submit_rejects_bad_prices(price):
    with pytest.raises(OrderError):
        OrderBook().submit("a", BID, price)


def test_depth_aggregates_levels():
    book = OrderBook()
    for p, price in [("a", 100), ("b", 100), ("c", 99)]:
        book.submit(p, BID, price)
    for p, price in [("d", 110), ("e", 111), ("f", 110)]:
        book.submit(p, ASK, price)
    assert book.depth() == {"bids": [(100, 2), (99, 1)], "asks": [(110, 2), (111, 1)]}
