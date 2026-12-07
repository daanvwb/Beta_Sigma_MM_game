"""Lobbies, players and rounds: the real-time game state machine.

Everything here runs on the server's single asyncio event loop. Command
handlers are synchronous (they mutate state and queue outgoing messages on
connections); only the round clock is an asyncio task.

Lobby states: waiting -> round -> results -> round -> results ...
"""

from __future__ import annotations

import asyncio
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.config import Settings
from app.orderbook import OrderBook, OrderError, Side, format_price, parse_price
from app.protocol import (
    AddQuestion,
    Cancel,
    Hello,
    Kick,
    NewGame,
    Ping,
    PlaceOrder,
    ProtocolError,
    RemoveQuestion,
    SkipRound,
    StartRound,
    parse_client_message,
)
from app.questions import Question, QuestionError, QuestionQueue
from app.scoring import Hint, Leaderboard, compute_hint, score_round

Message = dict[str, Any]

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
CODE_LENGTH = 5
MAX_NAME = 20
MAX_ROUNDS = 100  # upper bound for a fixed-length game
TAPE_LENGTH = 20
MAX_QUOTE_POINTS = 5000  # per round; beyond this the last point is overwritten


class LobbyError(Exception):
    """A request was refused. The message is safe to show to the user."""


class HostType(StrEnum):
    PASSIVE = "passive"  # runs the game, writes questions, doesn't trade
    PLAYING = "playing"  # trades, questions come only from the bank


class LobbyState(StrEnum):
    WAITING = "waiting"
    ROUND = "round"
    RESULTS = "results"


def now() -> float:
    return time.time()


def new_token() -> str:
    return secrets.token_urlsafe(24)


def clean_name(raw: str | None) -> str:
    name = " ".join((raw or "").split())
    if not name:
        raise LobbyError("Pick a username.")
    if len(name) > MAX_NAME:
        raise LobbyError(f"Usernames are at most {MAX_NAME} characters.")
    if not name.isprintable():
        raise LobbyError("That username has characters we can't show.")
    return name


class Connection:
    """One client connection. The transport (main.py) implements send/close."""

    def __init__(self) -> None:
        self.player_id: str | None = None
        self.is_host = False
        self.attached = False

    def send(self, msg: Message) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - overridden
        pass


@dataclass(slots=True)
class RateLimiter:
    rate: float
    burst: int
    tokens: float = 0.0
    last: float = 0.0

    def __post_init__(self) -> None:
        self.tokens = float(self.burst)

    def allow(self, t: float) -> bool:
        self.tokens = min(self.burst, self.tokens + (t - self.last) * self.rate)
        self.last = t
        if self.tokens >= 1:
            self.tokens -= 1
            return True
        return False


@dataclass(slots=True)
class Player:
    id: str
    name: str
    token: str
    limiter: RateLimiter
    conns: set[Connection] = field(default_factory=set)

    @property
    def connected(self) -> bool:
        return bool(self.conns)


@dataclass(slots=True)
class Round:
    number: int
    question: Question
    participants: list[str]
    started_at: float
    hint_at: float
    ends_at: float
    book: OrderBook = field(default_factory=OrderBook)
    trade_log: list[tuple[float, int]] = field(default_factory=list)  # (time, price)
    # Best bid/ask after every change, for the market chart: (time, bid, ask).
    quotes: list[tuple[float, int | None, int | None]] = field(default_factory=list)
    hint: Hint | None = None
    hint_bid: int | None = None
    hint_ask: int | None = None
    closed: bool = False
    task: asyncio.Task[None] | None = None


