"""Hourly SOL/USDC-style paper challenge bot.

The book is an equal-weight basket of whatever symbols the harness offers.
A symbol earns its slice only while price holds above a slow EMA and the
last day of bars is net positive; slices are refilled when they sag well
below target.  Exits are mechanical: stop-loss, take-profit, trailing
give-back, or a decisive EMA break.  Long only, paper money, deterministic.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SHORT_EMA = 9
LONG_EMA = 36
DAY_BARS = 24
LOSS_EXIT = -0.10
PROFIT_EXIT = 0.30
TRAIL_ON = 0.15
TRAIL_BACK = 0.08
TOP_UP_UNDER = 0.55
REST_BARS = 16
IMPACT_CEILING_BPS = 100
SLIP_BPS = 250
KEEP_CASH = 0.03


class SymbolMemory:
    """Everything remembered about one symbol between bars."""

    __slots__ = ("closes", "short_ema", "long_ema", "peak", "rest_until")

    def __init__(self):
        self.closes = []
        self.short_ema = None
        self.long_ema = None
        self.peak = None
        self.rest_until = -1

    def add_close(self, close):
        self.closes.append(close)
        del self.closes[: -DAY_BARS - 1]
        for attr, span in (("short_ema", SHORT_EMA), ("long_ema", LONG_EMA)):
            old = getattr(self, attr)
            alpha = 2.0 / (span + 1)
            setattr(self, attr, float(close) if old is None else old + alpha * (close - old))

    @property
    def day_change(self):
        if len(self.closes) < 6 or self.closes[0] <= 0:
            return None
        return self.closes[-1] / self.closes[0] - 1.0

    @property
    def healthy(self):
        change = self.day_change
        return (
            change is not None
            and change > 0
            and self.short_ema is not None
            and self.long_ema is not None
            and self.short_ema > self.long_ema
        )


class BasketBot:
    def __init__(self):
        self.memory = {}

    def mem(self, symbol):
        found = self.memory.get(symbol)
        if found is None:
            found = self.memory[symbol] = SymbolMemory()
        return found

    def absorb(self, state, batch):
        for bar in batch.get("bars", []):
            self.mem(bar["symbol"]).add_close(int(bar["c"]))
        for symbol, memory in self.memory.items():
            holding = state.positions.get(symbol)
            if holding is None:
                memory.peak = None
            else:
                worth = state.value(symbol, holding.qty)
                memory.peak = worth if memory.peak is None else max(memory.peak, worth)

    def sell_signal(self, state, symbol):
        holding = state.positions[symbol]
        memory = self.mem(symbol)
        worth = state.value(symbol, holding.qty)
        if holding.cost <= 0:
            return False
        change = worth / holding.cost - 1.0
        if change <= LOSS_EXIT or change >= PROFIT_EXIT:
            return True
        peak = memory.peak or worth
        if peak / holding.cost - 1.0 >= TRAIL_ON and worth <= peak * (1.0 - TRAIL_BACK):
            return True
        return (
            memory.short_ema is not None
            and memory.long_ema is not None
            and memory.short_ema < memory.long_ema * 0.985
        )

    def decide(self, state, batch):
        self.absorb(state, batch)
        if state.warming_up:
            return []
        caps = state.hello["caps"]
        limit = caps["max_orders_per_bar"]
        floor = int(state.hello["fees"]["min_notional_quote_units"])
        orders = []
        exiting = set()
        for symbol in sorted(state.positions):
            if len(orders) >= limit:
                break
            if self.sell_signal(state, symbol):
                orders.append({
                    "side": "sell",
                    "symbol": symbol,
                    "qty": state.positions[symbol].qty,
                    "max_slippage_bps": SLIP_BPS,
                })
                exiting.add(symbol)
                self.mem(symbol).rest_until = state.seq + REST_BARS

        slots_total = max(1, caps["max_open_positions"])
        slice_size = state.equity // slots_total
        budget = max(0, state.cash - int(state.equity * KEEP_CASH))
        open_count = len(state.positions)

        candidates = [
            s for s in state.symbols
            if s not in exiting
            and state.close(s) is not None
            and state.seq >= self.mem(s).rest_until
            and self.mem(s).healthy
        ]
        candidates.sort(key=lambda s: (-(self.mem(s).day_change or 0.0), s))

        for symbol in candidates:
            if len(orders) >= limit or budget < floor:
                break
            holding = state.positions.get(symbol)
            current = state.value(symbol, holding.qty) if holding else 0
            if holding is None and open_count >= slots_total:
                continue
            if holding is not None and current >= slice_size * TOP_UP_UNDER:
                continue
            spend = min(slice_size - current, budget, state.weight_room(symbol))
            if spend < floor:
                continue
            impact = state.impact_bps(symbol, spend)
            if impact is not None and impact > IMPACT_CEILING_BPS:
                continue
            orders.append({
                "side": "buy",
                "symbol": symbol,
                "notional_quote_units": spend,
                "max_slippage_bps": SLIP_BPS,
            })
            budget -= spend
            if holding is None:
                open_count += 1
        return orders


_bot = BasketBot()


def on_batch(state, batch):
    return _bot.decide(state, batch)


if __name__ == "__main__":
    makefun_bars.run(on_batch)
