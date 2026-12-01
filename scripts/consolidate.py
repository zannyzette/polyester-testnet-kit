#!/usr/bin/env python3
"""consolidate.py — jual aset hasil faucet jadi USDT.

Kenapa perlu: faucet memberi 4-6 aset berbeda. Bot volume di kit ini menghitung
ukuran order dari saldo USDT, jadi aset lain yang dibiarkan = modal nganggur dan
trip jadi kecil.

Cara kerja: untuk tiap saldo aset yang punya pair <ASET>-USDT, jual market IOC
sebesar saldo (dibulatkan ke bawah sesuai step pair), tunggu settle, ulangi
maksimal 3 putaran. Dust di bawah MIN_NOTIONAL ($5) dibiarkan.

    python scripts/consolidate.py
    python scripts/consolidate.py --dry          # tampilkan rencana, tanpa order
    python scripts/consolidate.py --skip ETH,SOL # jangan sentuh aset ini

PERINGATAN: jangan jalankan saat bot volume sedang memegang posisi di pair yang
sama. Hentikan bot dulu, atau masukkan aset dasarnya ke --skip.
"""

import argparse
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import poly  # noqa: E402

USDT = "USDT"
MIN_NOTIONAL = float(os.environ.get("MIN_NOTIONAL", "5"))
MAX_PASSES = 3


def sell_with_step(c, pair, qty, dp, account):
    """Jual qty; kalau ditolak karena step size, coba desimal lebih kasar."""
    for d in (dp, 4, 2, 1, 0):
        q = math.floor(qty * 10**d) / 10**d
        if q <= 0:
            continue
        try:
            return poly.place_market_sell(c, pair, q, dp=d, account=account), d
        except Exception as e:  # noqa: BLE001
            msg = str(e).lower()
            if "step size" in msg or "align" in msg:
                continue
            raise
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--skip", default=os.environ.get("SKIP_ASSETS", ""))
    ap.add_argument("--account", default=os.environ.get("ACCOUNT", "main"))
    args = ap.parse_args()

    skip = {s.strip().upper() for s in args.skip.split(",") if s.strip()}

    c = poly.client()
    try:
        names = poly.asset_map(c)
        tradable = set(poly.pairs(c))
        bal = poly.balances(c, account=args.account)
        start_usdt = bal.get(poly.USDT_ID, 0.0)
        print(f"USDT awal: {start_usdt:,.2f}")

        results = {}
        for aid, amount in sorted(bal.items()):
            code = names.get(aid)
            if not code or code == USDT or amount <= 0:
                continue
            if code in skip:
                results[code] = "di-skip (--skip)"
                continue
            pair = f"{code}-USDT"
            if pair not in tradable:
                results[code] = f"tidak ada pair {pair}, dibiarkan"
                continue

            try:
                bid, _ = poly.touch(c, pair)
            except Exception as e:  # noqa: BLE001
                results[code] = f"gagal baca harga: {str(e)[:50]}"
                continue

            notional = amount * bid
            if notional < MIN_NOTIONAL:
                results[code] = f"dust ({amount:g} ~ ${notional:.2f}), dibiarkan"
                continue

            if args.dry:
                results[code] = f"[dry] akan jual {amount:g} (~${notional:.2f}) di {pair}"
                continue

            sold = 0.0
            for p in range(MAX_PASSES):
                cur = poly.balances(c, account=args.account).get(aid, 0.0)
                if cur <= 0:
                    break
                try:
                    bid, _ = poly.touch(c, pair)
                except Exception:
                    break
                if cur * bid < MIN_NOTIONAL:
                    break
                cid, dp = sell_with_step(c, pair, cur, 6, args.account)
                if not cid:
                    results[code] = f"tidak bisa dijual (step size), sisa {cur:g}"
                    break
                time.sleep(8)
                after = poly.balances(c, account=args.account).get(aid, 0.0)
                print(f"  {pair} putaran {p + 1}: {cur:g} -> {after:g} (dp={dp})")
                sold += cur - after
                if after >= cur - 1e-12:
                    results[code] = "order diterima tapi saldo tidak berubah — CEK manual"
                    break
            else:
                end = poly.balances(c, account=args.account).get(aid, 0.0)
                results[code] = f"terjual {sold:g}, sisa {end:g}"

            if code not in results:
                end = poly.balances(c, account=args.account).get(aid, 0.0)
                results[code] = f"terjual {sold:g}, sisa {end:g}"

        end_usdt = poly.balances(c, account=args.account).get(poly.USDT_ID, 0.0)
        print(json.dumps({
            "hasil": results,
            "usdt_awal": round(start_usdt, 2),
            "usdt_akhir": round(end_usdt, 2),
            "selisih": round(end_usdt - start_usdt, 2),
        }, indent=1))
    finally:
        try:
            c.close()
        except Exception:
            pass


if __name__ == "__main__":
    main()
