#!/usr/bin/env python3
"""selftest.py — uji logika tanpa jaringan, tanpa kredensial, tanpa order.

Jalankan setelah clone / setelah mengubah script:

    python scripts/selftest.py

Yang diuji: normalisasi query & canonical string (vektor resmi), validasi format
key, matematika ukuran trip, pembulatan qty, dan jalur dry-run volume.py dengan
client palsu. Nol panggilan jaringan.
"""

import hashlib
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import poly  # noqa: E402
import polyrest  # noqa: E402

fails = []
checks = 0


def check(name, cond, detail=""):
    global checks
    checks += 1
    if cond:
        print(f"  OK    {name}")
    else:
        print(f"  GAGAL {name}" + (f"  ({detail})" if detail else ""))
        fails.append(name)


def eq(name, got, want):
    check(name, got == want, f"dapat {got!r}, harusnya {want!r}")


def load_volume_module():
    spec = importlib.util.spec_from_file_location("volume_mod", os.path.join(HERE, "volume.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    print("1) normalisasi query (vektor resmi)")
    raw = "tag=z&q=hello+world&literal=%2B&tag=a&empty="
    eq("canonical_query", polyrest.canonical_query(raw),
       "empty=&literal=%2B&q=hello%20world&tag=a&tag=z")
    eq("query kosong", polyrest.canonical_query(""), "")

    print("2) canonical string untuk signature")
    empty_hash = hashlib.sha256(b"").hexdigest()
    canon = polyrest.build_canonical("1700000000000", "get", "/v1/trading/daily-claim")
    eq("baris canonical", canon,
       "1700000000000\nGET\n/v1/trading/daily-claim\n\n" + empty_hash)
    canon2 = polyrest.build_canonical("1700000000000", "POST", "/v1/x", "", b"{}")
    eq("body ikut di-hash", canon2.splitlines()[-1], hashlib.sha256(b"{}").hexdigest())
    canon3 = polyrest.build_canonical("1", "GET", "/v1/x", "", b"", recv_window=5000)
    eq("recv_window jadi baris ke-2", canon3.splitlines()[1], "5000")

    print("3) validasi format key (nol jaringan)")
    good = "a" * 64
    eq("key valid", poly.check_key_format("ak_test", good), [])
    check("prefix 0x ditolak", any("0x" in p for p in poly.check_key_format("ak", "0x" + good)))
    check("key dobel ditolak", any("dua kali" in p for p in poly.check_key_format("ak", good * 2)))
    check("placeholder ditolak", any("<" in p for p in poly.check_key_format("ak", "<" + "a" * 62 + ">")))
    check("bukan hex ditolak", any("hex" in p for p in poly.check_key_format("ak", "z" * 64)))
    check("panjang salah ditolak", any("64" in p for p in poly.check_key_format("ak", "a" * 40)))
    check("key_id kosong ditolak", any("key_id" in p for p in poly.check_key_format("", good)))

    print("4) matematika ukuran trip")
    vol = load_volume_module()

    class Args:
        pair = None
        pairs = None
        dry = True

    for k in ("TRIP_PCT", "TRIP_CAP_USD", "TRIP_MIN_USD", "PAIR"):
        os.environ.pop(k, None)
    cfg = vol.Cfg(Args())
    eq("trip 12,5% dari $1.000", vol.trip_size(1000, cfg), 125.0)
    eq("cap menahan trip besar", vol.trip_size(100000, cfg), cfg.trip_cap)
    eq("min menahan trip kecil", vol.trip_size(10, cfg), cfg.trip_min)
    eq("default pair dari env", cfg.pair, "ETH-USDT")

    print("5) pembulatan qty selalu ke bawah")
    eq("floor_qty 6 desimal", poly.fmt_qty(1.23456789, 6), "1.234567")
    eq("floor_qty 0 desimal", poly.fmt_qty(99.9, 0), "99")
    check("tidak pernah membulatkan naik", float(poly.fmt_qty(0.9999999, 6)) <= 0.9999999)

    print("6) desimal harga")
    eq("harga > 100", poly.price_decimals(1700.5), 2)
    eq("harga < 1", poly.price_decimals(0.06021), 5)

    print("7) dry-run volume.py dengan client palsu (nol jaringan)")

    class FakeBalances:
        def __init__(self, d):
            self._d = d

        def list(self, account="main"):
            class B:
                pass
            out = []
            for k, v in self._d.items():
                b = B()
                b.asset_id = k
                b.trading = int(v * 10**18)
                out.append(b)

            class R:
                pass
            r = R()
            r.balances = out
            return r

    class FakeOrderbook:
        def get(self, symbol, depth=1):
            class Lvl:
                def __init__(self, px, qty):
                    class T:
                        ticks = int(px * 10**9)

                    class Q:
                        scaled = int(qty * 10**8)
                        scale = 8

                    self.price = T()
                    self.qty = Q()

            class Book:
                bids = [Lvl(1700.0, 5)]
                asks = [Lvl(1701.0, 5)]

            return Book()

    class FakeCatalog:
        spot_config = {
            "assets": [{"ledgerId": 1, "asset": "USDT"}, {"ledgerId": 6, "asset": "ETH"},
                       {"ledgerId": 2, "asset": "BTC"}],
            "pairs": [{"symbol": "ETH-USDT"}, {"symbol": "BTC-USDT"}],
        }

    class FakeClient:
        balances = FakeBalances({1: 1000.0, 6: 0.0})
        orderbook = FakeOrderbook()
        catalog = FakeCatalog()

        def close(self):
            pass

    real_client = poly.client
    poly.client = lambda: FakeClient()
    os.environ["PAIR"] = "ETH-USDT"
    try:
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        sys.argv = ["volume.py", "--dry"]
        with redirect_stdout(buf):
            rc = vol.main()
        out = buf.getvalue()
        check("dry-run tidak mengirim order", "Tidak ada order dikirim" in out, out[-200:])
        check("dry-run exit 0", rc == 0)
        check("dry-run menghitung notional", "125.00" in out, out[-300:])

        os.environ["ORDER_MODE"] = "market"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = vol.main()
        out = buf.getvalue()
        check("dry-run market tidak mengirim order", "Tidak ada order dikirim" in out, out[-200:])
        check("dry-run market pakai market buy", "market buy" in out and "mode=market" in out,
              out[-300:])

        os.environ["PAIRS"] = "ETH-USDT,BTC-USDT"
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = vol.main()
        out = buf.getvalue()
        check("dry-run PAIRS terbaca sebagai pool", "pair=ETH-USDT,BTC-USDT" in out, out[-300:])
        check("dry-run PAIRS pilih salah satu pair",
              "trip 1 ETH-USDT" in out or "trip 1 BTC-USDT" in out, out[-300:])
    finally:
        poly.client = real_client
        os.environ.pop("PAIR", None)
        os.environ.pop("ORDER_MODE", None)
        os.environ.pop("PAIRS", None)

    print("9) pemilihan pair acak")
    pool = ["BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT"]
    last, repeats, seen = None, 0, set()
    for _ in range(200):
        p = vol.pick_pair(pool, last)
        repeats += p == last
        seen.add(p)
        last = p
    eq("tidak pernah pair sama berturut-turut", repeats, 0)
    eq("semua pair kebagian", seen, set(pool))
    eq("pool 1 pair tetap jalan", vol.pick_pair(["ETH-USDT"], "ETH-USDT"), "ETH-USDT")

    print("8) fallback step size market order (nol jaringan)")
    sent = []
    real_place = poly.place_market

    def fake_place(c, pair, side, qty, dp=6, account="main"):
        sent.append((pair, dp))
        if pair == "SOL-USDT" and dp > 2:
            raise RuntimeError("quantity does not align with the pair step size")
        return f"cid-{dp}"

    poly.place_market = fake_place
    try:
        sys.argv = ["volume.py"]
        os.environ["ORDER_MODE"] = "market"
        cfg = vol.Cfg(type("Args", (), {"pair": "SOL-USDT", "pairs": None, "dry": False})())
        cid, q = vol.market_order(None, cfg, "SOL-USDT", "buy", 1.23456789)
        eq("turun ke desimal yang lolos", (cid, q), ("cid-2", 1.23))
        sent.clear()
        vol.market_order(None, cfg, "SOL-USDT", "sell", 1.23)
        eq("desimal diingat per pair", sent, [("SOL-USDT", 2)])
    finally:
        poly.place_market = real_place
        os.environ.pop("ORDER_MODE", None)

    print("-" * 62)
    if fails:
        print(f"GAGAL {len(fails)} dari {checks} cek: {', '.join(fails)}")
        return 1
    print(f"SEMUA LULUS — {checks} cek, nol panggilan jaringan.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
