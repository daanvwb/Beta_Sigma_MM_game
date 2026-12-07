# Game Rules

This document is the source of truth for how the game works. The few things
still open are listed under [Still open](#still-open) at the end.

## Overview

A multiplayer market making game built around Fermi estimates. Every round,
all players see the same question with a numerical answer (for example *"How
many skyscrapers does Hong Kong have?"*). For three minutes they trade a
contract that settles at the true answer, through one shared live order book.
When time runs out, every player's P&L is calculated against the true value
and players are ranked. Each rank earns points that go on a running
leaderboard. **Lower points are better.**

## Lobby

1. The host creates a lobby and chooses a host type (see [Host types](#host-types)).
   The host's screen shows a **QR code** for the lobby.
2. Players scan the QR code on their phone (or open the link on a computer)
   and land on the game website.
3. Each player picks a **username** and joins the lobby. Usernames are 1–20
   characters and **unique within the lobby** (ignoring upper/lower case):
   joining with a name that's already in the lobby rejoins as that player.
4. The host decides when the game starts.
5. **Joining mid-round:** a player who joins while a round is running watches
   it and plays from the next round. The round they missed counts as last
   place (see [Scoring](#scoring-and-leaderboard)).
6. **Disconnects:** a player who loses connection (phone locked, network
   drop) keeps their position, P&L and resting orders, and is still ranked.
   Reopening the page on the same device and browser puts them straight back
   in. On any other device or browser, **joining with the same username**
   puts them back in as the same player, with their position, orders and
   points. (So anyone typing that name gets that player; the host can remove
   an impostor. The playing host's own name can't be taken over.)
7. The host can **remove** a player from the lobby. Their resting orders are
   cancelled and they disappear from the leaderboard.
8. A lobby lives in the server's memory. It disappears when the server
   restarts (for example after an update) or after 6 hours with nobody
   connected, and the leaderboard goes with it.

## Game length

- When creating the lobby, the host picks the **number of rounds**: 5, 10
  (default), 15, 20, or unlimited. Each round is one question.
- Rounds are shown as "Round 3 of 10". After the last round the results screen
  shows the **final standings** and the winner (fewest total points).
- The host can then **start a new game** in the same lobby: the leaderboard
  goes back to zero, the players stay, and questions already played in this
  lobby are not repeated.
- With unlimited rounds, the host simply stops starting new rounds.

## Host types

A host who writes the questions knows the answers, so they can't also trade on
them. That's why every lobby has one of two host types:

| Host type | Plays? | Can write custom questions? |
|-----------|--------|-----------------------------|
| **Passive host** | No. They run the game but don't trade. | Yes |
| **Playing host** | Yes. They trade like any other player. | No. Questions only come from the built-in bank. |

## Questions

- Every question is a Fermi-style estimate with a single numerical answer,
  such as:
  - *How many skyscrapers does Hong Kong have?*
  - *How many people live in the Cayman Islands?*
  - *How many people on Earth work at trading firms?*
- The game ships with a **built-in question bank** (229 questions, including finance, maths, science, Belgium and Leuven sets). By default
  it picks a question at random. A question is **never repeated within a
  lobby**; a new lobby can draw from the whole bank again.
- A **passive host** can write custom questions in advance. These go to the
  **front of the queue** and are played before any random ones.
- All players see the same question at the same time.
- **Units:** when the answer is very large, the question names the unit to
  trade in. For example, *"What is the population of the world? (in
  millions)"* is traded as `8100`, not `8100000000`.

## Round flow

A round lasts **3 minutes**.

| Time | What happens |
|------|--------------|
| 0:00 | The question is shown and the market opens. |
| 1:00 | **Hint:** players are told whether the true value is **inside the market** (between the highest bid and the lowest ask) or **outside the market**. |
| 3:00 | The market closes. The true value is revealed and P&L is calculated. |

The hint uses the best bid and ask at exactly 1:00. A player can shape the
hint with their own quotes just before 1:00, for example by quoting tightly
around their own guess. That's intentional and part of the game.

**Skipping a question:** if a question turns out to be trivial, the host can
**skip** it at any time during the round. The round is cancelled: its trades
don't count, nobody gets points, it doesn't use up one of the game's rounds,
and everyone is told the answer. The question won't come up again in the lobby.

**Empty or one-sided book at 1:00:** a missing side counts as unbounded, and a
true value equal to the best bid or ask counts as inside. So with no asks,
"inside" means *at or above the best bid*; with no bids, *at or below the best
ask*; with an empty book the answer is always "inside".

## Trading

All trading happens through one **central order book**, which looks and
behaves like a real exchange order book.

- **Bids and asks:** players post a bid (the price they would buy at) and/or
  an ask (the price they would sell at) around where they think the fair
  value is.
- **Hitting and lifting:** players can trade aggressively by **selling into
  another player's bid** or **buying from another player's ask**.
- **Volume is always exactly 1.** Every order and every trade is for one
  unit. Once a bid or ask is hit or lifted, it's gone, and the player has to
  submit a new one to stay in the market.
- **One bid and one ask per player.** A player can have at most one bid and
  one ask in the book at the same time. Submitting a new bid replaces their
  current bid, and the same goes for asks. A replaced order goes to the back
  of the queue at its price.
- **Matching:** price-time priority. The best price trades first; at the same
  price, the earlier order trades first. A trade happens at the price of the
  order that was already resting in the book.
- **No trading with yourself:** an order that would trade against the
  player's own order on the other side is rejected, and their existing order
  stays. Move or cancel the other order first.
- **Cancel:** players can cancel their bid, ask or both at any time while the
  market is open. All resting orders are cancelled when the market closes.
- **Prices:** any positive number with **at most 2 decimal places**, so the
  smallest price step is 0.01.
- **Live book:** the order book shows live prices to everyone, so all players
  see the current state of the market.
- **Position:** every trade changes a player's net position by 1. Buying adds
  to it and selling takes away from it.

## Settlement and P&L

When the round ends, every trade is settled against the true value:

- Each unit **bought** at price *p* earns `true value − p`.
- Each unit **sold** at price *p* earns `p − true value`.

A player's P&L for the round is the sum over all of their trades.

## Scoring and leaderboard

- After each round, **every player in the lobby** is ranked by P&L. The
  **highest P&L gets 1 point**, second gets 2 points, and so on. Tied P&L
  shares the better rank (1, 2, 2, 4).
- Nobody can skip a round to avoid points. A player who doesn't trade has a
  P&L of 0 and is ranked like everyone else, which usually puts them around
  the middle.
- **Missed rounds count as last place.** A player who wasn't playing a round
  (because they joined later, or joined while it was running) gets **one point
  more than the number of players in that round**, so sitting out is never
  better than playing. A player who joins after some rounds have been played
  gets these points for every earlier round too.
- Points are added to a running **leaderboard**, shown after every round. For
  each player it shows their **profit in that round**, the points they earned,
  their **total points** and their **total profit** across all rounds.
- **The fewest total points wins.** Players with equal total points are
  ordered by higher total profit; if that's equal too, they share the place.

## Screens

- **Lobby:** a QR code and join link, the list of joined players, and the
  host's start button (plus a skip button during a round). A passive host also sees the custom question queue.
- **Game:** the question, a countdown timer, the live order book, controls
  for placing orders, the player's own position, and the hint once it
  appears.
- **Results:** the true value, every player's position and P&L, and the
  round ranking.
- **Leaderboard:** shown after every round: each player's profit that round,
  points that round, total points and total profit.
- **Host screen** (laptop / projector): QR code, players, start and next-round
  controls, the live order book, and a **market chart** of the best bid and
  ask over the round, with the answer shown after the round.

## Still open

- **Answer quality.** Every built-in question needs a reliable answer with a
  source and a reference date, plus clear units. The 229 questions have
  sources and dates, but their answers still need checking by a person
  (`uv run python scripts/review_questions.py`).
- **Inactivity** (from the README's later plans): a player who never trades
  scores 0 P&L, which usually lands mid-table. A penalty, or a requirement to
  keep a quote in the market, would push everyone to make markets.

## Decided

The questions that used to be open here are now rules above: matching and
cancels ([Trading](#trading)), the hint with an empty or one-sided book
([Round flow](#round-flow)), ties and missed rounds
([Scoring](#scoring-and-leaderboard)), leaderboard lifetime, joining
mid-round, disconnects and duplicate usernames ([Lobby](#lobby)), no repeated
questions ([Questions](#questions)), and hosting: the game runs online at
https://beta-sigma-mm.fly.dev so people can join from anywhere.
