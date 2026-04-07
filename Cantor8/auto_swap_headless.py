import os
import sys
import time
import math
import random
import string
import base64
import requests
import urllib3
import hmac
import hashlib
import nacl.signing
from mnemonic import Mnemonic
from dotenv import load_dotenv
from colorama import Fore, Style, init

# === INIT ===
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
init(autoreset=True)
load_dotenv()
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# === CONFIG ===
WALLET_API = "https://wallet-backend.main.digik.cantor8.tech/api"
VECTOR_API = "https://api.vectornine.tech"

MNEMONIC = os.getenv("MNEMONIC")
PROXY_URL = os.getenv("PROXY_URL")
TARGET_VOLUME = float(os.getenv("TARGET_VOLUME", 1000))
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", 15))

CC_PRICE = 0.15  # Estimasi harga CC

# === MIN & MAX SWAP AMOUNT (atur di .env) ===
MIN_SWAP_USDC = float(os.getenv("MIN_SWAP_USDC", 4.1))   # Default 4.1 USDC
MIN_SWAP_CC   = float(os.getenv("MIN_SWAP_CC", 26.0))    # Default 26 CC
MAX_SWAP_USDC = float(os.getenv("MAX_SWAP_USDC", 0))     # 0 = tidak dibatasi
MAX_SWAP_CC   = float(os.getenv("MAX_SWAP_CC", 0))       # 0 = tidak dibatasi

# =========================================================================
# KEY DERIVATION (BIP32 secp256k1 -> Ed25519)
# =========================================================================
SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141

def derive_private_key(mnemonic_phrase):
    mnemo = Mnemonic("english")
    seed = mnemo.to_seed(mnemonic_phrase, passphrase="")

    def bip32_master(seed_bytes):
        I = hmac.new(b"Bitcoin seed", seed_bytes, hashlib.sha512).digest()
        return int.from_bytes(I[:32], 'big'), I[32:]

    def bip32_child_hardened(key_int, chain, index):
        index = index | 0x80000000
        key_bytes = key_int.to_bytes(32, 'big')
        data = b'\x00' + key_bytes + index.to_bytes(4, 'big')
        I = hmac.new(chain, data, hashlib.sha512).digest()
        IL = int.from_bytes(I[:32], 'big')
        child_key = (IL + key_int) % SECP256K1_N
        return child_key, I[32:]

    mk, mc = bip32_master(seed)
    
    # Path: m/501'/800245900'/0'/0'/0'
    k, c = mk, mc
    for p in [501, 800245900, 0, 0, 0]:
        k, c = bip32_child_hardened(k, c, p)
        
    return k.to_bytes(32, 'big')

# =========================================================================
# LOGGER & HELPER
# =========================================================================
def log(msg, level="INFO"):
    colors = {"SUCCESS": Fore.GREEN, "ERROR": Fore.RED, "WARNING": Fore.YELLOW, "INFO": Fore.CYAN, "SWAP": Fore.MAGENTA}
    c = colors.get(level, Fore.WHITE)
    print(f"{c}[{time.strftime('%H:%M:%S')}] {msg}{Style.RESET_ALL}")

def gen_order_id():
    return f"ord_{''.join(random.choices(string.ascii_lowercase + string.digits, k=16))}"

