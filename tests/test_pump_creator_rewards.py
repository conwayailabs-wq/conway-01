"""Tests for autonomous Pump.fun / PumpSwap Creator Rewards watcher, claimer, vault 30/70 split, and /api/facts."""
from __future__ import annotations

import pytest

from api import routes_facts
from database import init_db
from economic_core import institutional_liquidity_sync as ils
from economic_core import pump_creator_rewards as pcr


@pytest.fixture()
def rewards_env(tmp_path, monkeypatch):
    db_file = tmp_path / "creator_rewards_test.db"
    monkeypatch.setenv("CONWAY_DB_PATH", str(db_file))
    monkeypatch.setenv("TEST_ENV", "true")
    monkeypatch.setattr(ils.config, "CARTORIO_WALLET", "8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG")
    monkeypatch.setattr(ils.config, "X402_RECEIVER_WALLET", "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    monkeypatch.setattr(ils.config, "CARTORIO_VAULT_LIQUIDITY_RATIO", 0.30)
    monkeypatch.setattr(pcr.config, "MAINNET_SIGNER_PUBKEY", "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    monkeypatch.setattr(pcr, "_WATCH_CACHE", {"ts": 0.0, "data": None})
    init_db()
    return db_file


def test_01_pda_derivation_and_collect_instruction_layout():
    addrs = pcr.derive_creator_vault_addresses()
    assert addrs["coin_creator"] == "9kTvQtoqd2DyG5QNSNya54GLM1vZimNTtFR372PEnBQb"
    assert addrs["pumpfun_creator_vault_pda"] == "J5PsAybuQK5FT2UYFtgJeiy6xdz8bvh5ieXFD6YUpUh9"
    assert addrs["pumpswap_vault_ata"] == "HWbsQsdCao7tGWk1Ftuo3WwpxFPz2oSXqnic8HhZzgr"

    ixs = pcr.build_fee_sharing_claim_instructions()
    assert len(ixs) == 2
    assert len(ixs[0].accounts) == 10  # TransferCreatorFeesToPump
    assert len(ixs[1].accounts) == 9   # DistributeCreatorFees
    assert str(ixs[1].accounts[-1].pubkey) == "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt"


def test_02_watcher_threshold_alert_on_failure_and_honest_status(rewards_env, monkeypatch):
    alerts = []
    monkeypatch.setattr(pcr, "_emit_creator_rewards_alert", lambda s, d, level="INFO": alerts.append((level, s)))
    monkeypatch.setattr(
        pcr,
        "inspect_pump_creator_rewards",
        lambda use_cache=False: {
            "pumpswap_claimable_wsol": 0.054396514,
            "pumpfun_claimable_sol": 0.000329601,
            "total_claimable_sol": 0.054726115,
            "pumpswap_vault_ata": "HWbsQsdCao7tGWk1Ftuo3WwpxFPz2oSXqnic8HhZzgr",
            "ready_to_claim": True,
        },
    )

    # Mock remote signer policy denial -> fails closed, alerts operator, status stays WATCHING_AWAITING_FIRST_AUTO_CLAIM
    monkeypatch.setattr(pcr, "_resolve_gas_only_keypair_path", lambda: None)
    monkeypatch.setattr(
        pcr,
        "_default_remote_sign_and_broadcast",
        lambda ixs, payer: (_ for _ in ()).throw(RuntimeError("Remote signer HTTP error 403: program_not_allowed")),
    )
    monkeypatch.setattr(pcr.config, "ALLOW_ONCHAIN_BROADCAST", False)
    blocked = pcr.run_autonomous_creator_rewards_check_and_claim()
    assert blocked["reason"] == "broadcast_blocked_by_flag"
    monkeypatch.setattr(pcr.config, "SIMULATION_MODE", False)
    monkeypatch.setattr(pcr.config, "ALLOW_ONCHAIN_BROADCAST", True)
    res = pcr.run_autonomous_creator_rewards_check_and_claim()
    assert res["claimed"] is False
    assert "program_not_allowed" in res["reason"]
    assert len(alerts) == 1
    assert alerts[0][0] == "ERROR"

    snap = pcr.get_creator_rewards_facts_snapshot(include_live_watch=False)
    assert snap["status"] == "WATCHING_AWAITING_FIRST_AUTO_CLAIM"
    assert snap["confirmed_claims_count"] == 0
    assert snap["separated_from_client_revenue"] is True


def test_03_confirmed_claim_splits_30_70_in_vault_alerts_and_updates_facts(rewards_env, monkeypatch):
    alerts = []
    monkeypatch.setattr(pcr, "_emit_creator_rewards_alert", lambda s, d, level="INFO": alerts.append((level, s)))
    monkeypatch.setattr(ils, "_emit_vault_movement_alert", lambda s, d: True)
    monkeypatch.setattr(ils, "_live_vault_balances", lambda w: {"sol_balance": 0.0, "usdc_balance": 0.0, "conway_sol_balance": 0.0, "source": "mock", "checked_at_utc": "2026-12-14T02:55:00Z"})
    monkeypatch.setattr(
        pcr,
        "inspect_pump_creator_rewards",
        lambda use_cache=False: {
            "pumpswap_claimable_wsol": 0.054396514,
            "pumpfun_claimable_sol": 0.000329601,
            "total_claimable_sol": 0.054726115,
            "pumpswap_vault_ata": "HWbsQsdCao7tGWk1Ftuo3WwpxFPz2oSXqnic8HhZzgr",
            "ready_to_claim": True,
        },
    )

    res = pcr.run_autonomous_creator_rewards_check_and_claim(
        signer_fn=lambda ix, payer: b"signed_tx_bytes",
        broadcast_fn=lambda tx: "5AutoClaimSigSolanaPumpSwap111111111111111111111111",
        sol_usd_price=100.0,
    )
    assert res["claimed"] is True
    assert res["amount_sol"] == 0.054726115
    assert round(res["amount_usd_est"], 4) == 5.4726
    assert res["vault_split"]["recorded"] is True
    assert round(res["vault_split"]["liquidity_share_usd"], 4) == round(5.4726115 * 0.30, 4)
    assert round(res["vault_split"]["operational_share_usd"], 4) == round(5.4726115 * 0.70, 4)
    assert len(alerts) == 1 and alerts[0][0] == "INFO"

    # /api/facts exposes creator_rewards strictly separated from revenue_x402
    facts = routes_facts.build_verified_facts()
    cr = facts["creator_rewards"]
    assert cr["status"] == "LIVE_AUTONOMOUS"
    assert cr["separated_from_client_revenue"] is True
    assert cr["confirmed_claims_count"] == 1
    assert cr["claims"][0]["tx_signature"] == "5AutoClaimSigSolanaPumpSwap111111111111111111111111"
    assert float(facts["revenue_x402"].get("delivered_revenue_usd") or 0.0) == 0.0  # strictly separated!


def test_04_gas_only_payer_strict_instruction_and_path_guards(tmp_path, monkeypatch):
    from solders.instruction import AccountMeta, Instruction
    from solders.pubkey import Pubkey

    # 1) Valid permissionless instructions pass guard
    ixs = pcr.build_fee_sharing_claim_instructions()
    pcr._assert_permissionless_claim_instructions_only(ixs)

    # 2) Any non-PumpSwap/Pump.fun instruction (e.g. System transfer) is hard-denied
    bad_ix = Instruction(Pubkey.from_string(pcr.SYSTEM_PROGRAM_ID), b"\x02\x00\x00\x00", [])
    with pytest.raises(RuntimeError, match="gas_payer_instruction_denied"):
        pcr._assert_permissionless_claim_instructions_only([bad_ix, ixs[1]])

    # 3) Any instruction requiring a signer account is hard-denied
    tampered = Instruction(
        ixs[0].program_id,
        bytes(ixs[0].data),
        [AccountMeta(Pubkey.from_string(pcr.AGENT_SHAREHOLDER_WALLET), is_signer=True, is_writable=True)],
    )
    with pytest.raises(RuntimeError, match="unexpected_signer_account"):
        pcr._assert_permissionless_claim_instructions_only([tampered, ixs[1]])

    # 4) Keypair path inside repo or .secrets is rejected (returns None)
    repo_file = pcr.__file__
    monkeypatch.setenv("CONWAY_CREATOR_CLAIM_GAS_KEYPAIR_FILE", repo_file)
    assert pcr._resolve_gas_only_keypair_path() is None

    # 5) External temp file outside repo is accepted
    ext_kp = tmp_path / "pump_claim_gas_payer.json"
    ext_kp.write_text("[]", encoding="utf-8")
    monkeypatch.setenv("CONWAY_CREATOR_CLAIM_GAS_KEYPAIR_FILE", str(ext_kp))
    assert pcr._resolve_gas_only_keypair_path() == str(ext_kp.resolve())


