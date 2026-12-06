import pytest

from app.orderbook import OrderBook, Side, Trade
from app.scoring import (
    Hint,
    Leaderboard,
    compute_hint,
    positions,
    rank,
    score_round,
    settle,
)


def trade(buyer: str, seller: str, price: int, tid: int = 1) -> Trade:
    return Trade(tid, buyer, seller, price, Side.BID)


# ---- hint -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("bid", "ask", "value", "expected"),
    [
        (100, 200, 150, Hint.INSIDE),
        (100, 200, 100, Hint.INSIDE),  # bounds are inclusive
        (100, 200, 200, Hint.INSIDE),
        (100, 200, 99, Hint.OUTSIDE),
        (100, 200, 201, Hint.OUTSIDE),
        (None, 200, 1, Hint.INSIDE),  # no bids: anything up to the ask is inside
        (None, 200, 201, Hint.OUTSIDE),
        (100, None, 10_000, Hint.INSIDE),  # no asks: anything from the bid up is inside
        (100, None, 99, Hint.OUTSIDE),
        (None, None, 42, Hint.INSIDE),  # empty book
    ],
)
def test_compute_hint(bid, ask, value, expected):
    assert compute_hint(bid, ask, value) is expected


# ---- settlement -----------------------------------------------------------


def test_settle_and_positions():
    trades = [trade("a", "b", 100), trade("a", "c", 120), trade("c", "a", 130)]
    # true value 110
    pnl = settle(trades, 110)
    assert pnl == {
        "a": (110 - 100) + (110 - 120) + (130 - 110),
        "b": 100 - 110,
        "c": 120 - 110 + 110 - 130,
    }
    assert sum(pnl.values()) == 0  # zero-sum
    assert positions(trades) == {"a": 1, "b": -1, "c": 0}


# ---- ranking --------------------------------------------------------------


def test_rank_with_ties():
    assert rank({"a": 50, "b": 10, "c": 10, "d": -5}) == {"a": 1, "b": 2, "c": 2, "d": 4}


def test_rank_all_tied():
    assert rank({"a": 0, "b": 0}) == {"a": 1, "b": 1}


def test_score_round_includes_non_traders():
    rows = score_round(["a", "b", "c", "idle"], [trade("a", "b", 100)], 150)
    by_id = {r.player_id: r for r in rows}
    assert by_id["a"].pnl == 50 and by_id["a"].rank == 1 and by_id["a"].position == 1
    assert by_id["idle"].pnl == 0 and by_id["c"].pnl == 0
    assert by_id["idle"].rank == 2 and by_id["c"].rank == 2  # tied at 0
    assert by_id["b"].pnl == -50 and by_id["b"].rank == 4 and by_id["b"].position == -1
    assert [r.player_id for r in rows] == ["a", "c", "idle", "b"]
    assert all(r.points == r.rank for r in rows)


def test_score_round_from_real_book():
    book = OrderBook()
    book.submit("mm", Side.BID, 9000)
    book.submit("mm", Side.ASK, 9500)
    book.submit("x", Side.BID, 9600)  # lifts mm's ask at 9500
    rows = {r.player_id: r for r in score_round(["mm", "x"], book.trades, 10000)}
    assert rows["x"].pnl == 500 and rows["mm"].pnl == -500


# ---- leaderboard ----------------------------------------------------------


def test_leaderboard_accumulates_points_and_pnl():
    lb = Leaderboard()
    lb.record(score_round(["a", "b", "c"], [trade("a", "b", 100)], 150))  # a:+50 b:-50 c:0
    lb.record(score_round(["a", "b", "c"], [trade("b", "c", 100)], 300))  # b:+200 c:-200 a:0
    rows = {r.player_id: r for r in lb.rows()}
    # round 1 ranks: a1 c2 b3 ; round 2 ranks: b1 a2 c3
    assert rows["a"].total_points == 3 and rows["a"].total_pnl == 50
    assert rows["b"].total_points == 4 and rows["b"].total_pnl == 150
    assert rows["c"].total_points == 5 and rows["c"].total_pnl == -200
    assert [r.player_id for r in lb.rows()] == ["a", "b", "c"]
    assert [r.standing for r in lb.rows()] == [1, 2, 3]
    assert rows["b"].last_round.pnl == 200 and rows["b"].last_round.round_no == 2


def test_leaderboard_ties_broken_by_total_pnl_then_shared():
    lb = Leaderboard()
    lb.record(score_round(["a", "b"], [trade("a", "b", 100)], 150))  # a rank 1, b rank 2
    lb.record(score_round(["a", "b"], [trade("b", "a", 100)], 300))  # b rank 1, a rank 2
    rows = lb.rows()
    # both have 3 points; b has more total P&L (-50 + 200 = 150 vs 50 - 200 = -150)
    assert [r.player_id for r in rows] == ["b", "a"]
    assert [r.standing for r in rows] == [1, 2]

    lb2 = Leaderboard()
    lb2.record(score_round(["a", "b"], [], 100))
    assert [r.standing for r in lb2.rows()] == [1, 1]


def test_missed_round_counts_as_last_place():
    lb = Leaderboard()
    lb.record(score_round(["a", "b"], [], 100), roster=["a", "b"])  # both rank 1
    lb.record(score_round(["a"], [], 100), roster=["a", "b"])  # b missed: 1 player -> 2 points
    rows = {r.player_id: r for r in lb.rows()}
    assert rows["a"].total_points == 2 and rows["a"].rounds_played == 2
    assert rows["b"].total_points == 3 and rows["b"].rounds_played == 1
    assert rows["b"].last_round.missed and rows["b"].last_round.rank is None
    assert rows["b"].last_round.points == 2


def test_late_joiner_backfilled_with_missed_rounds():
    lb = Leaderboard()
    lb.record(score_round(["a", "b", "c"], [], 100))  # 3 players
    lb.record(score_round(["a"], [], 100))  # 1 player
    lb.add_player("late")
    rows = {r.player_id: r for r in lb.rows()}
    assert rows["late"].total_points == (3 + 1) + (1 + 1)
    assert rows["late"].rounds_played == 0
    lb.add_player("late")  # idempotent
    assert len(lb.history["late"]) == 2


def test_late_joiner_never_beats_someone_who_played():
    lb = Leaderboard()
    trades = [trade("a", "b", 100)]
    lb.record(score_round(["a", "b"], trades, 50), roster=["a", "b", "late"])  # a loses
    rows = {r.player_id: r for r in lb.rows()}
    assert rows["late"].total_points > rows["a"].total_points


def test_remove_player():
    lb = Leaderboard()
    lb.record(score_round(["a", "b"], [], 100))
    lb.remove_player("b")
    assert [r.player_id for r in lb.rows()] == ["a"]
