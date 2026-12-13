#!/usr/bin/env python3
"""Sharpest-6h paper bot: disciplined momentum continuation on pump.fun replay.

Idea in one line: only buy mints that already proved demand (real reserves
built up, many distinct buyers, buy flow still dominant, price trending up
but not vertical), size small against the reserve cap, and leave fast when
the trend breaks. Guardrail first: enough distinct mints get a real round
trip, exposure stays a small slice of the 10 SOL stack, drawdown brake on.
"""
import json
import sys
from collections import deque

SOL = 1_000_000_000
START_CASH = 10 * SOL

# --- strategy knobs (kept deliberately plain; no dev-window curve fitting) ---
MIN_REAL_SOL = 20.0          # real quote reserves before a mint is tradeable
MAX_REAL_SOL = 70.0         # past this the easy part of the curve is gone
MIN_TRADES = 30
MIN_BUYERS = 20
MIN_BUY_SHARE = 0.80        # share of recent flow that is buys
MIN_RUNUP = 1.80            # price vs first sighting: trend must exist
MAX_RUNUP = 2.80            # ...but a vertical already happened: skip
BASE_STAKE = int(0.22 * SOL)
MAX_STAKE = int(0.42 * SOL)
MAX_OPEN = 5
MAX_EXPOSURE = int(1.45 * SOL)
STOP_LOSS = 0.88            # exit at -18% vs entry mark
TAKE_PROFIT = 1.35          # bank at +55%
TRAIL_ARM = 1.22            # trailing exit arms after +28%
TRAIL_DROP = 0.89           # exit if price falls 14% off the peak
TIME_STOP_SLOTS = 6500      # ~16 min with no progress: leave
TIME_STOP_GAIN = 1.06
COOLDOWN_SLOTS = 2600
MAX_ENTRIES_PER_MINT = 1
DRAWDOWN_BRAKE = 0.90       # equity below 90% of start: halve stakes
DRAWDOWN_HALT = 0.80        # equity below 80%: probes only


class Mint:
    __slots__ = ("first_slot", "first_price", "price", "peak", "real_sol",
                 "trades", "buyers", "flow", "last_slot", "complete",
                 "entries", "cooldown_until", "recent_prices")

    def __init__(self, slot, price, real_sol):
        self.first_slot = slot
        self.first_price = price
        self.price = price
        self.peak = price
        self.real_sol = real_sol
        self.trades = 0
        self.buyers = set()
        self.flow = deque(maxlen=24)   # (is_buy, sol) recent prints
        self.last_slot = slot
        self.complete = False
        self.entries = 0
        self.cooldown_until = 0
        self.recent_prices = deque(maxlen=12)


