# Polyester Testnet Kit — faucet harian + volume trading

Script buat ngurus akun **Polyester Testnet** (`testnet.polyester.com`) tanpa buka
browser tiap hari:

- **Klaim faucet harian** otomatis (1x per hari UTC)
- **Konsolidasi** aset hasil faucet jadi USDT
- **Volume trading** buat naikin tier VIP (maker round trip, fee paling murah)
- **Cek kesiapan** sebelum jalan (nol side effect)

Testnet = aset tanpa nilai uang. Yang dikejar di sini: **volume 30 hari** (dasar
tier VIP) dan kebiasaan harian, bukan profit.

> **Script ini tidak menyimpan atau mengirim private key ke mana pun.** Private key
> hanya dipakai lokal untuk menandatangani request; server cuma menyimpan public key.

---

## Daftar isi

0. [Konsep dasar (2 menit)](#0-konsep-dasar-2-menit)
1. [Syarat](#1-syarat)
2. [Install](#2-install)
3. [Login + verifikasi X/Discord](#3-login--verifikasi-xdiscord)
4. [Bikin API key + set permission (INI BAGIAN YANG SERING SALAH)](#4-bikin-api-key--set-permission-ini-bagian-yang-sering-salah)
5. [Cek kesiapan](#5-cek-kesiapan)
6. [Klaim faucet harian](#6-klaim-faucet-harian)
7. [Volume trading](#7-volume-trading)
8. [Ekonomi: hitung dulu sebelum bakar modal](#8-ekonomi-hitung-dulu-sebelum-bakar-modal)
9. [Jalan otomatis (cron / agent)](#9-jalan-otomatis-cron--agent)
10. [Troubleshooting](#10-troubleshooting)
11. [Keamanan](#11-keamanan)

---

## 0. Konsep dasar (2 menit)

| Istilah | Arti |
|---|---|
| Daily claim | Faucet harian. 1x per hari **kalender UTC** per root account, bukan tiap 24 jam bergulir |
| Trading balance | Tempat reward mendarat. Bukan Funding |
| Volume 30D | Total nilai transaksi 30 hari terakhir. Ini yang menentukan tier VIP |
| Maker / taker | Maker = order limit yang "nunggu" di buku (fee murah). Taker = order yang langsung makan buku (fee mahal) |
| Round trip | Beli lalu jual lagi. Volume yang dihitung = nilai beli + nilai jual |

Yang **tidak** bisa diotomatiskan: login/verifikasi akun (connect wallet, link X
atau Discord, enroll MFA). Itu wajib manual sekali di web. Setelah API key jadi,
semua sisanya bisa jalan headless.

---

## 1. Syarat

| Kebutuhan | Detail |
|---|---|
| Python | **>= 3.11** (SDK pakai fitur 3.11+; di 3.10 gagal import) |
| Akun Polyester | Login wallet (Rabby/MetaMask/Phantom) **atau** Google/email |
| Verifikasi sosial | X **atau** Discord terhubung ke akun (salah satu cukup) |
| MFA | Wajib di-enroll, syarat bikin API key |
| Modal | Testnet. Mulai dari hasil faucet dulu, jangan pakai apa pun yang bernilai nyata |

**Pilih login wallet, bukan Google/email**, kalau mau dijalankan otomatis: login
Google butuh OTP tiap sesi. Wallet = identitas akun (wallet sama = akun sama,
jangan ganti-ganti).

---

## 2. Install

```bash
git clone https://github.com/zannyzette/polyester-testnet-kit.git
cd polyester-testnet-kit

python3 -m venv .venv
. .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
python scripts/selftest.py    # uji logika, nol jaringan, nol kredensial
```

`selftest.py` harus berakhir `SEMUA LULUS`. Kalau gagal di sini, masalahnya
Python/paket, bukan akun.

---

## 3. Login + verifikasi X/Discord

Di `https://testnet.polyester.com`:

1. **Connect wallet** (Rabby/MetaMask/Phantom). Wallet ini jadi identitas akun.
2. **Link X atau Discord** di halaman akun. Salah satu cukup.
   Tanpa langkah ini, klaim akan selalu ditolak `SOCIAL_VERIFICATION_REQUIRED`,
   walau API key-nya benar.
3. **Enroll MFA** (Google Authenticator / TOTP). Tanpa MFA, tombol bikin API key
   tidak akan jalan.

Login **bukan** syarat cukup buat klaim — verifikasi sosial di langkah 2 yang
menentukan.

---

## 4. Bikin API key + set permission (INI BAGIAN YANG SERING SALAH)

Bagian ini penyebab #1 orang gagal di langkah pertama. Baca sampai habis.

### 4a. Bikin key

1. Buka `https://testnet.polyester.com/account/api-keys`
2. Klik **Generate in browser** (bukan yang lain)
3. **Private key tampil SEKALI.** Salin sekarang, kalau hilang harus bikin key baru
4. Simpan ke file, jangan ke chat / notes publik:

```bash
mkdir -p ~/.polyester && chmod 700 ~/.polyester
cat > ~/.polyester/api-key.json <<'JSON'
{"key_id": "ak_xxxxxxxxxxxxxxxx", "private_key": "TEMPEL_64_HEX_DI_SINI"}
JSON
chmod 600 ~/.polyester/api-key.json
```

> Format `private_key`: **tepat 64 karakter hex**, tanpa `0x`, tanpa tanda `<` `>`.
> Kalau panjangnya 128, kamu menempel dua kali. Kalau ada `<`/`>`, placeholder ikut tersalin.
> `scripts/check.py` memvalidasi ini otomatis sebelum menyentuh jaringan.

### 4b. Set permission — tab yang benar itu FUNDING, bukan Spot Trading

Ini yang bikin banyak orang mentok dengan error
`AUTH_API_KEY_ACCESS_DENIED: API key policy does not grant READ_DAILY_CLAIMS`.

Di halaman API Keys, buka **tab `FUNDING` → `Main Account Data`**:

| Item | Set ke | Kode policy |
|---|---|---|
| `Daily Reward Status` | **Read** | `READ_DAILY_CLAIMS` |
| `Claim Daily Reward` | **Write** | `CLAIM_DAILY_REWARD` |

Lalu buka tab **`SPOT TRADING`** dan aktifkan akses baca saldo + trading
(`Balances` read, `Orders` write) — dibutuhkan untuk volume trading.

**Terakhir dan paling sering kelewat:** klik **`Save Changes`**. Kalau masih ada
bar kuning *"You have N unsaved change"*, permission belum tersimpan dan error-nya
akan menyamar sebagai masalah key.

Ringkasnya:

| Yang mau dilakukan | Permission wajib | Tab |
|---|---|---|
| Cek status klaim | `READ_DAILY_CLAIMS` | FUNDING |
| Klaim faucet | `CLAIM_DAILY_REWARD` | FUNDING |
| Baca saldo | Balances read | SPOT TRADING |
| Trading volume | Orders read + write | SPOT TRADING |

Kalau key di-scope ke **Subaccount**, klaim **tidak akan pernah** jalan —
subaccount tidak punya jatah faucet sendiri. Pakai key root account.

---

## 5. Cek kesiapan

```bash
python scripts/check.py                 # default pair ETH-USDT
python scripts/check.py --pair SOL-USDT
```

Output 5 baris, tiap baris `OK` / `GAGAL` + hint tindakan:

```
[1/5] format key .................. OK   (key_id ak_6246…, 64 hex)
[2/5] signature & auth ............ OK   (35 aset terbaca)
[3/5] balances .................... OK   (USDT=120.00)
[4/5] status claim ................ OK   (AVAILABLE · 1.2 SOL, 150 USDC · reset 2026-12-02T00:00:00Z)
[5/5] pasar ....................... OK   (ETH-USDT bid 1697.79 / ask 1698.31 · spread 0.031% · depth5 $2,041/$180,198)
```

Aturan baca:

- Gagal di **langkah 1–2** = setup di sisi kamu (key/policy/jam), **bukan** script rusak
- `balances: semua nol` itu **normal** untuk akun baru — bukan error
- `depth` kecil (< $200) = buku tipis, pakai `TRIP_CAP_USD` kecil

Kalau jam mesin tidak sinkron, signature ditolak terus:

```bash
timedatectl status | grep -i synchronize    # harus "yes"
sudo timedatectl set-ntp true
```

---

## 6. Klaim faucet harian

```bash
python scripts/claim.py --status   # cek saja
python scripts/claim.py            # klaim kalau tersedia
```

Aturan yang dipakai script:

- 1 klaim per root account per hari **UTC**, gate lokal di `state/claim-state.json`
- `resetAt` dari server = kapan hari berikutnya dibuka
- `CLAIM_UNAVAILABLE` **bukan** error, itu "hari ini belum ada reward" — jangan diulang
- `CLAIM_OUTCOME_UNKNOWN` = hasil belum pasti, **jangan klaim ulang**, cek status

Reward masuk sebagai **4–6 aset acak** (BTC, ETH, SOL, HYPE, ZEC, TRX, USDC, dst),
totalnya bervariasi tiap hari. Jadi jangan bingung kalau hari ini lebih kecil dari
kemarin — komposisinya yang berubah, bukan akunnya yang rusak.

Setelah klaim, jadikan USDT dulu:

```bash
python scripts/consolidate.py --dry      # lihat rencana
python scripts/consolidate.py            # eksekusi
```

Alasan: bot volume menghitung ukuran order dari saldo **USDT**. Aset lain yang
dibiarkan = modal nganggur, trip jadi kecil. Dust di bawah $5 dibiarkan (bukan gagal).

---

## 7. Volume trading

```bash
python scripts/pairs.py                  # pilih pair: spread kecil + buku tebal
python scripts/volume.py --dry           # simulasi 1 trip, nol order
PAIR=SOL-USDT python scripts/volume.py   # jalan beneran
```

### Cara kerjanya

Satu trip = beli limit post-only di **best bid** → tunggu fill → jual limit
post-only di **best ask** → tunggu fill. Dua-duanya maker, jadi fee-nya fee maker.
Volume yang tercatat = nilai beli + nilai jual (2x notional per trip).

Kalau leg jual tidak fill dalam `FILL_TIMEOUT`, script **melepas posisi pakai
market IOC** (cut-loss kecil) supaya tidak ada posisi nyangkut. Ini disengaja:
posisi nyangkut lebih mahal daripada satu cut-loss.

### Settingan (semua lewat env, ada di `.env.example`)

| Env | Default | Arti |
|---|---|---|
| `PAIR` | `ETH-USDT` | **Pilih sendiri.** Tidak dikunci — lihat `scripts/pairs.py` |
| `TRIP_PCT` | `0.125` | Order = 12,5% dari saldo USDT |
| `TRIP_CAP_USD` | `500` | Batas atas notional per order |
| `TRIP_MIN_USD` | `40` | Batas bawah (di bawah ini tidak worth it) |
| `CASH_FLOOR` | `50` | USDT yang tidak boleh dipakai |
| `GUARD_PCT` | `0.95` | Stop kalau USDT turun 5% dari awal sesi |
| `MAX_MINUTES` | `30` | Panjang satu sesi |
| `MAX_TRIPS` | `20` | Batas jumlah trip per sesi |
| `FILL_TIMEOUT` | `75` | Detik menunggu fill per leg |
| `QTY_DP` | `6` | Desimal qty; kalau ditolak `step size`, script coba lebih kasar otomatis |

Default-nya **konservatif dengan sengaja**. Ukuran trip kecil yang berputar cepat
mengalahkan trip besar yang macet di buku tipis. Silakan naikkan sendiri **setelah**
kamu ukur: catat `volume / menit` di `state/volume.log`, lalu bandingkan setelah
`TRIP_CAP_USD` dinaikkan. Jangan naikkan cap tanpa angka pembanding.

### Yang perlu kamu ukur sendiri

- **Fill time** per leg (dari log). Kalau > 60 detik, order terlalu besar untuk buku itu
- **Burn rate**: `(USDT awal − USDT akhir) / volume`. Ini biaya riil kamu
- **Volume per jam**: dari `state/volume.log`

Tiga angka itu yang menentukan pair dan ukuran mana yang layak untuk modalmu —
beda pair, beda jawabannya.

---

## 8. Ekonomi: hitung dulu sebelum bakar modal

Volume bukan gratis. Tiap round trip kamu bayar fee, dan spread yang kamu tanggung
bisa lebih besar dari fee-nya.

```
net per round trip (%) = spread% − (2 × fee_maker%)
```

Contoh fee maker Polyester (VIP0 0,10%, turun terus sampai VIP10 0,005%): dengan
spread 0,03% dan fee maker 0,10%, satu round trip = **−0,17%** dari notional.
Artinya makin banyak volume, makin banyak modal testnet yang terbakar — itu wajar,
yang penting kamu tahu angkanya.

| Tier | Volume 30 hari | Fee maker |
|---|---|---|
| VIP0 | $0 | 0,100% |
| VIP1 | $100K | 0,080% |
| VIP2 | $500K | 0,065% |
| VIP3 | $1M | 0,050% |
| VIP5 | $10M | 0,030% |

**Tier dihitung 30 hari rolling.** Jadi naik tier butuh laju harian, bukan sekali
gencatan. Cek tier kamu di dashboard web — tier tidak muncul di API.

Cara menghitung kebutuhan modal sebelum mulai:

```
laju harian yang dibutuhkan = target volume 30 hari / 30
jumlah trip per hari        = laju harian / (2 × notional per trip)
burn per hari               = laju harian × burn rate terukur
```

Kalau burn per hari > modal yang masuk dari faucet per hari, modal akan habis.
Ukur dulu, jangan asumsi.

---

## 9. Jalan otomatis (cron / agent)

Urutan yang benar tiap hari: **claim → consolidate → volume**.

### Cron biasa

```cron
# klaim tiap 15 menit (script sendiri yang gate: cuma jalan sekali per hari UTC)
*/15 * * * * cd /path/ke/polyester-testnet-kit && .venv/bin/python scripts/claim.py >> state/cron.log 2>&1
# konsolidasi + volume, sekali sehari
30 1 * * * cd /path/ke/polyester-testnet-kit && .venv/bin/python scripts/consolidate.py >> state/cron.log 2>&1 && .venv/bin/python scripts/volume.py >> state/cron.log 2>&1
```

### Kalau dijalankan agent (Hermes / Muse)

Suruh agent-nya begini, satu perintah per langkah:

```
1. cd <folder kit> && .venv/bin/python scripts/selftest.py     -> harus SEMUA LULUS
2. .venv/bin/python scripts/check.py                            -> harus STATUS: SIAP
3. .venv/bin/python scripts/claim.py                            -> exit 0
4. .venv/bin/python scripts/consolidate.py                      -> lihat "selisih" positif
5. .venv/bin/python scripts/volume.py --dry                     -> cek notional wajar
6. .venv/bin/python scripts/volume.py                           -> jalan sesuai MAX_MINUTES
```

Aturan buat agent:

- **Jangan** retry `claim.py` kalau keluar `CLAIM_OUTCOME_UNKNOWN`
  atau `RATE_LIMIT_EXCEEDED` — cek `--status` dulu
- **Jangan** jalankan `consolidate.py` saat `volume.py` masih hidup di pair yang sama
  (pakai `--skip <ASET>` atau hentikan bot dulu)
- **Jangan** naikkan `TRIP_CAP_USD` tanpa mengukur fill time
- Exit code `1` = butuh tindakan manusia (policy, verifikasi sosial, key) — jangan diulang

---

## 10. Troubleshooting

| Gejala | Penyebab | Tindakan |
|---|---|---|
| `AUTH_API_KEY_ACCESS_DENIED: ... READ_DAILY_CLAIMS` | policy kurang, atau belum **Save Changes** | tab FUNDING → `Daily Reward Status` = Read, lalu Save |
| `SOCIAL_VERIFICATION_REQUIRED` | akun belum link X/Discord | link salah satu di web, lalu claim lagi |
| `SIGNATURE_INVALID` / `AUTH_SIGNATURE_INVALID` | private key salah, atau jam tidak sinkron | cek format 64 hex; `sudo timedatectl set-ntp true` |
| `AUTH_SESSION_KIND_NOT_ALLOWED` | pakai session token, bukan API key | pakai key dari halaman API Keys |
| `CLAIM_UNAVAILABLE` | belum ada reward hari ini | normal, baca `resetAt`, jangan spam |
| `quantity does not align with the pair step size` | desimal qty terlalu halus untuk pair itu | turunkan `QTY_DP` (6 → 4 → 2 → 0) |
| `MIN_NOTIONAL` | order kekecilan | naikkan `TRIP_MIN_USD` |
| `PRICE_BAND_VIOLATION` | harga terlalu jauh dari pasar | script ambil harga terbaru tiap trip; jalankan ulang |
| Order tidak fill, log `waiting` terus | buku tipis / antrean panjang di best bid | turunkan `TRIP_CAP_USD`, ganti pair |
| `ImportError: cannot import name 'Self'` | Python 3.10 | pakai Python >= 3.11 |
| `pip install polyester` aneh | paket salah nama | yang benar **`polyester-sdk`** (sudah ada di `requirements.txt`) |
| Saldo tidak berubah padahal order `accepted` | ledger lag beberapa detik–menit | tunggu, cek ulang; script verifikasi lewat history + saldo |

---

## 11. Keamanan

- Script **tidak pernah** mengirim private key. Yang dikirim hanya signature.
- Jangan commit `.env` atau `api-key.json` — sudah masuk `.gitignore`.
- Pakai wallet **khusus testnet**. Jangan pakai wallet utama.
- Simpan key dengan `chmod 600`. Jangan pernah menempel private key di chat,
  issue, atau screenshot.
- Kalau key bocor: hapus di halaman API Keys dan bikin baru (private key hanya
  tampil sekali).
- Script ini tidak menjanjikan profit atau airdrop. Testnet bisa reset/hilang
  kapan saja.

---

## Struktur

```
polyester-testnet-kit/
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
├── LICENSE
└── scripts/
    ├── poly.py         # helper: client, saldo, order, verifikasi fill
    ├── polyrest.py     # REST bertanda tangan Ed25519 (untuk endpoint claim)
    ├── check.py        # readiness check, nol side effect
    ├── claim.py        # klaim faucet harian
    ├── consolidate.py  # aset faucet -> USDT
    ├── pairs.py        # daftar pair + spread + kedalaman buku
    ├── volume.py       # maker round trip untuk volume VIP
    └── selftest.py     # uji logika offline
```

MIT License. Dipakai dengan risiko sendiri.
