#!/usr/bin/env python3
"""Reference order book: the best bid and ask after every message in a stage 1 extract.

    python3 order_book.py ../stage1/nvda_07302019.itch --out nvda_07302019.expected.csv

The SystemVerilog book is checked against this file, so this code aims to be
obviously correct, not fast.

Prices stay as ITCH's raw integers, in units of $0.0001. They are never turned
into floats, so the hardware's 32-bit prices can be compared exactly.

Field offsets are from the ITCH 5.0 spec, sections 1.3 and 1.4:
nasdaqtrader.com/content/technicalsupport/specifications/dataproducts/NQTVITCHspecification.pdf
"""
import argparse
import os
import struct
import sys

BUY, SELL = "B", "S"
EMPTY = (0, 0)  # what an empty side reports: price 0, shares 0


class BookError(Exception):
    """A message that cannot be right, so data is missing or misread."""


class OrderBook:
    """Two tables, the same two the hardware needs.

    orders: order reference -> [side, price, shares left]
    levels: side -> {price: total shares at that price}

    Executions, cancels and deletes only carry an order reference. `orders`
    turns that into a side and price, and `levels` gives the best price.
    """

    def __init__(self):
        self.orders = {}
        self.levels = {BUY: {}, SELL: {}}

    def best_bid(self):
        bids = self.levels[BUY]
        if not bids:
            return EMPTY
        price = max(bids)
        return price, bids[price]

    def best_ask(self):
        asks = self.levels[SELL]
        if not asks:
            return EMPTY
        price = min(asks)
        return price, asks[price]

    def apply(self, body):
        """Update the book with one ITCH message. Other message types do nothing."""
        kind = chr(body[0])

        if kind in "AF":  # add; F also has a firm ID at the end, which we ignore
            ref, side, shares = struct.unpack_from(">QcI", body, 11)
            (price,) = struct.unpack_from(">I", body, 32)
            self._add(ref, side.decode("latin-1"), price, shares)

        elif kind in "ECX":  # executed, executed at another price, partly cancelled
            # C also carries the trade price. The book ignores it, because the
            # shares leave the level where the order was displayed.
            ref, shares = struct.unpack_from(">QI", body, 11)
            self._reduce(ref, shares)

        elif kind == "D":  # delete: everything left goes
            (ref,) = struct.unpack_from(">Q", body, 11)
            self._reduce(ref, self._find(ref)[2])

        elif kind == "U":  # replace: remove the old order, add the new one
            old_ref, new_ref, shares, price = struct.unpack_from(">QQII", body, 11)
            side, _, left = self._find(old_ref)  # U has no side, so keep the old one
            self._reduce(old_ref, left)
            self._add(new_ref, side, price, shares)

    def _find(self, ref):
        if ref not in self.orders:
            raise BookError(f"order {ref} is not in the book")
        return self.orders[ref]

    def _add(self, ref, side, price, shares):
        if side not in (BUY, SELL):
            raise BookError(f"order {ref} has side {side!r}")
        if ref in self.orders:
            raise BookError(f"order {ref} was added twice")
        self.orders[ref] = [side, price, shares]
        level = self.levels[side]
        level[price] = level.get(price, 0) + shares

    def _reduce(self, ref, shares):
        order = self._find(ref)
        side, price, left = order
        if shares > left:
            raise BookError(f"order {ref} has {left} shares, cannot remove {shares}")

        order[2] -= shares
        if order[2] == 0:
            del self.orders[ref]

        level = self.levels[side]
        level[price] -= shares
        if level[price] == 0:
            del level[price]


def read_messages(stream):
    """Yield each message from [2-byte length][message]... ending in a zero length."""
    while True:
        prefix = stream.read(2)
        if len(prefix) < 2:
            raise BookError("the file has no end-of-session marker")
        length = int.from_bytes(prefix, "big")
        if length == 0:
            return
        body = stream.read(length)
        if len(body) < length:
            raise BookError("the last message is cut off")
        yield body


def write_expected(stream, out):
    """Write one CSV row per message and return the number of messages."""
    out.write("message,type,bid_price,bid_shares,ask_price,ask_shares\n")
    book = OrderBook()
    number = 0
    for number, body in enumerate(read_messages(stream), 1):
        try:
            book.apply(body)
        except BookError as error:
            raise BookError(f"message {number}: {error}") from None
        bid_price, bid_shares = book.best_bid()
        ask_price, ask_shares = book.best_ask()
        out.write(f"{number},{chr(body[0])},{bid_price},{bid_shares},{ask_price},{ask_shares}\n")
    return number


def main():
    parser = argparse.ArgumentParser(description="Write the best bid and ask after every message.")
    parser.add_argument("input", help="one stock's .itch file from stage 1")
    parser.add_argument("--out", required=True, help="output CSV")
    args = parser.parse_args()

    # Write to a temporary name so a failed run can't leave a file that looks finished.
    partial = args.out + ".partial"
    try:
        with open(args.input, "rb") as stream, open(partial, "w", newline="") as out:
            count = write_expected(stream, out)
    except (BookError, OSError) as error:
        if os.path.exists(partial):
            os.remove(partial)
        sys.exit(f"error: {error}")
    os.replace(partial, args.out)
    print(f"wrote {count:,} rows to {args.out}")


if __name__ == "__main__":
    main()
