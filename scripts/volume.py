#!/usr/bin/env python3
"""volume.py — naikin volume trading (jalur VIP) lewat round trip.

Dua mode (env ORDER_MODE):
    maker  (default) beli di best bid (post-only), tunggu fill, lalu jual di best
           ask (post-only). Fee maker (paling murah), tapi bisa lama nunggu fill.
    market beli market IOC lalu langsung jual market IOC. Fill instan, trip jauh
           lebih cepat, tapi bayar fee TAKER 2x + spread tiap trip.
           Kalau PAIRS diisi (mis. BTC-USDT,ETH-USDT,SOL-USDT,BNB-USDT), tiap trip
           memilih satu pair acak; beli dan jual di trip itu pakai aset yang sama.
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
    ORDER_MODE=market python scripts/volume.py
    ORDER_MODE=market PAIRS=BTC-USDT,ETH-USDT,SOL-USDT,BNB-USDT python scripts/volume.py
"""

import argparse
import json
import math
import os
import random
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
        self.mode = os.environ.get("ORDER_MODE", "maker").strip().lower()
        if self.mode not in ("maker", "market"):
            raise SystemExit(f"ORDER_MODE harus maker atau market, bukan {self.mode!r}")
        # pool pair acak — hanya dipakai mode market; maker selalu di PAIR
        pairs_env = args.pairs or os.environ.get("PAIRS", "")
        self.pairs = [p.strip().upper() for p in pairs_env.split(",") if p.strip()] or [self.pair]
        self.dp_by_pair = {}  # desimal qty yang lolos step size, per pair
        self.dry = args.dry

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


def save_state(cfg, volume, trips, cut_losses, status="running", started=None):
    """Snapshot progres sesi. "running" selama sesi jalan; status akhir
    (max_trips, guard_stop, interrupted, error: ...) ditulis saat sesi selesai."""
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = STATE + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"pair": ",".join(cfg.pairs) if cfg.mode == "market" else cfg.pair,
                       "mode": cfg.mode, "volume": round(volume, 2), "trips": trips,
                       "cut_losses": cut_losses, "status": status, "started": started,
                       "updated": time.time()}, f, indent=1)
        os.replace(tmp, STATE)  # atomik: pembaca tidak pernah lihat file setengah jadi
    except Exception:
        pass


def pick_pair(pool, last):
    """Pair acak dari pool, tapi tidak sama dengan trip sebelumnya (kalau pool
    berisi > 1 pair). 2 pair = selang-seling; 4 pair = acak dari 3 sisanya."""
    choices = [p for p in pool if p != last] or pool
    return random.choice(choices)


def market_order(c, cfg, pair, side, qty):
    """Market IOC dengan fallback step size: kalau qty ditolak karena desimalnya
    terlalu halus untuk pair itu, coba lebih kasar. Desimal yang lolos diingat
    per pair. Mengembalikan (client_order_id, qty_terkirim)."""
    start = cfg.dp_by_pair.get(pair, cfg.qty_dp)
    for d in sorted({x for x in (start, 4, 3, 2, 1, 0) if x <= start}, reverse=True):
        q = floor_qty(qty, d)
        if q <= 0:
            break
        try:
            cid = poly.place_market(c, pair, side, q, dp=d, account=cfg.account)
        except Exception as e:  # noqa: BLE001
            msg = str(e).lower()
            if "step size" in msg or "align" in msg:
                continue
            raise
        cfg.dp_by_pair[pair] = d
        return cid, q
    raise RuntimeError(f"{pair}: qty {qty:g} tidak lolos step size di desimal mana pun")


def wait_balance_move(c, cfg, asset_id, before, up, timeout=45):
    """Tunggu saldo aset naik (up=True) / turun dari `before` lalu stabil dua
    bacaan. Saldo = ground truth; history order sering telat/timeout. Kalau
    tidak bergerak sampai timeout, mengembalikan `before`."""
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            cur = poly.balances(c, account=cfg.account).get(asset_id, 0.0)
        except Exception as e:  # noqa: BLE001
            if not poly.is_transient(e):
                raise
            time.sleep(3)
            continue
        moved = cur > before + 1e-12 if up else cur < before - 1e-12
        if moved and last is not None and abs(cur - last) < 1e-12:
            return cur
        last = cur if moved else None
        time.sleep(3)
    return last if last is not None else before


