"""
tests/test_holders_1m_distributor.py
====================================
Unit tests for the 1,000,000 $Conway-Sol real-holder Token-2022 distributor:
  1. Classifies live accounts accurately (excludes pools/locks off-curve PDAs, self wallets, dust).
  2. Enforces the strict 2,000,000 City Airdrop reserve guard.
  3. Verifies exact raw integer token conservation (zero rounding loss) + CSV manifest output.
  4. Verifies 12-recipient signed Token-2022 TransferChecked batch transaction encoding & size <= 1232 bytes.
"""
from __future__ import annotations

import csv
import io
import struct

import pytest
from solders.hash import Hash
from solders.keypair import Keypair

import scripts.distribute_1m_to_holders as d1m


def _make_parsed_ata(pubkey: str, owner: str, ui_amount: float) -> dict:
    return {
        "pubkey": pubkey,
        "account": {
            "data": {
                "parsed": {
                    "info": {
                        "owner": owner,
                        "tokenAmount": {"uiAmount": ui_amount},
                    }
                }
            }
        },
    }


def test_classify_holders_excludes_off_curve_pools_locks_self_and_dust():
    kp1 = Keypair()
    kp2 = Keypair()
    kp_dust = Keypair()

    # Known off-curve PDA from Mainnet query: BP5H7CWy... (Jupiter Lock #1) & 2eSRwnu4... (Liquidity Pool PDA)
    raw = [
        _make_parsed_ata("AtaPool1111111111111111111111111111111111111", "2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM", 327_199_295.74),
        _make_parsed_ata("AtaJupLock1111111111111111111111111111111111", "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR", 4_546_584.39),
        _make_parsed_ata(d1m.AGENT_SOURCE_ATA, d1m.AGENT_HOT_WALLET, 3_727_477.397047),
        _make_parsed_ata("AtaHuman111111111111111111111111111111111111", str(kp1.pubkey()), 12_500.0),
        _make_parsed_ata("AtaHuman222222222222222222222222222222222222", str(kp2.pubkey()), 420.5),
        _make_parsed_ata("AtaDust1111111111111111111111111111111111111", str(kp_dust.pubkey()), 0.45),
        _make_parsed_ata("AtaZero1111111111111111111111111111111111111", str(Keypair().pubkey()), 0.0),
    ]

    summary = d1m.classify_holders(raw, min_balance=1.0)
    assert len(summary["excluded_off_curve"]) == 2
    assert len(summary["excluded_self"]) == 1
    assert len(summary["excluded_dust"]) == 1
    assert summary["agent_live_balance"] == pytest.approx(3_727_477.397047)
    assert [h["owner_wallet"] for h in summary["eligible_humans"]] == [str(kp1.pubkey()), str(kp2.pubkey())]


def test_reserve_guard_protects_2m_airdrop_pool():
    rem = d1m.assert_reserve_invariant(3_727_477.397047, 1_000_000.0, 2_000_000.0)
    assert rem == pytest.approx(2_727_477.397047)

    with pytest.raises(ValueError, match="Reserve invariant violated"):
        d1m.assert_reserve_invariant(3_727_477.397047, 2_000_000.0, 2_000_000.0)


def test_exact_1m_raw_unit_conservation_and_csv_manifest(tmp_path):
    holders = [
        {
            "owner_wallet": str(Keypair().pubkey()),
            "token_ata": str(Keypair().pubkey()),
            "balance_conway": float(1000 - i),
        }
        for i in range(254)
    ]
    allocs = d1m.compute_equal_distribution_raw_units(holders, total_tokens=1_000_000.0, decimals=6)
    assert len(allocs) == 254
    assert sum(a["reward_raw_units"] for a in allocs) == 1_000_000_000_000
    assert allocs[0]["reward_conway"] == pytest.approx(3937.007875, abs=1e-6)
    assert allocs[-1]["reward_conway"] == pytest.approx(3937.007874, abs=1e-6)

    out_csv = d1m.write_manifest_csv(tmp_path / "manifest.csv", allocs, batch_size=12)
    rows = list(csv.reader(io.StringIO(out_csv.read_text(encoding="utf-8-sig"))))
    assert len(rows) == 255  # header + 254 holders
    assert rows[1][1] == "1"  # Batch 1
    assert rows[-1][1] == "22"  # ceil(254 / 12) = Batch 22


def test_token2022_transfer_checked_batch_tx_size_and_encoding():
    payer = Keypair()
    source_ata = str(Keypair().pubkey())
    chunk = [
        {"token_ata": str(Keypair().pubkey()), "reward_raw_units": 3_937_007_874}
        for _ in range(12)
    ]
    bh = Hash.default()
    tx = d1m.build_batch_transaction(
        payer_keypair=payer,
        recent_blockhash=bh,
        source_ata=source_ata,
        mint=d1m.CONWAY_SOL_MINT,
        recipients_chunk=chunk,
    )
    tx_bytes = bytes(tx)
    assert len(tx_bytes) <= 1232

    # 2 ComputeBudget instructions + 12 TransferChecked instructions = 14 instructions
    ixs = tx.message.instructions
    assert len(ixs) == 14
    first_transfer = ixs[2]
    assert str(tx.message.account_keys[first_transfer.program_id_index]) == d1m.TOKEN_2022_PROGRAM_ID
    opcode, raw_amt, dec = struct.unpack("<BQB", bytes(first_transfer.data))
    assert opcode == 12
    assert raw_amt == 3_937_007_874
    assert dec == 6

