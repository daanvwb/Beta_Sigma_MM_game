# Game Rules

This document is the source of truth for how the game works. Rules that are
still undecided are listed under [Open questions](#open-questions) at the end.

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
3. Each player picks a **username** and joins the lobby.
4. The host decides when the game starts.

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
- The game ships with a **large built-in question bank**. By default it picks
  a question at random.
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
  current bid, and the same goes for asks.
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
  **highest P&L gets 1 point**, second gets 2 points, and so on.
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
  host's start button. A passive host also sees the custom question queue.
- **Game:** the question, a countdown timer, the live order book, controls
  for placing orders, the player's own position, and the hint once it
  appears.
- **Results:** the true value, every player's position and P&L, and the
  round ranking.
- **Leaderboard:** shown after every round: each player's profit that round,
  points that round, total points and total profit.

## Open questions

These rules aren't decided yet. Each comes with a suggested default.

### Trading mechanics

1. **Matching rules.** *Suggestion: standard price-time priority (better
   price fills first, then earlier orders), and a player's own bid and ask
   can never trade against each other.*
2. **Cancel and amend.** *Suggestion: players can cancel or replace their
   own resting orders at any time. All open orders are cancelled when the
   market closes.*

### The 1-minute hint

3. **Empty or one-sided book.** What does the hint say if there are no bids,
   no asks, or neither at 1:00? *Suggestion: a missing side counts as
   unbounded. For example, with no asks, "inside" means above the best bid.*

### Scoring

4. **Ties.** *Suggestion: tied P&L shares the better rank (1, 2, 2, 4).*
5. **Leaderboard lifetime.** Does it reset when the lobby closes, or carry
   across sessions?

### Lobby and players

6. **Joining mid-round.** *Suggestion: late joiners watch the current round
   and start playing from the next one.*
7. **Disconnects.** *Suggestion: a player who disconnects keeps their
   position and P&L and can rejoin with the same username.*
8. **Duplicate usernames.** *Suggestion: usernames must be unique within a
   lobby.*

### Questions

9. **Answer quality.** Every built-in question needs a reliable answer with
    a source and a reference date (for example "as of 2024"), plus clear
    units in the question text.
10. **No repeats.** *Suggestion: a question isn't repeated within the same
    session.*

### Hosting

11. **Where does it run?** Phones joining by QR code need to reach the
    server. One option is running it on a laptop, with everyone on the same
    Wi-Fi. The other is hosting it online so people can join from anywhere.
