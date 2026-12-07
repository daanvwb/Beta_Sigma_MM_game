"""End-to-end tests through HTTP and WebSockets, like a real phone would talk to the server."""

from decimal import Decimal

import pytest
from starlette.testclient import TestClient

from mmgame.questions import Question
from mmgame.server import GameServer, create_app

BANK = [Question(id=f"q{i}", text=f"Question {i}?", answer=Decimal(150)) for i in range(3)]


@pytest.fixture
def client():
    with TestClient(create_app(GameServer(bank=BANK, public_url="https://example.test"))) as c:
        yield c


def until(ws, predicate, limit=50):
    """Read messages until one matches."""
    for _ in range(limit):
        msg = ws.receive_json()
        if predicate(msg):
            return msg
    raise AssertionError("expected message never arrived")


def state_where(ws, predicate):
    return until(ws, lambda m: m["type"] == "state" and predicate(m))


def create(client, host_type="playing", **settings):
    r = client.post("/api/lobbies", json={"host_name": "alice", "host_type": host_type, "settings": settings})
    assert r.status_code == 200, r.text
    return r.json()


def join(client, pin, name):
    r = client.post(f"/api/lobbies/{pin}/join", json={"name": name})
    assert r.status_code == 200, r.text
    return r.json()


def test_pages_and_static_files(client):
    for path in ["/", "/play", "/screen", "/static/style.css", "/static/common.js", "/static/play.js",
                 "/static/screen.js", "/static/index.js"]:
        assert client.get(path).status_code == 200, path


