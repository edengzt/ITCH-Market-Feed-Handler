#!/usr/bin/env python3
"""Measure what the stage 3 price level structure has to handle:

    python3 book_stats.py ../stage1/nvda_07302019.itch nvda_07302019.expected.csv

One tick is $0.01, which is 100 in ITCH price units.
"""
import collections
import csv
import sys

from order_book import BUY, SELL, OrderBook, read_messages

TICK = 100
WINDOWS = (512, 1024, 2048, 4096, 8192)


def percentile(counter, percent):
    """Smallest value that at least `percent` % of the counted items don't exceed."""
    need = sum(counter.values()) * percent / 100
    seen = 0
    for value in sorted(counter):
        seen += counter[value]
        if seen >= need:
            return value


def best_window(updates, ticks):
    """The price range of `ticks` ticks that holds the most updates: (count, low tick)."""
    prices = sorted(updates)
    best = (0, 0)
    inside = first = 0
    for price in prices:
        inside += updates[price]
        while price - prices[first] >= ticks:
            inside -= updates[prices[first]]
            first += 1
        best = max(best, (inside, prices[first]))
    return best


def measure(itch_path, csv_path):
    book = OrderBook()
    peak_levels = {BUY: 0, SELL: 0}
    updates = collections.Counter()    # tick -> adds and removals at that price
    refills = collections.Counter()    # ticks from an emptied best level to the next one
    distances = collections.Counter()  # ticks from an update to its side's best price
    tops = collections.Counter()       # best price tick -> rows, during market hours
    off_tick = peak_order = peak_level = max_ref = 0
    market_open = False
    before = {BUY: 0, SELL: 0}

    with open(itch_path, "rb") as stream, open(csv_path, newline="") as f:
        for body, row in zip(read_messages(stream), csv.DictReader(f)):
            kind = chr(body[0])
            touched = []
            ref = int.from_bytes(body[11:19], "big")
            if kind in "ECXDU":
                side, price, _ = book.orders[ref]
                touched.append((side, price))
            book.apply(body)
            if kind in "AFU":
                new_ref = int.from_bytes(body[19:27], "big") if kind == "U" else ref
                side, price, shares = book.orders[new_ref]
                touched.append((side, price))
                peak_order = max(peak_order, shares)
                max_ref = max(max_ref, new_ref)
            elif kind == "S" and body[11:12] in (b"Q", b"M"):  # market opens, closes
                market_open = body[11:12] == b"Q"

            now = {BUY: int(row["bid_price"]), SELL: int(row["ask_price"])}
            for side, price in touched:
                updates[price // TICK] += 1
                off_tick += price % TICK != 0
                peak_level = max(peak_level, book.levels[side].get(price, 0))
                peak_levels[side] = max(peak_levels[side], len(book.levels[side]))
                if before[side]:
                    distances[abs(price - before[side]) // TICK] += 1
            for side in (BUY, SELL):
                # The old best is gone and the new one is worse: the hardware must search.
                if before[side] and now[side] and before[side] not in book.levels[side]:
                    refills[abs(now[side] - before[side]) // TICK] += 1
                if market_open and now[side]:
                    tops[now[side] // TICK] += 1
            before = now

    total = sum(updates.values())
    print(f"peak live price levels:     {peak_levels[BUY]:,} bid, {peak_levels[SELL]:,} ask")
    print(f"level updates:              {total:,}, {off_tick:,} not on a whole cent")
    print(f"order prices over the day:  ${min(updates) / 100:,.2f} to ${max(updates) / 100:,.2f}")
    print(f"best prices, market hours:  ${min(tops) / 100:,.2f} to ${max(tops) / 100:,.2f}, "
          f"{max(tops) - min(tops) + 1:,} ticks")
    print(f"largest order, level:       {peak_order:,} and {peak_level:,} shares")
    print(f"largest order reference:    {max_ref:,} ({max_ref.bit_length()} bits)")
    print("fixed table of N one-cent levels, placed with hindsight:")
    for ticks in WINDOWS:
        inside, low = best_window(updates, ticks)
        missed = sum(n for tick, n in tops.items() if not low <= tick < low + ticks)
        print(f"  {ticks:>5,}: holds {100 * inside / total:.2f}% of updates, "
              f"misses {missed:,} of {sum(tops.values()):,} best prices in market hours")
    print("ticks from an update to its side's best price: "
          + ", ".join(f"p{p} {percentile(distances, p):,}" for p in (50, 90, 99)))
    print(f"best level emptied, next one needed: {sum(refills.values()):,} times")
    print("  ticks to the next level: "
          + ", ".join(f"p{p} {percentile(refills, p):,}" for p in (50, 90, 99, 99.9))
          + f", max {max(refills):,}")


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: python3 book_stats.py FILE.itch FILE.expected.csv")
    measure(sys.argv[1], sys.argv[2])


if __name__ == "__main__":
    main()
