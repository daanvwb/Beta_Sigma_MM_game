"""Runtime settings, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    return float(raw) if raw else default


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


@dataclass(frozen=True)  # no slots: from_env reads class-level defaults
class Settings:
    round_seconds: float = 180.0  # length of a round
    hint_seconds: float = 60.0  # when the inside/outside hint is given
    book_interval: float = 0.1  # min seconds between order book broadcasts per lobby
    public_url: str = ""  # base URL used in join links / QR codes; empty = use request URL
    max_players: int = 100  # per lobby
    max_lobbies: int = 50
    lobby_idle_seconds: float = 6 * 3600  # empty lobbies older than this are removed
    orders_per_second: float = 10.0  # rate limit per player (sustained)
    order_burst: int = 20  # rate limit per player (burst)

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            round_seconds=_float("ROUND_SECONDS", cls.round_seconds),
            hint_seconds=_float("HINT_SECONDS", cls.hint_seconds),
            book_interval=_float("BOOK_INTERVAL", cls.book_interval),
            public_url=os.environ.get("PUBLIC_URL", "").rstrip("/"),
            max_players=_int("MAX_PLAYERS", cls.max_players),
            max_lobbies=_int("MAX_LOBBIES", cls.max_lobbies),
        )
