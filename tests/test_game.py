import random
from decimal import Decimal

import pytest

from mmgame.game import Game, GameError, HostType, Phase, Settings
from mmgame.orderbook import OrderRejected, Side
from mmgame.questions import Question, QuestionQueue
from mmgame.scoring import Hint

D = Decimal


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


BANK = [Question(id=f"q{i}", text=f"Question {i}?", answer=D(100 + i)) for i in range(5)]


def make_game(host_type=HostType.PLAYING, players=("bob", "carol"), bank=BANK, **settings):
    clock = Clock()
    queue = QuestionQueue(bank, rng=random.Random(0))
    game = Game("1234", "alice", host_type, bank, Settings.from_dict(settings), clock=clock, questions=queue)
    ids = {"alice": game.host.id}
    for name in players:
        ids[name] = game.join(name).id
    return game, clock, ids


def start(game, ids):
    game.start(ids["alice"])
    return game.round.question.answer


# ------------------------------------------------------------------ lobby


def test_join_and_unique_names():
    game, _, ids = make_game()
    assert [p.name for p in game.active_players()] == ["alice", "bob", "carol"]
    with pytest.raises(GameError):
        game.join("BOB")
    with pytest.raises(GameError):
        game.join("   ")
    with pytest.raises(GameError):
        game.join("x" * 17)
    assert game.join("  dave   d ").name == "dave d"


def test_token_lookup():
    game, _, ids = make_game()
    bob = game.players[ids["bob"]]
    assert game.player_by_token(bob.token) is bob
    assert game.player_by_token("nope") is None
    assert game.player_by_token(None) is None


def test_only_host_can_start_and_needs_two_players():
    game, _, ids = make_game(players=())
    with pytest.raises(GameError):
        game.start(ids["alice"])  # alice alone
    bob = game.join("bob").id
    with pytest.raises(GameError):
        game.start(bob)
    game.start(ids["alice"])
    assert game.phase is Phase.ROUND


def test_passive_host_does_not_count_as_player():
    game, _, ids = make_game(HostType.PASSIVE, players=("bob",))
    with pytest.raises(GameError):
        game.start(ids["alice"])
    game.join("carol")
    game.start(ids["alice"])
    assert ids["alice"] not in game.round.participants
    with pytest.raises(GameError):
        game.quote(ids["alice"], bid=10)


def test_settings_validation():
    assert Settings.from_dict({"num_rounds": "3"}).num_rounds == 3
    with pytest.raises(GameError):
        Settings.from_dict({"num_rounds": 0})
    with pytest.raises(GameError):
        Settings.from_dict({"round_seconds": 60, "hint_seconds": 60})
    with pytest.raises(GameError):
        Settings.from_dict({"break_seconds": "abc"})


def test_update_settings_only_in_lobby():
    game, _, ids = make_game()
    game.update_settings(ids["alice"], {"num_rounds": 3})
    assert game.settings.num_rounds == 3
    start(game, ids)
    with pytest.raises(GameError):
        game.update_settings(ids["alice"], {"num_rounds": 4})


# ------------------------------------------------------------- round flow


def test_full_round_timeline():
    game, clock, ids = make_game(round_seconds=180, hint_seconds=90, break_seconds=30, num_rounds=2)
    truth = start(game, ids)
    assert game.round.number == 1
    game.quote(ids["bob"], bid=truth - 10, ask=truth + 10)

    clock.advance(89)
    assert not game.tick()
    assert not game.round.hint_given
    clock.advance(1)
    assert game.tick()
    assert game.round.hint is Hint.INSIDE
    assert (game.round.hint_bid, game.round.hint_ask) == (truth - 10, truth + 10)

    clock.advance(90)
    assert game.tick()
    assert game.phase is Phase.RESULTS
    assert game.round is None

    clock.advance(30)
    assert game.tick()
    assert game.phase is Phase.ROUND and game.round.number == 2

    clock.advance(180)
    game.tick()
    clock.advance(30)
    game.tick()
    assert game.phase is Phase.FINISHED
    assert len(game.results) == 2


def test_hint_outside_and_no_market():
    game, clock, ids = make_game(round_seconds=60, hint_seconds=30)
    truth = start(game, ids)
    game.quote(ids["bob"], bid=truth + 1)
    clock.advance(30)
    game.tick()
    assert game.round.hint is Hint.OUTSIDE

    game, clock, ids = make_game(round_seconds=60, hint_seconds=30)
    start(game, ids)
    clock.advance(30)
    game.tick()
    assert game.round.hint_given and game.round.hint is None


