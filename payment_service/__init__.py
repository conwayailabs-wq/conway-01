"""
payment_service — Solana-native USDC payment & reconciliation for Conway.

READ-ONLY with respect to the blockchain.  This package NEVER:
  - signs transactions
  - sends transactions
  - calls request_airdrop
  - accesses private keys

It may write ONLY to the local SQLite database for bookkeeping.
"""
