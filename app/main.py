"""FastAPI entry point: HTTP routes and the WebSocket endpoint."""

from __future__ import annotations

import asyncio
import io
import json
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal

import segno
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import Settings
from app.lobby import Connection, HostType, LobbyError, LobbyManager, Message
from app.protocol import MAX_MESSAGE_CHARS
from app.questions import load_bank

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
OUTBOX_LIMIT = 500  # queued messages per connection before we drop a slow client


class CreateLobby(BaseModel):
    host_type: Literal["passive", "playing"]
    host_name: str | None = Field(default=None, max_length=100)
    rounds: int | None = Field(default=None, ge=1, le=100)  # None = unlimited


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    manager = LobbyManager(settings, load_bank())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        for lobby in list(manager.lobbies.values()):
            lobby.close()

    app = FastAPI(title="Beta Sigma MM Game", lifespan=lifespan)
    app.state.settings = settings
    app.state.manager = manager

    @app.middleware("http")
    async def revalidate_pages_and_assets(request: Request, call_next):
        """Make browsers check for a new version of pages and static files every time.

        Without this, browsers guess a cache lifetime and can keep showing the
        old page or script after a deploy. Unchanged files still come back as a
        cheap 304 thanks to their ETag / Last-Modified.
        """
        response = await call_next(request)
        path = request.url.path
        if path == "/" or path.startswith(("/j/", "/host/", "/static/")):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        """Liveness check used by the hosting platform."""
        return {"status": "ok"}

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/j/{code}", include_in_schema=False)
    def play_page(code: str) -> FileResponse:
        """Player page; the lobby code is read from the URL by the page itself."""
        return FileResponse(STATIC_DIR / "play.html")

    @app.get("/host/{code}", include_in_schema=False)
    def host_page(code: str) -> FileResponse:
        """Host screen (QR code, controls, projector view). Needs the host token."""
        return FileResponse(STATIC_DIR / "host.html")

    def join_url(request: Request, code: str) -> str:
        base = settings.public_url or str(request.base_url).rstrip("/")
        return f"{base}/j/{code}"

    @app.get("/qr/{code}.svg", include_in_schema=False)
    def qr_code(code: str, request: Request) -> Response:
        lobby = manager.get(code)
        if lobby is None:
            raise HTTPException(status_code=404, detail="Lobby not found.")
        buffer = io.BytesIO()
        segno.make(join_url(request, lobby.code), error="m").save(
            buffer, kind="svg", scale=10, border=2, dark="#000", light="#fff", xmldecl=False
        )
        return Response(
            buffer.getvalue(),
            media_type="image/svg+xml",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @app.post("/api/lobbies")
    def create_lobby(body: CreateLobby) -> dict[str, str | None]:
        try:
            lobby = manager.create(HostType(body.host_type), body.host_name, body.rounds)
        except LobbyError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        player = lobby.players.get(lobby.host_player_id or "")
        return {
            "code": lobby.code,
            "host_token": lobby.host_token,
            "player_token": player.token if player else None,
        }

    @app.get("/api/lobbies/{code}")
    def get_lobby(code: str, request: Request) -> dict[str, str | int | None]:
        lobby = manager.get(code)
        if lobby is None:
            raise HTTPException(status_code=404, detail="Lobby not found.")
        return {
            "code": lobby.code,
            "host_type": lobby.host_type.value,
            "state": lobby.state.value,
            "players": len(lobby.players),
            "total_rounds": lobby.total_rounds,
            "join_url": join_url(request, lobby.code),
        }

    @app.websocket("/ws/{code}")
    async def ws_endpoint(websocket: WebSocket, code: str) -> None:
        await websocket.accept()
        lobby = manager.get(code)
        if lobby is None:
            await websocket.send_text(
                json.dumps({"type": "error", "message": "Lobby not found.", "fatal": True})
            )
            await websocket.close(code=4404)
            return
        conn = WSConnection(websocket)
        sender = asyncio.create_task(conn.run_sender())
        receiver = asyncio.create_task(_receive_loop(websocket, lobby, conn))
        try:
            await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (sender, receiver):
                task.cancel()
            lobby.detach(conn)
            with suppress(Exception):
                await websocket.close()

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


class WSConnection(Connection):
    """Connection backed by a WebSocket, with a bounded outgoing queue."""

    def __init__(self, websocket: WebSocket) -> None:
        super().__init__()
        self.websocket = websocket
        self.outbox: asyncio.Queue[str | None] = asyncio.Queue(maxsize=OUTBOX_LIMIT)
        self.closed = False

    def send(self, msg: Message) -> None:
        if self.closed:
            return
        try:
            self.outbox.put_nowait(json.dumps(msg))
        except asyncio.QueueFull:
            self.close()  # too slow to keep up; it can reconnect and resync

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        with suppress(asyncio.QueueFull):
            self.outbox.put_nowait(None)

    async def run_sender(self) -> None:
        while True:
            item = await self.outbox.get()
            if item is None:
                break
            await self.websocket.send_text(item)
            if self.closed and self.outbox.empty():
                break
        await self.websocket.close()


async def _receive_loop(websocket: WebSocket, lobby, conn: WSConnection) -> None:
    try:
        while not conn.closed:
            raw = await websocket.receive_text()
            if len(raw) > MAX_MESSAGE_CHARS:
                conn.send({"type": "error", "message": "Message too large."})
                continue
            lobby.handle_raw(conn, raw)
    except (WebSocketDisconnect, KeyError, RuntimeError):
        return


app = create_app()