def test_settlement_points_and_awards():
    game, clock, ids = make_game(players=("bob", "carol", "dave"))
    truth = start(game, ids)
    a, b, c, d = ids["alice"], ids["bob"], ids["carol"], ids["dave"]
    game.quote(b, ask=truth - 10)
    game.buy(a, truth - 10)  # alice +10, bob -10
    game.quote(c, bid=truth - 5)
    game.sell(d, truth - 5)  # dave -5, carol +5
    game.end_round(a)

    r = game.results[-1]
    assert r.pnl == {a: D(10), b: D(-10), c: D(5), d: D(-5)}
    assert r.points == {a: 1, c: 2, d: 3, b: 4}
    assert r.ranked == [a, c, d, b]
    assert r.positions == {a: 1, b: -1, c: 1, d: -1}
    assert r.awards.best_trade_winner == a
    assert [(p.name, total, rank) for p, total, rank in game.leaderboard()] == [
        ("alice", 1, 1), ("carol", 2, 2), ("dave", 3, 3), ("bob", 4, 4)]


def test_non_traders_score_zero_and_ties():
    game, clock, ids = make_game(players=("bob", "carol"))
    start(game, ids)
    game.end_round(ids["alice"])
    r = game.results[-1]
    assert set(r.points.values()) == {1}


def test_quotes_are_cancelled_at_close():
    game, clock, ids = make_game()
    truth = start(game, ids)
    game.quote(ids["bob"], bid=truth - 1, ask=truth + 1)
    game.end_round(ids["alice"])
    with pytest.raises(GameError):
        game.buy(ids["carol"], truth + 1)


def test_late_joiner_gets_one_below_last_for_missed_rounds():
    game, clock, ids = make_game(players=("bob", "carol"), num_rounds=3)
    start(game, ids)
    eve = game.join("eve").id  # joins during round 1
    assert eve not in game.round.participants
    with pytest.raises(GameError):
        game.quote(eve, bid=1)
    game.end_round(ids["alice"])
    assert game.results[0].points_for(eve) == 4  # 3 ranked players + 1

    game.next(ids["alice"])
    assert eve in game.round.participants
    totals = {p.name: total for p, total, _ in game.leaderboard()}
    assert totals["eve"] == 4


def test_player_joining_between_rounds_plays_next_round():
    game, clock, ids = make_game()
    start(game, ids)
    game.end_round(ids["alice"])
    frank = game.join("frank").id
    game.next(ids["alice"])
    assert frank in game.round.participants


def test_removed_player_is_not_ranked_and_quotes_pulled():
    game, clock, ids = make_game(players=("bob", "carol", "dave"))
    truth = start(game, ids)
    game.quote(ids["bob"], bid=truth - 1)
    game.remove_player(ids["alice"], ids["bob"])
    assert game.round.book.best_bid is None
    game.end_round(ids["alice"])
    assert ids["bob"] not in game.results[-1].ranked
    assert ids["bob"] not in [p.id for p, _, _ in game.leaderboard()]
    assert game.player_by_token(game.players[ids["bob"]].token) is None
    with pytest.raises(GameError):
        game.remove_player(ids["alice"], ids["alice"])
    with pytest.raises(GameError):
        game.remove_player(ids["carol"], ids["dave"])


def test_removed_players_name_can_be_reused():
    game, _, ids = make_game()
    game.remove_player(ids["alice"], ids["bob"])
    assert game.join("bob").id != ids["bob"]


# --------------------------------------------------------------- quoting


def test_quote_both_sides_can_move_market_through_old_quotes():
    game, clock, ids = make_game()
    start(game, ids)
    b = ids["bob"]
    game.quote(b, bid=95, ask=100)
    game.quote(b, bid=102, ask=107)
    book = game.round.book
    assert book.order_of(b, Side.BID).price == D(102)
    assert book.order_of(b, Side.ASK).price == D(107)


def test_quote_rejects_crossed_pair_and_keeps_old_quotes():
    game, clock, ids = make_game()
    start(game, ids)
    b = ids["bob"]
    game.quote(b, bid=95, ask=100)
    with pytest.raises(OrderRejected):
        game.quote(b, bid=101, ask=101)
    with pytest.raises(OrderRejected):
        game.quote(b, bid="abc", ask=101)
    with pytest.raises(OrderRejected):
        game.quote(b, bid=100)  # only bid, crosses own ask
    assert game.round.book.order_of(b, Side.BID).price == D(95)
    assert game.round.book.order_of(b, Side.ASK).price == D(100)


def test_quote_unchanged_side_keeps_time_priority():
    game, clock, ids = make_game()
    start(game, ids)
    b, c = ids["bob"], ids["carol"]
    game.quote(b, bid=95, ask=105)
    game.quote(c, bid=95, ask=106)
    game.quote(b, bid=95, ask=104)  # bid unchanged
    assert game.round.book.best_bid.player_id == b


