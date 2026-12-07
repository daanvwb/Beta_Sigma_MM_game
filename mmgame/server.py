"""The web server: HTTP pages, a small JSON API and one WebSocket per client.

How it fits together:

- ``POST /api/lobbies`` creates a lobby (a ``Game``) and returns its PIN and the
  host's secret token. ``POST /api/lobbies/{pin}/join`` does the same for a
  player. The browser keeps the token in localStorage, so a reload or a locked
  phone reconnects as the same player.
- Each client then opens ``/ws/{pin}?token=...`` (or ``?screen=1`` for the big
  screen). It sends actions as JSON, like ``{"type": "buy", "price": 101}``, and
  receives a full ``state`` snapshot (see ``views.py``) after every change.
- Each lobby has a ticker task that calls ``game.tick()`` 10 times a second,
  so the hint, the end of the round and the next round happen on time.

All game logic runs on the single asyncio event loop and never awaits in the
middle of a change, so there are no race conditions and no locks.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import random
from collections import deque
from collections.abc import Callable
from pathlib import Path

import segno
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from mmgame.game import Game, GameError, HostType, Player, Settings
from mmgame.orderbook import OrderRejected, Side
from mmgame.questions import Question, load_bank
from mmgame.views import player_view, screen_view

log = logging.getLogger("mmgame")

STATIC = Path(__file__).parent / "static"
TICK_SECONDS = 0.1
RESYNC_SECONDS = 5.0  # resend state now and then so client timers never drift
IDLE_LOBBY_SECONDS = 3 * 3600  # forget a lobby with nobody connected after this
MAX_LOBBIES = 50


class Connection:
    """One open WebSocket. A writer task sends it the latest state whenever woken up."""

    def __init__(self, ws: WebSocket, lobby: Lobby, player: Player | None):
        self.ws = ws
        self.lobby = lobby
        self.player = player  # None for the big screen
        self.wake = asyncio.Event()
        self.outbox: deque[dict] = deque()  # one-off messages (errors, replies)

    def send(self, message: dict) -> None:
        self.outbox.append(message)
        self.wake.set()

    async def writer(self) -> None:
        # Several changes in quick succession are coalesced into one snapshot,
        # built at send time, so a slow phone never gets a backlog.
        try:
            while True:
                await self.wake.wait()
                self.wake.clear()
                while self.outbox:
                    await self.ws.send_json(self.outbox.popleft())
                game = self.lobby.game
                state = screen_view(game) if self.player is None else player_view(game, self.player)
                await self.ws.send_json(state)
        except asyncio.CancelledError:
            raise
        except Exception:  # the socket closed underneath us; the reader cleans up
            return


class Lobby:
    def __init__(self, game: Game):
        self.game = game
        self.connections: set[Connection] = set()
        self.ticker: asyncio.Task | None = None

    def broadcast(self) -> None:
        for conn in self.connections:
            conn.wake.set()

    async def run_ticker(self, on_idle: Callable[[Lobby], None]) -> None:
        since_resync = 0.0
        while True:
            await asyncio.sleep(TICK_SECONDS)
            since_resync += TICK_SECONDS
            try:
                changed = self.game.tick()
            except Exception:
                log.exception("Error in game tick for lobby %s", self.game.pin)
                changed = True
            if changed or since_resync >= RESYNC_SECONDS:
                since_resync = 0.0
                self.broadcast()
            idle = self.game.clock() - self.game.last_activity
            if not self.connections and idle > IDLE_LOBBY_SECONDS:
                on_idle(self)
                return

    def handle(self, conn: Connection, msg: dict) -> None:
        """Apply one client message. Raises GameError/OrderRejected for the client to see."""
        game, player = self.game, conn.player
        if player is None:
            raise GameError("The big screen can't take actions.")
        pid = player.id
        kind = msg.get("type")

        if kind == "quote":
            game.quote(pid, msg.get("bid"), msg.get("ask"))
        elif kind == "pull":
            side = msg.get("side")
            game.pull(pid, Side(side) if side in ("bid", "ask") else None)
        elif kind == "buy":
            game.buy(pid, msg.get("price"))
        elif kind == "sell":
            game.sell(pid, msg.get("price"))
        elif kind == "host":
            self._host_action(pid, msg)
        elif kind == "ping":
            return
        else:
            raise GameError("Unknown action.")

    def _host_action(self, pid: str, msg: dict) -> None:
        game = self.game
        action = msg.get("action")
        simple = {
            "start": game.start,
            "end_round": game.end_round,
            "skip_question": game.skip_question,
            "next": game.next,
            "pause": game.pause,
            "resume": game.resume,
            "end_game": game.end_game,
            "play_again": game.play_again,
        }
        if action in simple:
            simple[action](pid)
        elif action == "settings":
            game.update_settings(pid, msg.get("settings") or {})
        elif action == "add_question":
            game.add_question(pid, msg.get("text"), msg.get("answer"), msg.get("source"))
        elif action == "remove_question":
            game.remove_question(pid, str(msg.get("id")))
        elif action == "remove_player":
            target = game.remove_player(pid, str(msg.get("player_id")))
            for c in list(self.connections):
                if c.player is not None and c.player.id == target.id:
                    c.send({"type": "fatal", "message": "The host removed you from the lobby."})
        else:
            raise GameError("Unknown host action.")


class GameServer:
    def __init__(
        self,
        bank: list[Question] | None = None,
        public_url: str | None = None,
        clock: Callable[[], float] | None = None,
    ):
        self.bank = bank if bank is not None else load_bank()
        self.public_url = public_url
        self.clock = clock
        self.lobbies: dict[str, Lobby] = {}
        self._rng = random.Random()

    # ------------------------------------------------------------- lobbies

    def _new_pin(self) -> str:
        while True:
            pin = str(self._rng.randint(1000, 9999))
            if pin not in self.lobbies:
                return pin

    def create_lobby(self, host_name: object, host_type: object, settings: dict | None) -> tuple[Lobby, Player]:
        if len(self.lobbies) >= MAX_LOBBIES:
            raise GameError("The server is full. Try again later.")
        try:
            host_type = HostType(host_type)
        except ValueError:
            raise GameError("Choose a playing or passive host.") from None
        kwargs = {"clock": self.clock} if self.clock else {}
        game = Game(self._new_pin(), host_name, host_type, self.bank, Settings.from_dict(settings), **kwargs)
        lobby = Lobby(game)
        self.lobbies[game.pin] = lobby
        lobby.ticker = asyncio.get_running_loop().create_task(lobby.run_ticker(self._forget))
        log.info("Lobby %s created by %s (%s host)", game.pin, game.host.name, host_type.value)
        return lobby, game.host

    def _forget(self, lobby: Lobby) -> None:
        log.info("Lobby %s closed after being idle", lobby.game.pin)
        self.lobbies.pop(lobby.game.pin, None)

    async def shutdown(self) -> None:
        for lobby in self.lobbies.values():
            if lobby.ticker:
                lobby.ticker.cancel()

    # -------------------------------------------------------------- routes

    async def api_config(self, request: Request) -> Response:
        return JSONResponse({"public_url": self.public_url})

    async def api_create(self, request: Request) -> Response:
        body = await _json_body(request)
        try:
            lobby, host = self.create_lobby(body.get("host_name"), body.get("host_type"), body.get("settings"))
        except GameError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return JSONResponse({"pin": lobby.game.pin, "token": host.token, "player_id": host.id})

    async def api_lobby(self, request: Request) -> Response:
        lobby = self.lobbies.get(request.path_params["pin"])
        if lobby is None:
            return JSONResponse({"error": "There's no game with that PIN."}, status_code=404)
        game = lobby.game
        return JSONResponse({"pin": game.pin, "phase": game.phase.value, "host_name": game.host.name})

    async def api_join(self, request: Request) -> Response:
        lobby = self.lobbies.get(request.path_params["pin"])
        if lobby is None:
            return JSONResponse({"error": "There's no game with that PIN."}, status_code=404)
        body = await _json_body(request)
        try:
            player = lobby.game.join(body.get("name"))
        except GameError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        lobby.broadcast()
        return JSONResponse({"pin": lobby.game.pin, "token": player.token, "player_id": player.id})

    async def api_qr(self, request: Request) -> Response:
        text = request.query_params.get("text", "")[:300]
        if not text:
            return Response(status_code=400)
        buffer = io.BytesIO()
        segno.make(text, error="m").save(buffer, kind="svg", scale=10, border=2, dark="#111", light="#fff")
        return Response(buffer.getvalue(), media_type="image/svg+xml")

    async def websocket(self, ws: WebSocket) -> None:
        await ws.accept()
        lobby = self.lobbies.get(ws.path_params["pin"])
        if lobby is None:
            await _close_fatal(ws, "This game doesn't exist anymore.")
            return
        player = None
        if ws.query_params.get("screen") != "1":
            player = lobby.game.player_by_token(ws.query_params.get("token"))
            if player is None:
                await _close_fatal(ws, "You're not in this game. Join again with the PIN.")
                return

        conn = Connection(ws, lobby, player)
        lobby.connections.add(conn)
        if player:
            lobby.game.connect(player.id)
        lobby.broadcast()
        writer = asyncio.create_task(conn.writer())
        try:
            while True:
                text = await ws.receive_text()
                if player and player.removed:
                    break
                try:
                    msg = json.loads(text)
                    if not isinstance(msg, dict):
                        raise ValueError
                except ValueError:
                    conn.send({"type": "error", "message": "Bad message."})
                    continue
                try:
                    lobby.handle(conn, msg)
                    if msg.get("id") is not None:
                        conn.send({"type": "reply", "id": msg["id"], "ok": True})
                except (GameError, OrderRejected) as e:
                    conn.send({"type": "error", "id": msg.get("id"), "message": str(e)})
                except Exception:
                    log.exception("Error handling %r in lobby %s", msg, lobby.game.pin)
                    conn.send({"type": "error", "id": msg.get("id"), "message": "Something went wrong."})
                lobby.broadcast()
        except WebSocketDisconnect:
            pass
        finally:
            lobby.connections.discard(conn)
            if player:
                lobby.game.disconnect(player.id)
            lobby.broadcast()
            if player and player.removed:
                # let the writer deliver the "removed" message before closing
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(_drain(conn), timeout=1)
            writer.cancel()
            with contextlib.suppress(Exception):
                await ws.close()


async def _drain(conn: Connection) -> None:
    while conn.outbox:
        await asyncio.sleep(0.01)


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


async def _close_fatal(ws: WebSocket, message: str) -> None:
    await ws.send_json({"type": "fatal", "message": message})
    await ws.close(code=4000)


def _page(name: str):
    async def endpoint(request: Request) -> Response:
        return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})

    return endpoint


def create_app(server: GameServer | None = None) -> Starlette:
    server = server or GameServer()

    @contextlib.asynccontextmanager
    async def lifespan(app):
        yield
        await server.shutdown()

    app = Starlette(
        routes=[
            Route("/", _page("index.html")),
            Route("/play", _page("play.html")),
            Route("/screen", _page("screen.html")),
            Route("/api/config", server.api_config),
            Route("/api/lobbies", server.api_create, methods=["POST"]),
            Route("/api/lobbies/{pin}", server.api_lobby),
            Route("/api/lobbies/{pin}/join", server.api_join, methods=["POST"]),
            Route("/api/qr.svg", server.api_qr),
            WebSocketRoute("/ws/{pin}", server.websocket),
            Mount("/static", StaticFiles(directory=STATIC), name="static"),
        ],
        lifespan=lifespan,
    )
    app.state.server = server
    return app