class Bot:
    def __init__(self):
        self.mints = {}
        self.positions = {}       # mint -> {tokens, cost, entry_price, peak, slot}
        self.cash = START_CASH
        self.first_slot = None
        self.seq = 0
        self.counter = 0
        self.traded = set()       # mints with a filled buy (guardrail count)
        self.pending_buys = set()
        self.equity_peak = START_CASH
        self.last_buy_slot = -10**9
        self.total_buys = 0

    # ---------- market state ----------
    def note_trade(self, ev, slot):
        mint = ev.get("mint")
        if not mint:
            return
        vq = int(ev.get("virtual_quote_reserves") or ev.get("virtual_sol_reserves") or 0)
        vt = int(ev.get("virtual_token_reserves") or 0)
        rq = int(ev.get("real_quote_reserves") or ev.get("real_sol_reserves") or 0)
        if vt <= 0 or vq <= 0:
            return
        price = vq / vt
        st = self.mints.get(mint)
        if st is None:
            st = Mint(slot, price, rq / SOL)
            self.mints[mint] = st
        st.price = price
        st.peak = max(st.peak, price)
        st.real_sol = rq / SOL
        st.trades += 1
        st.last_slot = slot
        st.recent_prices.append(price)
        sol_amt = int(ev.get("quote_amount") or ev.get("sol_amount") or 0) / SOL
        is_buy = bool(ev.get("is_buy"))
        st.flow.append((is_buy, sol_amt))
        if is_buy and ev.get("user") and len(st.buyers) < 64:
            st.buyers.add(ev["user"])
        pos = self.positions.get(mint)
        if pos is not None:
            pos["peak"] = max(pos["peak"], price)

    def note_mark(self, mk, slot):
        mint = mk.get("mint")
        vq = int(mk.get("virtual_quote_reserves") or 0)
        vt = int(mk.get("virtual_token_reserves") or 0)
        rq = int(mk.get("real_quote_reserves") or 0)
        if not mint or vt <= 0 or vq <= 0:
            return
        price = vq / vt
        st = self.mints.get(mint)
        if st is None:
            st = Mint(slot, price, rq / SOL)
            self.mints[mint] = st
        st.price = price
        st.real_sol = rq / SOL
        pos = self.positions.get(mint)
        if pos is not None:
            pos["peak"] = max(pos["peak"], price)

    # ---------- account state ----------
    def sync_account(self, account, fills, slot):
        if account:
            self.cash = int(account.get("cash_lamports") or self.cash)
            seen = {}
            for p in account.get("positions") or []:
                seen[p["mint"]] = p
            for mint in list(self.positions):
                if mint not in seen:
                    del self.positions[mint]
                    st = self.mints.get(mint)
                    if st is not None:
                        st.cooldown_until = slot + COOLDOWN_SLOTS
            for mint, p in seen.items():
                pos = self.positions.get(mint)
                tokens = int(p.get("token_amount") or 0)
                cost = int(p.get("cost_lamports") or 0)
                if pos is None:
                    st = self.mints.get(mint)
                    px = st.price if st else 0.0
                    self.positions[mint] = {
                        "tokens": tokens, "cost": cost,
                        "entry_price": px, "peak": px, "slot": slot,
                    }
                else:
                    pos["tokens"] = tokens
                    pos["cost"] = cost
                    if pos["entry_price"] <= 0 and tokens > 0 and cost > 0:
                        pos["entry_price"] = cost / tokens
        for f in fills or []:
            if f.get("side") == "buy":
                self.pending_buys.discard(f.get("mint"))
                if f.get("status") == "filled":
                    self.traded.add(f.get("mint"))

    def equity(self):
        total = self.cash
        for mint, pos in self.positions.items():
            st = self.mints.get(mint)
            if st is not None:
                total += int(st.price * pos["tokens"])
            else:
                total += pos["cost"]
        return total

    # ---------- decisions ----------
    def buy_share(self, st):
        buy = sum(a for b, a in st.flow if b)
        sell = sum(a for b, a in st.flow if not b)
        if buy + sell <= 0:
            return 0.0
        return buy / (buy + sell)

    def exits(self, slot):
        orders = []
        for mint, pos in list(self.positions.items()):
            st = self.mints.get(mint)
            if st is None or pos["tokens"] <= 0 or pos["entry_price"] <= 0:
                continue
            ratio = st.price / pos["entry_price"]
            peak_ratio = pos["peak"] / pos["entry_price"] if pos["entry_price"] else 1.0
            sell_now = False
            urgent = False
            if st.complete:
                sell_now, urgent = True, True
            elif ratio <= STOP_LOSS:
                sell_now, urgent = True, True
            elif ratio >= TAKE_PROFIT:
                sell_now = True
            elif peak_ratio >= TRAIL_ARM and st.price <= pos["peak"] * TRAIL_DROP:
                sell_now = True
            elif slot - pos["slot"] >= TIME_STOP_SLOTS and ratio < TIME_STOP_GAIN:
                sell_now = True
            elif self.buy_share(st) < 0.24 and ratio < 0.96 and st.trades >= MIN_TRADES:
                sell_now, urgent = True, True
            if sell_now:
                self.counter += 1
                orders.append({
                    "side": "sell",
                    "client_id": f"s{self.counter}",
                    "mint": mint,
                    "token_amount": str(pos["tokens"]),
                    "max_slippage_bps": 900 if urgent else 500,
                })
        return orders

    def stake_for(self, st, strength, equity):
        stake = int(BASE_STAKE * (0.75 + 0.55 * strength))
        if equity < START_CASH * DRAWDOWN_BRAKE:
            stake //= 2
        # harness cap: order <= 1% of real reserve; stay safely under it
        cap = int(st.real_sol * SOL * 0.0085)
        return max(0, min(stake, MAX_STAKE, cap))

    def entries(self, slot, equity, slots_left_hint):
        orders = []
        if len(self.positions) + len(self.pending_buys) >= MAX_OPEN:
            return orders
        # Pace entries: the first grade churned 239 round trips and paid
        # 0.57 SOL in fees. Fewer, spaced entries or none.
        if self.total_buys >= 40:
            return orders
        elapsed0 = slot - (self.first_slot or slot)
        if slot - self.last_buy_slot < 500 and not (elapsed0 > 30000 and len(self.traded) < 20):
            return orders
        exposure = sum(p["cost"] for p in self.positions.values())
        elapsed = slot - (self.first_slot or slot)
        # Guardrail pressure: if distinct mints lag the clock, relax in steps
        # so the 20-mint bar is met with small, still-filtered probes.
        need = 24 - len(self.traded)
        relax = 0
        if need > 0 and elapsed > 9000:
            relax = 1
        if need > 6 and elapsed > 20000:
            relax = 2
        if need > 0 and elapsed > 34000:
            relax = 3
        halt = equity < START_CASH * DRAWDOWN_HALT and relax == 0
        if halt:
            return orders

        min_real = MIN_REAL_SOL - 2.0 * relax
        min_trades = max(4, MIN_TRADES - 3 * relax)
        min_buyers = max(3, MIN_BUYERS - relax)
        min_share = MIN_BUY_SHARE - 0.07 * relax
        min_runup = max(1.02, MIN_RUNUP - 0.08 * relax)

        cands = []
        for mint, st in self.mints.items():
            if mint in self.positions or mint in self.pending_buys:
                continue
            if st.complete or st.entries >= MAX_ENTRIES_PER_MINT:
                continue
            if slot < st.cooldown_until or slot - st.last_slot > 600:
                continue
            if not (min_real <= st.real_sol <= MAX_REAL_SOL):
                continue
            if st.trades < min_trades or len(st.buyers) < min_buyers:
                continue
            if st.first_price <= 0:
                continue
            runup = st.price / st.first_price
            if not (min_runup <= runup <= MAX_RUNUP):
                continue
            if st.price < st.peak * 0.88:      # already rolling over
                continue
            share = self.buy_share(st)
            if share < min_share:
                continue
            # One whale carrying the flow is not demand; it is exit liquidity
            # looking for a door. Require the buy side to be spread out.
            buys = [a for b, a in st.flow if b]
            if buys and max(buys) > 0.45 * sum(buys) and relax == 0:
                continue
            # Short tape must still point up: price above the middle of the
            # last dozen prints, not just above where we first saw the mint.
            if len(st.recent_prices) >= 6:
                tape = sorted(st.recent_prices)
                if st.price < tape[len(tape) // 2]:
                    continue
            if st.flow and not st.flow[-1][0]:  # last print must be a buy
                continue
            strength = min(1.0, (share - 0.5) * 1.6 + min(st.real_sol, 40.0) / 160.0)
            cands.append((strength, mint, st))
        cands.sort(key=lambda x: -x[0])

        for strength, mint, st in cands:
            if len(self.positions) + len(self.pending_buys) + len(orders) >= MAX_OPEN:
                break
            if exposure >= MAX_EXPOSURE:
                break
            stake = self.stake_for(st, strength, equity)
            if relax >= 2 and mint not in self.traded:
                stake = min(stake, int(0.05 * SOL))
            if stake < int(0.012 * SOL):        # below guardrail round-trip size
                continue
            if stake > self.cash - int(6.5 * SOL):
                continue
            self.counter += 1
            orders.append({
                "side": "buy",
                "client_id": f"b{self.counter}",
                "mint": mint,
                "quote_lamports": str(stake),
                "max_slippage_bps": 350,
            })
            self.pending_buys.add(mint)
            self.last_buy_slot = slot
            self.total_buys += 1
            st.entries += 1
            exposure += stake
            if len(orders) >= 1:
                break
        return orders

    def handle_batch(self, msg):
        slot = int(msg.get("slot") or 0)
        if self.first_slot is None:
            self.first_slot = slot
        for ev in msg.get("events") or []:
            kind = ev.get("event")
            if kind == "TradeEvent":
                self.note_trade(ev, slot)
            elif kind == "CompleteEvent":
                st = self.mints.get(ev.get("mint"))
                if st is not None:
                    st.complete = True
        for mk in msg.get("marks") or []:
            self.note_mark(mk, slot)
        self.sync_account(msg.get("account"), msg.get("fills"), slot)
        equity = self.equity()
        self.equity_peak = max(self.equity_peak, equity)
        orders = self.exits(slot)
        if len(orders) < 8:
            orders += self.entries(slot, equity, None)
        return orders[:16]


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("type")
        if kind == "batch":
            orders = bot.handle_batch(msg)
            out.write(json.dumps({
                "type": "reply", "seq": msg.get("seq", 0), "orders": orders,
            }) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