# =========================================================================
# BOT CLASS
# =========================================================================
class HeadlessSwapBot:
    def __init__(self, mnemonic):
        self.total_volume = 0.0
        
        # 1. Setup Keys
        self.priv_key_bytes = derive_private_key(mnemonic)
        self.sk = nacl.signing.SigningKey(self.priv_key_bytes)
        self.pk_hex = self.sk.verify_key.encode().hex()
        
        # 2. Setup Sessions
        self.wallet = requests.Session()
        self.wallet.verify = False
        self.vector = requests.Session()
        self.vector.verify = False
        
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        self.wallet.headers.update(headers)
        self.vector.headers.update(headers)
        
        if PROXY_URL:
            proxies = {"http": PROXY_URL, "https": PROXY_URL}
            self.wallet.proxies = proxies
            self.vector.proxies = proxies
            
        self.party_id = None

    # --- Wallet Auth ---
    def login_wallet(self):
        log("🔑 Melakukan login wallet via signature...", "INFO")
        try:
            # Get Party ID from recovery
            r = self.wallet.post(f"{WALLET_API}/accounts/recovery_v3", json={"public_keys": [self.pk_hex]}, timeout=15)
            res = r.json().get("results", [])
            if not res or res[0] is None:
                log("Gagal menemukan party_id dari public key.", "ERROR")
                return False
            
            self.party_id = res[0].get("party_id")
            log(f"Party ID: {self.party_id}", "SUCCESS")
            
            # Challenge
            cr = self.wallet.post(f"{WALLET_API}/auth/challenge", json={"party_id": self.party_id, "scopes": []}, timeout=15)
            challenge = cr.json().get("challenge")
            
            # Sign Challenge
            sig = self.sk.sign(challenge.encode()).signature.hex()
            
            # Login
            lr = self.wallet.post(f"{WALLET_API}/auth/login", json={
                "party_id": self.party_id,
                "signature": sig,
                "challenge": challenge
            }, timeout=15)
            
            if lr.status_code == 200:
                token = lr.json().get("access_token")
                self.wallet.headers.update({"Authorization": f"Bearer {token}"})
                log("✅ Login Wallet Sukses!", "SUCCESS")
                return True
            else:
                log(f"Login gagal: {lr.text}", "ERROR")
                return False
        except Exception as e:
            log(f"Error login wallet: {e}", "ERROR")
            return False

    # --- Vector Auth ---
    def login_vector(self):
        log("🔑 Melakukan login VectorNine API...", "INFO")
        try:
            r = self.vector.get(f"{VECTOR_API}/auth/nonce", timeout=15)
            nonce = r.json().get("nonce")
            
            # Signature untuk vector bukan signature dari private key, 
            # tapi dari app sniff, signature-nya body plain.
            # Cek snippet: POST /auth/signature {cantonAddress, nonce}
            sr = self.vector.post(f"{VECTOR_API}/auth/signature", json={
                "cantonAddress": self.party_id,
                "nonce": nonce
            }, timeout=15)
            
            if sr.status_code == 200:
                token = sr.json().get("accessToken")
                self.vector.headers.update({"Authorization": f"Bearer {token}"})
                log("✅ Login Vector Sukses!", "SUCCESS")
                return True
            else:
                log(f"Vector login gagal: {sr.text}", "ERROR")
                return False
        except Exception as e:
            log(f"Error login vector: {e}", "ERROR")
            return False

    # --- Balance ---
    def get_balance(self):
        try:
            r = self.wallet.get(f"{WALLET_API}/balance", timeout=15)
            if r.status_code == 200:
                data = r.json()
                h = data.get("holdings", {})
                usdc = float(h.get("USDCx", {}).get("balance", 0))
                cc = float(h.get("Amulet", {}).get("balance", 0))
                return usdc, cc
            elif r.status_code == 401:
                log("Token wallet expire, re-login...", "WARNING")
                if self.login_wallet():
                    return self.get_balance()
        except Exception as e:
            log(f"Error get balance: {e}", "ERROR")
        return 0, 0

    # --- Transfer HTTP (Bypass Browser) ---
    def execute_api_transfer(self, target_address, amount, memo, asset_symbol):
        log(f"Mempersiapkan transfer via API: {amount} {asset_symbol}...", "INFO")
        try:
            # 1. Prepare
            pr = self.wallet.post(f"{WALLET_API}/transfer/prepare", json={
                "instrument_id": asset_symbol,
                "receiver_party_id": target_address,
                "amount": str(amount),
                "reason": memo,
                "app_name": "swap-v1"
            }, timeout=15)
            
            if pr.status_code != 200:
                log(f"Prepare gagal: {pr.text}", "ERROR")
                return False
                
            p_data = pr.json()
            command_id = p_data.get("command_id")
            prepared_tx_b64 = p_data.get("prepared_tx_b64")
            hash_b64 = p_data.get("hash_b64")
            hashing_scheme = p_data.get("hashing_scheme_version")
            
            # 2. Sign the Hash
            tx_bytes = base64.b64decode(hash_b64)
            signed = self.sk.sign(tx_bytes)
            signature_b64 = base64.b64encode(signed.signature).decode('utf-8')
            
            # 3. Execute
            er = self.wallet.post(f"{WALLET_API}/transaction/execute", json={
                "command_id": command_id,
                "prepared_tx_b64": prepared_tx_b64,
                "hashing_scheme_version": hashing_scheme,
                "signature_b64": signature_b64
            }, timeout=15)
            
            if er.status_code == 200:
                log(f"Execute transfer API SUKSES! (Cmd: {command_id[:8]})", "SUCCESS")
                return True
            else:
                log(f"Execute gagal: {er.text}", "ERROR")
                return False
                
        except Exception as e:
            log(f"Error api transfer: {e}", "ERROR")
            return False

    # --- Swap Flow ---
    def do_swap(self, from_asset, to_asset, amount):
        asset_label = {"0x0": "CC/Amulet", "USDCX": "USDCx"}
        dir_name = f"{asset_label.get(from_asset, from_asset)} -> {asset_label.get(to_asset, to_asset)}"
        log(f"=== SWAP: {amount:.4f} {dir_name} ===", "SWAP")

        amount = math.floor(amount * 10000) / 10000.0

        # 1. Quote
        qr = self.vector.post(f"{VECTOR_API}/quotes", json={
            "fromAsset": from_asset, "fromChain": "CC", "sendAmount": str(amount),
            "toAsset": to_asset, "toChain": "CC"
        }, timeout=15)
        
        if qr.status_code != 200:
            log(f"Quote gagal: {qr.text}", "ERROR")
            return False
        
        quote_id = qr.json().get("quoteId")
        
        # 2. Order
        order_id = gen_order_id()
        or_req = self.vector.post(f"{VECTOR_API}/orders", json={
            "orderId": order_id, "quoteId": quote_id, "toAddress": self.party_id
        }, timeout=15)
        
        if or_req.status_code not in [200, 201]:
            # Jika 401, re-login vector
            if or_req.status_code == 401:
                log("Token vector expire, re-login...", "WARNING")
                if self.login_vector():
                    return False # Skip this loop, retry next
            log(f"Order gagal: {or_req.text}", "ERROR")
            return False
            
        data = or_req.json()
        deposit = data.get("deposit", {})
        deposit_addr = deposit.get("address", "")
        deposit_memo = deposit.get("memo", "")
        deposit_asset = deposit.get("asset", "")
        
        log(f"Order {order_id} dibuat!", "INFO")

        # 3. Transfer HTTP
        ui_asset = "USDCx" if deposit_asset == "USDCX" else "Amulet"
        success = self.execute_api_transfer(deposit_addr, amount, deposit_memo, ui_asset)
        if not success:
            log("Transfer HTTP gagal!", "ERROR")
            return False

        # 4. Poll Order
        log("Menunggu status order diproses (ini bisa memakan waktu)...", "INFO")
        last_status = ""
        while True:
            try:
                psr = self.vector.get(f"{VECTOR_API}/orders/{order_id}", timeout=10)
                if psr.status_code == 200:
                    status = psr.json().get("status", "")
                    if status != last_status:
                        log(f"Status Order {order_id}: {status}", "INFO")
                        last_status = status
                    
                    if status == "COMPLETED":
                        # Tambah volume
                        usd_vol = amount if from_asset == "USDCX" else amount * CC_PRICE
                        self.total_volume += usd_vol
                        log(f"SWAP {order_id} SELESAI!", "SUCCESS")
                        log(f"Total Volume: ${self.total_volume:.2f} / ${TARGET_VOLUME}", "SUCCESS")
                        return True
                    elif status in ["EXPIRED", "CANCELLED", "FAILED"]:
                        log(f"Order gagal, status: {status}", "ERROR")
                        return False
            except Exception as e:
                pass
            time.sleep(10)
        
    def wait_and_clear_active_orders(self):
        """Tunggu order yang sedang berjalan, atau batalkan jika nyangkut belum deposit."""
        while True:
            try:
                r = self.vector.get(f"{VECTOR_API}/orders/active", timeout=10)
                if r.status_code == 200:
                    active = r.json()
                    if not active:
                        return True # Tidak ada order aktif, aman untuk lanjut
                        
                    for o in active:
                        oid = o.get("orderId")
                        status = o.get("status", "")
                        
                        if status == "AWAITING_DEPOSIT":
                            log(f"Membatalkan order lama yang menyangkut: {oid}", "WARNING")
                            self.vector.post(f"{VECTOR_API}/orders/{oid}/cancel", timeout=10)
                        else:
                            log(f"Menunggu Active Order '{oid}' selesai (Status: {status})...", "INFO")
                    
                    time.sleep(10) # Tunggu 10 detik lalu cek lagi
                else:
                    return False
            except Exception as e:
                time.sleep(5)

    # --- Run Loop ---
    def run(self):
        log("=" * 50, "INFO")
        log("🚀 CANTOR8 HEADLESS SWAP BOT v4", "SUCCESS")
        log("Tidak butuh browser, langsung API-level transfer!", "SUCCESS")
        log(f"Target Volume: ${TARGET_VOLUME}", "INFO")
        log("=" * 50, "INFO")

        if not self.login_wallet():
            return
        if not self.login_vector():
            return

        while self.total_volume < TARGET_VOLUME:
            try:
                # 1. Pastikan tidak ada order yang sedang proses
                self.wait_and_clear_active_orders()

                # 2. Cek Saldo
                usdc, cc = self.get_balance()
                log(f"Saldo: {usdc:.4f} USDCx | {cc:.2f} CC", "INFO")

                usdc_ok = usdc > MIN_SWAP_USDC
                cc_ok = cc > MIN_SWAP_CC

                if usdc_ok:
                    # Kalau saldo > MAX → swap sejumlah MAX
                    # Kalau saldo < MAX tapi > MIN → swap semua sisa
                    if MAX_SWAP_USDC > 0 and usdc > MAX_SWAP_USDC:
                        swap_usdc = MAX_SWAP_USDC
                        log(f"Swap MAX: {swap_usdc:.4f} USDCx (saldo: {usdc:.4f})", "WARNING")
                    else:
                        swap_usdc = usdc
                        log(f"Swap semua sisa: {swap_usdc:.4f} USDCx", "INFO")
                    self.do_swap("USDCX", "0x0", swap_usdc)
                elif cc_ok:
                    # Kalau saldo > MAX → swap sejumlah MAX
                    # Kalau saldo < MAX tapi > MIN → swap semua sisa
                    if MAX_SWAP_CC > 0 and cc > MAX_SWAP_CC:
                        swap_cc = MAX_SWAP_CC
                        log(f"Swap MAX: {swap_cc:.2f} CC (saldo: {cc:.2f})", "WARNING")
                    else:
                        swap_cc = cc
                        log(f"Swap semua sisa: {swap_cc:.2f} CC", "INFO")
                    self.do_swap("0x0", "USDCX", swap_cc)
                else:
                    log(f"USDC {usdc:.4f} < MIN {MIN_SWAP_USDC} & CC {cc:.2f} < MIN {MIN_SWAP_CC}. Tunggu {POLL_INTERVAL} detik...", "WARNING")
                    time.sleep(POLL_INTERVAL)
                    continue
                
                time.sleep(3) # Jeda aman antar swap

            except KeyboardInterrupt:
                break
            except Exception as e:
                log(f"Error loop: {e}", "ERROR")
                time.sleep(10)

        log("🎉 BOT SELESAI.", "SUCCESS")

if __name__ == "__main__":
    mnemonics = []

    # Cek dari file accounts.txt jika ada
    if os.path.exists("accounts.txt"):
        with open("accounts.txt", "r") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    mnemonics.append(line)
    
    # Jika accounts.txt kosong, fallback ke .env
    if not mnemonics and MNEMONIC:
        mnemonics.append(MNEMONIC)

    if not mnemonics:
        print("ERROR: Tidak ada mnemonic ditemukan!")
        print("Tambahkan mnemonic di file accounts.txt (satu per baris) atau di .env")
        sys.exit(1)
        
    print(f"Ditemukan {len(mnemonics)} akun untuk dijalankan.")
    
    for idx, mn_phrase in enumerate(mnemonics):
        print("\n" + "#" * 60)
        print(f"🌟 MEMPROSES AKUN KE-{idx+1} 🌟")
        print("#" * 60)
        
        bot = HeadlessSwapBot(mn_phrase)
        try:
            bot.run()
        except KeyboardInterrupt:
            print("\nBerhenti secara paksa oleh pengguna.")
            sys.exit(0)
            
    print("\n✅ Semua akun telah selesai diproses!")