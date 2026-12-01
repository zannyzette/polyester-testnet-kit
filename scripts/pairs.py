#!/usr/bin/env python3
"""pairs.py — daftar pair yang bisa ditradingkan + spread & kedalaman buku.

Pakai ini untuk memilih PAIR sendiri. Bot volume di kit ini TIDAK mengunci satu
pair: pilih yang spread-nya masuk akal dan bukunya cukup tebal.

    python scripts/pairs.py
    python scripts/pairs.py --depth 5 --top 10
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import poly  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--depth", type=int, default=5, help="level buku yang dihitung (1,5,10,20,50)")
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()

    c = poly.client()
    rows = []
    try:
        for sym in poly.pairs(c):
            try:
                bid, ask = poly.touch(c, sym)
                d_bid, d_ask = poly.book_depth_usd(c, sym, depth=args.depth)
                spread = (ask - bid) / ask * 100 if ask else 0.0
                rows.append((sym, bid, ask, spread, d_bid, d_ask))
            except Exception:
                continue
    finally:
        try:
            c.close()
        except Exception:
            pass

    rows.sort(key=lambda r: r[3])
    print(f"{'PAIR':<14}{'BID':>12}{'ASK':>12}{'SPREAD%':>9}{'DEPTH_BID$':>12}{'DEPTH_ASK$':>12}")
    print("-" * 71)
    for sym, bid, ask, spread, d_bid, d_ask in rows[: args.top]:
        print(f"{sym:<14}{bid:>12.6g}{ask:>12.6g}{spread:>9.3f}{d_bid:>12,.0f}{d_ask:>12,.0f}")
    print("-" * 71)
    print("Spread kecil = biaya bolak-balik kecil. Depth kecil = order besar akan macet,"
          " bukan gagal — turunkan TRIP_CAP_USD.")


if __name__ == "__main__":
    main()
