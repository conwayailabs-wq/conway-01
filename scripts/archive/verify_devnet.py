import sys
from solana.rpc.api import Client
from solders.pubkey import Pubkey

RPC_URL = "https://api.devnet.solana.com"
SENDER = Pubkey.from_string("3r2p6prFz7oxq13b6YBhzDjGBK16Xh6waiRemSaBbW27")
TREASURY = Pubkey.from_string("34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp")
USDC_MINT = Pubkey.from_string("4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU")

def check():
    print("GATE 1 - CONFIG")
    print(f"RPC={RPC_URL}")
    client = Client(RPC_URL)
    
    print("\nGATE 2 - IDENTITIES")
    # check sender
    sender_info = client.get_account_info(SENDER).value
    print(f"Sender account exists: {sender_info is not None}")
    if sender_info:
        print(f"Sender SOL balance: {sender_info.lamports / 1e9} SOL")
        
    # check treasury
    treasury_info = client.get_account_info(TREASURY).value
    print(f"Treasury account exists: {treasury_info is not None}")
    if treasury_info:
        print(f"Treasury SOL balance: {treasury_info.lamports / 1e9} SOL")
        
    # check mint
    mint_info = client.get_account_info(USDC_MINT).value
    print(f"USDC Mint exists: {mint_info is not None}")
    
    # check token accounts
    TOKEN_PROGRAM_ID = Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")
    
    sender_tokens = client.get_token_accounts_by_owner(SENDER, {"mint": USDC_MINT}).value
    if sender_tokens:
        balance = client.get_token_account_balance(sender_tokens[0].pubkey).value
        print(f"Sender USDC Balance: {balance.ui_amount} (decimals: {balance.decimals})")
        
    treasury_tokens = client.get_token_accounts_by_owner(TREASURY, {"mint": USDC_MINT}).value
    if treasury_tokens:
        balance = client.get_token_account_balance(treasury_tokens[0].pubkey).value
        print(f"Treasury USDC Balance: {balance.ui_amount} (decimals: {balance.decimals})")
        print("Treasury USDC ATA exists: True")
        
    print("\nGATE 3 - TREASURY ADDRESS CONSISTENCY")
    import os
    os.environ["SOLANA_RPC_URL"] = RPC_URL
    os.environ["NETWORK"] = "solana-devnet"
    os.environ["DEVNET_USDC_MINT"] = str(USDC_MINT)
    
    from config import Config
    print(f"Config Treasury Wallet: {Config.TREASURY_OWNER_WALLET}")
    
    print("\nGATE 4 - CREATE INVOICE")
    from database import get_db, init_db
    import uuid, time
    init_db()
    
    invoice_id = f"inv_test_{uuid.uuid4().hex[:8]}"
    amount = 0.05
    amount_base_units = int(amount * 1_000_000)
    
    with get_db() as conn:
        conn.execute("""
            INSERT INTO invoices (id, client_id, expected_mint, payment_address, amount_base_units, status, created_at, reconciliation_status)
            VALUES (?, ?, ?, ?, ?, 'OPEN', ?, 'PENDING')
        """, (invoice_id, "test_client", str(USDC_MINT), str(TREASURY), amount_base_units, time.time()))
        conn.commit()
        
    print(f"INVOICE_ID={invoice_id}")
    print(f"INVOICE_STATUS=OPEN")
    print(f"INVOICE_AMOUNT_BASE_UNITS={amount_base_units}")
    print(f"INVOICE_PAYMENT_ADDRESS={TREASURY}")
    print(f"INVOICE_EXPECTED_MINT={USDC_MINT}")
    
    print("\nGATE 5 - READY")
    print(f"EXPECTED_MEMO={invoice_id}")
    print(f"AMOUNT_UI={amount}")
    print("READY_FOR_EXTERNAL_PAYMENT=YES")

if __name__ == "__main__":
    check()
