"""Read-only on-chain token scanner for Agent Wallet (6xdr...ZqPt).

Consults Solana Mainnet RPC for:
1. Native SOL balance
2. Conway Token balance (5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump)
3. Other SPL / Token-2022 balances (USDC, etc.)
4. Instructions for Jupiter Lock (lock.jup.ag)
"""
import json
import urllib.request
import sys

WALLET = "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"
CONWAY_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
EXISTING_LOCK_ACCOUNT = "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR"
RPC_ENDPOINTS = [
    "https://api.mainnet-beta.solana.com",
    "https://rpc.ankr.com/solana",
    "https://solana-mainnet.rpc.extrnode.com"
]

def call_rpc(method, params):
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8")
    for url in RPC_ENDPOINTS:
        try:
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json", "User-Agent": "ConwayAgent/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if "result" in data:
                    return data["result"]
        except Exception:
            continue
    raise RuntimeError("Nao foi possivel conectar a nenhum RPC da Solana Mainnet.")

def main():
    print("=" * 70)
    print(" [CONWAY] Consulta On-Chain da Carteira do Agente")
    print(f" Carteira Alvo : {WALLET}")
    print(f" Token Oficial : $Conway-Sol ({CONWAY_MINT})")
    print("=" * 70)

    # 1. SOL Balance
    print("\n[1/3] Consultando saldo SOL...")
    try:
        res = call_rpc("getBalance", [WALLET])
        sol = res["value"] / 1_000_000_000.0
        print(f" -> Saldo SOL: {sol:.6f} SOL")
    except Exception as e:
        print(f" -> Erro ao ler SOL: {e}")

    # 2. SPL Tokens (Standard + Token-2022)
    print("\n[2/3] Consultando tokens SPL na carteira...")
    tokens = []
    for prog_name, prog_id in [("SPL Standard", "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"), ("Token-2022", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb")]:
        try:
            res = call_rpc("getTokenAccountsByOwner", [WALLET, {"programId": prog_id}, {"encoding": "jsonParsed"}])
            for item in res.get("value", []):
                info = item["account"]["data"]["parsed"]["info"]
                mint = info["mint"]
                amount = info["tokenAmount"]["uiAmount"]
                decimals = info["tokenAmount"]["decimals"]
                tokens.append({"mint": mint, "amount": amount, "decimals": decimals, "program": prog_name})
        except Exception as e:
            print(f" -> Aviso ({prog_name}): {e}")

    conway_token = None
    if tokens:
        print("\nTokens encontrados:")
        for t in tokens:
            tag = ""
            if t["mint"] == CONWAY_MINT:
                tag = " <=== [TOKEN OFICIAL $Conway-Sol]"
                conway_token = t
            elif t["mint"] == "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v":
                tag = " (USDC)"
            print(f" - Mint: {t['mint']}")
            print(f"   Saldo: {t['amount']} (Decimais: {t['decimals']}){tag}")
    else:
        print(" -> Nenhum token com saldo ativo encontrado nas contas padrão.")

    # 3. Existing Lock Status
    print("\n[3/3] Consultando status do Jupiter Lock anterior...")
    print(f" -> Conta Lock Anterior: {EXISTING_LOCK_ACCOUNT}")
    try:
        lock_res = call_rpc("getTokenAccountBalance", [EXISTING_LOCK_ACCOUNT])
        lock_amount = lock_res["value"]["uiAmountString"]
        print(f" -> Saldo atualmente bloqueado no Jupiter Lock: {lock_amount} $Conway-Sol")
    except Exception as e:
        print(f" -> Info Lock: Acesse https://solscan.io/account/{EXISTING_LOCK_ACCOUNT}")

    print("\n" + "=" * 70)
    print(" [JUPITER LOCK] Orientacoes para Bloqueio de Novos Tokens")
    print("=" * 70)
    if conway_token and conway_token["amount"] > 0:
        print(f" Quantidade nova na carteira pronta para bloquear: {conway_token['amount']} $Conway-Sol")
    print(f"\nLock registrado anteriormente no Storefront: 4.54M")
    print(f"Solscan do Lock: https://solscan.io/account/{EXISTING_LOCK_ACCOUNT}")
    print("\nPasso a passo para novo lock:")
    print("1. Abra https://lock.jup.ag (ou https://app.streamflow.finance)")
    print("2. Conecte a carteira que detem os tokens adicionais")
    print(f"3. Selecione o Token Mint: {CONWAY_MINT}")
    print("4. Crie o novo contrato de lock (ou adicione ao vesting)")
    print("5. Apos a transacao, guarde o novo endereço do Lock/Vesting para atualizarmos o Storefront!")
    print("=" * 70)

if __name__ == "__main__":
    main()

