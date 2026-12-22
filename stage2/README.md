# Stage 2: Python reference order book

This produces the expected best bid and ask after every message. In stage 3 the
SystemVerilog book has to match it row for row.

```
cd stage2
python3 test_stage2.py
python3 order_book.py ../stage1/nvda_07302019.itch --out nvda_07302019.expected.csv
python3 check_expected.py ../stage1/nvda_07302019.itch nvda_07302019.expected.csv
python3 book_stats.py ../stage1/nvda_07302019.itch nvda_07302019.expected.csv
```

To use another stock, give it that stock's stage 1 file. Nothing here names a stock.
The CSV files stay out of git because they are derived from Nasdaq data.

## How the book works

It keeps two tables:

| Table | Key | Value | Why it exists |
|---|---|---|---|
| `orders` | order reference | side, price, shares left | Executions, cancels and deletes give only a reference |
| `levels` (one per side) | price | total shares there | Gives the best price and its size |

The best bid is the highest key in the bid levels. The best ask is the lowest key
in the ask levels. Each message changes the tables like this (ITCH 5.0 spec, 1.3 and 1.4):

| Type | Meaning | What the book does |
|---|---|---|
| A, F | Add | Store the order and add its shares to its level |
| E | Executed | Take the shares off the order and its level |
| C | Executed at another price | Same as E. The trade price is ignored |
| X | Partly cancelled | Same as E |
| D | Deleted | Take off all the shares that are left |
| U | Replaced | Delete the old reference, then add the new one on the same side |
| others | | Nothing |

An order with no shares left is removed, and so is a level with no shares left.

Three details are easy to get wrong:

- **C carries a price that is not the order's price.** The shares leave the level where
  the order was displayed. Using the trade price would corrupt two levels.
- **U has no side.** It has to be read from the old order before that order is removed.
- **P (trade) is not a book change.** It reports a trade against a hidden order, which was
  never added to the book.

If a message is impossible, such as a delete for an unknown order, the script stops with
an error. Skipping it would hide missing data.

## Output format

One row for every message in the input, including the ones that don't change the book:

```
message,type,bid_price,bid_shares,ask_price,ask_shares
4,D,0,0,1000200,50
```

Prices are ITCH's integers in units of $0.0001, so 1000200 is $100.02. They are never
converted to floats, which can't hold most cent values exactly. An empty side is price 0
and shares 0, and shares 0 is the reliable sign, since no real level has 0 shares.

## How we know it's right

- `test_stage2.py` has small cases worked out by hand.
- `check_expected.py` recomputes every row with a second book written a different way: a heap
  of orders for each side and no level totals.
- It also tests the book against the market. Nasdaq fills the best price first, so each `E`
  should hit an order at the best price at that moment. Neither book knows that rule.

Limit: both books were written from the same reading of the spec, so the second book alone
would not catch a misread rule. The execution test is the one that could, but it covers the
best price only, not deeper levels.

## How the hardware will differ

`max()` and `min()` look at every level. That is fine in Python, but hardware can't do it in
one cycle. A dictionary also never fills up or collides, while a table in block RAM can do
both. Those are the two stage 3 design problems, and `book_stats.py` measures how hard they are.
