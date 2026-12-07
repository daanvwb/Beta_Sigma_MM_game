"""Bot players, for testing on your own or filling up a quiet game.

    python -m mmgame.bots --pin 1234 --n 5

Bots join through the same HTTP and WebSocket API as a phone. For questions
from the built-in bank they "know" the answer with some noise (by default
the true value times a random factor of roughly ±30%), so their markets look
realistic. For custom questions they only follow the market.

Bots aren't part of the game rules; they're just regular players with
names starting with "bot".
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import urllib.request
from urllib.parse import urlparse

import websockets

from mmgame.questions import load_bank

NAMES = ["bot-alpha", "bot-beta", "bot-gamma", "bot-delta", "bot-theta", "bot-kappa", "bot-sigma", "bot-omega",
         "bot-vega", "bot-rho"]


def post(url: str, body: dict) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())


def nice(price: float) -> float:
    """Round a price to 3 significant digits (at most 2 decimals), like a human would quote."""
    if price <= 0:
        return 0.01
    digits = max(0, min(2, 2 - int(math.floor(math.log10(price)))))
    return max(0.01, round(price, digits))


class Bot:
    def __init__(self, base_url: str, pin: str, name: str, noise: float, answers: dict[str, float], rng: random.Random):
        self.base_url = base_url.rstrip("/")
        self.pin = pin
        self.name = name
        self.noise = noise
        self.answers = answers
        self.rng = rng
        self.state: dict | None = None
        self.beliefs: dict[str, float | None] = {}  # question text -> what this bot thinks

    def belief(self, question: str, market_mid: float | None) -> float | None:
        if question not in self.beliefs:
            truth = self.answers.get(question)
            if truth is None:
                guess = None
            elif question.startswith("In what year") or question.startswith("Which year"):
                guess = round(truth + self.rng.gauss(0, 100 * self.noise))  # ±30 years, not ±30%
            else:
                guess = truth * math.exp(self.rng.gauss(0, self.noise))
            self.beliefs[question] = guess
        own = self.beliefs[question]
        if own is None:
            return market_mid
        if market_mid is None:
            return own
        return 0.7 * own + 0.3 * market_mid  # listen to the market a bit

    async def run(self) -> None:
        joined = post(f"{self.base_url}/api/lobbies/{self.pin}/join", {"name": self.name})
        scheme = "wss" if urlparse(self.base_url).scheme == "https" else "ws"
        ws_url = f"{scheme}://{urlparse(self.base_url).netloc}/ws/{self.pin}?token={joined['token']}"
        async with websockets.connect(ws_url) as ws:
            print(f"{self.name} joined lobby {self.pin}")
            await asyncio.gather(self.listen(ws), self.act(ws))

    async def listen(self, ws) -> None:
        async for raw in ws:
            msg = json.loads(raw)
            if msg["type"] == "state":
                self.state = msg
            elif msg["type"] == "fatal":
                print(f"{self.name}: {msg['message']}")
                raise SystemExit

    async def act(self, ws) -> None:
        while True:
            await asyncio.sleep(self.rng.uniform(1.5, 5))
            s = self.state
            if not s or s["phase"] != "round" or s["paused"] or not s["round"].get("me"):
                continue
            r, me = s["round"], s["round"]["me"]
            bid, ask = r["best_bid"], r["best_ask"]
            mid = (bid + ask) / 2 if bid and ask else None
            fair = self.belief(r["question"], mid)
            if fair is None:
                continue
            edge = self.rng.uniform(0.03, 0.12)
            if me["buy_price"] is not None and me["buy_price"] < fair * (1 - edge):
                await ws.send(json.dumps({"type": "buy", "price": me["buy_price"]}))
            elif me["sell_price"] is not None and me["sell_price"] > fair * (1 + edge):
                await ws.send(json.dumps({"type": "sell", "price": me["sell_price"]}))
            else:
                width = self.rng.uniform(0.02, 0.10)
                new_bid, new_ask = nice(fair * (1 - width)), nice(fair * (1 + width))
                if new_bid < new_ask:
                    await ws.send(json.dumps({"type": "quote", "bid": new_bid, "ask": new_ask}))


async def main_async(args) -> None:
    answers = {q.text: float(q.answer) for q in load_bank()}
    rng = random.Random(args.seed)
    names = NAMES[: args.n] if args.n <= len(NAMES) else [f"bot-{i}" for i in range(1, args.n + 1)]
    bots = [Bot(args.url, args.pin, name, args.noise, answers, random.Random(rng.random())) for name in names]
    await asyncio.gather(*(bot.run() for bot in bots))


def main() -> None:
    parser = argparse.ArgumentParser(description="Add bot players to a game.")
    parser.add_argument("--pin", required=True, help="the game PIN")
    parser.add_argument("--n", type=int, default=4, help="number of bots (default 4)")
    parser.add_argument("--url", default="http://localhost:8000", help="server address")
    parser.add_argument("--noise", type=float, default=0.3, help="how wrong bots are, as log-normal sigma (default 0.3)")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
