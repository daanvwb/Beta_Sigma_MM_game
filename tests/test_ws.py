"""End-to-end tests over real WebSockets using FastAPI's TestClient."""

import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture
def client():
    app = create_app(Settings(round_seconds=0.6, hint_seconds=0.2, book_interval=0))
    with TestClient(app) as c:
        yield c


def recv_until(ws, type_: str, where=lambda m: True, limit: int = 50) -> dict:
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == type_ and where(msg):
            return msg
    raise AssertionError(f"no {type_!r} message")


def test_create_and_lookup_lobby(client):
    r = client.post("/api/lobbies", json={"host_type": "passive"})
    assert r.status_code == 200
    code = r.json()["code"]
    info = client.get(f"/api/lobbies/{code.lower()}").json()
    assert info == {
        "code": code,
        "host_type": "passive",
        "state": "waiting",
        "players": 0,
        "total_rounds": None,
        "join_url": f"http://testserver/j/{code}",
    }
    assert client.get("/api/lobbies/ZZZZZ").status_code == 404
    assert client.post("/api/lobbies", json={"host_type": "playing"}).status_code == 400


def test_unknown_lobby_ws(client):
    with client.websocket_connect("/ws/NOPE1") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error" and msg["fatal"]


def test_round_over_websockets(client):
    created = client.post("/api/lobbies", json={"host_type": "playing", "host_name": "Hosty"})
    data = created.json()
    code = data["code"]
    with (
        client.websocket_connect(f"/ws/{code}") as host,
        client.websocket_connect(f"/ws/{code}") as bob,
    ):
        host.send_json({"type": "hello", "host_token": data["host_token"]})
        welcome = recv_until(host, "welcome")
        assert welcome["is_host"] and welcome["name"] == "Hosty"

        bob.send_json({"type": "hello", "name": "Bob"})
        assert recv_until(bob, "welcome")["name"] == "Bob"

        host.send_json({"type": "start_round"})
        rnd = recv_until(bob, "round")
        assert rnd["participant"] and "answer" not in rnd
        assert rnd["ends_at"] > rnd["server_now"]

        host.send_json({"type": "order", "side": "ask", "price": "10"})
        recv_until(host, "you")
        bob.send_json({"type": "order", "side": "bid", "price": 12})
        you = recv_until(bob, "you", lambda m: m["trades"])
        assert you["position"] == 1 and you["trades"] == [{"side": "buy", "price": "10"}]

        bob.send_json({"type": "ping", "t": 1.5})
        pong = recv_until(bob, "pong")
        assert pong["t"] == 1.5 and abs(pong["server_now"] - time.time()) < 5

        recv_until(bob, "hint")
        res = recv_until(bob, "results")
        assert res["round_no"] == 1
        assert {r["name"] for r in res["leaderboard"]} == {"Hosty", "Bob"}


def test_qr_code_and_host_page(client):
    code = client.post("/api/lobbies", json={"host_type": "passive"}).json()["code"]
    qr = client.get(f"/qr/{code}.svg")
    assert qr.status_code == 200
    assert qr.headers["content-type"] == "image/svg+xml"
    assert qr.text.lstrip().startswith("<svg")
    assert client.get("/qr/ZZZZZ.svg").status_code == 404
    assert 'src="/static/js/host.js"' in client.get(f"/host/{code}").text


def test_public_url_used_for_join_link():
    app = create_app(Settings(public_url="https://mm.example.test"))
    with TestClient(app) as c:
        code = c.post("/api/lobbies", json={"host_type": "passive"}).json()["code"]
        assert c.get(f"/api/lobbies/{code}").json()["join_url"] == (
            f"https://mm.example.test/j/{code}"
        )


def test_create_lobby_with_fixed_rounds(client):
    r = client.post("/api/lobbies", json={"host_type": "passive", "rounds": 10})
    assert client.get(f"/api/lobbies/{r.json()['code']}").json()["total_rounds"] == 10
    for bad in (0, 101, "ten"):
        assert (
            client.post("/api/lobbies", json={"host_type": "passive", "rounds": bad}).status_code
            == 422
        )
