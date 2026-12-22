#!/usr/bin/env python3
"""Check the expected output two ways that don't use order_book.py:

    python3 check_expected.py ../stage1/nvda_07302019.itch nvda_07302019.expected.csv

1. Recompute. A second book, written differently: no price level table, only a
   heap of orders per side. Every row must match.
2. Compare with the market. Nasdaq fills the best price first, so an 'E'
   execution should hit an order that is at the best price at that moment.
   Nothing in the book code knows this rule, so a wrong book would break it.
   This one is reported, not required.
"""
import csv
import heapq
import sys


def number(body, start, size):
    return int.from_bytes(body[start:start + size], "big")


def bodies(path):
    with open(path, "rb") as f:
        data = f.read()
    pos = 0
    while True:
        size = number(data, pos, 2)
        if size == 0:
            return
        yield data[pos + 2:pos + 2 + size]
        pos += 2 + size


class HeapBook:
    """Live orders plus one heap per side, best price on top. Dead orders stay
    in the heap until they reach the top."""

    def __init__(self):
        self.live = {}                       # ref -> [is_buy, price, shares]
        self.heaps = {True: [], False: []}   # (sort key, ref)
        self.at_price = {}                   # (is_buy, price) -> refs seen there

    def add(self, ref, is_buy, price, shares):
        self.live[ref] = [is_buy, price, shares]
        heapq.heappush(self.heaps[is_buy], (-price if is_buy else price, ref))
        self.at_price.setdefault((is_buy, price), set()).add(ref)

    def remove(self, ref, shares=None):
        is_buy, price, left = self.live[ref]
        if shares is None or shares == left:
            del self.live[ref]
            self.at_price[is_buy, price].discard(ref)
        else:
            self.live[ref][2] = left - shares

    def best(self, is_buy):
        heap = self.heaps[is_buy]
        while heap and heap[0][1] not in self.live:
            heapq.heappop(heap)
        if not heap:
            return 0, 0
        price = abs(heap[0][0])
        return price, sum(self.live[ref][2] for ref in self.at_price[is_buy, price])


def check(itch_path, csv_path):
    book = HeapBook()
    top = {True: (0, 0), False: (0, 0)}
    rows = mismatches = executions = at_best = crossed = 0
    with open(csv_path, newline="") as f:
        expected = csv.reader(f)
        next(expected)
        for body in bodies(itch_path):
            kind = chr(body[0])
            ref = number(body, 11, 8)

            if kind == "E":
                is_buy, price, _ = book.live[ref]
                executions += 1
                at_best += price == top[is_buy][0]

            if kind in ("A", "F"):
                book.add(ref, body[19:20] == b"B", number(body, 32, 4), number(body, 20, 4))
            elif kind in ("E", "C", "X"):
                book.remove(ref, number(body, 19, 4))
            elif kind == "D":
                book.remove(ref)
            elif kind == "U":
                is_buy = book.live[ref][0]
                book.remove(ref)
                book.add(number(body, 19, 8), is_buy, number(body, 31, 4), number(body, 27, 4))

            top = {side: book.best(side) for side in (True, False)}
            rows += 1
            wanted = [str(rows), kind] + [str(n) for n in top[True] + top[False]]
            mismatches += next(expected, None) != wanted
            crossed += top[True][1] > 0 and top[False][1] > 0 and top[True][0] >= top[False][0]
        mismatches += sum(1 for _ in expected)  # extra rows
    return rows, mismatches, executions, at_best, crossed


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: python3 check_expected.py FILE.itch FILE.expected.csv")
    rows, mismatches, executions, at_best, crossed = check(sys.argv[1], sys.argv[2])
    print(f"rows checked:                   {rows:,}")
    print(f"rows that differ:               {mismatches:,}")
    print(f"executions at the best price:   {at_best:,} of {executions:,}")
    print(f"rows with best bid >= best ask: {crossed:,}")
    sys.exit(1 if mismatches else 0)


if __name__ == "__main__":
    main()
