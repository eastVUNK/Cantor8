import os
import sys
import time
import requests
import hashlib
import hmac
import nacl.signing
import urllib3
import urllib.parse
import threading
from mnemonic import Mnemonic
from colorama import Fore, Style, init
from dotenv import load_dotenv
import telebot

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
init(autoreset=True)
load_dotenv()
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

WALLET_API = "https://wallet-backend.main.digik.cantor8.tech/api"
VECTOR_API = "https://api.vectornine.tech"
PROXY_URL = os.getenv("PROXY_URL")

TELEGRAM_TOKEN = ""
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
bot = telebot.TeleBot(TELEGRAM_TOKEN)
accounts_data = [] # Untuk menyimpan state akun secara global


SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141

# ==========================================
# KEY DERIVATION
# ==========================================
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
    k, c = mk, mc
    for p in [501, 800245900, 0, 0, 0]:
        k, c = bip32_child_hardened(k, c, p)
    return k.to_bytes(32, 'big')

def get_address_from_mnemonic(mnemonic):
    try:
        priv_key_bytes = derive_private_key(mnemonic)
        sk = nacl.signing.SigningKey(priv_key_bytes)
        pk_hex = sk.verify_key.encode().hex()

        session = requests.Session()
        session.verify = False
        if PROXY_URL:
            session.proxies = {"http": PROXY_URL, "https": PROXY_URL}

        r = session.post(f"{WALLET_API}/accounts/recovery_v3", json={"public_keys": [pk_hex]}, timeout=15)
        res = r.json().get("results", [])
        if res and res[0] is not None:
            return res[0].get("party_id")
    except Exception as e:
        print(Fore.RED + f"Error get address: {e}")
    return None

