"""The game state machine for one lobby.

Phases (see docs/RULES.md, "Round flow"):

    LOBBY --start--> ROUND --time up / end round--> RESULTS --break over / next-->
        ROUND ... --after the last round--> FINISHED --play again--> LOBBY

Everything is plain, synchronous Python. Time comes from an injected
``clock`` and the server calls ``tick()`` a few times per second to move the
game along (give the hint, close the market, start the next round). Tests use
a fake clock to jump straight to any moment.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum

from mmgame.orderbook import OrderBook, OrderRejected, PlayerId, Side, Trade, parse_price
from mmgame.questions import InvalidQuestion, Question, QuestionQueue
from mmgame.scoring import Awards, Hint, awards, hint, positions, rank_points, settle

MAX_NAME_LENGTH = 16
MIN_PLAYERS = 2


class Phase(str, Enum):
    LOBBY = "lobby"
    ROUND = "round"
    RESULTS = "results"
    FINISHED = "finished"


class HostType(str, Enum):
    PLAYING = "playing"  # trades like everyone else, questions only from the bank
    PASSIVE = "passive"  # doesn't trade, can write custom questions


class GameError(Exception):
    """An action that isn't allowed right now. The message is shown to the player."""


@dataclass
class Settings:
    num_rounds: int = 8
    round_seconds: int = 180
    hint_seconds: int = 90
    break_seconds: int = 30

    LIMITS = {
        "num_rounds": (1, 50),
        "round_seconds": (30, 1800),
        "hint_seconds": (5, 1795),
        "break_seconds": (5, 600),
    }

    @classmethod
    def from_dict(cls, data: dict | None) -> Settings:
        settings = cls()
        for name, (lo, hi) in cls.LIMITS.items():
            if data and data.get(name) is not None:
                try:
                    value = int(data[name])
                except (TypeError, ValueError):
                    raise GameError(f"{name} must be a whole number.") from None
                if not lo <= value <= hi:
                    raise GameError(f"{name} must be between {lo} and {hi}.")
                setattr(settings, name, value)
        if settings.hint_seconds >= settings.round_seconds:
            raise GameError("The hint must come before the end of the round.")
        return settings

    def to_dict(self) -> dict:
        return {name: getattr(self, name) for name in self.LIMITS}


@dataclass
class Player:
    id: PlayerId
    name: str
    token: str = field(repr=False)
    is_host: bool = False
    plays: bool = True
    removed: bool = False
    connections: int = 0

    @property
    def connected(self) -> bool:
        return self.connections > 0


@dataclass
class Round:
    number: int  # 1-based
    question: Question
    participants: list[PlayerId]  # who trades in this round
    started_at: float
    hint_at: float
    ends_at: float
    book: OrderBook = field(init=False)
    hint_given: bool = False
    hint: Hint | None = None
    hint_bid: Decimal | None = None
    hint_ask: Decimal | None = None


@dataclass(frozen=True)
class RoundResult:
    number: int
    question: Question
    trades: list[Trade]
    hint_given: bool
    hint: Hint | None
    hint_bid: Decimal | None
    hint_ask: Decimal | None
    ranked: list[PlayerId]  # best P&L first
    pnl: dict[PlayerId, Decimal]
    positions: dict[PlayerId, int]
    points: dict[PlayerId, int]
    awards: Awards

    def points_for(self, player_id: PlayerId) -> int:
        """Anyone who wasn't ranked (joined late) gets one place below last."""
        return self.points.get(player_id, len(self.ranked) + 1)


