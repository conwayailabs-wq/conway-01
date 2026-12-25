"""Regression checks for digital city plot checkout rail selection and Memo display."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_plot_inspector_restricts_selector_to_verified_solana_usdc_and_shows_memo() -> None:
    js_path = REPO_ROOT / "frontend" / "city" / "ui_inspector.js"
    text = js_path.read_text(encoding="utf-8")

    assert '<option value="solana-usdc" selected>' in text
    for unverified_rail in ("conway-sol", "solana-sol", "bitcoin-lightning", "monero-xmr"):
        assert f'<option value="{unverified_rail}" disabled>' in text

    assert "Required Solana Memo:" in text
    assert "escapeHtml(data.memo || data.order_id)" in text


def test_plots_storefront_indicates_solana_usdc_settlement() -> None:
    html_path = REPO_ROOT / "frontend" / "city_plots_store.html"
    text = html_path.read_text(encoding="utf-8")

    assert "Settlement live in Solana USDC" in text
    assert "Solana USDC verified" in text

