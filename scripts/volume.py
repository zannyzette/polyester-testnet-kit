#!/usr/bin/env python3
"""volume.py — naikin volume trading (jalur VIP) lewat round trip maker.

Cara kerjanya: beli di best bid (post-only), tunggu fill, lalu jual di best ask
(post-only). Dua-duanya limit maker, jadi fee-nya fee maker (paling murah).
Satu putaran = 1 round trip = volume 2x notional.

INI BUKAN BOT PROFIT. Tujuannya mengumpulkan volume 30 hari supaya naik tier VIP.
Selisih spread vs 2x fee maker bisa negatif — baca README bagian "Ekonomi"
sebelum menyalakan dengan modal besar.

Settingan default kit ini sengaja KONSERVATIF:
    TRIP_PCT     0.125   -> order = 12,5% dari saldo USDT
    TRIP_CAP_USD 500     -> batas atas per order
    GUARD_PCT    0.95    -> berhenti kalau USDT turun 5% dari awal sesi
    MAX_MINUTES  30      -> sesi pendek, gampang diawasi
    MAX_TRIPS    20

PAIR tidak dikunci. Pilih sendiri lewat env PAIR (lihat `python scripts/pairs.py`).

Pakai:
    python scripts/volume.py                # jalan sesuai .env
    python scripts/volume.py --dry          # simulasi 1 trip, tanpa order
    PAIR=SOL-USDT python scripts/volume.py

PATCH LOKAL 2026-12-10 (Pan, atas persetujuan Yuzril):
- --dry sekarang BENAR-BENAR dry: tidak ada order apa pun yang dikirim,
  termasuk langkah "jual posisi yang dipegang dulu" (bug asli: langkah itu
  jalan sebelum cek dry dan pernah market-sell 12,4976 SOL nyata).
- SELL_HELD (default 0): posisi base yang sudah dipegang TIDAK dijual
  otomatis. Trip hanya membeli lalu menjual sejumlah yang dibelinya.
  Set SELL_HELD=1 hanya kalau memang mau melikuidasi posisi nyangkut.
"""

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import poly  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(ROOT, "state")
STATE = os.path.join(STATE_DIR, "volume-state.json")
LOG = os.path.join(STATE_DIR, "volume.log")


def log(msg):
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}"
    print(line, flush=True)
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except Exception:
        pass


class Cfg:
    def __init__(self, args):
        self.pair = args.pair or os.environ.get("PAIR", "ETH-USDT")
        self.account = os.environ.get("ACCOUNT", "main")
        self.trip_pct = float(os.environ.get("TRIP_PCT", "0.125"))
        self.trip_cap = float(os.environ.get("TRIP_CAP_USD", "500"))
        self.trip_min = float(os.environ.get("TRIP_MIN_USD", "40"))
        self.cash_floor = float(os.environ.get("CASH_FLOOR", "50"))
        self.guard_pct = float(os.environ.get("GUARD_PCT", "0.95"))
        self.max_minutes = float(os.environ.get("MAX_MINUTES", "30"))
        self.max_trips = int(os.environ.get("MAX_TRIPS", "20"))
        self.target_usd = float(os.environ.get("TARGET_VOL_USD", "0"))  # 0 = tanpa target
        self.fill_timeout = float(os.environ.get("FILL_TIMEOUT", "75"))
        self.qty_dp = int(os.environ.get("QTY_DP", "6"))
        self.dry = args.dry
        # PATCH 2026-12-10: default JANGAN jual posisi base yang dipegang.
        # Trip hanya jual sejumlah yang dibeli di leg buy-nya sendiri.
        self.sell_held = os.environ.get("SELL_HELD", "0") == "1"

    @property
    def base(self):
        return self.pair.split("-")[0]

    @property
    def quote(self):
        return self.pair.split("-")[1]


def trip_size(usdt, cfg):
    """Ukuran notional per trip: fraksi saldo, di-clamp ke min..cap."""
    raw = usdt * cfg.trip_pct
    return max(cfg.trip_min, min(cfg.trip_cap, raw))