def test_quote_that_crosses_trades():
    game, clock, ids = make_game()
    start(game, ids)
    game.quote(ids["bob"], ask=100)
    trades = game.quote(ids["carol"], bid=101, ask=110)
    assert len(trades) == 1 and trades[0].price == D(100)
    assert game.round.book.order_of(ids["carol"], Side.BID) is None
    assert game.round.book.order_of(ids["carol"], Side.ASK).price == D(110)


def test_quote_needs_a_price():
    game, clock, ids = make_game()
    start(game, ids)
    with pytest.raises(GameError):
        game.quote(ids["bob"], bid="", ask=None)


def test_pull():
    game, clock, ids = make_game()
    start(game, ids)
    game.quote(ids["bob"], bid=95, ask=105)
    game.pull(ids["bob"], Side.ASK)
    assert game.round.book.best_ask is None
    game.pull(ids["bob"])
    assert game.round.book.best_bid is None


# ----------------------------------------------------------- host actions


def test_pause_freezes_time_and_trading():
    game, clock, ids = make_game(round_seconds=60, hint_seconds=30)
    start(game, ids)
    clock.advance(10)
    game.pause(ids["alice"])
    assert game.time_left(game.round.ends_at) == 50
    clock.advance(100)
    assert not game.tick()
    assert game.time_left(game.round.ends_at) == 50
    with pytest.raises(GameError):
        game.quote(ids["bob"], bid=1)
    game.resume(ids["alice"])
    assert game.time_left(game.round.ends_at) == 50
    clock.advance(49)
    game.tick()
    assert game.phase is Phase.ROUND
    clock.advance(1)
    game.tick()
    assert game.phase is Phase.RESULTS


def test_skip_question_restarts_round_without_scoring():
    game, clock, ids = make_game(round_seconds=60, hint_seconds=30)
    start(game, ids)
    first = game.round.question
    game.quote(ids["bob"], ask=50)
    game.buy(ids["carol"], 50)
    clock.advance(40)
    game.skip_question(ids["alice"])
    assert game.round.number == 1
    assert game.round.question != first
    assert game.round.book.trades == []
    assert game.time_left(game.round.ends_at) == 60
    assert game.results == []


def test_running_out_of_questions_finishes():
    game, clock, ids = make_game(bank=BANK[:1], num_rounds=3)
    start(game, ids)
    game.end_round(ids["alice"])
    game.next(ids["alice"])
    assert game.phase is Phase.FINISHED
    assert game.ended_reason
    assert len(game.results) == 1


def test_end_game_and_play_again():
    game, clock, ids = make_game()
    start(game, ids)
    game.end_round(ids["alice"])
    game.next(ids["alice"])
    game.end_game(ids["alice"])
    assert game.phase is Phase.FINISHED
    assert len(game.results) == 1  # the round in progress was thrown away
    game.play_again(ids["alice"])
    assert game.phase is Phase.LOBBY and game.results == []
    assert len(game.active_players()) == 3


def test_questions_are_not_repeated_across_games_in_a_lobby():
    game, clock, ids = make_game(num_rounds=1)
    seen = set()
    for _ in range(len(BANK)):
        start(game, ids)
        seen.add(game.round.question.id)
        game.end_round(ids["alice"])
        game.next(ids["alice"])
        game.play_again(ids["alice"])
    assert len(seen) == len(BANK)


def test_custom_questions_only_for_passive_host_and_come_first():
    game, clock, ids = make_game()
    with pytest.raises(GameError):
        game.add_question(ids["alice"], "How many?", 5)

    game, clock, ids = make_game(HostType.PASSIVE)
    with pytest.raises(GameError):
        game.add_question(ids["bob"], "How many?", 5)
    with pytest.raises(GameError):
        game.add_question(ids["alice"], "How many?", -5)
    with pytest.raises(GameError):
        game.add_question(ids["alice"], "Ambiguous?", "1,500")
    q1 = game.add_question(ids["alice"], "First?", "1500")
    q2 = game.add_question(ids["alice"], "Second?", 2)
    q3 = game.add_question(ids["alice"], "Third?", "3,14159")
    assert q3.answer == D("3.14159")
    game.remove_question(ids["alice"], q2.id)
    assert q1.answer == D(1500)
    game.start(ids["alice"])
    assert game.round.question == q1
    game.end_round(ids["alice"])
    game.next(ids["alice"])
    assert game.round.question == q3
    game.end_round(ids["alice"])
    game.next(ids["alice"])
    assert not game.round.question.custom


def test_ending_paused_round_unpauses():
    game, clock, ids = make_game()
    start(game, ids)
    game.pause(ids["alice"])
    game.end_round(ids["alice"])
    assert game.paused_at is None
    clock.advance(30)
    assert game.tick() and game.phase is Phase.ROUND
