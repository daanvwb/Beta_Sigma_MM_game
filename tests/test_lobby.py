"""Lobby state machine tests, driven directly (no network)."""

import asyncio
import json
import random

import pytest

from app.config import Settings
from app.lobby import Connection, HostType, Lobby, LobbyError, LobbyManager, LobbyState
from app.questions import Question, QuestionQueue

BANK = [
    Question("q1", "How many?", "", 10000),  # answer 100.00
    Question("q2", "How tall?", "metres", 5000),
]


class FakeConn(Connection):
    def __init__(self) -> None:
        super().__init__()
        self.sent: list[dict] = []
        self.closed = False

    def send(self, msg):
        self.sent.append(msg)

    def close(self):
        self.closed = True

    def last(self, type_: str) -> dict:
        return next(m for m in reversed(self.sent) if m["type"] == type_)

    def all(self, type_: str) -> list[dict]:
        return [m for m in self.sent if m["type"] == type_]

    def do(self, lobby: Lobby, **msg) -> None:
        lobby.handle_raw(self, json.dumps(msg))


FAST = Settings(round_seconds=0.3, hint_seconds=0.1, book_interval=0)


def make_lobby(host_type=HostType.PASSIVE, settings=FAST, **kw) -> Lobby:
    return Lobby("ABCDE", host_type, QuestionQueue(BANK, random.Random(0)), settings, **kw)


def join(lobby: Lobby, name: str) -> FakeConn:
    conn = FakeConn()
    conn.do(lobby, type="hello", name=name)
    return conn


def host(lobby: Lobby) -> FakeConn:
    conn = FakeConn()
    conn.do(lobby, type="hello", host_token=lobby.host_token)
    return conn


def run(coro):
    return asyncio.run(coro)


# ---- joining --------------------------------------------------------------


def test_join_gives_welcome_and_token():
    lobby = make_lobby()
    alice = join(lobby, "  Alice  ")
    welcome = alice.last("welcome")
    assert welcome["name"] == "Alice" and welcome["token"] and not welcome["is_host"]
    assert [p["name"] for p in alice.last("lobby")["players"]] == ["Alice"]


def test_must_hello_first():
    lobby = make_lobby()
    conn = FakeConn()
    conn.do(lobby, type="ping")
    assert conn.last("error")["message"] == "Say hello first."


@pytest.mark.parametrize("name", ["", "   ", "x" * 21, "bad\x00name"])
def test_invalid_names(name):
    conn = FakeConn()
    conn.do(make_lobby(), type="hello", name=name)
    assert conn.all("error") and not conn.attached


def test_same_name_rejoins_as_the_same_player():
    lobby = make_lobby()
    first = join(lobby, "Alice")
    again = join(lobby, "alice")  # other device, or the token was lost
    assert again.last("welcome")["player_id"] == first.last("welcome")["player_id"]
    assert again.last("welcome")["token"] == first.last("welcome")["token"]
    assert again.last("welcome")["name"] == "Alice"
    assert len(lobby.players) == 1
    lobby.detach(first)
    assert lobby.players[again.player_id].connected


def test_rejoin_by_name_keeps_position_and_points():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        alice, bob = join(lobby, "Alice"), join(lobby, "Bob")
        h.do(lobby, type="start_round")
        alice.do(lobby, type="order", side="bid", price="90")
        bob.do(lobby, type="order", side="ask", price="90")
        lobby.detach(alice)
        alice2 = join(lobby, "ALICE")
        assert alice2.last("you")["position"] == 1
        await asyncio.sleep(0.4)  # past the close
        row = next(r for r in alice2.last("results")["leaderboard"] if r["name"] == "Alice")
        assert not row["missed"] and row["round_pnl"] not in ("0", "0.00")

    run(scenario())


def test_cannot_take_the_playing_hosts_name():
    lobby = make_lobby(HostType.PLAYING, host_name="Hank")
    conn = join(lobby, "hank")
    assert "host" in conn.last("error")["message"] and not conn.attached


def test_kicked_player_can_rejoin_with_same_name():
    lobby = make_lobby()
    h = host(lobby)
    alice = join(lobby, "Alice")
    h.do(lobby, type="kick", player_id=alice.player_id)
    again = join(lobby, "Alice")
    assert again.attached and again.player_id != alice.player_id


def test_invalid_json_and_message():
    lobby = make_lobby()
    alice = join(lobby, "Alice")
    lobby.handle_raw(alice, "{not json")
    alice.do(lobby, type="order", side="up", price=1)
    assert [m["message"] for m in alice.all("error")] == ["Invalid JSON.", "Invalid message."]


