"""Day-long cbBTC scalper for make.fun's btc-race-24h-20261130-0200.

Two books share one long-only position in CBBTC (1-minute bars, $1,000 paper
USDC, fills at the next bar's open, ~26 bps for a full-size round trip):

  ANCHOR GRID (the profit book, $200 lots, at most $800): sticky price
  anchors. Buy one lot each time the close falls 15 bps below the last
  anchor-buy; sell one lot each time it rises 15 bps above the last
  anchor-sell. Anchors move only when a grid order is sent, so the book
  buys real dips and sells real rallies instead of churning on noise. Over
  a full day the price swings in slow multi-hour waves of 100-170 bps, and
  the grid rides each wave down and back up.

  BAND SCALP (the trade-count book, $100 lots, at most $400): mean
  reversion around a 16-bar EMA of closes. Buy one lot when the close is
  20 bps or more below the EMA; sell one lot when it is 20 bps or more
  above it. The band is deliberately wide: a round trip costs roughly
  15 bps in fee, slippage and pool impact on a $100 lot, so a narrow band
  (the 4 bps band of the earlier 4-hour bot) churns at a loss, while a
  20 bps band clears its costs and still fires often enough to keep the
  trade count comfortably above the race guardrail.

Why this shape: on 1-minute bars the trend is tiny next to the noise
(the dev window's mean 1-minute return is +0.01 bps against a 6.8 bps
stdev) and every round trip pays ~15-26 bps, so fast trend systems
whipsaw and every regime switch is a loss. Small lots keep the impact
per leg to ~2-3 bps. Local replay on the dev window: net PnL +$13.05
on 32 trades, max drawdown 0.62% (own exact-protocol replay). Official
kit grade-local: net PnL +$14.85 on 34 trades, max drawdown 0.78%,
0 rejected orders, deterministic (two runs, identical action logs).

Determinism: all decisions use integer arithmetic on the bars' integer
closes only. No clock, no environment, no randomness, no network, no
files. Two runs on the same data produce the same orders.

Protocol: agent-fun/bars-replay/v1, spoken through the kit's Python shim
(vendor/makefun_bars.py, a byte-identical copy of the kit SDK).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"
# Orders are capped at 1% of slippage past the close they were decided on, so
# a fill into a sudden gap is refused (and re-sent next bar) instead of
# executing far from the price the decision was based on.
MAX_SLIPPAGE_BPS = 100
# Amounts in quote units (1 USDC = 1,000,000 quote units).
MIN_NOTIONAL = 100_000_000  # 100 USDC, the harness minimum per order
# Anchor grid: $200 lots, at most $800 held, 15 bps between anchor steps.
GRID_LOT = 200_000_000
GRID_MAX = 800_000_000
GRID_STEP_BPS = 15
# Band scalp: $100 lots, at most $400 held, 20 bps around the EMA.
SCALP_LOT = 100_000_000
SCALP_MAX = 400_000_000
SCALP_BAND_BPS = 20
EMA_LEN = 16


class DayTrader:
    """Close history, EMA16, grid anchors and the two quantity books."""

    def __init__(self):
        self.bars_seen = 0       # fresh CBBTC bars answered so far
        self.ema = None          # EMA16 of closes (integer)
        self.buy_anchor = None   # close of the last anchor-grid buy sent
        self.sell_anchor = None  # close of the last anchor-grid sell sent
        self.grid_qty = 0        # CBBTC qty owned by the grid book
        self.scalp_qty = 0       # CBBTC qty owned by the scalp book
        self._next_grid = 1      # deterministic client-id counters
        self._next_scalp = 1

    # -- pricing helpers (qty_scale 8, price_scale 5, quote_scale 6) -----
    @staticmethod
    def _value(qty, price):
        return qty * price * 10 ** 6 // 10 ** 13

    @staticmethod
    def _qty_for(target_units, price):
        # Qty worth about target_units at price, with a 1% buffer so
        # truncation never drops a sell below the $100 minimum notional.
        return target_units * 10 ** 13 // (price * 10 ** 6) * 101 // 100 + 1

    def _sell_order(self, book_qty, total_qty, lot, close, tag, counter):
        """One lot's sell from a book, or None if it cannot be sent."""
        if book_qty <= 0:
            return None
        qty = min(self._qty_for(lot, close), book_qty)
        if qty <= 0:
            return None
        # A sell must be worth at least $100 at the decision close unless
        # it empties the whole position.
        if qty < total_qty and self._value(qty, close) < MIN_NOTIONAL:
            return None
        return {"side": "sell", "symbol": SYMBOL, "qty": qty,
                "max_slippage_bps": MAX_SLIPPAGE_BPS,
                "client_id": "%s%d" % (tag, counter)}

    # -- protocol --------------------------------------------------------
    def on_batch(self, state, batch):
        # Fold the previous batch's fills into the books first: a fill's
        # client_id says which book it belongs to (a = anchor grid,
        # m = band scalp).
        for fill in batch.get("fills", []):
            if fill.get("status") != "filled":
                continue
            cid = fill.get("client_id") or ""
            qty = int(fill.get("qty") or 0)
            if qty <= 0:
                continue
            if cid.startswith("a"):
                if fill.get("side") == "buy":
                    self.grid_qty += qty
                else:
                    self.grid_qty = max(0, self.grid_qty - qty)
            elif cid.startswith("m"):
                if fill.get("side") == "buy":
                    self.scalp_qty += qty
                else:
                    self.scalp_qty = max(0, self.scalp_qty - qty)

        fresh = any(bar["symbol"] == SYMBOL for bar in batch.get("bars", []))
        if not fresh or state.warming_up:
            return []
        close = state.close(SYMBOL)
        if close is None:
            return []
        self.bars_seen += 1
        if self.ema is None:
            self.ema = close
        else:
            self.ema = self.ema + (2 * (close - self.ema)) // (EMA_LEN + 1)
        if self.bars_seen < 3:
            # No decisions on the first two bars: the anchors are seeded
            # from the third bar's close.
            return []
        if self.buy_anchor is None:
            self.buy_anchor = close
        if self.sell_anchor is None:
            self.sell_anchor = close

        held = state.positions.get(SYMBOL)
        total_qty = held.qty if held else 0
        orders = []
        spent = 0  # quote units the buys of this reply will spend

        # Anchor grid: sticky anchors, patient buys and sells.
        grid_val = self._value(self.grid_qty, close)
        if close * 10000 <= self.buy_anchor * (10000 - GRID_STEP_BPS):
            if grid_val + GRID_LOT <= GRID_MAX and state.cash >= GRID_LOT:
                orders.append({"side": "buy", "symbol": SYMBOL,
                               "notional_quote_units": GRID_LOT,
                               "max_slippage_bps": MAX_SLIPPAGE_BPS,
                               "client_id": "a%d" % self._next_grid})
                self._next_grid += 1
                spent += GRID_LOT
                self.buy_anchor = close
        if close * 10000 >= self.sell_anchor * (10000 + GRID_STEP_BPS):
            if grid_val >= GRID_LOT:
                order = self._sell_order(self.grid_qty, total_qty, GRID_LOT,
                                         close, "a", self._next_grid)
                if order is not None:
                    self._next_grid += 1
                    orders.append(order)
                    self.sell_anchor = close

        # Band scalp: mean reversion around the EMA, wide band only.
        if self.bars_seen >= EMA_LEN + 2:
            scalp_val = self._value(self.scalp_qty, close)
            if close * 10000 < self.ema * (10000 - SCALP_BAND_BPS):
                if scalp_val + SCALP_LOT <= SCALP_MAX and state.cash - spent >= SCALP_LOT:
                    orders.append({"side": "buy", "symbol": SYMBOL,
                                   "notional_quote_units": SCALP_LOT,
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS,
                                   "client_id": "m%d" % self._next_scalp})
                    self._next_scalp += 1
                    spent += SCALP_LOT
            elif close * 10000 > self.ema * (10000 + SCALP_BAND_BPS):
                if scalp_val >= SCALP_LOT:
                    order = self._sell_order(self.scalp_qty, total_qty, SCALP_LOT,
                                             close, "m", self._next_scalp)
                    if order is not None:
                        self._next_scalp += 1
                        orders.append(order)
        return orders


def main():
    bot = DayTrader()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
