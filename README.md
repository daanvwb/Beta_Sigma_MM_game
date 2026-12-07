# Beta Sigma MM Game

A live, multiplayer **market making game** built around Fermi estimates, played
in the browser on a computer or a phone.

> **Status:** playable and live at https://beta-sigma-mm.fly.dev. Built-in
> question answers still need checking (see "Question bank").

## How it works

1. **Join:** the host opens a lobby and shows a QR code. Players scan it, pick
   a username and join the lobby. The host is either a **passive host**, who
   writes custom questions but doesn't play, or a **playing host**, who plays
   but can't write questions.
2. **Question:** when the host starts the game, every player sees the same
   estimation question, such as *"How many skyscrapers does Hong Kong
   have?"* Questions come from a large built-in bank, or from a queue of
   custom questions written in advance by a passive host. Very large answers
   are traded in a stated unit, for example "in millions".
3. **Trade:** for **3 minutes**, players trade a contract that settles at the
   true answer, through a shared live order book. They post bids and asks
   around their estimate, and sell into other players' bids or buy from
   their asks. **Every order is for exactly 1 unit**, and prices have at
   most 2 decimal places.
4. **Hint:** at **1:00**, everyone learns whether the true value is **inside
   or outside the market** (between the best bid and the best ask).
5. **Settle:** at **3:00**, the true value is revealed and every player's P&L
   is calculated from their trades.
6. **Score:** players are ranked by P&L. **1st gets 1 point, 2nd gets 2
   points**, and so on. Points add up on a leaderboard shown after every
   game, and **the fewest points wins**.

The full rules, including the open questions that still need deciding, are in
[docs/RULES.md](docs/RULES.md).

## Later plans

Ideas for after the core game works:

- **Inactivity penalty:** right now a player who never trades scores a P&L of
  0. A penalty, or a requirement to keep a quote in the market, would push
  everyone to actually make markets.

## Tech stack

- **Backend:** Python, which runs the lobby, the order book, the game clock
  and scoring.
- **Frontend:** a mobile-friendly web page that gets live updates from the
  backend over WebSockets.
- **Language:** English.

## Repository layout

```
.
├── app/
│   ├── main.py       # FastAPI app: HTTP API and the WebSocket endpoint
│   ├── lobby.py      # Lobbies, players, rounds, the game clock and broadcasts
│   ├── protocol.py   # WebSocket message formats
│   ├── orderbook.py  # Order book and matching (pure logic)
│   ├── scoring.py    # Hint, settlement, ranking and leaderboard (pure logic)
│   ├── questions.py  # Question bank loading and the per-lobby queue
│   └── config.py     # Settings from environment variables
├── data/
│   └── questions.json  # Built-in question bank (see "Question bank" below)
├── scripts/
│   ├── review_questions.py  # List / mark-verified questions in the bank
│   └── bots.py       # Load test: simulated players play full rounds
├── static/           # Frontend: plain HTML, CSS and JS, no build step
│   ├── index.html    # Start page: join with a code, or create a lobby
│   ├── play.html     # Player screen (served at /j/<CODE>)
│   ├── host.html     # Host screen: QR code, controls, projector view (/host/<CODE>)
│   └── js/           # ws.js (connection), book.js, results.js, play.js, host.js
├── tests/            # pytest tests
├── docs/
│   └── RULES.md      # Game rules, the source of truth for game mechanics
├── pyproject.toml    # Dependencies and tool settings (managed with uv)
├── Dockerfile        # Production image
├── fly.toml          # Fly.io deployment config
└── README.md
```

## Getting started

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/)
(`curl -LsSf https://astral.sh/uv/install.sh | sh`).

```bash
uv sync                                    # install dependencies into .venv
uv run uvicorn app.main:app --reload       # start the server on http://localhost:8000
uv run pytest                              # run the tests
uv run ruff check . && uv run ruff format .  # lint and format
```

`GET /healthz` returns `{"status": "ok"}` when the server is up.

For quick local testing, shorten the rounds with environment variables:

```bash
ROUND_SECONDS=30 HINT_SECONDS=10 uv run uvicorn app.main:app --reload
```

| Variable | Default | Meaning |
|----------|---------|---------|
| `ROUND_SECONDS` | 180 | Round length |
| `HINT_SECONDS` | 60 | When the inside/outside hint is given |
| `PUBLIC_URL` | (request URL) | Base URL used in join links and QR codes |
| `MAX_PLAYERS` | 100 | Players per lobby |
| `MAX_LOBBIES` | 50 | Lobbies per server |

## Deploying (Fly.io)

The game runs as a single machine on [Fly.io](https://fly.io), configured by
[fly.toml](fly.toml) and built from the [Dockerfile](Dockerfile).

> **All game state lives in memory on one machine.** Never scale past one
> machine, and never deploy while people are playing: a deploy or restart
> ends every lobby.

First time:

1. Install flyctl (`curl -L https://fly.io/install.sh | sh`) and run `fly auth login`.
2. Pick an app name and put it in `fly.toml` (`app = ...` and `PUBLIC_URL`).
3. Create the app without deploying: `fly launch --no-deploy --copy-config`
   (or `fly apps create <name>`).
4. Deploy: `fly deploy`, then check https://&lt;name&gt;.fly.dev/healthz.
5. Make sure only one machine exists: `fly scale count 1`.

To load-test a server (not while people are playing), run
`uv run python scripts/bots.py --url https://<name>.fly.dev --players 30`.

After that, `fly deploy` ships the current code. Useful commands:
`fly status`, `fly logs`, and `fly machine stop` / `fly machine start` to
switch the server off and on between game nights.

## Question bank

The built-in questions live in [data/questions.json](data/questions.json).
Each one has:

| Field | Meaning |
|-------|---------|
| `id` | Unique id, e.g. `tall-mount-everest` |
| `text` | The question, without the unit |
| `unit` | Unit the answer is traded in, e.g. `metres` or `millions` (`""` if none). Shown as "(in …)" |
| `answer` | Positive number with at most 2 decimals, at most 10,000,000 (use a bigger unit otherwise) |
| `source` | Where the answer comes from |
| `as_of` | Year the answer refers to, or `-` for timeless facts |
| `verified` | `true` once a person has checked the answer against the source |

The server refuses to start if the file is invalid, and `uv run pytest` checks
it too. To review answers:

```bash
uv run python scripts/review_questions.py                 # list unverified questions
uv run python scripts/review_questions.py --verify ID ... # mark as checked
```

## Working together

- `main` should always be in a working state.
- Make changes on a feature branch (`git checkout -b feature/order-book`) and
  merge through a pull request so the other person can review.
- Update `docs/RULES.md` whenever game mechanics change.

### **Milestones**: each one goes on its own branch with a pull request:

1. Project setup.
2. Order book and scoring, with tests.
3. The real-time lobby and game clock.
4. The player screen.
5. The host screen with the QR code.
6. The question bank.
7. Deploying online.
8. Load testing with 30 simulated players, then a real playtest on phones.