def test_reconnect_with_token_restores_player():
    lobby = make_lobby()
    alice = join(lobby, "Alice")
    token = alice.last("welcome")["token"]
    lobby.detach(alice)
    assert not lobby.players["p1"].connected
    again = FakeConn()
    again.do(lobby, type="hello", token=token)
    assert again.last("welcome")["player_id"] == "p1"
    assert len(lobby.players) == 1 and lobby.players["p1"].connected


def test_bad_host_token_is_not_host():
    lobby = make_lobby()
    conn = FakeConn()
    conn.do(lobby, type="hello", host_token="nope", name="Mallory")
    assert not conn.is_host
    conn.do(lobby, type="start_round")
    assert conn.last("error")["message"] == "Only the host can do that."


def test_passive_host_needs_no_name_and_is_not_a_player():
    lobby = make_lobby()
    h = host(lobby)
    assert h.last("welcome")["is_host"] and h.player_id is None
    assert lobby.players == {}
    assert h.last("queue")["bank_remaining"] == 2


def test_passive_host_cannot_join_as_player():
    lobby = make_lobby()
    conn = FakeConn()
    conn.do(lobby, type="hello", host_token=lobby.host_token, name="Sneaky")
    assert conn.is_host and conn.player_id is None and lobby.players == {}


def test_playing_host_is_a_player():
    lobby = make_lobby(HostType.PLAYING, host_name="Hosty")
    h = host(lobby)
    assert h.player_id == lobby.host_player_id
    assert h.last("welcome")["name"] == "Hosty"


def test_start_needs_players():
    lobby = make_lobby()
    h = host(lobby)
    h.do(lobby, type="start_round")
    assert "at least one player" in h.last("error")["message"]


# ---- questions ------------------------------------------------------------


def test_only_passive_host_writes_questions():
    lobby = make_lobby(HostType.PLAYING, host_name="Hosty")
    h = host(lobby)
    h.do(lobby, type="add_question", text="Q?", answer=5)
    assert "passive host" in h.last("error")["message"]


def test_custom_questions_go_first_and_answer_shown_to_passive_host():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        join(lobby, "Alice")
        h.do(lobby, type="add_question", text="Custom?", unit="kg", answer="12.5")
        assert h.last("queue")["questions"][0]["answer"] == "12.50"
        h.do(lobby, type="add_question", text="Bad?", answer="1.234")
        assert "2 decimal" in h.last("error")["message"]
        h.do(lobby, type="start_round")
        rnd = h.last("round")
        assert rnd["question"] == {"text": "Custom?", "unit": "kg"}
        assert rnd["answer"] == "12.50"
        lobby.close()

    run(scenario())


# ---- trading --------------------------------------------------------------


def test_full_round_flow():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        alice, bob, carol = join(lobby, "Alice"), join(lobby, "Bob"), join(lobby, "Carol")
        h.do(lobby, type="add_question", text="How many?", answer=100)
        h.do(lobby, type="start_round")
        assert lobby.state is LobbyState.ROUND
        assert "answer" not in alice.last("round")

        alice.do(lobby, type="order", side="bid", price="90")
        alice.do(lobby, type="order", side="ask", price=110)
        assert alice.last("you")["bid"] == "90" and alice.last("you")["ask"] == "110"
        assert bob.last("book")["best_bid"] == "90"

        bob.do(lobby, type="order", side="bid", price="115.5")  # lifts Alice's ask at 110
        assert bob.last("you")["position"] == 1
        assert bob.last("you")["trades"] == [{"side": "buy", "price": "110"}]
        assert alice.last("you")["position"] == -1 and alice.last("you")["ask"] is None
        assert carol.last("book")["tape"][0]["price"] == "110"

        await asyncio.sleep(0.15)  # past the hint
        hint = carol.last("hint")
        assert hint == {
            "type": "hint",
            "round_no": 1,
            "hint": "inside",
            "best_bid": "90",
            "best_ask": None,
        }

        await asyncio.sleep(0.25)  # past the close
        assert lobby.state is LobbyState.RESULTS
        res = carol.last("results")
        assert res["answer"] == "100"
        pnl = {r["name"]: r["pnl"] for r in res["rows"]}
        assert pnl == {"Alice": "10", "Bob": "-10", "Carol": "0"}
        assert {r["name"]: r["rank"] for r in res["rows"]} == {"Alice": 1, "Carol": 2, "Bob": 3}
        lb = {r["name"]: r for r in res["leaderboard"]}
        assert lb["Alice"]["total_points"] == 1 and lb["Alice"]["round_pnl"] == "10"
        assert lb["Bob"]["total_pnl"] == "-10"

        alice.do(lobby, type="order", side="bid", price=1)
        assert alice.last("error")["message"] == "The market is closed."

        # Reconnecting in the results screen gets the results again.
        late = FakeConn()
        late.do(lobby, type="hello", token=alice.last("welcome")["token"])
        assert late.last("results")["round_no"] == 1

    run(scenario())


