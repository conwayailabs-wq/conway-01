#!/usr/bin/env python3
"""
scripts/seed_blacklist.py
Semeia a blacklist permanente com tokens que ja causaram perdas confirmadas.
Execute UMA VEZ apos o servidor estar UP:
    python scripts/seed_blacklist.py
"""
import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from economic_core.trade_memory import record_permanent_blacklist

# Lista de mints que o agente ja sabe que perdeu dinheiro ou que sao conhecidos
# como armadilha. Adicione novos mints aqui conforme identificados.
KNOWN_LOSERS = [
    # Token Scan — o agente ja perdeu dinheiro aqui. NUNCA MAIS.
    # Adicione o mint address real do "Token Scan" quando identificado.
    # Por enquanto bana pelo nome no reason para alertar o sistema.
    {
        "mint": "PLACEHOLDER_TOKEN_SCAN_MINT",
        "reason": "confirmed_loss:Token_Scan_multiple_failed_buys",
        "loss_usd": 0.50,
    },
    # Adicione outros tokens problematicos aqui conforme descobertos
]

if __name__ == "__main__":
    print("Semeando blacklist permanente...")
    for entry in KNOWN_LOSERS:
        mint = entry["mint"]
        if "PLACEHOLDER" in mint:
            print(f"  [SKIP] {mint} — substitua pelo mint address real")
            continue
        ok = record_permanent_blacklist(
            mint=mint,
            reason=entry["reason"],
            loss_usd=entry.get("loss_usd", 0.0),
        )
        if ok:
            print(f"  [BLACKLISTED] {mint[:20]}... | {entry['reason']}")
        else:
            print(f"  [FALHOU] {mint}")
    print("Feito. O agente nunca mais tentara negociar estes tokens.")
