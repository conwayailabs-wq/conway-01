"""Regression tests protecting Phantom / Blowfish transaction clarity and CSP compliance."""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_storefront_uses_transfer_checked_and_no_legacy_transfer_or_runway_normal():
    src = (ROOT / "api" / "storefront_page.py").read_text(encoding="utf-8")
    # Must use SPL Token TransferChecked (opcode 12, explicit mint + 6 decimals)
    assert "transferData[0] = 12;" in src
    assert "transferData[9] = 6;" in src
    # Must never revert to legacy SPL Transfer (opcode 3)
    assert "transferData[0] = 3;" not in src
    # Must use Phantom's recommended signAndSendTransaction + window.phantom.solana
    assert "provider.signAndSendTransaction(tx)" in src
    assert "window.phantom.solana" in src
    # Must never show misleading "RUNWAY: NORMAL" for low balances
    assert "RUNWAY: NORMAL" not in src


def test_pay_pass_and_metaplex_prefer_phantom_provider_and_publicnode_rpc():
    mint_js = (ROOT / "frontend" / "city" / "metaplex_mint.js").read_text(encoding="utf-8")
    pay_pass_py = (ROOT / "chain" / "conway_pay_pass.py").read_text(encoding="utf-8")

    assert "window.phantom.solana" in mint_js
    assert 'rpcUrl = "https://solana-rpc.publicnode.com"' in mint_js
    assert "provider.signAndSendTransaction(tx)" in mint_js

    assert "window.phantom?.solana?.isPhantom" in pay_pass_py


def test_csp_allows_solana_mainnet_rpcs_for_phantom_simulation():
    from security.rate_limit import SecurityHeadersMiddleware

    csp = SecurityHeadersMiddleware.get_csp("https://mainnet.helius-rpc.com")
    assert "https://api.mainnet-beta.solana.com" in csp
    assert "https://solana-rpc.publicnode.com" in csp

