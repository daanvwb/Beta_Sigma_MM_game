# Game Rules

This document is the source of truth for how the game works.

## Overview

A multiplayer market making game built around Fermi estimates, played
Kahoot-style: everyone trades on their phone while a shared **big screen**
shows the market. Every round, all players see the same question with a
numerical answer (for example *"How many skyscrapers does Hong Kong have?"*).
For three minutes they trade a contract that settles at the true answer,
through one shared live order book. When time runs out, every player's P&L is
calculated against the true value and players are ranked. Each rank earns
points that go on a running leaderboard. **Lower points are better**, like in
golf.

## Words used in this document

- **Lobby:** one session that players join with a QR code.
- **Game:** a series of rounds played in a lobby (8 rounds by default).
- **Round:** one question, one market, one settlement.

## Lobby

1. The host creates a lobby, chooses a host type (see
   [Host types](#host-types)) and the game settings.
2. The host opens the **big screen** on a laptop connected to a projector or
   TV. It shows a **QR code** and a join link for the lobby.
3. Players scan the QR code on their phone (or open the link on a computer)
   and land on the game website.
4. Each player picks a **username** and joins the lobby. Usernames are
   unique within a lobby (case doesn't matter) and at most 16 characters.
5. The host decides when the game starts. A game needs at least 2 players
   (a passive host doesn't count).

### Game settings

The host chooses these when creating the lobby:

| Setting | Default |
|---------|---------|
| Number of rounds | 8 |
| Round length | 3:00 |
| Hint time | 1:30 |
| Results and leaderboard pause between rounds | 30 seconds |

## Host types

A host who writes the questions knows the answers, so they can't also trade on
them. That's why every lobby has one of two host types:

| Host type | Plays? | Can write custom questions? |
|-----------|--------|-----------------------------|
| **Passive host** | No. They run the game but don't trade. | Yes |
| **Playing host** | Yes. They trade like any other player. | No. Questions only come from the built-in bank. |

The host's controls are on the host's **own device**, never on the big
screen. That way the answers to custom questions are never projected. A
passive host also sees the answer of the current question on their device.

### Host controls

| Control | What it does |
|---------|--------------|
| **Start game** | Starts round 1. |
| **Pause / Resume** | Freezes the clock and all trading, during a round or a break. |
| **End round** | Closes the market now and settles the round as usual. |
| **Skip question** | Throws away the current question and its trades, and restarts the round with a new question. Everyone in the lobby at that moment plays the new question. |
| **Next round now** | Skips the rest of the break between rounds. |
| **End game** | Stops the game. A round in progress is thrown away; finished rounds count. |
| **Play again** | After a game: back to the lobby with the same players and a fresh leaderboard. Questions already played in this lobby aren't repeated. |
| **Remove** | Removes a player. Their quotes are pulled and they no longer appear in rankings. |

## Questions

- Every question is a Fermi-style estimate with a single numerical answer,
  such as:
  - *How many skyscrapers does Hong Kong have?*
  - *How many people live in the Cayman Islands?*
  - *How many people on Earth work at trading firms?*
- The game ships with a **large built-in question bank** with a mix of
  topics. It includes plenty of **finance and markets** questions and some
  questions about **Leuven and Belgium**. By default the game picks a
  question at random.
- There are no difficulty levels.
- A **passive host** can write custom questions in advance. These go to the
  **front of the queue** and are played before any random ones.
- All players see the same question at the same time.
- A question is never repeated within the same lobby.
- **Units:** when the answer is very large, the question names the unit to
  trade in. For example, *"What is the population of the world? (in
  millions)"* is traded as `8100`, not `8100000000`.
- **No live questions.** Market questions refer to a fixed date instead, for
  example *"What did the S&P 500 close at on 20 June 2026?"*
- Every built-in question has a reliable answer, a source and a reference
  date (for example "as of 2024").

## Round flow

A round lasts **3 minutes** by default.

| Time | What happens |
|------|--------------|
| 0:00 | The question is shown and the market opens. |
| 1:30 | **Hint:** players are told whether the true value is **inside the market** (between the highest bid and the lowest ask) or **outside the market**. |
| 3:00 | The market closes. All open quotes are cancelled. The true value is revealed and P&L is calculated. |

After the round, the results and the leaderboard are shown for 30 seconds,
then the next round starts.

### The hint

- The hint uses the best bid and best ask at exactly the hint time.
- The bounds count as inside: a true value equal to the best bid or the best
  ask is **inside**.
- **One-sided market:** a missing side counts as unbounded. For example, with
  bids but no asks, "inside" means "at or above the best bid".
- **Empty market:** with no bids and no asks, there's no hint ("no market, no
  hint").
- A player can shape the hint with their own quotes just before the hint time,
  for example by quoting tightly around their own guess. That's intentional
  and part of the game.

## Trading

All trading happens through one **central order book**. Players can only
trade while the market is open.

### Quotes

- **Bids and asks:** players post a bid (the price they would buy at) and/or
  an ask (the price they would sell at) around where they think the fair
  value is. Players don't have to quote. Only trading aggressively is fine
  too.
- **Volume is always exactly 1.** Every quote and every trade is for one
  unit. Once a bid or ask is hit or lifted, it's gone, and the player has to
  submit a new one to stay in the market.
- **One bid and one ask per player.** A player can have at most one bid and
  one ask in the book at the same time. Submitting a new bid replaces their
  current bid, and the same goes for asks.
- **Pulling:** players can pull (cancel) their bid, their ask or both at any
  time.
- **Prices:** any positive number with **at most 2 decimal places**, so the
  smallest price step is 0.01. A decimal comma is fine (`101,5` means
  101.5), as typed on phones with a European keypad. Something ambiguous like
  `1,500` is rejected.
- **No crossing yourself:** a player's bid must be below their own ask. A bid
  at or above their own ask is rejected, and the same goes for an ask at or
  below their own bid. A player can never trade with themselves.

### Trading aggressively

- **Buy** buys 1 unit from the lowest ask of another player. **Sell** sells 1
  unit into the highest bid of another player.
- The player's phone sends the price they saw on screen. If the market has
  moved to a worse price before the order arrives, the order is rejected
  ("the market moved") rather than filled at a price the player didn't see.
- **Crossing quote:** a new bid at or above another player's ask (or a new
  ask at or below another player's bid) trades immediately, at the price of
  the quote already in the book. Because the new quote replaced the player's
  old one, they have no quote on that side afterwards.

### Matching

- **Price-time priority:** the best price trades first. At the same price,
  the quote that was placed earliest trades first.
- Every trade is for 1 unit and happens at the price of the quote that was
  already resting in the book.

### What players see

- **The market:** in the first version, the **best bid and best ask** and the
  most recent trades. A full order book with several price levels comes
  later.
- **Their own state:** their current bid and ask, their **position** (units
  bought minus units sold) and their list of trades.
- Players **don't** see a live P&L during the round.
- Trading is **anonymous** during the round. Nobody can see who quoted what
  or who they traded with. After the round, the results reveal every trade
  with names, for the banter.

## Settlement and P&L

When the round ends, every trade is settled against the true value:

- Each unit **bought** at price *p* earns `true value − p`.
- Each unit **sold** at price *p* earns `p − true value`.

A player's P&L for the round is the sum over all of their trades.

## Scoring and leaderboard

- After each round, **every player in the lobby** is ranked by P&L. The
  **highest P&L gets 1 point**, second gets 2 points, and so on.
- **Ties** share the better rank. For example, four players with P&Ls of 50,
  20, 20 and −10 get 1, 2, 2 and 4 points.
- Nobody can skip a round to avoid points. A player who doesn't trade has a
  P&L of 0 and is ranked like everyone else, which usually puts them around
  the middle. A player who disconnects is still ranked.
- Ranking by place instead of adding up P&L means one big outlier trade (for
  example, a quote with an extra zero) can't decide the whole game.
- Points are added to a running **leaderboard**, shown after every round.
- **The fewest total points wins.**
- The leaderboard lasts as long as the lobby. Saving leaderboards to disk is
  a later plan.

### Round awards

The results after each round also hand out a few awards, for fun. They don't
affect points.

- **Best trade:** the single trade with the biggest profit, with both players
  named.
- **Busiest trader:** the player with the most trades.

## Players joining and leaving

- **Joining mid-game:** a player who joins during a round watches it and
  starts playing from the next round. For every round they missed, they get
  the points of one place below last (number of ranked players + 1), so
  joining late is never an advantage.
- **Disconnects:** a player whose phone locks or loses connection keeps
  their quotes, position and points. Reopening the page reconnects them as
  the same player.
- **Removing players:** the host can remove a player from the lobby.

## Screens

- **Big screen** (projected, shared by everyone):
  - *Lobby:* QR code, join link and the list of joined players.
  - *Round:* the question, a countdown timer, the best bid and ask, the
    latest trades, a price chart of trades over time, and the hint once it
    appears.
  - *Results:* the true value, a chart of the round's trades with the answer
    drawn in, the awards, and the round ranking.
  - *Leaderboard:* the running point totals, shown during the second half of
    the break.
  - *Final standings:* a podium and the points of every round.
- **Phone** (each player):
  - The question, the timer, the best bid and ask, entry boxes for their own
    bid and ask, big **Buy** and **Sell** buttons, buttons to pull quotes,
    their position and their trades, and the hint once it appears.
- **Host controls** (the host's own device): game settings, the start button,
  skip and end-round buttons, removing players and, for a passive host, the
  custom question queue. A playing host sees these controls on top of their
  normal phone screen.

## Later plans

- **Order book depth:** show several price levels, like a real exchange.
- **Bigger volume and more quotes:** allow quotes for more than 1 unit, or
  more than one quote per side.
- **Inactivity penalty:** a penalty or a quoting requirement that pushes
  everyone to actually make markets.
- **Saved leaderboards:** save each game's final leaderboard to disk, only
  readable from the code.

## Hosting

The game runs on the host's laptop. Shared networks like eduroam block phones
from reaching a laptop directly, so the laptop makes the game reachable
through a free Cloudflare tunnel, which gives it a public https link. The QR
code on the big screen points to that link. All game state lives in the
server's memory: restarting the server ends every game.
