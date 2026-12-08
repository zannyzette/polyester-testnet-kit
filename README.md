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

Output 6 baris, tiap baris `OK` / `GAGAL` + hint tindakan:

```
[1/6] format key .................. OK   (key_id ak_6246…, 64 hex)
[2/6] signature & auth ............ OK   (35 aset terbaca)
[3/6] balances .................... OK   (USDT=120.00)
[4/6] status claim ................ OK   (AVAILABLE · 1.2 SOL, 150 USDC · reset 2026-12-02T00:00:00Z)
[5/6] tier & fee .................. OK   (VIP3 · maker 0.05% · taker 0.105%)
[6/6] pasar ....................... OK   (ETH-USDT bid 1697.79 / ask 1698.31 · spread 0.031% · depth5 $2,041/$180,198)
```

Baris **tier & fee** diambil dari `GET /v1/spot/fee-rates` — jadi kamu bisa lihat
tier dan rate persis untuk pair itu tanpa buka dashboard. Angka ini yang dipakai
untuk menghitung untung/rugi per round trip (lihat bab 8).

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
PAIR=SOL-USDT python scripts/volume.py   # jalan beneran (mode maker)

# mode market, pair acak tiap trip — tulis dalam SATU baris
ORDER_MODE=market python scripts/volume.py --pairs BTC-USDT,ETH-USDT,SOL-USDT,BNB-USDT
```

Ada dua mode, dipilih lewat `ORDER_MODE`:

| | `maker` (default) | `market` |
|---|---|---|
| Order | limit post-only di best bid / best ask | market IOC beli, lalu market IOC jual |
| Fee | 2 × fee maker (murah) | 2 × fee **taker** + spread penuh |
| Kecepatan | tergantung antrean buku, bisa > 1 menit per leg | ~15 detik per trip |
| Pair | satu (`PAIR`) | acak per trip dari `PAIRS` |

### Cara kerjanya

Satu trip = beli limit post-only di **best bid** → tunggu fill → jual limit
post-only di **best ask** → tunggu fill. Dua-duanya maker, jadi fee-nya fee maker.
Volume yang tercatat = nilai beli + nilai jual (2x notional per trip).

Kalau leg jual tidak fill dalam `FILL_TIMEOUT`, script **melepas posisi pakai
market IOC** (cut-loss kecil) supaya tidak ada posisi nyangkut. Ini disengaja:
posisi nyangkut lebih mahal daripada satu cut-loss.

### Mode market (`ORDER_MODE=market`)

```bash
ORDER_MODE=market python scripts/volume.py --dry --pairs BTC-USDT,SOL-USDT   # cek rencana
ORDER_MODE=market python scripts/volume.py --pairs BTC-USDT,SOL-USDT
```

Atau taruh di `.env` supaya tidak perlu flag:

```
ORDER_MODE=market
PAIRS=BTC-USDT,ETH-USDT,SOL-USDT,BNB-USDT
```

Satu trip = pilih pair → market buy → tunggu saldo aset naik → market sell
**seluruh** saldo aset itu → tunggu saldo turun. Contoh log:

```
trip 4: SOL-USDT
market buy fill 8.67263 (~$520.62)
market sell fill 8.67263 (~$520.18)
trip 4: selesai (+$1,040.80, total volume $4,166.55)
```

Aturan yang dipakai:

- **Pair acak, tapi tidak pernah sama dengan trip sebelumnya.** 2 pair =
  selang-seling (BTC → SOL → BTC …); 4 pair = acak dari 3 sisanya. Beli dan jual
  dalam satu trip selalu aset yang sama.
- **Fill diverifikasi lewat saldo, bukan history order.** Endpoint history sering
  telat/timeout di testnet; saldo lebih andal. Angka volume di log jadi
  **perkiraan** (`~$`, qty × harga buku saat itu) — volume resmi tetap dari server.
- **Sisa posisi dilepas dulu.** Sebelum tiap trip, aset base dari **semua** pair di
  `PAIRS` yang nilainya ≥ $5 dijual market. Jangan simpan BTC/ETH/SOL/BNB yang mau
  kamu pegang di akun yang sama. Dust < $5 dibiarkan (di bawah min notional).
- **Step size per pair.** Kalau qty ditolak `step size`, desimal otomatis dicoba
  lebih kasar (6 → 4 → 3 → 2 → 1 → 0) dan yang lolos diingat per pair.
- **API sibuk tidak mematikan sesi.** Timeout / `catching up` / 5xx pada
  pembacaan diulang otomatis (5x, jeda makin panjang). Trip yang tetap gagal
  dilewati (`API sibuk ... — lanjut setelah jeda`); sesi baru berhenti setelah 5
  kegagalan beruntun.
- **Order yang timeout saat dikirim TIDAK dikirim ulang** — bisa jadi sudah masuk.
  Script cek saldo; kalau ternyata fill, langsung dijual di trip yang sama.
- Kalau jual tidak mengurangi saldo, log menulis alasan dari server, mis.
  `SOL-USDT: market sell 8.7 TIDAK mengurangi saldo — cancelled (...)`.

Ekonominya: tiap round trip bayar **2 × fee taker + spread penuh** (plus slippage
kalau buku tipis). Rumus bab 8 jadi `−(spread% + 2 × fee_taker%)` — burn rate bisa
beberapa kali lipat mode maker. `GUARD_PCT` tetap aktif; mulai dengan sesi pendek
(`MAX_TRIPS=5`) dan ukur burn rate dulu.

### Settingan (semua lewat env, ada di `.env.example`)

| Env | Default | Arti |
|---|---|---|
| `ORDER_MODE` | `maker` | `maker` = limit post-only (fee murah, fill lambat). `market` = market IOC beli+jual (fill instan, fee taker) |
| `PAIRS` | (kosong) | Mode market: pair acak per trip, mis. `BTC-USDT,ETH-USDT,SOL-USDT,BNB-USDT`. Kosong = pakai `PAIR` |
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

### Order type lain (dan kenapa bot ini tidak memakainya)

Polyester juga punya **Iceberg**, **TWAP**, **Ladder**, dan **Peg** (SDK: parameter
`display_qty` dan `peg` di `orders.create`). Untuk mengejar volume, dua di antaranya
justru merugikan:

| Tipe | Cara kerja | Untuk volume? |
|---|---|---|
| Iceberg | Cuma sebagian size tampil di buku; tiap bagian habis, bagian berikutnya muncul **di belakang antrean** | ❌ lebih lambat fill-nya. Gunanya menyembunyikan size, bukan mempercepat |
| Peg | Harga dikaitkan ke best bid/ask saat order dipasang | ⚠️ netral — bot ini sudah ambil harga buku terbaru tiap trip |
| TWAP / Ladder | Memecah order jadi beberapa bagian berjadwal | ⚠️ bisa berguna kalau notional-mu jauh di atas `TRIP_CAP_USD` |

Kalau kamu memang mau menyembunyikan ukuran (misal buku pair sangat tipis), iceberg
tetap valid — tapi **jangan** harapkan fill lebih cepat. Aturan yang tidak berubah:
refill masuk antrean belakang, jadi order bisa lebih lama menggantung.

### Yang perlu kamu ukur sendiri

- **Fill time** per leg (dari log). Kalau > 60 detik, order terlalu besar untuk buku itu
- **Burn rate**: `(USDT awal − USDT akhir) / volume`. Ini biaya riil kamu
- **Volume per jam**: dari `state/volume.log`

Tiga angka itu yang menentukan pair dan ukuran mana yang layak untuk modalmu —
beda pair, beda jawabannya.

### File state

| File | Isi |
|---|---|
| `state/volume.log` | Log teks semua sesi, satu baris per kejadian (order, fill, error). Sumber untuk ukur fill time & volume per jam |
| `state/volume-state.json` | **Snapshot sesi terakhir saja** (ditimpa tiap trip, bukan catatan per order). Dibaca cron/agent untuk tahu bot masih jalan atau tidak |

Field `status` di `volume-state.json`:

| Status | Arti |
|---|---|
| `running` | sesi sedang jalan (ditulis saat mulai dan tiap trip selesai) |
| `max_trips` / `max_minutes` / `target` | selesai normal, batas tercapai |
| `guard_stop` | USDT turun di bawah `GUARD_PCT` × saldo awal |
| `no_cash` / `too_small` | USDT tidak cukup untuk satu trip |
| `buy_failed` / `buy_rejected` / `buy_unfilled` | leg beli gagal beruntun |
| `interrupted` | dihentikan manual (Ctrl+C) |
| `error: ...` | error yang bukan gangguan sementara (mis. key/permission) |

`volume` di file ini = volume **sesi itu saja**, bukan total harian / 30 hari.
`--dry` tidak menulis file ini.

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

**Tier dihitung 30 hari rolling** (atau rata-rata equity 30 hari — yang lebih tinggi
yang dipakai). Jadi naik tier butuh laju harian, bukan sekali gencatan. Rate persis
untuk akunmu bisa dibaca dari API tanpa dashboard:

```bash
python scripts/check.py          # baris [5/6] tier & fee
```

Tier dan volume tidak dijumlahkan: kamu masuk tier kalau memenuhi **salah satu**
ambang (volume 30D **atau** rata-rata equity 30D).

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
- Cek `state/volume-state.json`: `status` selain `running` = sesi sudah selesai;
  `error: ...` = baca `state/volume.log` sebelum menjalankan ulang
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
| `Request timed out` / `Orders are catching up ... retry the request` | API testnet sedang sibuk | diulang otomatis; kalau sesi tetap berhenti, tunggu beberapa menit lalu jalankan ulang |
| Mode market: pair tidak pernah berganti | `--pairs` terpotong ke baris baru, jadi script pakai `PAIR` | tulis command dalam satu baris, atau isi `PAIRS` di `.env`. Cek baris `start pair=...` di log |
| `market sell ... TIDAK mengurangi saldo — <alasan>` | order jual ditolak / dibatalkan server | baca alasannya; sisa posisi dicoba lagi di awal trip berikutnya |
| `volume-state.json` masih `running` padahal bot mati | proses dibunuh paksa (kill -9, mesin mati) | normal untuk kasus itu; jalankan ulang, file diperbarui saat sesi baru mulai |
| Order iceberg terasa lambat | refill iceberg selalu masuk **belakang** antrean | wajar. Kalau prioritas kecepatan, pakai limit biasa (bot ini sudah begitu) |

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