class Game:
    def __init__(
        self,
        pin: str,
        host_name: str,
        host_type: HostType,
        bank: list[Question],
        settings: Settings | None = None,
        clock: Callable[[], float] = time.monotonic,
        questions: QuestionQueue | None = None,
    ):
        self.pin = pin
        self.host_type = HostType(host_type)
        self.settings = settings or Settings()
        self.clock = clock
        self.questions = questions or QuestionQueue(bank)
        self.players: dict[PlayerId, Player] = {}
        self.phase = Phase.LOBBY
        self.round: Round | None = None
        self.results: list[RoundResult] = []
        self.paused_at: float | None = None
        self.break_ends_at: float | None = None
        self.ended_reason: str | None = None
        self.last_activity = clock()
        self._next_player_id = 1
        self.host = self._add_player(host_name, is_host=True, plays=self.host_type is HostType.PLAYING)

    # ------------------------------------------------------------- players

    def _add_player(self, name: object, is_host: bool = False, plays: bool = True) -> Player:
        name = " ".join(str(name or "").split())
        if not name:
            raise GameError("Pick a username.")
        if len(name) > MAX_NAME_LENGTH:
            raise GameError(f"Usernames can be at most {MAX_NAME_LENGTH} characters.")
        if any(p.name.casefold() == name.casefold() for p in self.active_players()):
            raise GameError("That username is taken.")
        player = Player(id=f"p{self._next_player_id}", name=name, token=secrets.token_urlsafe(16),
                        is_host=is_host, plays=plays)
        self._next_player_id += 1
        self.players[player.id] = player
        self._touch()
        return player

    def join(self, name: object) -> Player:
        """A new player joins. During a round they watch and play from the next one."""
        return self._add_player(name)

    def player_by_token(self, token: str | None) -> Player | None:
        if not token:
            return None
        for p in self.players.values():
            if not p.removed and secrets.compare_digest(p.token, token):
                return p
        return None

    def active_players(self) -> list[Player]:
        return [p for p in self.players.values() if not p.removed]

    def trading_players(self) -> list[Player]:
        """Players who trade and score: everyone except a passive host."""
        return [p for p in self.active_players() if p.plays]

    def connect(self, player_id: PlayerId) -> None:
        self.players[player_id].connections += 1
        self._touch()

    def disconnect(self, player_id: PlayerId) -> None:
        p = self.players[player_id]
        p.connections = max(0, p.connections - 1)
        self._touch()

    # -------------------------------------------------------- host actions

    def _require_host(self, player_id: PlayerId) -> None:
        if player_id != self.host.id:
            raise GameError("Only the host can do that.")

    def _require_phase(self, *phases: Phase) -> None:
        if self.phase not in phases:
            raise GameError("That isn't possible right now.")

    def update_settings(self, player_id: PlayerId, data: dict) -> None:
        self._require_host(player_id)
        self._require_phase(Phase.LOBBY, Phase.FINISHED)
        self.settings = Settings.from_dict({**self.settings.to_dict(), **(data or {})})
        self._touch()

    def remove_player(self, player_id: PlayerId, target_id: PlayerId) -> Player:
        self._require_host(player_id)
        target = self.players.get(target_id)
        if target is None or target.removed:
            raise GameError("That player isn't in the lobby.")
        if target.is_host:
            raise GameError("The host can't be removed.")
        target.removed = True
        if self.round:
            self.round.book.cancel(target_id)
        self._touch()
        return target

    def add_question(self, player_id: PlayerId, text: object, answer: object, source: object = "") -> Question:
        self._require_host(player_id)
        if self.host_type is not HostType.PASSIVE:
            raise GameError("Only a passive host can write questions.")
        try:
            q = self.questions.add_custom(text, answer, source)
        except InvalidQuestion as e:
            raise GameError(str(e)) from None
        self._touch()
        return q

    def remove_question(self, player_id: PlayerId, question_id: str) -> None:
        self._require_host(player_id)
        if not self.questions.remove_custom(question_id):
            raise GameError("That question isn't in the queue.")
        self._touch()

    def start(self, player_id: PlayerId) -> None:
        self._require_host(player_id)
        self._require_phase(Phase.LOBBY)
        if len(self.trading_players()) < MIN_PLAYERS:
            raise GameError(f"You need at least {MIN_PLAYERS} players to start.")
        self.results = []
        self.ended_reason = None
        self._start_round(self.clock())

    def end_round(self, player_id: PlayerId) -> None:
        """Close the market now and settle the round."""
        self._require_host(player_id)
        self._require_phase(Phase.ROUND)
        self._settle(self.clock())

    def skip_question(self, player_id: PlayerId) -> None:
        """Throw away the current question and its trades, and restart the round with a new one."""
        self._require_host(player_id)
        self._require_phase(Phase.ROUND)
        self._start_round(self.clock())

    def next(self, player_id: PlayerId) -> None:
        """Skip the rest of the break between rounds."""
        self._require_host(player_id)
        self._require_phase(Phase.RESULTS)
        self._advance(self.clock())

    def pause(self, player_id: PlayerId) -> None:
        self._require_host(player_id)
        self._require_phase(Phase.ROUND, Phase.RESULTS)
        if self.paused_at is None:
            self.paused_at = self.clock()
            self._touch()

    def resume(self, player_id: PlayerId) -> None:
        self._require_host(player_id)
        if self.paused_at is None:
            return
        shift = self.clock() - self.paused_at
        self.paused_at = None
        if self.round:
            self.round.started_at += shift
            self.round.hint_at += shift
            self.round.ends_at += shift
        if self.break_ends_at is not None:
            self.break_ends_at += shift
        self._touch()

    def end_game(self, player_id: PlayerId) -> None:
        """Stop the game. A round in progress is thrown away, finished rounds count."""
        self._require_host(player_id)
        self._require_phase(Phase.ROUND, Phase.RESULTS)
        self._finish("The host ended the game.")

    def play_again(self, player_id: PlayerId) -> None:
        """Back to the lobby with everyone still in it, for a new game with a fresh leaderboard."""
        self._require_host(player_id)
        self._require_phase(Phase.FINISHED)
        self.phase = Phase.LOBBY
        self.results = []
        self.ended_reason = None
        self._touch()

    # -------------------------------------------------------------- trading

    def _require_trader(self, player_id: PlayerId) -> Round:
        if self.phase is not Phase.ROUND or self.round is None:
            raise GameError("The market is closed.")
        if self.paused_at is not None:
            raise GameError("The game is paused.")
        player = self.players.get(player_id)
        if player is None or player.removed or player_id not in self.round.participants:
            raise GameError("You're not trading in this round. You'll join in the next one.")
        return self.round

    def quote(self, player_id: PlayerId, bid: object = None, ask: object = None) -> list[Trade]:
        """Set the player's bid and/or ask. Returns any trades this caused.

        Quoting both sides at once is atomic: moving the whole market up (e.g.
        95/100 to 102/107) works even though the new bid is above the old ask.
        A side whose price doesn't change keeps its place in the queue.
        """
        rnd = self._require_trader(player_id)
        book = rnd.book
        new = {Side.BID: None if bid in (None, "") else parse_price(bid),
               Side.ASK: None if ask in (None, "") else parse_price(ask)}
        if new[Side.BID] is None and new[Side.ASK] is None:
            raise GameError("Enter a bid or an ask.")
        if new[Side.BID] is not None and new[Side.ASK] is not None and new[Side.BID] >= new[Side.ASK]:
            raise OrderRejected("self_cross", "Your bid must be below your ask.")

        changing = []
        for side, price in new.items():
            current = book.order_of(player_id, side)
            if price is not None and (current is None or current.price != price):
                changing.append(side)
        if new[Side.BID] is not None and new[Side.ASK] is not None:
            for side in changing:  # clear the way so the new pair can't hit the old quotes
                book.cancel(player_id, side)

        trades = []
        for side in changing:
            result = book.place(player_id, side, new[side])
            if result.trade:
                trades.append(result.trade)
        self._touch()
        return trades

    def pull(self, player_id: PlayerId, side: Side | None = None) -> None:
        rnd = self._require_trader(player_id)
        rnd.book.cancel(player_id, side)
        self._touch()

    def buy(self, player_id: PlayerId, price: object) -> Trade:
        rnd = self._require_trader(player_id)
        trade = rnd.book.buy(player_id, price)
        self._touch()
        return trade

    def sell(self, player_id: PlayerId, price: object) -> Trade:
        rnd = self._require_trader(player_id)
        trade = rnd.book.sell(player_id, price)
        self._touch()
        return trade

    # ----------------------------------------------------------------- time

    def tick(self) -> bool:
        """Move the game along according to the clock. Returns True if anything changed."""
        if self.paused_at is not None:
            return False
        now = self.clock()
        changed = False
        if self.phase is Phase.ROUND and self.round:
            if not self.round.hint_given and now >= self.round.hint_at:
                self._give_hint()
                changed = True
            if now >= self.round.ends_at:
                self._settle(now)
                changed = True
        elif self.phase is Phase.RESULTS and self.break_ends_at is not None and now >= self.break_ends_at:
            self._advance(now)
            changed = True
        return changed

    def time_left(self, deadline: float | None) -> float | None:
        """Seconds until ``deadline``, frozen while paused."""
        if deadline is None:
            return None
        now = self.paused_at if self.paused_at is not None else self.clock()
        return max(0.0, deadline - now)

    # ------------------------------------------------------------- internal

    def _touch(self) -> None:
        self.last_activity = self.clock()

    def _start_round(self, now: float) -> None:
        question = self.questions.next()
        if question is None:
            self._finish("We ran out of questions.")
            return
        s = self.settings
        rnd = Round(
            number=len(self.results) + 1,
            question=question,
            participants=[p.id for p in self.trading_players()],
            started_at=now,
            hint_at=now + s.hint_seconds,
            ends_at=now + s.round_seconds,
        )
        # Trade times are seconds since the round started, for the price chart.
        rnd.book = OrderBook(clock=lambda: self.clock() - rnd.started_at)
        self.round = rnd
        self.phase = Phase.ROUND
        self.paused_at = None
        self.break_ends_at = None
        self._touch()

    def _give_hint(self) -> None:
        rnd = self.round
        bid, ask = rnd.book.best_bid, rnd.book.best_ask
        rnd.hint_bid = bid.price if bid else None
        rnd.hint_ask = ask.price if ask else None
        rnd.hint = hint(rnd.hint_bid, rnd.hint_ask, rnd.question.answer)
        rnd.hint_given = True

    def _settle(self, now: float) -> None:
        rnd = self.round
        rnd.book.clear()
        trades = list(rnd.book.trades)
        truth = rnd.question.answer
        ranked_ids = [pid for pid in rnd.participants if not self.players[pid].removed]
        all_pnl = settle(trades, truth, ranked_ids)
        pnl = {pid: all_pnl[pid] for pid in ranked_ids}
        points = rank_points(pnl)
        ranked_ids.sort(key=lambda pid: (points[pid], self.players[pid].name.casefold()))
        pos = positions(trades)
        self.results.append(
            RoundResult(
                number=rnd.number,
                question=rnd.question,
                trades=trades,
                hint_given=rnd.hint_given,
                hint=rnd.hint,
                hint_bid=rnd.hint_bid,
                hint_ask=rnd.hint_ask,
                ranked=ranked_ids,
                pnl=all_pnl,
                positions={pid: pos.get(pid, 0) for pid in set(all_pnl) | set(pos)},
                points=points,
                awards=awards(trades, truth),
            )
        )
        self.round = None
        self.phase = Phase.RESULTS
        self.paused_at = None
        self.break_ends_at = now + self.settings.break_seconds
        self._touch()

    def _advance(self, now: float) -> None:
        if len(self.results) >= self.settings.num_rounds:
            self._finish(None)
        else:
            self._start_round(now)

    def _finish(self, reason: str | None) -> None:
        self.phase = Phase.FINISHED
        self.round = None
        self.paused_at = None
        self.break_ends_at = None
        self.ended_reason = reason
        self._touch()

    # ---------------------------------------------------------- leaderboard

    def leaderboard(self) -> list[tuple[Player, int, int]]:
        """(player, total points, rank) for everyone who plays, best (fewest points) first."""
        totals = {p.id: sum(r.points_for(p.id) for r in self.results) for p in self.trading_players()}
        # rank_points ranks the highest value first, so rank on minus the total.
        ranks = rank_points({pid: Decimal(-t) for pid, t in totals.items()})
        rows = [(self.players[pid], totals[pid], ranks[pid]) for pid in totals]
        rows.sort(key=lambda row: (row[2], row[0].name.casefold()))
        return rows
