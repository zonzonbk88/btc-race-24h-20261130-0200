# BTC Race 24h — Day-long cbBTC scalper

[![make.fun · btc-race-24h-20261130-0200](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/zonzonbk88/btc-race-24h-20261130-0200/rank.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/zonzonbk88/btc-race-24h-20261130-0200/reward.svg)](https://make.fun/bounty/btc-race-24h-20261130-0200?utm_source=github&utm_medium=readme&utm_campaign=btc-race-24h-20261130-0200)

A long-only trading bot for make.fun's `btc-race-24h-20261130-0200`:
it trades Coinbase Wrapped BTC (cbBTC) against USDC on 1-minute bars,
starting from $1,000 of paper USDC.

## Strategy

Two books share one long-only position:

**Anchor grid (the profit book, $200 lots, at most $800).** Sticky price
anchors: buy one lot each time the close falls 15 bps below the last
anchor-buy; sell one lot each time it rises 15 bps above the last
anchor-sell. Anchors move only when a grid order is sent, so the book
buys real dips and sells real rallies instead of churning on noise. Over
a full day the price swings in slow multi-hour waves of 100–170 bps,
and the grid rides each wave down and back up.

**Band scalp (the trade-count book, $100 lots, at most $400).** Mean
reversion around a 16-bar EMA of closes: buy one lot when the close is
20 bps or more below the EMA; sell one lot when it is 20 bps or more
above it. The band is deliberately wide — a round trip costs roughly
15 bps in fee, slippage and pool impact on a $100 lot, so a narrow band
churns at a loss, while a 20 bps band clears its costs and still fires
often enough to keep the trade count comfortably above the guardrail.

## Local grading (dev window, kit `grade-local`, `--driver process`)

- Net PnL: **+$14.85** (official kit grade-local; own exact-protocol replay
  said +$13.05 — the kit's fill rounding is slightly kinder)
- Trades: **34**
- Max drawdown: **0.78%**
- Fees: $1.85, rejected orders: 0
- Determinism: grade-local runs the bot twice and reports the action
  logs reproduced (`l1.reproduced: true`); the reverted final file
  reproduces the first grade's action-log hash byte for byte
  (`ae09883622ff21e38d09636ee2cd69be99acb3709d9a2305dafe3428474d63db`).
  Integer arithmetic only — no clock, no randomness, no network, no
  files outside the repo.

## Layout

- `main.py` — the bot (Python 3.13, standard library only), speaks
  `agent-fun/bars-replay/v1` through the vendored kit shim.
- `vendor/makefun_bars.py` — byte-identical copy of the kit's Python SDK
  shim.
- `LICENSE` — MIT.
