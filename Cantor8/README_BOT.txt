# CANTOR8 HEADLESS AUTO SWAP SWAP BOT

Bot ini digunakan untuk auto-swap di Cantor8 tanpa perlu browser (headless), dan tanpa butuh konfirmasi Passkey secara manual. Bot langsung berinteraksi dengan API VectorNine dan Cantor8 menggunakan Mnemonic Phrase milikmu.

## APAKAH BUTUH TOKEN?
**TIDAK BUTUH SAMA SEKALI!** 
Script ini sangat canggih. Kamu tidak perlu mencari `WALLET_TOKEN` atau `VECTOR_TOKEN` menggunakan `get_token.py` atau browser extension lagi! Script ini akan OTOMATIS membuat token resmi baru setiap kali dibutuhkan langsung menggunakan kunci Mnemonic dompetmu. Kalau token kadaluarsa 24 jam pun, bot akan otomatis login ulang dengan aman!

## CARA PENGGUNAAN (BACA DENGAN TELITI)

1. Pastikan kamu sudah menginstal **Python 3.10+**
2. Buka folder ini di Terminal / Command Prompt.
3. Install semua library yang dibutuhkan (cukup sekali):
   ```bash
   pip install clint colorama python-dotenv nacl requests pynacl mnemonic
   ```
4. Buka file `.env` dengan Notepad/VSCode (DILARANG MENGEDIT FILE `.py`).
5. Atur parameter target bot pada file `.env`:
   ```env
   TARGET_VOLUME=1000
   POLL_INTERVAL=15
   ```
   *Catatan: Target volume dalam hitungan USD per akun. Jika limitnya sudah tercapai, bot akan pindah ke akun selanjutnya.*

6. **PENJELASAN UNTUK MULTI-AKUN (Banyak Mnemonic)**
   Kamu bisa menjalankan puluhan akun sekaligus secara *bergiliran / antre*. Caranya:
   Buat file bernama `accounts.txt` persis di dalam folder yang sama dengan bot ini.
   Lalu tulis 1 mnemonic untuk 1 baris. Contoh isi file `accounts.txt`:
   ```
   unknown oval fee panel scout gallery grace cement wait diagram logic connect avoid rule razor belt urge foil judge space west afraid domain sunset
   kata1 kata2 kata3 kata4 kata5 kata6 kata7 kata8 kata9 kata10 kata11 kata12
   ```
   *(Jika file accounts.txt tidak ada, bot akan membaca MNEMONIC dari file .env)*

7. Jalankan Bot:
   ```bash
   python auto_swap_headless.py
   ```

## ⚠️ PERINGATAN KERAS ⚠️
- **DILARANG KERAS** mengubah isi atau mengedit file `auto_swap_headless.py`. Satu spasi atau indentasi ('tab') yang salah bisa membuat script error atau kunci salah tergenerate, dan saldo bisa lenyap.
- Bot ini membaca file `accounts.txt` dan `.env` di folder yang sama untuk mengetahui akun siapa yang sedang diproses. Jangan bagikan file `accounts.txt` milikmu ke siapapun!
- Jangan pernah menjalankan bot saat proses swap manual sedang berlangsung. Biarkan bot mengeksekusi order satu-per-satu dari awal hingga selesai.
