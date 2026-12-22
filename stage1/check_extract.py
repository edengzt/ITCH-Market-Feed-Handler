#!/usr/bin/env python3
"""Sanity-check an extracted file: python3 check_extract.py payx.itch

Every execute, cancel, delete and replace must name an order that was added
earlier and is still live. If one doesn't, messages are missing or misread.
This checks order IDs and share counts only. It is not the order book (stage 2).
"""
import collections
import struct
import sys


def messages(path):
    with open(path, "rb") as f:
        while True:
            prefix = f.read(2)
            if len(prefix) < 2:
                raise ValueError("no end-of-session marker")
            (length,) = struct.unpack(">H", prefix)
            if length == 0:
                return
            body = f.read(length)
            if len(body) < length:
                raise ValueError("the last message is cut off")
            yield body


def check(path):
    live = {}  # order reference -> shares remaining
    kinds = collections.Counter()
    errors = []
    peak = 0
    last_time = 0

    for number, m in enumerate(messages(path), 1):
        kind = chr(m[0])
        kinds[kind] += 1

        when = int.from_bytes(m[5:11], "big")
        if when < last_time:
            errors.append(f"message {number}: time goes backwards")
        last_time = when

        if kind not in "AFECXDU":
            continue
        (ref,) = struct.unpack_from(">Q", m, 11)

        if kind in "AF":
            if ref in live:
                errors.append(f"message {number}: order {ref} added twice")
            (live[ref],) = struct.unpack_from(">I", m, 20)
        elif ref not in live:
            errors.append(f"message {number}: {kind} for unknown order {ref}")
        elif kind in "ECX":
            (shares,) = struct.unpack_from(">I", m, 19)
            live[ref] -= shares
            if live[ref] < 0:
                errors.append(f"message {number}: order {ref} has negative shares")
            if live[ref] <= 0:
                del live[ref]
        elif kind == "D":
            del live[ref]
        elif kind == "U":
            del live[ref]
            new_ref, shares = struct.unpack_from(">QI", m, 19)
            if new_ref in live:
                errors.append(f"message {number}: order {new_ref} added twice")
            live[new_ref] = shares
        peak = max(peak, len(live))

    return kinds, peak, len(live), errors


def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python3 check_extract.py FILE")
    kinds, peak, left, errors = check(sys.argv[1])
    print("messages by type:", dict(kinds.most_common()))
    print(f"total messages:   {sum(kinds.values()):,}")
    print(f"peak live orders: {peak:,}")
    print(f"live at the end:  {left:,}")
    print(f"errors:           {len(errors):,}")
    for error in errors[:10]:
        print("  " + error)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