def test_config_and_qr(client):
    assert client.get("/api/config").json() == {"public_url": "https://example.test"}
    r = client.get("/api/qr.svg", params={"text": "https://example.test/?pin=1234"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert client.get("/api/qr.svg").status_code == 400


def test_create_and_join_errors(client):
    assert client.post("/api/lobbies", json={"host_name": "", "host_type": "playing"}).status_code == 400
    assert client.post("/api/lobbies", json={"host_name": "x", "host_type": "nope"}).status_code == 400
    assert client.post("/api/lobbies", json={"host_name": "x", "host_type": "playing",
                                             "settings": {"num_rounds": 0}}).status_code == 400
    lobby = create(client)
    assert client.post(f"/api/lobbies/{lobby['pin']}/join", json={"name": "ALICE"}).status_code == 400
    assert client.post("/api/lobbies/0000/join", json={"name": "bob"}).status_code == 404
    assert client.get(f"/api/lobbies/{lobby['pin']}").json()["phase"] == "lobby"
    assert client.get("/api/lobbies/0000").status_code == 404


def test_bad_token_and_unknown_lobby_are_fatal(client):
    lobby = create(client)
    with client.websocket_connect(f"/ws/{lobby['pin']}?token=wrong") as ws:
        assert ws.receive_json()["type"] == "fatal"
    with client.websocket_connect("/ws/0000?screen=1") as ws:
        assert ws.receive_json()["type"] == "fatal"


def test_full_round_over_websockets(client):
    lobby = create(client)
    pin = lobby["pin"]
    bob = join(client, pin, "bob")

    with client.websocket_connect(f"/ws/{pin}?token={lobby['token']}") as alice_ws, \
         client.websocket_connect(f"/ws/{pin}?token={bob['token']}") as bob_ws, \
         client.websocket_connect(f"/ws/{pin}?screen=1") as screen:

        s = state_where(alice_ws, lambda m: len(m["players"]) == 2 and all(p["connected"] for p in m["players"]))
        assert s["you"]["is_host"] and s["host"]["questions_left"] == 3

        # Only the host can start.
        bob_ws.send_json({"type": "host", "action": "start", "id": 1})
        assert until(bob_ws, lambda m: m["type"] == "error")["id"] == 1

        alice_ws.send_json({"type": "host", "action": "start", "id": 2})
        until(alice_ws, lambda m: m.get("type") == "reply" and m["id"] == 2)
        state_where(screen, lambda m: m["phase"] == "round")

        bob_ws.send_json({"type": "quote", "bid": "140", "ask": "155,5", "id": 3})
        until(bob_ws, lambda m: m.get("type") == "reply" and m["id"] == 3)
        s = state_where(screen, lambda m: m["round"] and m["round"]["best_ask"] == 155.5)
        assert s["round"]["best_bid"] == 140

        # Price moved protection: alice saw 150 but the ask is 155.50.
        alice_ws.send_json({"type": "buy", "price": 150, "id": 4})
        assert "moved" in until(alice_ws, lambda m: m["type"] == "error")["message"]

        alice_ws.send_json({"type": "buy", "price": 155.5, "id": 5})
        s = state_where(alice_ws, lambda m: m["round"] and m["round"].get("me", {}).get("position") == 1)
        assert s["round"]["trades"][0]["price"] == 155.5

        alice_ws.send_json({"type": "host", "action": "end_round"})
        s = state_where(screen, lambda m: m["phase"] == "results")
        result = s["result"]
        assert result["answer"] == 150
        assert [(r["name"], r["pnl"]) for r in result["ranking"]] == [("bob", 5.5), ("alice", -5.5)]

        bob_s = state_where(bob_ws, lambda m: m["phase"] == "results")
        assert bob_s["leaderboard"][0]["name"] == "bob"


def test_bad_messages_get_errors(client):
    lobby = create(client)
    with client.websocket_connect(f"/ws/{lobby['pin']}?token={lobby['token']}") as ws:
        ws.send_text("not json")
        assert until(ws, lambda m: m["type"] == "error")["message"] == "Bad message."
        ws.send_json({"type": "teleport"})
        assert until(ws, lambda m: m["type"] == "error")
        ws.send_json({"type": "buy", "price": 1})
        assert "closed" in until(ws, lambda m: m["type"] == "error")["message"]
    with client.websocket_connect(f"/ws/{lobby['pin']}?screen=1") as ws:
        ws.send_json({"type": "buy", "price": 1})
        assert until(ws, lambda m: m["type"] == "error")


def test_removed_player_is_kicked(client):
    lobby = create(client)
    pin = lobby["pin"]
    bob = join(client, pin, "bob")
    with client.websocket_connect(f"/ws/{pin}?token={lobby['token']}") as alice_ws, \
         client.websocket_connect(f"/ws/{pin}?token={bob['token']}") as bob_ws:
        state_where(bob_ws, lambda m: True)
        alice_ws.send_json({"type": "host", "action": "remove_player", "player_id": bob["player_id"]})
        assert until(bob_ws, lambda m: m["type"] == "fatal")
    with client.websocket_connect(f"/ws/{pin}?token={bob['token']}") as ws:
        assert ws.receive_json()["type"] == "fatal"


def test_passive_host_writes_questions(client):
    lobby = create(client, host_type="passive")
    pin = lobby["pin"]
    bob, carol = join(client, pin, "bob"), join(client, pin, "carol")
    with client.websocket_connect(f"/ws/{pin}?token={lobby['token']}") as host_ws, \
         client.websocket_connect(f"/ws/{pin}?token={bob['token']}") as bob_ws:
        host_ws.send_json({"type": "host", "action": "add_question", "text": "Bridges in Leuven?", "answer": "42"})
        s = state_where(host_ws, lambda m: m["host"]["custom_questions"])
        assert s["host"]["custom_questions"][0]["answer"] == 42
        b = state_where(bob_ws, lambda m: True)
        assert "host" not in b

        host_ws.send_json({"type": "host", "action": "start"})
        s = state_where(host_ws, lambda m: m["phase"] == "round")
        assert s["round"]["question"] == "Bridges in Leuven?"
        assert s["host"]["answer"] == 42
        b = state_where(bob_ws, lambda m: m["phase"] == "round")
        assert "host" not in b and "answer" not in b["round"]
