#!/usr/bin/env python3
"""Tests on hand-built messages with known answers: python3 test_stage2.py"""
import io
import os
import struct
import tempfile
import unittest

import check_expected
import order_book
from order_book import BookError, OrderBook

EMPTY = (0, 0)


def header(kind):
    return kind + struct.pack(">HH", 258, 0) + (1).to_bytes(6, "big")


def add(ref, side, shares, price, kind=b"A"):
    body = header(kind) + struct.pack(">QcI8sI", ref, side, shares, b"X".ljust(8), price)
    return body + (b"MPID" if kind == b"F" else b"")


def executed(ref, shares):
    return header(b"E") + struct.pack(">QIQ", ref, shares, 7)


def executed_at(ref, shares, price):
    return header(b"C") + struct.pack(">QIQcI", ref, shares, 7, b"Y", price)


def cancel(ref, shares):
    return header(b"X") + struct.pack(">QI", ref, shares)


def delete(ref):
    return header(b"D") + struct.pack(">Q", ref)


def replace(old, new, shares, price):
    return header(b"U") + struct.pack(">QQII", old, new, shares, price)


def system(code=b"O"):
    return header(b"S") + code


def book_after(*bodies):
    book = OrderBook()
    for body in bodies:
        book.apply(body)
    return book


class BookTests(unittest.TestCase):
    def check(self, bodies, bid, ask):
        book = book_after(*bodies)
        self.assertEqual((book.best_bid(), book.best_ask()), (bid, ask))

    def test_empty_book(self):
        self.check([], EMPTY, EMPTY)

    def test_highest_bid_and_lowest_ask_win(self):
        self.check([add(1, b"B", 100, 1000000), add(2, b"B", 200, 1000100), add(3, b"B", 300, 999900),
                    add(4, b"S", 400, 1000500), add(5, b"S", 500, 1000300), add(6, b"S", 600, 1000900)],
                   (1000100, 200), (1000300, 500))

    def test_shares_at_one_price_add_up_across_both_add_types(self):
        self.check([add(1, b"B", 100, 1000000), add(2, b"B", 50, 1000000, b"F")],
                   (1000000, 150), EMPTY)

    def test_partial_then_full_execution_falls_to_next_level(self):
        day = [add(1, b"B", 100, 1000000), add(2, b"B", 70, 999000), executed(1, 40)]
        self.check(day, (1000000, 60), EMPTY)
        self.check(day + [executed(1, 60)], (999000, 70), EMPTY)

    def test_execution_with_price_reduces_the_displayed_level(self):
        # The shares leave the order's own price, not the price it traded at.
        self.check([add(1, b"S", 100, 1000000), add(2, b"S", 80, 1000200), executed_at(1, 30, 1000200)],
                   EMPTY, (1000000, 70))

    def test_partial_cancel_and_cancel_to_zero(self):
        day = [add(1, b"S", 100, 1000000), cancel(1, 30)]
        self.check(day, EMPTY, (1000000, 70))
        book = book_after(*day, cancel(1, 70))
        self.assertEqual((book.best_ask(), book.orders), (EMPTY, {}))

    def test_delete_one_of_two_orders_keeps_the_level(self):
        self.check([add(1, b"B", 100, 1000000), add(2, b"B", 50, 1000000), delete(1)],
                   (1000000, 50), EMPTY)

    def test_replace_keeps_the_side_and_uses_the_new_reference(self):
        day = [add(1, b"S", 100, 1000000), replace(1, 2, 60, 1000300)]
        self.check(day, EMPTY, (1000300, 60))
        self.check(day + [delete(2)], EMPTY, EMPTY)
        with self.assertRaises(BookError):
            book_after(*day, delete(1))

    def test_other_messages_leave_the_book_alone(self):
        self.check([add(1, b"B", 100, 1000000), system()], (1000000, 100), EMPTY)

    def test_impossible_messages_are_rejected(self):
        one = add(1, b"B", 100, 1000000)
        cases = {
            "unknown order": [delete(9)],
            "replace unknown order": [replace(9, 10, 100, 1000000)],
            "reference added twice": [one, one],
            "replace onto a live reference": [one, add(2, b"B", 1, 1000000), replace(1, 2, 5, 1000000)],
            "too many shares executed": [one, executed(1, 101)],
            "bad side": [add(1, b"Z", 100, 1000000)],
        }
        for name, bodies in cases.items():
            with self.subTest(name), self.assertRaises(BookError):
                book_after(*bodies)


class FileTests(unittest.TestCase):
    def test_one_row_per_message_in_order(self):
        bodies = [system(), add(1, b"B", 100, 1000000), add(2, b"S", 50, 1000200), delete(1)]
        data = b"".join(struct.pack(">H", len(b)) + b for b in bodies) + b"\0\0"
        out = io.StringIO()
        self.assertEqual(order_book.write_expected(io.BytesIO(data), out), 4)
        self.assertEqual(out.getvalue().splitlines(), [
            "message,type,bid_price,bid_shares,ask_price,ask_shares",
            "1,S,0,0,0,0",
            "2,A,1000000,100,0,0",
            "3,A,1000000,100,1000200,50",
            "4,D,0,0,1000200,50",
        ])

    def test_cut_off_file_is_rejected(self):
        body = add(1, b"B", 100, 1000000)
        whole = struct.pack(">H", len(body)) + body
        for data in (whole, whole[:-1], b"\0"):
            with self.subTest(size=len(data)), self.assertRaises(BookError):
                list(order_book.read_messages(io.BytesIO(data)))

    def test_checker_agrees_and_catches_a_wrong_row(self):
        bodies = [add(1, b"B", 100, 1000000), add(2, b"B", 60, 1000000), add(3, b"B", 50, 999900),
                  add(4, b"S", 70, 1000200), executed(1, 100), executed_at(4, 20, 1000100),
                  replace(3, 5, 80, 1000100), cancel(2, 10), delete(5), executed(2, 50)]
        data = b"".join(struct.pack(">H", len(b)) + b for b in bodies) + b"\0\0"
        out = io.StringIO()
        order_book.write_expected(io.BytesIO(data), out)
        good = out.getvalue()
        bad = good.replace("5,E,1000000,60,", "5,E,1000000,61,")
        short = good[:good.rindex("10,E")]
        self.assertNotEqual(good, bad)
        with tempfile.TemporaryDirectory() as folder:
            itch, table = os.path.join(folder, "x.itch"), os.path.join(folder, "x.csv")
            with open(itch, "wb") as f:
                f.write(data)
            for text, mismatches in ((good, 0), (bad, 1), (short, 1)):
                with open(table, "w") as f:
                    f.write(text)
                rows, wrong, executions, at_best, crossed = check_expected.check(itch, table)
                self.assertEqual((rows, wrong, executions, at_best, crossed), (10, mismatches, 2, 2, 0))


if __name__ == "__main__":
    unittest.main()