class Lobby:
    def __init__(
        self,
        code: str,
        host_type: HostType,
        questions: QuestionQueue,
        settings: Settings,
        *,
        host_name: str | None = None,
        total_rounds: int | None = None,
        clock: Callable[[], float] = now,
    ) -> None:
        if total_rounds is not None and not 1 <= total_rounds <= MAX_ROUNDS:
            raise LobbyError(f"Number of rounds must be between 1 and {MAX_ROUNDS}.")
        self.code = code
        self.total_rounds = total_rounds  # None = unlimited
        self.games_played = 0  # completed fixed-length games in this lobby
        self.host_type = HostType(host_type)
        self.questions = questions
        self.settings = settings
        self.clock = clock
        self.host_token = new_token()
        self.players: dict[str, Player] = {}
        self.names: dict[str, str] = {}  # every player id ever seen -> name
        self._by_token: dict[str, str] = {}
        self._next_player = 1
        self.state = LobbyState.WAITING
        self.round: Round | None = None
        self.leaderboard = Leaderboard()
        self.last_results: Message | None = None
        # What was on screen before the current round, restored if it is skipped.
        self._before_round: tuple[Round | None, Message | None, LobbyState] | None = None
        self.conns: set[Connection] = set()
        self.host_player_id: str | None = None
        self.last_activity = clock()
        self._book_flush: asyncio.TimerHandle | None = None
        self._last_book_sent = 0.0
        if self.host_type is HostType.PLAYING:
            self.host_player_id = self._add_player(clean_name(host_name)).id

    # ------------------------------------------------------------------
    # Connections
    # ------------------------------------------------------------------

    def handle_raw(self, conn: Connection, raw: str) -> None:
        """Entry point for every text frame received on a connection."""
        self.last_activity = self.clock()
        try:
            msg = parse_client_message(raw)
            if not conn.attached:
                if not isinstance(msg, Hello):
                    raise LobbyError("Say hello first.")
                self.attach(conn, msg)
                return
            self._dispatch(conn, msg)
        except (LobbyError, ProtocolError, OrderError, QuestionError) as exc:
            conn.send({"type": "error", "message": str(exc)})

    def attach(self, conn: Connection, hello: Hello) -> None:
        is_host = bool(hello.host_token) and secrets.compare_digest(
            hello.host_token or "", self.host_token
        )
        player: Player | None = None
        if hello.token and hello.token in self._by_token:
            player = self.players[self._by_token[hello.token]]
        elif is_host and self.host_player_id:
            player = self.players[self.host_player_id]
        elif hello.name is not None and not (is_host and self.host_type is HostType.PASSIVE):
            # A passive host writes the questions, so they can never trade.
            name = clean_name(hello.name)
            # Rejoining under the same name (new browser, lost token, socket that
            # never closed) takes the player back with their position and points.
            player = self._player_named(name) or self._add_player(name)
        elif not is_host:
            raise LobbyError("Pick a username.")

        conn.is_host = is_host
        conn.attached = True
        self.conns.add(conn)
        if player is not None:
            conn.player_id = player.id
            player.conns.add(conn)
        conn.send(
            {
                "type": "welcome",
                "code": self.code,
                "host_type": self.host_type.value,
                "is_host": is_host,
                "player_id": player.id if player else None,
                "name": player.name if player else None,
                "token": player.token if player else None,
                "server_now": self.clock(),
            }
        )
        self._send_snapshot(conn)
        self._broadcast_lobby()

    def detach(self, conn: Connection) -> None:
        if conn not in self.conns:
            return
        self.conns.discard(conn)
        if conn.player_id and conn.player_id in self.players:
            self.players[conn.player_id].conns.discard(conn)
        self.last_activity = self.clock()
        self._broadcast_lobby()

    def close(self) -> None:
        """Shut the lobby down (used when it is removed)."""
        if self.round and self.round.task:
            self.round.task.cancel()
        if self._book_flush:
            self._book_flush.cancel()
        for conn in list(self.conns):
            conn.close()
        self.conns.clear()

    def _player_named(self, name: str) -> Player | None:
        for player in self.players.values():
            if player.name.casefold() == name.casefold():
                if player.id == self.host_player_id:
                    raise LobbyError("That username is the host's. Pick another one.")
                return player
        return None

    def _add_player(self, name: str) -> Player:
        if len(self.players) >= self.settings.max_players:
            raise LobbyError("This lobby is full.")
        pid = f"p{self._next_player}"
        self._next_player += 1
        player = Player(
            pid,
            name,
            new_token(),
            RateLimiter(self.settings.orders_per_second, self.settings.order_burst),
        )
        self.players[pid] = player
        self.names[pid] = name
        self._by_token[player.token] = pid
        # Joining later counts every earlier round as missed (last place).
        self.leaderboard.add_player(pid)
        return player

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    def _dispatch(self, conn: Connection, msg: Any) -> None:
        match msg:
            case Hello():
                raise LobbyError("Already connected.")
            case Ping():
                conn.send({"type": "pong", "t": msg.t, "server_now": self.clock()})
            case PlaceOrder():
                self._place_order(conn, msg)
            case Cancel():
                self._cancel(conn, msg)
            case StartRound():
                self._require_host(conn)
                self.start_round()
            case AddQuestion():
                self._require_question_writer(conn)
                self.questions.add_custom(msg.text, msg.unit, msg.answer)
                self._send_queue()
            case RemoveQuestion():
                self._require_question_writer(conn)
                self.questions.remove_custom(msg.id)
                self._send_queue()
            case Kick():
                self._require_host(conn)
                self.kick(msg.player_id)
            case NewGame():
                self._require_host(conn)
                self.new_game()
            case SkipRound():
                self._require_host(conn)
                self.skip_round()

    def _require_host(self, conn: Connection) -> None:
        if not conn.is_host:
            raise LobbyError("Only the host can do that.")

    def _require_question_writer(self, conn: Connection) -> None:
        self._require_host(conn)
        if self.host_type is not HostType.PASSIVE:
            raise LobbyError("Only a passive host can write questions.")

    def _trading_player(self, conn: Connection) -> tuple[Player, Round]:
        rnd = self.round
        if self.state is not LobbyState.ROUND or rnd is None or rnd.closed:
            raise LobbyError("The market is closed.")
        if conn.player_id is None or conn.player_id not in rnd.participants:
            raise LobbyError("You're watching this round. You'll play from the next one.")
        return self.players[conn.player_id], rnd

    def _place_order(self, conn: Connection, msg: PlaceOrder) -> None:
        player, rnd = self._trading_player(conn)
        if not player.limiter.allow(self.clock()):
            raise LobbyError("Slow down: too many orders.")
        price = parse_price(msg.price)
        result = rnd.book.submit(player.id, Side(msg.side), price)
        if result.trade:
            rnd.trade_log.append((self.clock(), result.trade.price))
            for pid in {result.trade.buyer_id, result.trade.seller_id}:
                self._send_you(pid)
        else:
            self._send_you(player.id)
        self._book_changed()

    def _cancel(self, conn: Connection, msg: Cancel) -> None:
        player, rnd = self._trading_player(conn)
        sides = [Side.BID, Side.ASK] if msg.side == "both" else [Side(msg.side)]
        changed = [rnd.book.cancel(player.id, s) for s in sides]
        self._send_you(player.id)
        if any(changed):
            self._book_changed()

    def kick(self, player_id: str) -> None:
        player = self.players.pop(player_id, None)
        if player is None:
            raise LobbyError("No such player.")
        if player_id == self.host_player_id:
            self.players[player_id] = player
            raise LobbyError("The host can't kick themselves.")
        self._by_token.pop(player.token, None)
        self.leaderboard.remove_player(player_id)
        if self.round and not self.round.closed and player_id in self.round.participants:
            self.round.participants.remove(player_id)
            self.round.book.cancel_player(player_id)
            self._book_changed()
        for conn in list(player.conns):
            conn.send({"type": "kicked", "message": "The host removed you from the lobby."})
            conn.player_id = None
            conn.close()
        self._broadcast_lobby()

    # ------------------------------------------------------------------
    # Round lifecycle
    # ------------------------------------------------------------------

    @property
    def game_over(self) -> bool:
        """A fixed-length game has played its last round."""
        return (
            self.total_rounds is not None
            and self.leaderboard.rounds_played >= self.total_rounds
            and self.state is LobbyState.RESULTS
        )

    def new_game(self) -> None:
        """Start over: fresh leaderboard, same players and lobby, no repeated questions."""
        if self.state is LobbyState.ROUND:
            raise LobbyError("Wait for the current round to finish.")
        self.leaderboard = Leaderboard()
        for pid in self.players:
            self.leaderboard.add_player(pid)
        self.round = None
        self.last_results = None
        self.state = LobbyState.WAITING
        self.games_played += 1
        for pid in self.players:
            self._send_you(pid)
        self._broadcast_lobby()

    def start_round(self) -> Round:
        if self.state is LobbyState.ROUND:
            raise LobbyError("A round is already running.")
        if self.game_over:
            raise LobbyError("That was the last round. Start a new game to play again.")
        participants = list(self.players)
        if not participants:
            raise LobbyError("Wait for at least one player to join.")
        question = self.questions.next()
        t0 = self.clock()
        rnd = Round(
            number=self.leaderboard.rounds_played + 1,
            question=question,
            participants=participants,
            started_at=t0,
            hint_at=t0 + self.settings.hint_seconds,
            ends_at=t0 + self.settings.round_seconds,
        )
        self._before_round = (self.round, self.last_results, self.state)
        self.round = rnd
        self.state = LobbyState.ROUND
        self.last_results = None
        rnd.task = asyncio.get_running_loop().create_task(self._run_clock(rnd))
        self._broadcast_lobby()
        for conn in list(self.conns):
            conn.send(self._round_msg(conn))
            conn.send(self._book_msg())
            if conn.player_id:
                conn.send(self._you_msg(conn.player_id))
        if self.host_type is HostType.PASSIVE:
            self._send_queue()
        return rnd

    def skip_round(self) -> None:
        """Void the running round: trades are undone, nobody scores, it doesn't count."""
        rnd = self.round
        if rnd is None or rnd.closed or self.state is not LobbyState.ROUND:
            raise LobbyError("No round is running.")
        rnd.closed = True
        if rnd.task and rnd.task is not asyncio.current_task():
            rnd.task.cancel()
        if self._book_flush is not None:
            self._book_flush.cancel()
            self._book_flush = None
        self.round, self.last_results, self.state = self._before_round or (
            None,
            None,
            LobbyState.WAITING,
        )
        self._before_round = None
        q = rnd.question
        notice = {
            "type": "skipped",
            "round_no": rnd.number,
            "question": {"text": q.text, "unit": q.unit},
            "answer": format_price(q.answer),
        }
        for conn in list(self.conns):
            conn.send(notice)
            self._send_snapshot(conn)

    async def _run_clock(self, rnd: Round) -> None:
        await asyncio.sleep(max(0.0, rnd.hint_at - self.clock()))
        self.give_hint(rnd)
        await asyncio.sleep(max(0.0, rnd.ends_at - self.clock()))
        self.close_round(rnd)

    def give_hint(self, rnd: Round) -> None:
        if rnd.closed or rnd.hint is not None:
            return
        bid, ask = rnd.book.best_bid(), rnd.book.best_ask()
        rnd.hint_bid = bid.price if bid else None
        rnd.hint_ask = ask.price if ask else None
        rnd.hint = compute_hint(rnd.hint_bid, rnd.hint_ask, rnd.question.answer)
        self._broadcast(self._hint_msg(rnd))

    def close_round(self, rnd: Round) -> None:
        if rnd.closed:
            return
        if rnd.hint is None:
            self.give_hint(rnd)
        rnd.closed = True
        rnd.book.cancel_all()
        participants = [p for p in rnd.participants if p in self.players]
        scores = score_round(participants, rnd.book.trades, rnd.question.answer)
        self.leaderboard.record(scores, roster=list(self.players))
        self.state = LobbyState.RESULTS
        self.last_results = self._results_msg(rnd, scores)
        self._flush_book()
        self._broadcast(self.last_results)
        for pid in self.players:
            self._send_you(pid)
        self._broadcast_lobby()

    # ------------------------------------------------------------------
    # Outgoing messages
    # ------------------------------------------------------------------

    def _broadcast(self, msg: Message) -> None:
        for conn in list(self.conns):
            conn.send(msg)

    def _broadcast_lobby(self) -> None:
        self._broadcast(self._lobby_msg())

    def _send_snapshot(self, conn: Connection) -> None:
        """Everything a (re)connecting client needs to render the current screen."""
        conn.send(self._lobby_msg())
        rnd = self.round
        if rnd is not None and self.state is LobbyState.ROUND:
            conn.send(self._round_msg(conn))
            conn.send(self._book_msg())
            if rnd.hint is not None:
                conn.send(self._hint_msg(rnd))
        if rnd is not None and conn.is_host and self.state is not LobbyState.WAITING:
            conn.send(self._history_msg(rnd))
        if self.state is LobbyState.RESULTS and self.last_results:
            conn.send(self.last_results)
        if conn.player_id:
            conn.send(self._you_msg(conn.player_id))
        if conn.is_host and self.host_type is HostType.PASSIVE:
            conn.send(self._queue_msg())

    def _send_you(self, player_id: str) -> None:
        player = self.players.get(player_id)
        if player is None:
            return
        msg = self._you_msg(player_id)
        for conn in list(player.conns):
            conn.send(msg)

    def _send_queue(self) -> None:
        msg = self._queue_msg()
        for conn in list(self.conns):
            if conn.is_host:
                conn.send(msg)

    def _book_changed(self) -> None:
        """Record the new best quotes and broadcast the book (rate-limited)."""
        if self.round is not None and not self.round.closed:
            self._record_quotes(self.round)
        if self._book_flush is not None:
            return
        loop = asyncio.get_running_loop()
        wait = self._last_book_sent + self.settings.book_interval - loop.time()
        if wait <= 0:
            self._flush_book()
        else:
            self._book_flush = loop.call_later(wait, self._flush_book)

    def _record_quotes(self, rnd: Round) -> None:
        bid, ask = rnd.book.best_bid(), rnd.book.best_ask()
        point = (self.clock(), bid.price if bid else None, ask.price if ask else None)
        if rnd.quotes and rnd.quotes[-1][1:] == point[1:]:
            return  # top of book unchanged
        if len(rnd.quotes) >= MAX_QUOTE_POINTS:
            rnd.quotes[-1] = point
        else:
            rnd.quotes.append(point)

    def _flush_book(self) -> None:
        if self._book_flush is not None:
            self._book_flush.cancel()
            self._book_flush = None
        try:
            self._last_book_sent = asyncio.get_running_loop().time()
        except RuntimeError:
            pass
        if self.round is not None:
            self._broadcast(self._book_msg())

    def _lobby_msg(self) -> Message:
        participants = (
            set(self.round.participants)
            if self.round and self.state is LobbyState.ROUND
            else set(self.players)
        )
        return {
            "type": "lobby",
            "code": self.code,
            "host_type": self.host_type.value,
            "state": self.state.value,
            "round_no": self.round.number if self.round else 0,
            "rounds_played": self.leaderboard.rounds_played,
            "total_rounds": self.total_rounds,
            "game_over": self.game_over,
            "host_connected": any(c.is_host for c in self.conns),
            "players": [
                {
                    "id": p.id,
                    "name": p.name,
                    "connected": p.connected,
                    "is_host": p.id == self.host_player_id,
                    "participant": p.id in participants,
                }
                for p in self.players.values()
            ],
        }

    def _round_msg(self, conn: Connection) -> Message:
        rnd = self.round
        assert rnd is not None
        q = rnd.question
        msg: Message = {
            "type": "round",
            "round_no": rnd.number,
            "total_rounds": self.total_rounds,
            "question": {"text": q.text, "unit": q.unit},
            "server_now": self.clock(),
            "started_at": rnd.started_at,
            "hint_at": rnd.hint_at,
            "ends_at": rnd.ends_at,
            "participant": conn.player_id in rnd.participants,
        }
        # A passive host knows the answers anyway; a playing host must not see them.
        if conn.is_host and self.host_type is HostType.PASSIVE:
            msg["answer"] = format_price(q.answer)
        return msg

    def _book_msg(self) -> Message:
        rnd = self.round
        assert rnd is not None
        depth = rnd.book.depth()
        bid, ask = rnd.book.best_bid(), rnd.book.best_ask()
        return {
            "type": "book",
            "round_no": rnd.number,
            "bids": [[format_price(p), n] for p, n in depth["bids"]],
            "asks": [[format_price(p), n] for p, n in depth["asks"]],
            "best_bid": format_price(bid.price) if bid else None,
            "best_ask": format_price(ask.price) if ask else None,
            "tape": [
                {"price": format_price(p), "t": t}
                for t, p in reversed(rnd.trade_log[-TAPE_LENGTH:])
            ],
            "t": self.clock(),
            "trade_count": len(rnd.book.trades),
        }

    def _history_msg(self, rnd: Round) -> Message:
        """Full quote and trade history of a round, for the host's market chart."""

        def fmt(cents: int | None) -> str | None:
            return format_price(cents) if cents is not None else None

        return {
            "type": "history",
            "round_no": rnd.number,
            "started_at": rnd.started_at,
            "hint_at": rnd.hint_at,
            "ends_at": rnd.ends_at,
            "hint": rnd.hint.value if rnd.hint else None,
            "quotes": [[t, fmt(b), fmt(a)] for t, b, a in rnd.quotes],
            "trades": [[t, format_price(p)] for t, p in rnd.trade_log],
        }

    def _hint_msg(self, rnd: Round) -> Message:
        return {
            "type": "hint",
            "round_no": rnd.number,
            "hint": rnd.hint.value if rnd.hint else None,
            "best_bid": format_price(rnd.hint_bid) if rnd.hint_bid is not None else None,
            "best_ask": format_price(rnd.hint_ask) if rnd.hint_ask is not None else None,
        }

    def _you_msg(self, player_id: str) -> Message:
        rnd = self.round
        msg: Message = {
            "type": "you",
            "player_id": player_id,
            "participant": False,
            "position": 0,
            "bid": None,
            "ask": None,
            "trades": [],
        }
        if rnd is None:
            return msg
        trades = []
        position = 0
        for t in rnd.book.trades:
            if t.buyer_id == player_id:
                trades.append({"side": "buy", "price": format_price(t.price)})
                position += 1
            elif t.seller_id == player_id:
                trades.append({"side": "sell", "price": format_price(t.price)})
                position -= 1
        bid = rnd.book.order_of(player_id, Side.BID)
        ask = rnd.book.order_of(player_id, Side.ASK)
        msg.update(
            round_no=rnd.number,
            participant=player_id in rnd.participants,
            position=position,
            bid=format_price(bid.price) if bid else None,
            ask=format_price(ask.price) if ask else None,
            trades=trades,
        )
        return msg

    def _biggest_trade(self, rnd: Round) -> Message | None:
        """The round's biggest trade: furthest from the answer (earliest wins a tie).

        Every trade is zero-sum, so this is both the best trade (for the winner)
        and the worst (for the loser).
        """
        trades = rnd.book.trades
        if not trades:
            return None
        answer = rnd.question.answer
        t = max(trades, key=lambda tr: (abs(answer - tr.price), -tr.trade_id))
        profit = abs(answer - t.price)
        return {
            "buyer_id": t.buyer_id,
            "buyer": self.names.get(t.buyer_id, "?"),
            "seller_id": t.seller_id,
            "seller": self.names.get(t.seller_id, "?"),
            "price": format_price(t.price),
            "profit": format_price(profit),
            "winner": "buyer" if answer > t.price else "seller" if answer < t.price else None,
        }

    def _results_msg(self, rnd: Round, scores: list[Any]) -> Message:
        q = rnd.question
        return {
            "biggest_trade": self._biggest_trade(rnd),
            "trade_count": len(rnd.book.trades),
            "type": "results",
            "round_no": rnd.number,
            "total_rounds": self.total_rounds,
            "final": self.total_rounds is not None and rnd.number >= self.total_rounds,
            "question": {"text": q.text, "unit": q.unit},
            "answer": format_price(q.answer),
            "source": q.source,
            "as_of": q.as_of,
            "hint": rnd.hint.value if rnd.hint else None,
            "rows": [
                {
                    "player_id": s.player_id,
                    "name": self.names.get(s.player_id, "?"),
                    "pnl": format_price(s.pnl),
                    "position": s.position,
                    "rank": s.rank,
                    "points": s.points,
                }
                for s in scores
            ],
            "leaderboard": [
                {
                    "player_id": r.player_id,
                    "name": self.names.get(r.player_id, "?"),
                    "standing": r.standing,
                    "total_points": r.total_points,
                    "total_pnl": format_price(r.total_pnl),
                    "rounds_played": r.rounds_played,
                    "round_pnl": format_price(r.last_round.pnl) if r.last_round else None,
                    "round_points": r.last_round.points if r.last_round else None,
                    "missed": r.last_round.missed if r.last_round else False,
                }
                for r in self.leaderboard.rows()
            ],
        }

    def _queue_msg(self) -> Message:
        return {
            "type": "queue",
            "questions": [
                {"id": q.id, "text": q.text, "unit": q.unit, "answer": format_price(q.answer)}
                for q in self.questions.custom
            ],
            "bank_remaining": self.questions.bank_remaining,
        }