# ==========================================
# TELEGRAM BOT LOGIC
# ==========================================
def get_chat_id():
    global TELEGRAM_CHAT_ID
    if TELEGRAM_CHAT_ID:
        return TELEGRAM_CHAT_ID
    
    print(Fore.YELLOW + "\n[!] Chat ID Telegram belum ada.")
    print(Fore.YELLOW + ">>> SILAKAN KIRIM PESAN APA SAJA (Misal: /start) KE BOT TELEGRAM ANDA SEKARANG <<<")
    
    while not TELEGRAM_CHAT_ID:
        try:
            r = requests.get(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates", timeout=10)
            data = r.json()
            if data.get("ok") and data.get("result"):
                # Ambil chat id dari pesan terakhir
                chat_id = str(data["result"][-1]["message"]["chat"]["id"])
                TELEGRAM_CHAT_ID = chat_id
                
                # Simpan ke file .env agar tidak minta lagi nanti
                with open(".env", "a") as f:
                    f.write(f"\nTELEGRAM_CHAT_ID={chat_id}\n")
                    
                print(Fore.GREEN + f"✅ Berhasil mendapatkan Chat ID: {TELEGRAM_CHAT_ID}")
                send_telegram_msg("✅ Bot terhubung! Memulai pemantauan transaksi & reward...")
                return TELEGRAM_CHAT_ID
        except Exception as e:
            pass
        
        time.sleep(3)
        print(Fore.CYAN + "Menunggu pesan dari Telegram...", end="\r")
        
    return TELEGRAM_CHAT_ID

def send_telegram_msg(msg):
    chat_id = get_chat_id()
    if chat_id:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        try:
            requests.post(url, json={"chat_id": chat_id, "text": msg}, timeout=10)
        except Exception as e:
            print(Fore.RED + f"Gagal kirim tele: {e}")

# ==========================================
# TELEGRAM BOT COMMANDS
# ==========================================
@bot.message_handler(commands=['start', 'help'])
def send_welcome(message):
    global TELEGRAM_CHAT_ID
    if not TELEGRAM_CHAT_ID:
        TELEGRAM_CHAT_ID = str(message.chat.id)
        with open(".env", "a") as f:
            f.write(f"\nTELEGRAM_CHAT_ID={TELEGRAM_CHAT_ID}\n")
        print(Fore.GREEN + f"✅ Berhasil mendapatkan Chat ID via /start: {TELEGRAM_CHAT_ID}")
    
    bot.reply_to(message, "🌟 Halo! Saya Bot Monitor Reward Vector. 🌟\n\nGunakan perintah berikut:\n/balance - Cek status saldo, swap, dan reward saat ini.")

def get_wallet_balance(mnemonic):
    try:
        priv_key_bytes = derive_private_key(mnemonic)
        sk = nacl.signing.SigningKey(priv_key_bytes)
        pk_hex = sk.verify_key.encode().hex()

        session = requests.Session()
        session.verify = False
        if PROXY_URL:
            session.proxies = {"http": PROXY_URL, "https": PROXY_URL}

        r = session.post(f"{WALLET_API}/accounts/recovery_v3", json={"public_keys": [pk_hex]}, timeout=15)
        res = r.json().get("results", [])
        if not res or res[0] is None:
            return 0, 0
        
        party_id = res[0].get("party_id")
        
        cr = session.post(f"{WALLET_API}/auth/challenge", json={"party_id": party_id, "scopes": []}, timeout=15)
        challenge = cr.json().get("challenge")
        sig = sk.sign(challenge.encode()).signature.hex()
        
        lr = session.post(f"{WALLET_API}/auth/login", json={
            "party_id": party_id,
            "signature": sig,
            "challenge": challenge
        }, timeout=15)
        
        token = lr.json().get("access_token")
        if not token:
            return 0, 0
            
        session.headers.update({"Authorization": f"Bearer {token}"})
        br = session.get(f"{WALLET_API}/balance", timeout=15)
        if br.status_code == 200:
            h = br.json().get("holdings", {})
            usdc = float(h.get("USDCx", {}).get("balance", 0))
            cc = float(h.get("Amulet", {}).get("balance", 0))
            return usdc, cc
    except Exception as e:
        pass
    return 0, 0

@bot.message_handler(commands=['balance'])
def check_balance_cmd(message):
    bot.reply_to(message, "⏳ Sedang mengecek data dari server Vector... mohon tunggu.")
    
    session = requests.Session()
    session.verify = False
    if PROXY_URL:
        session.proxies = {"http": PROXY_URL, "https": PROXY_URL}
        
    response_msgs = []
    
    for acc in accounts_data:
        try:
            url = f"{VECTOR_API}/leaderboard?limit=1&address={acc['encoded_addr']}&includeRewards=true&includeAll=true"
            r = session.get(url, timeout=10)
            if r.status_code == 200:
                data = r.json()
                user_data = data.get("requestedAddress", {})
                
                if user_data:
                    current_swap = user_data.get("swapCount", 0)
                    current_reward = user_data.get("rewardTotalCc", "0")
                    vol_usd = user_data.get("volumeUsd", "0")
                    rank = user_data.get("rank", "-")
                    
                    usdc_bal, cc_bal = get_wallet_balance(acc['mnemonic'])
                    
                    msg = (
                        f"👤 *Akun {acc['id']}*\n"
                        f"💳 Addr: `{acc['address'][:10]}...`\n"
                        f"💰 Saldo: {usdc_bal:.4f} USDCx | {cc_bal:.4f} CC\n"
                        f"🔄 Swap: {current_swap}\n"
                        f"🏆 Rank: {rank}\n"
                        f"💵 Vol USD: ${vol_usd}\n"
                        f"🎁 Reward CC: {current_reward}\n"
                        f"------------------------"
                    )
                    response_msgs.append(msg)
            else:
                response_msgs.append(f"❌ Akun {acc['id']}: API Error ({r.status_code})")
        except Exception as e:
            response_msgs.append(f"❌ Akun {acc['id']}: Gagal mengecek data")
            
    if response_msgs:
        final_msg = "\n".join(response_msgs)
        # Pisah pesan jika tertalu panjang (Telegram max 4096)
        if len(final_msg) > 4000:
            for x in range(0, len(final_msg), 4000):
                bot.send_message(message.chat.id, final_msg[x:x+4000], parse_mode="Markdown")
        else:
            bot.send_message(message.chat.id, final_msg, parse_mode="Markdown")
    else:
        bot.send_message(message.chat.id, "Belum ada akun yang terdaftar.")

def start_telegram_polling():
    while True:
        try:
            bot.polling(none_stop=True, interval=2)
        except Exception as e:
            print(Fore.RED + f"Telegram polling error: {e}")
            time.sleep(5)


# ==========================================
# MAIN MONITORING LOOP
# ==========================================
if __name__ == '__main__':
    print("="*50)
    print("🌟 BOT TELEGRAM REWARD MONITORING 🌟")
    print("="*50)

    # 1. Start Telegram Polling Thread
    threading.Thread(target=start_telegram_polling, daemon=True).start()

    # 2. Pastikan Chat ID ada (Kirim pesan Telegram pertama kali)
    get_chat_id()

    # 2. Baca akun
    mnemonics = []
    if os.path.exists("accounts.txt"):
        with open("accounts.txt", "r") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    mnemonics.append(line)
    
    if not mnemonics and os.getenv("MNEMONIC"):
        mnemonics.append(os.getenv("MNEMONIC"))

    if not mnemonics:
        print("Mnemonic tidak ditemukan di accounts.txt atau .env")
        sys.exit(1)

    print(f"\nMenyiapkan {len(mnemonics)} akun...")
    
    for idx, mn in enumerate(mnemonics):
        addr = get_address_from_mnemonic(mn)
        if addr:
            accounts_data.append({
                "id": idx + 1,
                "mnemonic": mn,
                "address": addr,
                "encoded_addr": urllib.parse.quote(addr),
                "last_swap_count": -1,
                "last_reward": "0"
            })
            print(Fore.GREEN + f"✅ Akun {idx+1} Siap: {addr[:15]}...")
        else:
            print(Fore.RED + f"❌ Akun {idx+1} Gagal mendapatkan address!")

    session = requests.Session()
    session.verify = False
    session.headers.update({
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    })
    if PROXY_URL:
        session.proxies = {"http": PROXY_URL, "https": PROXY_URL}

    print("\n" + Fore.CYAN + "Memulai loop pemantauan (cek setiap 15 detik)...")
    
    while True:
        for acc in accounts_data:
            try:
                url = f"{VECTOR_API}/leaderboard?limit=1&address={acc['encoded_addr']}&includeRewards=true&includeAll=true"
                r = session.get(url, timeout=10)
                if r.status_code == 200:
                    data = r.json()
                    user_data = data.get("requestedAddress", {})
                    
                    if user_data:
                        current_swap = user_data.get("swapCount", 0)
                        current_reward = user_data.get("rewardTotalCc", "0")
                        vol_usd = user_data.get("volumeUsd", "0")
                        rank = user_data.get("rank", "-")
                        
                        # Jika pertama kali run, inisiasi awal:
                        if acc["last_swap_count"] == -1:
                            acc["last_swap_count"] = current_swap
                            acc["last_reward"] = current_reward
                            print(f"[Akun {acc['id']}] Initial Swap: {current_swap} | Reward: {current_reward} CC | Rank: {rank}")
                            continue
                        
                        # Jika ada penambahan tx / swap!
                        if current_swap > acc["last_swap_count"]:
                            added_swap = current_swap - acc["last_swap_count"]
                            
                            # Log terminal
                            print(Fore.MAGENTA + f"\n🎉 [Akun {acc['id']}] TX SUKSES! | Swap: {acc['last_swap_count']} -> {current_swap}")
                            
                            # Kirim notif telegram
                            msg = (
                                f"🚀 *TX SUKSES (Akun {acc['id']})*!\n\n"
                                f"🔄 *Swap Count*: {acc['last_swap_count']} ➡️ {current_swap} (+{added_swap})\n"
                                f"🏆 *Rank*: {rank}\n"
                                f"💵 *Vol USD*: ${vol_usd}\n"
                                f"🎁 *Reward CC*: {current_reward}"
                            )
                            send_telegram_msg(msg)
                            
                            # Update ke storage local
                            acc["last_swap_count"] = current_swap
                            acc["last_reward"] = current_reward
                            
                else:
                    print(Fore.RED + f"API Error: {r.status_code}")
                    
            except Exception as e:
                pass
            
            time.sleep(2) # jeda antar akun
        
        # Jeda 15 detik untuk polling ke Vector API lagi
        time.sleep(15)
