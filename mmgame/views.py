"""What each client gets to see: JSON-ready snapshots of the game.

The server sends a full snapshot to a client after every change (snapshots are
small, a few KB). Each audience gets its own view, and this module is the one
place that decides what's visible to whom:

- a **player** sees the market, their own quotes, position and trades, but not
  who is behind the other quotes and not the answer until the round is over;
- the **big screen** sees the public market and, after a round, everything;
- the **host** additionally sees host controls and, only if passive, the answer
  and the custom question queue.
"""

from __future__ import annotations

from decimal import Decimal

from mmgame.game import Game, HostType, Phase, Player, RoundResult
from mmgame.orderbook import Side, Trade

PLAYER_TAPE_LENGTH = 15


def num(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _header(game: Game) -> dict:
    current = game.round.number if game.round else len(game.results)
    return {
        "type": "state",
        "pin": game.pin,
        "phase": game.phase.value,
        "paused": game.paused_at is not None,
        "host_type": game.host_type.value,
        "host_name": game.host.name,
        "settings": game.settings.to_dict(),
        "round_number": current,
        "num_rounds": game.settings.num_rounds,
        "break_left": game.time_left(game.break_ends_at),
        "ended_reason": game.ended_reason,
        "players": [
            {"id": p.id, "name": p.name, "connected": p.connected, "plays": p.plays, "is_host": p.is_host}
            for p in game.active_players()
        ],
    }


def _anonymous_trade(t: Trade) -> dict:
    return {"price": num(t.price), "t": round(t.time, 2), "side": "buy" if t.aggressor_id == t.buyer_id else "sell"}


def _round_public(game: Game, tape_length: int | None) -> dict | None:
    rnd = game.round
    if rnd is None:
        return None
    bid, ask = rnd.book.best_bid, rnd.book.best_ask
    trades = rnd.book.trades if tape_length is None else rnd.book.trades[-tape_length:]
    return {
        "number": rnd.number,
        "question": rnd.question.text,
        "time_left": game.time_left(rnd.ends_at),
        "round_seconds": game.settings.round_seconds,
        "hint_in": None if rnd.hint_given else game.time_left(rnd.hint_at),
        "hint": (
            {"result": rnd.hint.value if rnd.hint else None, "bid": num(rnd.hint_bid), "ask": num(rnd.hint_ask)}
            if rnd.hint_given
            else None
        ),
        "best_bid": num(bid.price) if bid else None,
        "best_ask": num(ask.price) if ask else None,
        "trades": [_anonymous_trade(t) for t in trades],
        "trade_count": len(rnd.book.trades),
        "num_traders": len(rnd.participants),
    }


def _result(game: Game, r: RoundResult) -> dict:
    def name(pid):
        return game.players[pid].name

    a = r.awards
    return {
        "number": r.number,
        "question": r.question.text,
        "answer": num(r.question.answer),
        "source": r.question.source,
        "as_of": r.question.as_of,
        "custom": r.question.custom,
        "hint": (
            {"result": r.hint.value if r.hint else None, "bid": num(r.hint_bid), "ask": num(r.hint_ask)}
            if r.hint_given
            else None
        ),
        "ranking": [
            {"id": pid, "name": name(pid), "pnl": num(r.pnl[pid]), "position": r.positions.get(pid, 0),
             "points": r.points[pid]}
            for pid in r.ranked
        ],
        "trades": [
            {"buyer": name(t.buyer_id), "seller": name(t.seller_id), "price": num(t.price), "t": round(t.time, 2),
             "aggressor": name(t.aggressor_id)}
            for t in r.trades
        ],
        "awards": {
            "best_trade": None if a.best_trade is None else {
                "buyer": name(a.best_trade.buyer_id),
                "seller": name(a.best_trade.seller_id),
                "price": num(a.best_trade.price),
                "winner": name(a.best_trade_winner),
                "profit": num(a.best_trade_profit),
            },
            "busiest": None if not a.busiest_traders else {
                "names": [name(pid) for pid in a.busiest_traders],
                "count": a.busiest_count,
            },
        },
    }


def _leaderboard(game: Game) -> list[dict]:
    return [
        {"id": p.id, "name": p.name, "total": total, "rank": rank,
         "rounds": [r.points_for(p.id) for r in game.results]}
        for p, total, rank in game.leaderboard()
    ]


def _results_part(game: Game) -> dict:
    show = game.phase in (Phase.RESULTS, Phase.FINISHED) and game.results
    return {
        "result": _result(game, game.results[-1]) if show else None,
        "leaderboard": _leaderboard(game),
    }


def player_view(game: Game, player: Player) -> dict:
    view = _header(game)
    rnd = game.round
    trading = rnd is not None and player.id in rnd.participants
    view["you"] = {"id": player.id, "name": player.name, "is_host": player.is_host, "plays": player.plays,
                   "trading": trading}
    view["round"] = _round_public(game, PLAYER_TAPE_LENGTH)
    if trading:
        book = rnd.book
        bid, ask = book.order_of(player.id, Side.BID), book.order_of(player.id, Side.ASK)
        other_bid, other_ask = book.best(Side.BID, player.id), book.best(Side.ASK, player.id)
        best_bid, best_ask = book.best_bid, book.best_ask
        mine = [t for t in book.trades if player.id in (t.buyer_id, t.seller_id)]
        view["round"]["me"] = {
            "bid": num(bid.price) if bid else None,
            "ask": num(ask.price) if ask else None,
            "best_bid_mine": best_bid is not None and best_bid.player_id == player.id,
            "best_ask_mine": best_ask is not None and best_ask.player_id == player.id,
            "buy_price": num(other_ask.price) if other_ask else None,  # what Buy would pay
            "sell_price": num(other_bid.price) if other_bid else None,  # what Sell would get
            "position": sum(1 if t.buyer_id == player.id else -1 for t in mine),
            "trades": [
                {"seq": t.seq, "side": "buy" if t.buyer_id == player.id else "sell", "price": num(t.price),
                 "t": round(t.time, 2), "aggressor": t.aggressor_id == player.id}
                for t in mine
            ],
        }
    view.update(_results_part(game))
    if player.is_host:
        view["host"] = _host_part(game)
    return view


def _host_part(game: Game) -> dict:
    passive = game.host_type is HostType.PASSIVE
    host = {"questions_left": game.questions.remaining, "custom_questions": None, "answer": None}
    if passive:
        host["custom_questions"] = [
            {"id": q.id, "text": q.text, "answer": num(q.answer), "source": q.source} for q in game.questions.custom
        ]
        if game.round:
            q = game.round.question
            host["answer"] = num(q.answer)
            host["source"] = q.source
    return host


def screen_view(game: Game) -> dict:
    view = _header(game)
    view["round"] = _round_public(game, None)
    view.update(_results_part(game))
    return view
