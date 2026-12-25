import struct, datetime, requests, base64

RPC = "https://api.mainnet-beta.solana.com"
ESCROWS = {
    "Lock #1": "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR",
    "Lock #2": "F26NGeFmsgUecKw381JY2cz9cJptJSMnZiPoApFL2XQG"
}

def b58encode(b: bytes) -> str:
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    n = int.from_bytes(b, "big")
    res = []
    while n > 0:
        n, r = divmod(n, 58)
        res.append(alphabet[r])
    pad = 0
    for byte in b:
        if byte == 0: pad += 1
        else: break
    return "1" * pad + "".join(reversed(res))

CANCEL_MODES = {0: "NONE", 1: "CREATOR_ONLY", 2: "RECIPIENT_ONLY", 3: "CREATOR_RECIPIENT"}
UPDATE_RECIPIENT_MODES = {0: "NONE", 1: "CREATOR_ONLY", 2: "RECIPIENT_ONLY", 3: "CREATOR_RECIPIENT"}

for name, addr in ESCROWS.items():
    print(f"\n==========================================")
    print(f"DECODING {name}: {addr}")
    print(f"==========================================")
    r = requests.post(RPC, json={"jsonrpc":"2.0","id":1,"method":"getAccountInfo","params":[addr, {"encoding":"base64"}]}).json()
    raw = base64.b64decode(r["result"]["value"]["data"][0])
    
    # Header: 8 bytes discriminator
    disc = raw[:8]
    offset = 8
    
    recipient = b58encode(raw[offset:offset+32]); offset += 32
    token_mint = b58encode(raw[offset:offset+32]); offset += 32
    creator = b58encode(raw[offset:offset+32]); offset += 32
    base = b58encode(raw[offset:offset+32]); offset += 32
    
    escrow_bump = raw[offset]; offset += 1
    update_recipient_mode = raw[offset]; offset += 1
    cancel_mode = raw[offset]; offset += 1
    token_program_flag = raw[offset]; offset += 1
    padding0 = raw[offset:offset+4]; offset += 4
    
    (cliff_time, frequency, cliff_unlock_amount, amount_per_period, 
     number_of_period, total_claimed_amount, vesting_start_time, cancelled_at) = struct.unpack("<8Q", raw[offset:offset+64])
    
    def ts_to_utc(ts):
        if ts == 0: return "None / 0"
        return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()
    
    print(f"creator               : {creator}")
    print(f"recipient             : {recipient}")
    print(f"token_mint            : {token_mint}")
    print(f"cancel_mode           : {cancel_mode} ({CANCEL_MODES.get(cancel_mode, 'UNKNOWN')})")
    print(f"update_recipient_mode : {update_recipient_mode} ({UPDATE_RECIPIENT_MODES.get(update_recipient_mode, 'UNKNOWN')})")
    print(f"vesting_start_time    : {vesting_start_time} ({ts_to_utc(vesting_start_time)})")
    print(f"cliff_time            : {cliff_time} ({ts_to_utc(cliff_time)})")
    print(f"frequency             : {frequency} seconds ({frequency/86400:.2f} days)")
    print(f"cliff_unlock_amount   : {cliff_unlock_amount} ({cliff_unlock_amount / 1e6} tokens)")
    print(f"amount_per_period     : {amount_per_period} ({amount_per_period / 1e6} tokens)")
    print(f"number_of_period      : {number_of_period}")
    print(f"total_claimed_amount  : {total_claimed_amount} ({total_claimed_amount / 1e6} tokens)")
    print(f"cancelled_at          : {cancelled_at} ({ts_to_utc(cancelled_at)})")
    
    # Calcular data final de desbloqueio
    end_time = max(cliff_time, vesting_start_time) + (frequency * number_of_period)
    print(f"calculated_unlock_end : {end_time} ({ts_to_utc(end_time)})")

