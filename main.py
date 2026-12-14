"""Flow-confirmed reserve-crossing bot for pumpfun-replay/v2 (Dec 14 sprint).

Design notes from measuring the kit's dev window before writing this:

- Most coins that attract SOL still die, and the graduations that complete
  inside their creation slot can never be bought. Any edge has to come from
  exit discipline and fill selection, not from picking winners.
- A buy with tight max-slippage is a free limit order: if the curve pumps
  during the 2-slot fill delay, the fill is rejected at no cost.
- The first whale-sized sell after entry is the best early-warning signal
  in the tape; leaving on it beats waiting for a trailing stop, which the
  ensuing cascade gaps straight through.

Rules: buy the first crossing of 10 SOL real reserve when the last two
minutes of flow are buy-led with at least five distinct buyers (0.06 SOL);
add 0.30 SOL if a held coin crosses 20 SOL still working; bank 60% at
+25%; trail the rest 12% from peak (armed +15%); hard cut -12%; exit on a
>=0.25 SOL sell, a creator sell, a 90-second stall in profit, or after
20 minutes. One entry per coin, no averaging down.

Deterministic, stdlib only, bounded per-mint state.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bot  # noqa: E402

SOL = 1_000_000_000

ENTRY_RQ = 10 * SOL
ENTRY_STAKE = 60_000_000
ADD_RQ = 20 * SOL
ADD_STAKE = 300_000_000
MAX_RQ = 85 * SOL
MAX_AGE_SEC = 1200
FLOW_SEC = 120
MIN_BUY_SHARE = 0.55
MIN_BUYERS = 5
MIN_CLIP = 10_000_000
TP_GAIN = 0.25
TP_FRAC = 0.60
TRAIL_STOP = 0.12
TRAIL_ARM = 0.15
HARD_STOP = 0.12
TIME_STOP_SEC = 1200
STALL_SEC = 90
BIG_SELL = 250_000_000
CREATOR_SELL = 100_000_000
SLIPPAGE_BPS = 125


class Bot:
    def __init__(self):
        self.coins = {}      # mint -> dict
        self.held = set()    # mints entered and not yet fully exited
        self.now = 0

    def coin(self, mint, created, creator):
        c = self.coins.get(mint)
        if c is None:
            c = {
                "created": created, "creator": creator, "trades": deque(),
                "judged": False, "added": False, "entered": False,
                "done": False, "vwap": 0.0, "peak": 0.0, "peak_t": 0,
                "entry_t": 0, "buy_pending": False, "sell_pending": False,
                "banked": False, "flee": False,
            }
            self.coins[mint] = c
        return c

    @staticmethod
    def price(curve):
        vt = curve.virtual_token_reserves
        return curve.virtual_quote_reserves / vt if vt > 0 else 0.0

    def flow_confirmed(self, c):
        cutoff = self.now - FLOW_SEC
        buy = sell = 0
        buyers = set()
        for (t, is_buy, quote, user) in c["trades"]:
            if t < cutoff:
                continue
            if is_buy:
                buy += quote
                buyers.add(user)
            else:
                sell += quote
        total = buy + sell
        return total > 0 and buy / total >= MIN_BUY_SHARE and len(buyers) >= MIN_BUYERS

    def sell_fraction(self, c, curve):
        """Fraction of the holding to sell now, or None to keep holding."""
        price = self.price(curve)
        if price <= 0 or c["vwap"] <= 0:
            return None
        if price > c["peak"]:
            c["peak"] = price
            c["peak_t"] = self.now
        gain = price / c["vwap"] - 1.0
        if c["flee"] or gain <= -HARD_STOP:
            return 1.0
        if not c["banked"] and gain >= TP_GAIN:
            return TP_FRAC
        if c["peak"] >= c["vwap"] * (1.0 + TRAIL_ARM) \
                and price <= c["peak"] * (1.0 - TRAIL_STOP):
            return 1.0
        if gain >= 0.05 and self.now - c["peak_t"] >= STALL_SEC:
            return 1.0
        if self.now - c["entry_t"] >= TIME_STOP_SEC:
            return 1.0
        return None

    def on_batch(self, state, batch):
        touched = []
        for e in batch["events"]:
            mint = e["mint"]
            t = int(e.get("block_time") or e.get("timestamp") or 0)
            if t > self.now:
                self.now = t
            kind = e["event"]
            if kind == "CreateEvent":
                self.coin(mint, t, e.get("creator"))
                touched.append(mint)
            elif kind == "TradeEvent":
                c = self.coin(mint, 0, e.get("creator"))
                quote = int(e["quote_amount"])
                c["trades"].append((t, bool(e["is_buy"]), quote, e.get("user")))
                while c["trades"] and c["trades"][0][0] < t - FLOW_SEC:
                    c["trades"].popleft()
                if c["entered"] and not c["done"] and not e["is_buy"]:
                    if quote >= BIG_SELL or \
                            (e.get("user") == c["creator"] and quote >= CREATOR_SELL):
                        c["flee"] = True
                touched.append(mint)
            else:
                c = self.coins.get(mint)
                if c is not None:
                    c["done"] = True
        for f in batch["fills"]:
            c = self.coins.get(f["mint"])
            if c is not None:
                c["buy_pending" if f["side"] == "buy" else "sell_pending"] = False
        for mint, holding in state.positions.items():
            c = self.coins.get(mint)
            if c is None or holding.token_amount <= 0:
                continue
            if not c["entered"]:
                c["entered"] = True
                c["entry_t"] = self.now
                c["peak"] = holding.cost_lamports / holding.token_amount
                c["peak_t"] = self.now
                self.held.add(mint)
            c["vwap"] = holding.cost_lamports / holding.token_amount
        for mint in list(self.held):
            c = self.coins[mint]
            if mint not in state.positions and not c["buy_pending"] \
                    and not c["sell_pending"]:
                c["done"] = True
                self.held.discard(mint)

        orders = []
        cap = state.hello["caps"]["max_orders_per_batch"]
        tx = state.tx_fee_lamports()
        free = state.free_cash_lamports()

        for mint in list(state.positions.keys()):
            if len(orders) >= cap:
                break
            c = self.coins.get(mint)
            curve = state.curves.get(mint)
            if c is None or curve is None or curve.complete or c["sell_pending"]:
                continue
            frac = self.sell_fraction(c, curve)
            if frac is None:
                continue
            tokens = state.positions[mint].token_amount
            orders.append({
                "side": "sell", "mint": mint,
                "token_amount": tokens if frac >= 1.0 else max(1, int(tokens * frac)),
                "max_slippage_bps": SLIPPAGE_BPS,
            })
            c["sell_pending"] = True
            if frac < 1.0:
                c["banked"] = True
            free -= tx

        seen = set()
        for mint in touched:
            if mint in seen or len(orders) >= cap:
                continue
            seen.add(mint)
            c = self.coins.get(mint)
            curve = state.curves.get(mint)
            if c is None or curve is None or curve.complete or c["done"]:
                continue
            rq = curve.real_quote_reserves
            # Add-on for a held coin crossing the higher threshold.
            if mint in state.positions:
                if c["added"] or c["sell_pending"] or c["buy_pending"] \
                        or c["banked"] or c["flee"] or rq < ADD_RQ:
                    continue
                c["added"] = True
                if c["vwap"] > 0 and self.price(curve) < c["vwap"] * 0.95:
                    continue
                clip = min(state.max_buy_lamports(mint), ADD_STAKE)
                if clip < MIN_CLIP or free < clip + tx:
                    continue
                orders.append({"side": "buy", "mint": mint, "quote_lamports": clip,
                               "max_slippage_bps": SLIPPAGE_BPS})
                c["buy_pending"] = True
                free -= clip + tx
                continue
            # Fresh entry on the first crossing, judged once.
            if c["entered"] or c["buy_pending"] or c["judged"] or rq < ENTRY_RQ:
                continue
            c["judged"] = True
            if rq > MAX_RQ:
                continue
            if c["created"] and self.now - c["created"] > MAX_AGE_SEC:
                continue
            if not self.flow_confirmed(c):
                continue
            if state.committed_position_count() + \
                    sum(1 for o in orders if o["side"] == "buy") \
                    >= state.hello["caps"]["max_open_positions"]:
                continue
            clip = min(state.max_buy_lamports(mint), ENTRY_STAKE)
            if clip < MIN_CLIP or free < clip + tx:
                continue
            orders.append({"side": "buy", "mint": mint, "quote_lamports": clip,
                           "max_slippage_bps": SLIPPAGE_BPS})
            c["buy_pending"] = True
            c["entry_t"] = self.now
            free -= clip + tx
        return orders


_bot = Bot()
on_batch = _bot.on_batch

if __name__ == "__main__":
    makefun_bot.run(on_batch)
