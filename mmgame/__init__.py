"""Beta Sigma market making game.

The package is split in layers, from pure logic to networking:

- ``orderbook``: the central limit order book and matching engine.
- ``scoring``: settlement, P&L, ranking, the hint and the round awards.

Both are plain Python with no I/O, so they can be tested in isolation.
"""
