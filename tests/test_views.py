import json
import random
from decimal import Decimal

from mmgame.game import Game, HostType
from mmgame.questions import Question, QuestionQueue
from mmgame.views import player_view, screen_view

SECRET = Decimal("98765.4321")
BANK = [Question(id="q1", text="Secret question?", answer=SECRET, source="Top secret source")]


def make(host_type=HostType.PLAYING):
    game = Game("1234", "alice", host_type, BANK, questions=QuestionQueue(BANK, random.Random(0)))
    bob = game.join("bob")
    carol = game.join("carol")
    return game, bob, carol


def dump(view):
    return json.dumps(view)


def test_answer_is_never_sent_to_players_or_screen_during_round():
    game, bob, carol = make()
    game.start(game.host.id)
    game.quote(bob.id, bid=100, ask=200)
    game.buy(carol.id, 200)
    for view in (player_view(game, bob), player_view(game, game.host), screen_view(game)):
        text = dump(view)
        assert "98765" not in text
        assert "Top secret source" not in text


def test_passive_host_sees_answer_during_round():
    game, bob, carol = make(HostType.PASSIVE)
    game.start(game.host.id)
    view = player_view(game, game.host)
    assert view["host"]["answer"] == float(SECRET)
    assert "98765" not in dump(player_view(game, bob))


def test_round_is_anonymous_for_players():
    game, bob, carol = make()
    game.start(game.host.id)
    game.quote(bob.id, ask=200)
    game.buy(carol.id, 200)
    view = player_view(game, game.host)
    assert view["round"]["trades"] == [{"price": 200.0, "t": 0.0, "side": "buy"}]
    assert "bob" not in dump(view["round"]) and "carol" not in dump(view["round"])


def test_player_view_of_own_state():
    game, bob, carol = make()
    game.start(game.host.id)
    game.quote(bob.id, bid=100, ask=200)
    game.quote(carol.id, bid=90, ask=190)
    game.buy(carol.id, 200)
    me = player_view(game, carol)["round"]["me"]
    assert me["bid"] == 90 and me["ask"] == 190
    assert me["best_ask_mine"] and not me["best_bid_mine"]
    assert me["buy_price"] is None  # only her own ask is left
    assert me["sell_price"] == 100
    assert me["position"] == 1
    assert me["trades"][0]["side"] == "buy" and me["trades"][0]["aggressor"]
    bob_me = player_view(game, bob)["round"]["me"]
    assert bob_me["position"] == -1 and not bob_me["trades"][0]["aggressor"]


def test_results_reveal_names_and_answer():
    game, bob, carol = make()
    game.start(game.host.id)
    game.quote(bob.id, ask=200)
    game.buy(carol.id, 200)
    game.end_round(game.host.id)
    view = screen_view(game)
    r = view["result"]
    assert r["answer"] == float(SECRET)
    assert r["trades"][0]["buyer"] == "carol" and r["trades"][0]["seller"] == "bob"
    assert r["awards"]["best_trade"]["winner"] == "carol"
    assert [row["name"] for row in r["ranking"]] == ["carol", "alice", "bob"]
    assert [row["name"] for row in view["leaderboard"]] == ["carol", "alice", "bob"]
    assert view["leaderboard"][0]["rounds"] == [1]


def test_watching_player_has_no_trading_panel():
    game, bob, carol = make()
    game.start(game.host.id)
    late = game.join("dave")
    view = player_view(game, late)
    assert view["you"]["trading"] is False
    assert "me" not in view["round"]
