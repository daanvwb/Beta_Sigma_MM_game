"""Load test: simulated players play full rounds against a running server.

    uv run python scripts/bots.py                                  # local server, 30 bots
    uv run python scripts/bots.py --url https://beta-sigma-mm.fly.dev --players 30 --rounds 2

A passive host creates a lobby, adds custom questions with a known answer,
and starts each round. Every bot has its own estimate of the answer and keeps
quoting a bid and an ask around it, sometimes trading straight against the
best price. Bots ping the server every 2 s; the pong waits in the same
outgoing queue as game messages, so its round trip shows any slowdown.

At the end it checks every round's results (all bots ranked, P&L sums to
zero) and prints latency and error statistics. Exit code 1 if a check fails.

Don't run this against the live server while people are playing.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
import urllib.request
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

import websockets

ANSWER = 1000  # answer of the custom questions the bots trade


@dataclass
class Stats:
    rtts: list[float] = field(default_factory=list)  # ms, measured during rounds
    idle_rtts: list[float] = field(default_factory=list)  # ms, before the first round
    errors: Counter[str] = field(default_factory=Counter)
    orders: int = 0
    messages: int = 0
    disconnects: int = 0


def fmt(value: float) -> str:
    return str(Decimal(str(round(value, 2))).normalize().quantize(Decimal("0.01")))


def http_json(url: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


class Bot:
    def __init__(self, name: str, ws_url: str, stats: Stats, rng: random.Random) -> None:
        self.name = name
        self.ws_url = ws_url
        self.stats = stats
        self.rng = rng
        self.ws = None
        self.in_round = False
        self.best_bid: float | None = None
        self.best_ask: float | None = None
        self.results: dict[int, dict] = {}
        self.round_no = 0

    async def connect(self) -> None:
        self.ws = await websockets.connect(self.ws_url, max_size=2**20)
        await self.ws.send(json.dumps({"type": "hello", "name": self.name}))

    async def send(self, msg: dict) -> None:
        await self.ws.send(json.dumps(msg))

    async def listen(self) -> None:
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                self.stats.messages += 1
                kind = msg["type"]
                if kind == "pong":
                    rtt = (time.time() - msg["t"]) * 1000
                    (self.stats.rtts if self.in_round else self.stats.idle_rtts).append(rtt)
                elif kind == "round":
                    self.in_round = True
                    self.round_no = msg["round_no"]
                elif kind == "book":
                    self.best_bid = float(msg["best_bid"]) if msg["best_bid"] else None
                    self.best_ask = float(msg["best_ask"]) if msg["best_ask"] else None
                elif kind == "results":
                    self.in_round = False
                    self.results[msg["round_no"]] = msg
                elif kind == "error":
                    self.stats.errors[msg["message"]] += 1
        except websockets.ConnectionClosed:
            self.stats.disconnects += 1

    async def pinger(self) -> None:
        while True:
            await asyncio.sleep(2)
            await self.send({"type": "ping", "t": time.time()})

    async def trade(self) -> None:
        """Quote around a personal estimate; it drifts toward the market over time."""
        estimate = ANSWER * self.rng.lognormvariate(0, 0.35)
        while True:
            await asyncio.sleep(self.rng.uniform(0.5, 2.5))
            if not self.in_round:
                estimate = ANSWER * self.rng.lognormvariate(0, 0.35)
                continue
            if self.best_bid and self.best_ask:
                mid = (self.best_bid + self.best_ask) / 2
                estimate = 0.85 * estimate + 0.15 * mid  # learn from the market
            roll = self.rng.random()
            if roll < 0.12 and self.best_ask and self.best_ask < estimate:
                msg = {"type": "order", "side": "bid", "price": fmt(self.best_ask)}  # lift
            elif roll < 0.24 and self.best_bid and self.best_bid > estimate:
                msg = {"type": "order", "side": "ask", "price": fmt(self.best_bid)}  # hit
            else:
                half_spread = estimate * self.rng.uniform(0.02, 0.15)
                side = self.rng.choice(["bid", "ask"])
                price = estimate - half_spread if side == "bid" else estimate + half_spread
                msg = {"type": "order", "side": side, "price": fmt(max(0.01, price))}
            await self.send(msg)
            self.stats.orders += 1


async def run(args: argparse.Namespace) -> int:
    base = args.url.rstrip("/")
    ws_base = base.replace("https://", "wss://").replace("http://", "ws://")
    rng = random.Random(args.seed)
    stats = Stats()

    lobby = http_json(f"{base}/api/lobbies", {"host_type": "passive", "rounds": args.rounds})
    code = lobby["code"]
    print(f"Lobby {code} on {base}: {args.players} bots, {args.rounds} round(s)")

    host = await websockets.connect(f"{ws_base}/ws/{code}", max_size=2**22)
    await host.send(json.dumps({"type": "hello", "host_token": lobby["host_token"]}))
    for i in range(args.rounds):
        await host.send(
            json.dumps(
                {"type": "add_question", "text": f"Load test question {i + 1}?", "answer": ANSWER}
            )
        )

    host_results: dict[int, dict] = {}
    host_errors: list[str] = []
    round_started = asyncio.Event()

    async def host_listen() -> None:
        async for raw in host:
            msg = json.loads(raw)
            if msg["type"] == "results":
                host_results[msg["round_no"]] = msg
            elif msg["type"] == "round":
                round_started.set()
            elif msg["type"] == "error":
                host_errors.append(msg["message"])

    tasks = [asyncio.create_task(host_listen())]
    bots = [
        Bot(f"bot{i:02d}", f"{ws_base}/ws/{code}", stats, random.Random(rng.random()))
        for i in range(args.players)
    ]
    t0 = time.time()
    await asyncio.gather(*(b.connect() for b in bots))
    print(f"  {len(bots)} bots connected in {time.time() - t0:.1f}s")
    for b in bots:
        tasks += [
            asyncio.create_task(b.listen()),
            asyncio.create_task(b.pinger()),
            asyncio.create_task(b.trade()),
        ]
    await asyncio.sleep(5)  # idle latency baseline

    for n in range(1, args.rounds + 1):
        round_started.clear()
        await host.send(json.dumps({"type": "start_round"}))
        await asyncio.wait_for(round_started.wait(), 15)
        print(f"  round {n} started", flush=True)
        deadline = time.time() + args.round_timeout
        while n not in host_results and time.time() < deadline:
            await asyncio.sleep(1)
        res = host_results.get(n)
        if res is None:
            print(f"  round {n}: NO RESULTS within {args.round_timeout}s")
            break
        trades = sum(abs(r["position"]) for r in res["rows"]) // 2
        print(
            f"  round {n} done: {len(res['rows'])} ranked, ~{trades}+ trades, hint {res['hint']}",
            flush=True,
        )
        await asyncio.sleep(2)

    for t in tasks:
        t.cancel()
    await asyncio.gather(*(b.ws.close() for b in bots), host.close(), return_exceptions=True)

    # ---- checks
    failures = []
    for n in range(1, args.rounds + 1):
        res = host_results.get(n)
        if res is None:
            failures.append(f"round {n}: no results")
            continue
        names = {r["name"] for r in res["rows"]}
        if names != {b.name for b in bots}:
            failures.append(f"round {n}: {len(names)} ranked, expected {len(bots)}")
        total = sum(Decimal(r["pnl"]) for r in res["rows"])
        if total != 0:
            failures.append(f"round {n}: P&L sums to {total}, expected 0")
        missing = [b.name for b in bots if n not in b.results]
        if missing:
            failures.append(f"round {n}: {len(missing)} bots never got results")
    if stats.disconnects:
        failures.append(f"{stats.disconnects} bot connections dropped")
    if host_errors:
        failures.append(f"host errors: {Counter(host_errors).most_common(3)}")

    def pct(values: list[float], p: float) -> float:
        return (
            sorted(values)[min(len(values) - 1, int(len(values) * p))] if values else float("nan")
        )

    print("\nResults")
    print(f"  orders sent: {stats.orders}  messages received: {stats.messages}")
    if stats.idle_rtts:
        print(f"  ping idle:      median {statistics.median(stats.idle_rtts):.0f} ms")
    if stats.rtts:
        median, p95, worst = statistics.median(stats.rtts), pct(stats.rtts, 0.95), max(stats.rtts)
        print(
            f"  ping in rounds: median {median:.0f} ms, p95 {p95:.0f} ms, "
            f"max {worst:.0f} ms ({len(stats.rtts)} samples)"
        )
    if stats.errors:
        print("  errors sent to bots (expected ones like self-cross are fine):")
        for message, count in stats.errors.most_common(6):
            print(f"    {count:5d}  {message}")
    print("\n" + ("ALL CHECKS PASSED" if not failures else "FAILED:\n  " + "\n  ".join(failures)))
    return 0 if not failures else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="server base URL")
    parser.add_argument("--players", type=int, default=30)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument(
        "--round-timeout", type=float, default=240, help="seconds to wait for results"
    )
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
