#!/usr/bin/env python3
"""Pull one stock's messages out of a full-day Nasdaq TotalView-ITCH 5.0 file.

    python3 extract_itch.py 07302019.NASDAQ_ITCH50.gz --stock PAYX --out payx.itch

The .gz is decompressed in chunks in memory, never onto disk.

Input and output use the same framing (Nasdaq BinaryFILE):
    [2-byte big-endian length N][N-byte ITCH message] ... [length 0 = end of session]
The BinaryFILE spec requires that final zero length, but Nasdaq's 07302019 sample
leaves it out. So the test for a complete day is ITCH's own last message, the
"End of Messages" system event. The output always gets the zero length.

Specs:
  ITCH 5.0    nasdaqtrader.com/content/technicalsupport/specifications/dataproducts/NQTVITCHspecification.pdf
  BinaryFILE  nasdaqtrader.com/content/technicalSupport/specifications/dataproducts/binaryfile.pdf
"""
import argparse
import csv
import gzip
import os
import sys
import time

# Total message length in bytes for each type, from the ITCH 5.0 spec tables
# (offset + length of the last field). Used to detect a misaligned stream.
MESSAGE_LENGTH = {
    "S": 12, "R": 39, "H": 25, "Y": 20, "L": 26, "V": 35, "W": 12, "K": 28,
    "J": 35, "h": 21, "A": 36, "F": 40, "E": 31, "C": 36, "X": 23, "D": 19,
    "U": 35, "P": 44, "Q": 40, "B": 19, "I": 50, "N": 20, "O": 48,
}
# Same table indexed by the raw type byte, because a list lookup is fast.
LENGTH_BY_BYTE = [0] * 256
for _type, _length in MESSAGE_LENGTH.items():
    LENGTH_BY_BYTE[ord(_type)] = _length

SYSTEM_EVENT = ord("S")
STOCK_DIRECTORY = ord("R")
END_OF_MESSAGES = ord("C")  # system event code of the day's last message
CHUNK_BYTES = 8 * 1024 * 1024


class ItchError(Exception):
    """The input is not a complete, well-formed ITCH 5.0 file."""


def extract(stream, stock, out, chunk_bytes=CHUNK_BYTES):
    """Copy `stock`'s messages, plus system events, from `stream` to `out`.

    Returns (messages_read, messages_written, counts, symbols), where counts[n]
    is the number of messages with stock locate n and symbols[n] is its ticker.
    """
    wanted_symbol = stock.encode("ascii").ljust(8)  # 8 bytes, space padded
    wanted_locate = -1                              # unknown until its 'R' arrives
    counts = [0] * 65536                            # locate is a 16-bit field
    symbols = {}
    written = 0
    last_event = None
    buf = b""
    ended = False

    while not ended:
        try:
            chunk = stream.read(chunk_bytes)
        except EOFError:
            raise ItchError("the .gz is cut off: the download is incomplete") from None
        if not chunk:
            if buf:
                raise ItchError("the file ends in the middle of a message")
            break

        # A message can straddle two chunks, so keep the unfinished tail.
        buf += chunk
        end = len(buf)
        pos = 0

        while pos + 2 <= end:
            length = buf[pos] << 8 | buf[pos + 1]
            if length == 0:
                ended = True
                break

            start = pos + 2
            stop = start + length
            if stop > end:
                break  # rest of this message is in the next chunk

            kind = buf[start]
            if LENGTH_BY_BYTE[kind] != length:
                raise ItchError(
                    f"message {sum(counts) + 1}: type {chr(kind)!r} has length {length}, "
                    f"spec says {LENGTH_BY_BYTE[kind] or 'no such type'}")

            locate = buf[start + 1] << 8 | buf[start + 2]
            counts[locate] += 1

            if kind == STOCK_DIRECTORY:
                symbol = buf[start + 11:start + 19]
                symbols[locate] = symbol.decode("ascii").rstrip()
                if symbol == wanted_symbol:
                    wanted_locate = locate
            elif kind == SYSTEM_EVENT:
                last_event = buf[start + 11]

            if locate == wanted_locate or kind == SYSTEM_EVENT:
                out.write(buf[pos:stop])  # length prefix included
                written += 1

            pos = stop

        buf = buf[pos:]

    if last_event != END_OF_MESSAGES:
        raise ItchError("the day is incomplete: no End of Messages event")
    if wanted_locate < 0:
        raise ItchError(f"{stock} is not in this file's stock directory")
    out.write(b"\x00\x00")
    return sum(counts), written, counts, symbols


def write_counts(path, counts, symbols):
    """Save messages per stock, busiest first, to help choose a stock."""
    rows = sorted(((counts[n], symbol) for n, symbol in symbols.items()), reverse=True)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["rank", "stock", "messages"])
        for rank, (count, symbol) in enumerate(rows, 1):
            writer.writerow([rank, symbol, count])


def main():
    parser = argparse.ArgumentParser(description="Extract one stock from an ITCH 5.0 .gz file.")
    parser.add_argument("input", help="full-day file, still gzipped")
    parser.add_argument("--stock", required=True, help="ticker, for example PAYX")
    parser.add_argument("--out", required=True, help="output file")
    parser.add_argument("--counts", help="also save messages per stock to this CSV")
    args = parser.parse_args()

    # Write to a temporary name so a failed run can't leave a file that looks finished.
    partial = args.out + ".partial"
    began = time.time()
    try:
        with gzip.open(args.input, "rb") as stream, open(partial, "wb") as out:
            read, written, counts, symbols = extract(stream, args.stock.upper(), out)
    except (ItchError, OSError) as error:
        if os.path.exists(partial):
            os.remove(partial)
        sys.exit(f"error: {error}")
    os.replace(partial, args.out)

    if args.counts:
        write_counts(args.counts, counts, symbols)
    print(f"read {read:,} messages in {time.time() - began:.0f} s")
    print(f"wrote {written:,} messages, {os.path.getsize(args.out):,} bytes, to {args.out}")


if __name__ == "__main__":
    main()