def order_reason(c, cfg, cid, pair):
    """Status + alasan reject/cancel dari history, untuk log. Best effort."""
    try:
        h = poly.find_hist(c, cid, pair, account=cfg.account, tries=2)
    except Exception:  # noqa: BLE001
        return "history tidak terbaca"
    if not h:
        return "tidak ada di history"
    return f"{h['status']}" + (f" ({h['why']})" if h.get("why") else "")


def sell_all(c, cfg, pair, asset_id, held):
    """Market sell seluruh `held`, verifikasi lewat saldo. Mengembalikan qty
    yang benar-benar terjual (0 kalau tidak bergerak)."""
    try:
        cid, _ = market_order(c, cfg, pair, "sell", held)
    except Exception as e:  # noqa: BLE001
        if not poly.is_transient(e):
            log(f"{pair}: market sell ditolak: {str(e)[:150]}")
            return 0.0
        cid = None
        log(f"{pair}: market sell belum pasti ({str(e)[:100]}) — cek saldo")
    left = wait_balance_move(c, cfg, asset_id, held, up=False)
    sold = held - left
    if sold <= 0:
        why = order_reason(c, cfg, cid, pair) if cid else "create timeout"
        log(f"{pair}: market sell {held:g} TIDAK mengurangi saldo — {why}")
    return max(0.0, sold)


def release_leftovers(c, cfg, base_ids, bal):
    """Jual market aset base yang masih dipegang (posisi nyangkut), diverifikasi
    lewat saldo. Dust di bawah $5 dibiarkan — tidak bisa dijual (min notional)."""
    for pair, asset_id in base_ids.items():
        held = bal.get(asset_id, 0.0)
        if held <= 1e-6:
            continue
        try:
            bid, _ = poly.touch(c, pair)
            if held * bid < 5:
                continue
            log(f"masih pegang {pair.split('-')[0]}={held:g} — dilepas dulu")
            sold = sell_all(c, cfg, pair, asset_id, held)
            if sold > 0:
                log(f"{pair}: sisa terjual {sold:g} (~${sold * bid:,.2f})")
        except Exception as e:  # noqa: BLE001
            log(f"{pair}: gagal melepas sisa {held:g}: {str(e)[:150]}")


