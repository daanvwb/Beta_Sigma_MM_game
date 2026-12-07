# Beta Sigma MM Game

A live, multiplayer **market making game** built around Fermi estimates.
It's played Kahoot-style: everyone trades on their phone while a big screen
shows the market and the leaderboard.

> **Status:** playable. Lobby, trading, hint, settlement, scoring, host
> controls, custom questions, a 160-question bank, the big screen and bots
> all work. Not yet tested with real people.

## How it works

1. **Join:** the host creates a game and opens the big screen, which shows a
   QR code. Players scan it, pick a username and join. The host is either a
   **passive host**, who writes custom questions but doesn't play, or a
   **playing host**, who plays but can't write questions.
2. **Question:** every player sees the same estimation question, such as
   *"How many people lived in the Cayman Islands at the 2021 census? (in
   thousands)"*.
3. **Trade:** for **3 minutes**, players trade a contract that settles at the
   true answer. They post a bid and an ask around their estimate, and sell
   into other players' bids or buy from their asks. **Every order is for
   exactly 1 unit.**
4. **Hint:** at **1:30**, everyone learns whether the true value is **inside
   or outside the market** (between the best bid and the best ask).
5. **Settle:** at **3:00**, the true value is revealed and every player's P&L
   is calculated from their trades.
6. **Score:** players are ranked by P&L. **1st gets 1 point, 2nd gets 2
   points**, and so on. **The fewest points wins**, like in golf.

The full rules are in [docs/RULES.md](docs/RULES.md).

## Running the game

You need Python 3.11 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### On your own network (home Wi-Fi)

```bash
python -m mmgame
```

It prints the address to open, e.g. `http://192.168.1.20:8000`. Phones on
the same Wi-Fi can join.

### At uni, on eduroam

Eduroam blocks phones from reaching your laptop directly, so the game goes
through a free Cloudflare tunnel instead:

```bash
brew install cloudflared   # once
python -m mmgame --tunnel
```

After a few seconds it prints a public link like
`https://some-words.trycloudflare.com`. Open that link (not localhost) and
everything, including the QR code, works from any phone on any network. You
don't need a Cloudflare account. The link changes every time you start the
server.

### Playing

1. **Host:** open the link on your phone, choose **Host**, pick playing or
   passive host and the settings, and create the game. Your phone now has the
   host controls.
2. **Big screen:** on the laptop connected to the projector, open the same
   link, choose **Big screen** and enter the PIN. It shows the QR code.
3. **Players:** scan the QR code, pick a username, and wait for the host to
   press **Start game**.

### Trying it alone, with bots

Start a game as described above, then add bot players with the PIN:

```bash
python -m mmgame.bots --pin 1234 --n 5
```

For bank questions, bots know the answer with about ±30% noise (±30 years
for "in what year" questions) and quote around it. For custom questions they
follow the market. Stop them with Ctrl+C.

### Tests

```bash
pytest
```

## How the code is organized

```
mmgame/
├── orderbook.py      # Order book and matching engine (price-time priority, 1 lot)
├── scoring.py        # Settlement, P&L, ranking points, the hint, awards
├── questions.py      # Loading the question bank, the per-lobby question queue
├── game.py           # The game state machine: lobby, rounds, timers, host actions
├── views.py          # What each client may see (players never see the answer)
├── server.py         # HTTP + WebSocket server (Starlette)
├── __main__.py       # `python -m mmgame`: starts the server, optionally a tunnel
├── bots.py           # `python -m mmgame.bots`: bot players for testing
├── data/
│   └── questions.json  # The question bank
└── static/           # The frontend: plain HTML, CSS and JavaScript, no build step
    ├── index.html/js   # Landing page: join, host, or open the big screen
    ├── play.html/js    # Phone page: trading, results, and host controls
    ├── screen.html/js  # Big screen: QR code, live market, chart, leaderboard
    ├── common.js       # Shared helpers (WebSocket with auto-reconnect, formatting)
    └── style.css
tests/                # pytest tests for every layer
docs/RULES.md         # The game rules
```

The layers depend on each other in one direction: `orderbook` → `scoring` →
`game` → `views` → `server`. Everything up to `views` is plain Python with no
networking, so most of the logic is tested without a browser or a server.

**How a client talks to the server.** A phone first calls the JSON API to
create or join a game, and gets a secret token that it keeps in the browser.
It then opens a WebSocket to `/ws/<pin>?token=...`, sends actions like
`{"type": "buy", "price": 101}`, and receives a full snapshot of what it may
see after every change. Reopening the page reconnects with the same token,
so a locked phone or a reload never loses a player.

## Question bank

The bank is [mmgame/data/questions.json](mmgame/data/questions.json). Each
question has an `id`, `text`, `answer`, `category`, `source` and optionally
`as_of`. Answers must be positive, and large answers should name a unit in
the text, e.g. "(in thousands)". The tests check that the file is valid.

## Later plans

- **Order book depth:** show several price levels, like a real exchange.
- **Bigger volume and more quotes per player.**
- **Inactivity penalty:** push everyone to actually make markets.
- **Saved leaderboards:** store final leaderboards on disk.

## Working together

- `main` should always be in a working state.
- Make changes on a feature branch (`git checkout -b feature/order-book`) and
  merge through a pull request so the other person can review.
- Update `docs/RULES.md` whenever game mechanics change.