class LobbyManager:
    """All lobbies on this server, keyed by their join code."""

    def __init__(
        self,
        settings: Settings,
        bank: list[Question],
        *,
        clock: Callable[[], float] = now,
    ) -> None:
        self.settings = settings
        self.bank = bank
        self.clock = clock
        self.lobbies: dict[str, Lobby] = {}

    def get(self, code: str) -> Lobby | None:
        return self.lobbies.get(code.strip().upper())

    def create(
        self,
        host_type: HostType,
        host_name: str | None = None,
        total_rounds: int | None = None,
    ) -> Lobby:
        self.cleanup()
        if len(self.lobbies) >= self.settings.max_lobbies:
            raise LobbyError("The server is full. Try again later.")
        code = self._new_code()
        lobby = Lobby(
            code,
            HostType(host_type),
            QuestionQueue(self.bank),
            self.settings,
            host_name=host_name,
            total_rounds=total_rounds,
            clock=self.clock,
        )
        self.lobbies[code] = lobby
        return lobby

    def cleanup(self) -> None:
        """Remove lobbies nobody is connected to and that have been idle for a long time."""
        cutoff = self.clock() - self.settings.lobby_idle_seconds
        for code, lobby in list(self.lobbies.items()):
            if not lobby.conns and lobby.last_activity < cutoff:
                lobby.close()
                del self.lobbies[code]

    def _new_code(self) -> str:
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            if code not in self.lobbies:
                return code