def market_trip(c, cfg, pair, qty, base_id, base_before, bid, ask):
    """Satu round trip taker: market buy lalu market sell, dua-duanya diverifikasi
    lewat SALDO (bukan history, yang sering timeout). Mengembalikan perkiraan
    volume (USD), atau None kalau leg beli tidak menambah saldo."""
    cid = None
    try:
        cid, _ = market_order(c, cfg, pair, "buy", qty)
    except Exception as e:  # noqa: BLE001
        if not poly.is_transient(e):
            log(f"market buy ditolak: {str(e)[:150]}")
            return None
        # timeout saat create = hasil belum pasti; JANGAN kirim ulang, cek saldo
        log(f"market buy belum pasti ({str(e)[:100]}) — cek saldo")
    after = wait_balance_move(c, cfg, base_id, base_before, up=True)
    filled = after - base_before
    if filled <= 0:
        why = order_reason(c, cfg, cid, pair) if cid else "create timeout"
        log(f"market buy tidak menambah saldo — {why}")
        return None
    vol = filled * ask
    log(f"market buy fill {filled:g} (~${vol:,.2f})")

    # jual SEMUA yang dipegang di aset ini, bukan cuma `filled`, supaya tidak
    # ada sisa yang tertinggal waktu trip berikutnya pindah pair
    bid2, _ = poly.touch(c, pair)
    sold = sell_all(c, cfg, pair, base_id, after)
    vol += sold * bid2
    log(f"market sell fill {sold:g} (~${sold * bid2:,.2f})")
    return vol


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default=None)
    ap.add_argument("--pairs", default=None, help="mode market: daftar pair acak, pisah koma")
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    cfg = Cfg(args)
    pool = cfg.pairs if cfg.mode == "market" else [cfg.pair]
    log(f"start pair={','.join(pool)} mode={cfg.mode} trip_pct={cfg.trip_pct} cap=${cfg.trip_cap:.0f} "
        f"max_minutes={cfg.max_minutes:.0f} max_trips={cfg.max_trips} dry={cfg.dry}")

    c = poly.client()
    volume = 0.0
    trips = 0
    skips = 0
    cut_losses = 0
    status = "stopped"
    started = time.time()
    last_pair = None

    try:
        names = poly.asset_map(c)
        base_ids = {}
        for p in pool:
            base, _, quote = p.partition("-")
            if quote != "USDT":
                raise SystemExit(f"{p}: kit ini hanya mendukung quote USDT")
            bid_ = next((k for k, v in names.items() if v == base), None)
            if bid_ is None:
                raise SystemExit(f"aset {base} tidak ada di katalog")
            base_ids[p] = bid_
        base_id = base_ids[pool[0]]  # dipakai jalur maker (pool = [PAIR])
        quote_id = poly.USDT_ID

        bal = poly.balances(c, account=cfg.account)
        usdt0 = bal.get(quote_id, 0.0)
        guard_level = usdt0 * cfg.guard_pct
        held_s = " ".join(f"{p.split('-')[0]}={bal.get(i, 0):g}" for p, i in base_ids.items())
        log(f"saldo awal USDT={usdt0:,.2f} {held_s} guard_stop_below={guard_level:,.2f}")
        if not cfg.dry:
            save_state(cfg, volume, trips, cut_losses, started=started)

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
                # posisi nyangkut dilepas dulu: jangan beli di atasnya
                release_leftovers(c, cfg, base_ids, bal)
                bal = poly.balances(c, account=cfg.account)
                usdt = bal.get(quote_id, 0.0)
                if usdt <= cfg.cash_floor or usdt < guard_level:
                    status = "guard_stop" if usdt < guard_level else "no_cash"
                    log(f"stop: USDT {usdt:,.2f} (guard {guard_level:,.2f}, floor {cfg.cash_floor:.0f})")
                    break

                pair = pick_pair(pool, last_pair) if cfg.mode == "market" else cfg.pair
                last_pair = pair
                bid, ask = poly.touch(c, pair)
                if cfg.mode == "market":
                    # market buy makan ask; sisakan ruang untuk slippage + fee taker
                    budget = min(trip_size(usdt, cfg), (usdt - cfg.cash_floor) / 1.003)
                    qty = floor_qty(budget / ask, cfg.qty_dp)
                    if qty * ask < 5:
                        status = "too_small"
                        log(f"qty terlalu kecil ({qty:g} @ {ask:g})")
                        break
                    if cfg.dry:
                        log(f"[DRY] rencana trip {trips + 1} {pair}: market buy {qty:g} "
                            f"@ ~{ask:g} (~${qty * ask:,.2f}), lalu market sell @ ~{bid:g} "
                            f"(~${qty * bid:,.2f}). Tidak ada order dikirim.")
                        status = "dry_run"
                        break
                    trips += 1
                    log(f"trip {trips}: {pair}")
                    try:
                        res = market_trip(c, cfg, pair, qty, base_ids[pair],
                                          bal.get(base_ids[pair], 0.0), bid, ask)
                    except Exception as e:  # noqa: BLE001
                        if not poly.is_transient(e):
                            raise
                        # posisi yang mungkin sudah terbuka dilepas di awal trip berikutnya
                        log(f"trip {trips}: API sibuk ({str(e)[:100]}) — lanjut setelah jeda")
                        res = None
                    if res is None:
                        trips -= 1
                        skips += 1
                        if skips >= 5:
                            status = "buy_failed"
                            break
                        time.sleep(5 * skips)
                        continue
                    volume += res
                    skips = 0
                    log(f"trip {trips}: selesai (+${res:,.2f}, total volume ${volume:,.2f})")
                    save_state(cfg, volume, trips, cut_losses, started=started)
                    continue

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
                save_state(cfg, volume, trips, cut_losses, started=started)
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
    if not cfg.dry:  # dry-run jangan menimpa hasil sesi asli terakhir
        save_state(cfg, volume, trips, cut_losses, status=status, started=started)
    log(f"SELESAI status={status} volume=${volume:,.2f} trips={trips} "
        f"cut_loss={cut_losses} durasi={mins:.1f} menit")
    print(json.dumps({"status": status, "volume": round(volume, 2), "trips": trips,
                      "cut_losses": cut_losses, "minutes": round(mins, 1)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