def test_self_cross_error_reaches_player():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        alice = join(lobby, "Alice")
        h.do(lobby, type="start_round")
        alice.do(lobby, type="order", side="ask", price=100)
        alice.do(lobby, type="order", side="bid", price=100)
        assert "your own ask" in alice.last("error")["message"]
        alice.do(lobby, type="cancel", side="both")
        assert alice.last("you")["ask"] is None
        lobby.close()

    run(scenario())


def test_late_joiner_watches_then_scores_missed_round():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        join(lobby, "Alice")
        h.do(lobby, type="start_round")
        late = join(lobby, "Late")
        assert late.last("round")["participant"] is False
        late.do(lobby, type="order", side="bid", price=1)
        assert "watching" in late.last("error")["message"]
        await asyncio.sleep(0.4)
        lb = {r["name"]: r for r in late.last("results")["leaderboard"]}
        assert lb["Late"]["missed"] and lb["Late"]["total_points"] == 2  # 1 played + 1
        assert lb["Alice"]["total_points"] == 1

    run(scenario())


def test_disconnected_player_is_still_ranked_and_keeps_orders():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        alice, bob = join(lobby, "Alice"), join(lobby, "Bob")
        h.do(lobby, type="add_question", text="How many?", answer=100)
        h.do(lobby, type="start_round")
        alice.do(lobby, type="order", side="ask", price=50)
        lobby.detach(alice)
        bob.do(lobby, type="order", side="bid", price=50)  # still trades with Alice
        await asyncio.sleep(0.4)
        pnl = {r["name"]: r["pnl"] for r in bob.last("results")["rows"]}
        assert pnl == {"Bob": "50", "Alice": "-50"}

    run(scenario())


def test_rate_limit():
    async def scenario():
        settings = Settings(round_seconds=5, hint_seconds=1, book_interval=0, order_burst=3)
        lobby = make_lobby(settings=settings, clock=lambda: 1000.0)
        h = host(lobby)
        alice = join(lobby, "Alice")
        h.do(lobby, type="start_round")
        for price in range(1, 6):
            alice.do(lobby, type="order", side="bid", price=price)
        assert [m["message"] for m in alice.all("error")] == ["Slow down: too many orders."] * 2
        lobby.close()

    run(scenario())


def test_book_broadcasts_are_coalesced():
    async def scenario():
        lobby = make_lobby(settings=Settings(round_seconds=5, hint_seconds=1, book_interval=0.1))
        h = host(lobby)
        alice = join(lobby, "Alice")
        h.do(lobby, type="start_round")
        before = len(h.all("book"))
        for price in range(1, 6):
            alice.do(lobby, type="order", side="bid", price=price)
        await asyncio.sleep(0.15)
        books = h.all("book")[before:]
        assert 1 <= len(books) <= 2
        assert books[-1]["best_bid"] == "5"
        lobby.close()

    run(scenario())


def test_kick():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        alice, bob = join(lobby, "Alice"), join(lobby, "Bob")
        h.do(lobby, type="start_round")
        alice.do(lobby, type="order", side="bid", price=5)
        bob.do(lobby, type="kick", player_id="p1")
        assert bob.last("error")["message"] == "Only the host can do that."
        h.do(lobby, type="kick", player_id="p1")
        assert alice.closed and alice.last("kicked")
        assert h.last("book")["best_bid"] is None
        assert [p["name"] for p in h.last("lobby")["players"]] == ["Bob"]
        lobby.close()

    run(scenario())


def test_second_round_uses_new_question_and_accumulates():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        join(lobby, "Alice")
        h.do(lobby, type="start_round")
        q1 = h.last("round")["question"]
        h.do(lobby, type="start_round")
        assert "already running" in h.last("error")["message"]
        await asyncio.sleep(0.4)
        h.do(lobby, type="start_round")
        assert h.last("round")["round_no"] == 2 and h.last("round")["question"] != q1
        await asyncio.sleep(0.4)
        assert h.last("results")["leaderboard"][0]["total_points"] == 2
        h.do(lobby, type="start_round")
        assert "No questions left" in h.last("error")["message"]

    run(scenario())