def floor_qty(qty, dp):
    return math.floor(qty * 10**dp) / 10**dp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default=None)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    cfg = Cfg(args)
    log(f"start pair={cfg.pair} trip_pct={cfg.trip_pct} cap=${cfg.trip_cap:.0f} "
        f"max_minutes={cfg.max_minutes:.0f} max_trips={cfg.max_trips} dry={cfg.dry}")

    c = poly.client()
    volume = 0.0
    trips = 0
    skips = 0
    cut_losses = 0
    status = "stopped"
    started = time.time()

    try:
        names = poly.asset_map(c)
        base_id = next((k for k, v in names.items() if v == cfg.base), None)
        if base_id is None:
            raise SystemExit(f"aset {cfg.base} tidak ada di katalog")
        quote_id = poly.USDT_ID if cfg.quote == "USDT" else None
        if quote_id is None:
            raise SystemExit("kit ini hanya mendukung quote USDT")

        bal = poly.balances(c, account=cfg.account)
        usdt0 = bal.get(quote_id, 0.0)
        guard_level = usdt0 * cfg.guard_pct
        log(f"saldo awal {cfg.quote}={usdt0:,.2f} {cfg.base}={bal.get(base_id, 0):g} "
            f"guard_stop_below={guard_level:,.2f}")

        if usdt0 < cfg.trip_min + cfg.cash_floor:
            log(f"saldo USDT {usdt0:,.2f} terlalu kecil untuk trip ${cfg.trip_min:.0f} "
                f"+ cash floor ${cfg.cash_floor:.0f}. Claim/consolidate dulu.")
            status = "no_cash"
        else:
            while True:
                if (time.time() - started) / 60 >= cfg.max_minutes:
                    status = "max_minutes"
                    break
                if cfg.max_trips and trips >= cfg.max_trips:
                    status = "max_trips"
                    break
                if cfg.target_usd and volume >= cfg.target_usd:
                    status = "target"
                    break

                bal = poly.balances(c, account=cfg.account)
                usdt = bal.get(quote_id, 0.0)
                held = bal.get(base_id, 0.0)
                if held > 1e-6:
                    # PATCH 2026-12-10: dry run TIDAK BOLEH kirim order apa pun,
                    # dan posisi yang dipegang tidak dijual otomatis (SELL_HELD=0).
                    # Trip hanya menjual sejumlah yang dibeli di leg buy-nya.
                    if cfg.dry:
                        log(f"[DRY] pegang {cfg.base}={held:g} — TIDAK dijual "
                            f"(dry run; SELL_HELD={int(cfg.sell_held)})")
                    elif cfg.sell_held:
                        # posisi nyangkut: jangan beli di atasnya
                        log(f"masih pegang {cfg.base}={held:g} — dilepas dulu")
                        poly.place_market_sell(c, cfg.pair, held, dp=cfg.qty_dp, account=cfg.account)
                        time.sleep(12)
                        bal = poly.balances(c, account=cfg.account)
                        usdt = bal.get(quote_id, 0.0)
                    else:
                        log(f"pegang {cfg.base}={held:g} — dibiarkan (SELL_HELD=0); "
                            f"trip hanya jual sejumlah yang dibeli")
                if usdt <= cfg.cash_floor or usdt < guard_level:
                    status = "guard_stop" if usdt < guard_level else "no_cash"
                    log(f"stop: USDT {usdt:,.2f} (guard {guard_level:,.2f}, floor {cfg.cash_floor:.0f})")
                    break

                bid, ask = poly.touch(c, cfg.pair)
                budget = min(trip_size(usdt, cfg), (usdt - cfg.cash_floor) / 1.001)
                qty = floor_qty(budget / bid, cfg.qty_dp)
                if qty * bid < 5:
                    status = "too_small"
                    log(f"qty terlalu kecil ({qty:g} @ {bid:g})")
                    break

                if cfg.dry:
                    log(f"[DRY] rencana trip {trips + 1}: buy {qty:g} {cfg.base} @ {bid:g} "
                        f"(~${qty * bid:,.2f}), lalu sell @ {ask:g} (~${qty * ask:,.2f}). "
                        f"Tidak ada order dikirim.")
                    status = "dry_run"
                    break

                trips += 1
                log(f"trip {trips}: buy {qty:g} @ {bid:g} (~${qty * bid:,.2f})")

                # --- leg beli (maker, post-only di best bid)
                try:
                    cid = poly.place_limit(c, cfg.pair, "buy", qty, bid, dp=cfg.qty_dp,
                                           account=cfg.account)
                except Exception as e:  # noqa: BLE001
                    log(f"buy ditolak: {str(e)[:150]}")
                    skips += 1
                    if skips >= 3:
                        status = "buy_rejected"
                        break
                    time.sleep(10)
                    continue

                filled, avg = poly.wait_fill(c, cid, cfg.pair, timeout=cfg.fill_timeout,
                                             account=cfg.account)
                if filled <= 0:
                    o = poly.find_open(c, cid, account=cfg.account)
                    if o is not None:
                        poly.cancel(c, getattr(o, "order_id", None), account=cfg.account)
                    h = poly.find_hist(c, cid, cfg.pair, account=cfg.account, tries=3)
                    filled = h["cum"] if h else 0.0
                    avg = h["avg"] if h else 0.0
                if filled <= 0:
                    log(f"trip {trips}: buy tidak fill (skips={skips + 1})")
                    skips += 1
                    if skips >= 3:
                        status = "buy_unfilled"
                        break
                    continue
                if filled < qty - 1e-9:
                    o = poly.find_open(c, cid, account=cfg.account)
                    if o is not None:
                        poly.cancel(c, getattr(o, "order_id", None), account=cfg.account)
                buy_px = avg or bid
                volume += filled * buy_px
                log(f"trip {trips}: buy fill {filled:g} @ {buy_px:g} "
                    f"(+${filled * buy_px:,.2f}, total ${volume:,.2f})")

                # --- leg jual (maker, post-only di best ask)
                time.sleep(3)
                poly.settle(c, base_id, bal.get(base_id, 0.0) + filled, timeout=120,
                            account=cfg.account)
                bid2, ask2 = poly.touch(c, cfg.pair)
                sell_px = max(ask2, buy_px * 1.0002)
                try:
                    scid = poly.place_limit(c, cfg.pair, "sell", filled, sell_px, dp=cfg.qty_dp,
                                            account=cfg.account)
                except Exception as e:  # noqa: BLE001
                    log(f"sell ditolak: {str(e)[:150]} — lepas market")
                    scid = poly.place_market_sell(c, cfg.pair, filled, dp=cfg.qty_dp,
                                                  account=cfg.account)
                    sell_px = bid2

                sfilled, savg = poly.wait_fill(c, scid, cfg.pair, timeout=cfg.fill_timeout,
                                               account=cfg.account)
                if sfilled < filled - 1e-9:
                    o = poly.find_open(c, scid, account=cfg.account)
                    if o is not None:
                        poly.cancel(c, getattr(o, "order_id", None), account=cfg.account)
                    rest = filled - max(0.0, sfilled)
                    log(f"trip {trips}: sell sisa {rest:g} -> market IOC untuk melepas posisi")
                    cut_losses += 1
                    try:
                        mid = poly.place_market_sell(c, cfg.pair, rest, dp=cfg.qty_dp,
                                                     account=cfg.account)
                        mh = poly.find_hist(c, mid, cfg.pair, account=cfg.account, tries=12)
                        if mh and mh["cum"] > 0:
                            sfilled += mh["cum"]
                            volume += mh["cum"] * (mh["avg"] or bid2)
                    except Exception as e:  # noqa: BLE001
                        log(f"market sell gagal: {str(e)[:150]} — cek posisi manual")
                else:
                    volume += sfilled * (savg or sell_px)

                log(f"trip {trips}: sell fill {sfilled:g} @ {savg or sell_px:g} "
                    f"(total volume ${volume:,.2f})")
                skips = 0

                try:
                    os.makedirs(STATE_DIR, exist_ok=True)
                    json.dump({"pair": cfg.pair, "volume": round(volume, 2), "trips": trips,
                               "cut_losses": cut_losses, "status": "running",
                               "updated": time.time()}, open(STATE, "w"), indent=1)
                except Exception:
                    pass
    except KeyboardInterrupt:
        status = "interrupted"
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        status = f"error: {type(e).__name__}: {str(e)[:150]}"
        log(status)
    finally:
        try:
            c.close()
        except Exception:
            pass

    mins = (time.time() - started) / 60
    log(f"SELESAI status={status} volume=${volume:,.2f} trips={trips} "
        f"cut_loss={cut_losses} durasi={mins:.1f} menit")
    print(json.dumps({"status": status, "volume": round(volume, 2), "trips": trips,
                      "cut_losses": cut_losses, "minutes": round(mins, 1)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
