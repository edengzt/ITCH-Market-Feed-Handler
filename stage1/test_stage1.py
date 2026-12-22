#!/usr/bin/env python3
"""Tests on hand-built messages with known answers: python3 test_stage1.py"""
import gzip
import io
import os
import struct
import tempfile
import unittest

import check_extract
import extract_itch

END = b"\x00\x00"


def frame(body):
    return struct.pack(">H", len(body)) + body


def header(kind, locate, when):
    return kind + struct.pack(">HH", locate, 0) + when.to_bytes(6, "big")


def system(code, when):
    return frame(header(b"S", 0, when) + code)


def directory(locate, symbol, when=1):
    # Only the symbol matters here; the other 20 bytes are filler.
    return frame(header(b"R", locate, when) + symbol.ljust(8) + b" " * 20)


def add(locate, ref, shares, when):
    return frame(header(b"A", locate, when)
                 + struct.pack(">QcI8sI", ref, b"B", shares, b"X".ljust(8), 1000000))


def executed(locate, ref, shares, when):
    return frame(header(b"E", locate, when) + struct.pack(">QIQ", ref, shares, 7))


def cancel(locate, ref, shares, when):
    return frame(header(b"X", locate, when) + struct.pack(">QI", ref, shares))


def delete(locate, ref, when):
    return frame(header(b"D", locate, when) + struct.pack(">Q", ref))


def replace(locate, old, new, shares, when):
    return frame(header(b"U", locate, when) + struct.pack(">QQII", old, new, shares, 1000100))


# Locate 258 is 0x0102, so swapped bytes would give 513, which is the other stock.
OURS, OTHER = 258, 513
DAY = [
    (True, system(b"O", 0)),
    (True, directory(OURS, b"PAYX")),
    (False, directory(OTHER, b"PAY")),     # a prefix of our symbol
    (True, add(OURS, 10, 100, 2)),
    (False, add(OTHER, 11, 100, 3)),
    (True, executed(OURS, 10, 40, 4)),
    (True, replace(OURS, 10, 12, 50, 5)),
    (False, delete(OTHER, 11, 6)),
    (True, cancel(OURS, 12, 20, 7)),
    (True, delete(OURS, 12, 8)),
    (True, system(b"C", 9)),
]
INPUT = b"".join(m for _, m in DAY) + END
EXPECTED = b"".join(m for keep, m in DAY if keep) + END


def run(data, stock="PAYX", chunk=extract_itch.CHUNK_BYTES):
    out = io.BytesIO()
    result = extract_itch.extract(io.BytesIO(data), stock, out, chunk)
    return out.getvalue(), result


class ExtractTests(unittest.TestCase):
    def test_exact_output_at_every_chunk_size(self):
        for chunk in range(1, len(INPUT) + 2):
            with self.subTest(chunk=chunk):
                self.assertEqual(run(INPUT, chunk=chunk)[0], EXPECTED)

    def test_input_without_final_zero_length(self):
        # Nasdaq's real 07302019 file is like this.
        for chunk in (1, 7, 4096):
            with self.subTest(chunk=chunk):
                self.assertEqual(run(INPUT[:-2], chunk=chunk)[0], EXPECTED)

    def test_counts(self):
        _, (read, written, counts, symbols) = run(INPUT)
        self.assertEqual((read, written), (11, 8))
        self.assertEqual((counts[0], counts[OURS], counts[OTHER]), (2, 6, 3))
        self.assertEqual(symbols, {OURS: "PAYX", OTHER: "PAY"})

    def test_bad_input_is_rejected(self):
        cases = {
            "no End of Messages": (INPUT[:-2 - len(DAY[-1][1])], "PAYX"),
            "ends mid-message": (INPUT[:-3], "PAYX"),
            "unknown stock": (INPUT, "NOPE"),
            "one byte lost": (INPUT[:30] + INPUT[31:], "PAYX"),
        }
        for name, (data, stock) in cases.items():
            with self.subTest(name), self.assertRaises(extract_itch.ItchError):
                run(data, stock)

    def test_cut_off_gzip_is_rejected(self):
        cut = gzip.compress(INPUT)[:-20]
        with gzip.open(io.BytesIO(cut)) as stream:
            with self.assertRaises(extract_itch.ItchError):
                extract_itch.extract(stream, "PAYX", io.BytesIO())


class CheckTests(unittest.TestCase):
    def check(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "x.itch")
            with open(path, "wb") as f:
                f.write(data)
            return check_extract.check(path)

    def test_good_file(self):
        kinds, peak, left, errors = self.check(EXPECTED)
        self.assertEqual((sum(kinds.values()), peak, left, errors), (8, 1, 0, []))

    def test_missing_add_is_caught(self):
        errors = self.check(EXPECTED.replace(add(OURS, 10, 100, 2), b""))[3]
        self.assertIn("unknown order 10", errors[0])


if __name__ == "__main__":
    unittest.main()