# ---- manager --------------------------------------------------------------


def test_manager_create_get_and_cleanup():
    t = [0.0]
    manager = LobbyManager(Settings(lobby_idle_seconds=10), BANK, clock=lambda: t[0])
    lobby = manager.create(HostType.PASSIVE)
    assert len(lobby.code) == 5 and manager.get(lobby.code.lower()) is lobby
    t[0] = 100.0
    manager.cleanup()
    assert manager.get(lobby.code) is None


def test_manager_playing_host_needs_name():
    manager = LobbyManager(Settings(), BANK)
    with pytest.raises(LobbyError):
        manager.create(HostType.PLAYING)


def test_quote_history_for_market_chart():
    async def scenario():
        lobby = make_lobby(settings=Settings(round_seconds=5, hint_seconds=1, book_interval=0))
        h = host(lobby)
        alice, bob = join(lobby, "Alice"), join(lobby, "Bob")
        h.do(lobby, type="start_round")
        alice.do(lobby, type="order", side="bid", price=90)
        alice.do(lobby, type="order", side="bid", price=95)
        bob.do(lobby, type="order", side="bid", price=80)  # top of book unchanged: not recorded
        bob.do(lobby, type="order", side="ask", price=110)
        alice.do(lobby, type="order", side="bid", price=110)  # lifts Bob's ask
        rnd = lobby.round
        assert [(b, a) for _, b, a in rnd.quotes] == [
            (9000, None),
            (9500, None),
            (9500, 11000),
            (8000, None),  # Alice's 95 bid replaced by a filled order; Bob's 80 is best
        ]
        assert [p for _, p in rnd.trade_log] == [11000]
        assert h.last("book")["t"] >= rnd.started_at

        # A host reconnecting mid-round gets the whole history.
        again = host(lobby)
        hist = again.last("history")
        assert hist["round_no"] == 1 and hist["ends_at"] == rnd.ends_at and hist["hint"] is None
        assert hist["quotes"][2][1:] == ["95", "110"]
        assert hist["quotes"][0][2] is None
        assert [p for _, p in hist["trades"]] == ["110"]
        # Players don't get it.
        late_player = FakeConn()
        late_player.do(lobby, type="hello", token=alice.last("welcome")["token"])
        assert not late_player.all("history")
        lobby.close()

    run(scenario())


def test_history_survives_into_results_but_not_closing_cancels():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        alice = join(lobby, "Alice")
        h.do(lobby, type="start_round")
        alice.do(lobby, type="order", side="ask", price=120)
        await asyncio.sleep(0.4)  # round closes, which cancels every order
        assert lobby.state is LobbyState.RESULTS
        assert [(b, a) for _, b, a in lobby.round.quotes] == [(None, 12000)]
        again = host(lobby)
        assert again.last("history")["quotes"][0][2] == "120"

    run(scenario())


def test_fixed_number_of_rounds_and_new_game():
    async def scenario():
        lobby = make_lobby(total_rounds=2)
        h = host(lobby)
        alice = join(lobby, "Alice")
        assert h.last("lobby")["total_rounds"] == 2 and not h.last("lobby")["game_over"]

        h.do(lobby, type="start_round")
        assert alice.last("round")["total_rounds"] == 2
        await asyncio.sleep(0.4)
        assert alice.last("results")["final"] is False
        assert not h.last("lobby")["game_over"]

        h.do(lobby, type="start_round")
        await asyncio.sleep(0.4)
        res = alice.last("results")
        assert res["round_no"] == 2 and res["final"] is True
        assert h.last("lobby")["game_over"] is True

        h.do(lobby, type="start_round")
        assert "last round" in h.last("error")["message"]
        alice.do(lobby, type="new_game")
        assert alice.last("error")["message"] == "Only the host can do that."

        h.do(lobby, type="new_game")
        info = alice.last("lobby")
        assert info["state"] == "waiting" and info["rounds_played"] == 0
        assert not info["game_over"] and info["round_no"] == 0
        assert lobby.games_played == 1

        # Questions don't repeat across games in the same lobby: the bank only has 2.
        h.do(lobby, type="start_round")
        assert "No questions left" in h.last("error")["message"]

    run(scenario())


def test_new_game_resets_leaderboard_but_keeps_players():
    async def scenario():
        lobby = make_lobby(total_rounds=1)
        h = host(lobby)
        join(lobby, "Alice")
        join(lobby, "Bob")
        h.do(lobby, type="start_round")
        await asyncio.sleep(0.4)
        assert lobby.leaderboard.rounds_played == 1
        h.do(lobby, type="new_game")
        assert lobby.leaderboard.rounds_played == 0
        assert sorted(r.player_id for r in lobby.leaderboard.rows()) == ["p1", "p2"]
        assert all(r.total_points == 0 for r in lobby.leaderboard.rows())
        assert [p["name"] for p in h.last("lobby")["players"]] == ["Alice", "Bob"]

    run(scenario())


def test_unlimited_rounds_never_final():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        join(lobby, "Alice")
        h.do(lobby, type="start_round")
        await asyncio.sleep(0.4)
        res = h.last("results")
        assert res["total_rounds"] is None and res["final"] is False
        assert h.last("lobby")["game_over"] is False

    run(scenario())


@pytest.mark.parametrize("bad", [0, 101])
def test_total_rounds_bounds(bad):
    with pytest.raises(LobbyError):
        make_lobby(total_rounds=bad)


def test_results_include_biggest_trade():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        ann, ben, cat = join(lobby, "Ann"), join(lobby, "Ben"), join(lobby, "Cat")
        h.do(lobby, type="add_question", text="How many?", answer=100)
        h.do(lobby, type="start_round")
        ben.do(lobby, type="order", side="ask", price=80)
        ann.do(lobby, type="order", side="bid", price=80)  # Ann buys at 80: +20 / Ben -20
        cat.do(lobby, type="order", side="bid", price=110)
        ben.do(lobby, type="order", side="ask", price=110)  # Ben sells at 110: +10 / Cat -10
        await asyncio.sleep(0.4)
        res = h.last("results")
        assert res["trade_count"] == 2
        assert res["biggest_trade"] == {
            "buyer_id": "p1",
            "buyer": "Ann",
            "seller_id": "p2",
            "seller": "Ben",
            "price": "80",
            "profit": "20",
            "winner": "buyer",
        }
        # Each player can work out their own best/worst from their trades.
        assert ben.last("you")["trades"] == [
            {"side": "sell", "price": "80"},
            {"side": "sell", "price": "110"},
        ]

    run(scenario())


def test_no_trades_no_biggest_trade():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        join(lobby, "Ann")
        h.do(lobby, type="start_round")
        await asyncio.sleep(0.4)
        assert h.last("results")["biggest_trade"] is None
        assert h.last("results")["trade_count"] == 0

    run(scenario())


# ---- skipping a round -------------------------------------------------------


def test_skip_first_round_voids_it_and_goes_back_to_waiting():
    async def scenario():
        lobby = make_lobby(total_rounds=5)
        h = host(lobby)
        alice, bob = join(lobby, "Alice"), join(lobby, "Bob")
        h.do(lobby, type="add_question", text="Trivial?", answer=7)
        h.do(lobby, type="start_round")
        alice.do(lobby, type="order", side="bid", price="5")
        bob.do(lobby, type="order", side="ask", price="5")  # a trade that gets voided
        alice.do(lobby, type="skip_round")
        assert alice.last("error")["message"] == "Only the host can do that."

        h.do(lobby, type="skip_round")
        assert lobby.state is LobbyState.WAITING and lobby.round is None
        skipped = bob.last("skipped")
        assert skipped["question"]["text"] == "Trivial?" and skipped["answer"] == "7"
        assert bob.last("lobby")["state"] == "waiting" and bob.last("lobby")["rounds_played"] == 0
        assert bob.last("you")["position"] == 0
        await asyncio.sleep(0.4)  # the round clock was cancelled: no results arrive
        assert not bob.all("results")

        h.do(lobby, type="start_round")  # the next round is round 1 again, new question
        assert h.last("round")["round_no"] == 1
        assert h.last("round")["question"]["text"] != "Trivial?"
        h.do(lobby, type="skip_round")
        h.do(lobby, type="skip_round")
        assert h.last("error")["message"] == "No round is running."
        lobby.close()

    run(scenario())


def test_skip_later_round_restores_previous_results():
    async def scenario():
        lobby = make_lobby()
        h = host(lobby)
        alice = join(lobby, "Alice")
        h.do(lobby, type="start_round")
        await asyncio.sleep(0.4)
        assert lobby.state is LobbyState.RESULTS
        h.do(lobby, type="start_round")
        assert h.last("round")["round_no"] == 2
        h.do(lobby, type="skip_round")
        assert lobby.state is LobbyState.RESULTS
        assert alice.last("lobby")["state"] == "results"
        assert alice.last("results")["round_no"] == 1
        assert h.last("history")["round_no"] == 1  # host chart shows round 1 again
        assert lobby.leaderboard.rounds_played == 1
        lobby.close()

    run(scenario())
