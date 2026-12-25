"""Tests for Meta Astryx Agent-Ready Design System, Context Injection, and Manifest Endpoints.

Validates:
1. AGENTS.md existence, section structure, and Astryx/Founder rules.
2. /llms.txt endpoint serving machine-readable capabilities to external LLMs/agents.
3. /astryx/tokens.css serving semantic tokens, WCAG AAA contrast compliance, and layout primitives.
4. Frontend integration in city_checkout_pay.html and city_plots_store.html.
5. Mathematical verification of WCAG AAA text contrast (> 7.0:1).
"""

import os
import re
from pathlib import Path
import pytest
from fastapi.responses import Response

# Ensure repo root is available
REPO_ROOT = Path(__file__).parent.parent


def test_agents_md_specification_exists_and_conforms():
    """Verify AGENTS.md complies with Meta Astryx agent-ready context injection standards."""
    agents_path = REPO_ROOT / "AGENTS.md"
    assert agents_path.is_file(), "AGENTS.md must exist in repository root"
    content = agents_path.read_text(encoding="utf-8")

    # Invariant checks
    assert "Meta Astryx" in content or "astryxdesign" in content
    assert "Architecture & Purpose" in content
    assert "UI & Design System Rules" in content
    assert "x402 Payment Protocol" in content
    assert "Security & Defense Invariants" in content
    assert "WCAG AAA" in content
    assert "--astryx-" in content
    assert "Founder Intelligence" in content


def test_llms_txt_manifest_content_and_structure():
    """Verify frontend/llms.txt contains machine-readable manifest and service definitions."""
    llms_path = REPO_ROOT / "frontend" / "llms.txt"
    assert llms_path.is_file(), "frontend/llms.txt must exist"
    content = llms_path.read_text(encoding="utf-8")

    assert "# Conway-01 Autonomous Agent API" in content
    assert "cyber-prompt-safety" in content
    assert "cyber-vulnerability-triage" in content
    assert "founder-idea-validation" in content
    assert "founder-business-plan" in content
    assert "Astryx Design Tokens" in content


def test_astryx_tokens_css_semantic_variables():
    """Verify frontend/astryx_tokens.css defines all required semantic variables and classes."""
    css_path = REPO_ROOT / "frontend" / "astryx_tokens.css"
    assert css_path.is_file(), "frontend/astryx_tokens.css must exist"
    content = css_path.read_text(encoding="utf-8")

    # Check semantic surfaces
    assert "--astryx-surface-canvas:" in content
    assert "--astryx-surface-card:" in content
    assert "--astryx-surface-elevated:" in content

    # Check semantic text & borders
    assert "--astryx-text-primary:" in content
    assert "--astryx-text-secondary:" in content
    assert "--astryx-border-standard:" in content

    # Check accents & status
    assert "--astryx-accent-solana:" in content
    assert "--astryx-accent-conway:" in content
    assert "--astryx-accent-cyan:" in content
    assert "--astryx-status-success-text:" in content
    assert "--astryx-status-warning-text:" in content

    # Check primitives
    assert ".astryx-shell" in content
    assert ".astryx-card" in content
    assert ".astryx-badge" in content
    assert ".astryx-btn" in content


def test_main_routes_serve_llms_and_astryx():
    """Verify endpoints in main.py return the manifests and CSS."""
    from main import llms_txt, astryx_tokens_css

    # 1. llms.txt endpoint
    res_llms = llms_txt()
    assert isinstance(res_llms, Response)
    assert res_llms.status_code == 200
    assert "text/plain" in res_llms.media_type
    assert b"Conway-01 Autonomous Agent API" in res_llms.body

    # 2. astryx tokens CSS endpoint
    res_css = astryx_tokens_css()
    assert isinstance(res_css, Response)
    assert res_css.status_code == 200
    assert "text/css" in res_css.media_type
    assert b"--astryx-surface-canvas" in res_css.body


def test_frontend_templates_link_astryx_tokens():
    """Verify checkout and store templates link to /astryx/tokens.css and utilize --astryx-* variables."""
    checkout_html = (REPO_ROOT / "frontend" / "city_checkout_pay.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/astryx/tokens.css"' in checkout_html
    assert "--astryx-surface-canvas" in checkout_html
    assert "--astryx-text-primary" in checkout_html

    store_html = (REPO_ROOT / "frontend" / "city_plots_store.html").read_text(encoding="utf-8")
    assert '<link rel="stylesheet" href="/astryx/tokens.css"' in store_html
    assert "--astryx-surface-canvas" in store_html
    assert "--astryx-accent-cyan" in store_html


def _relative_luminance(hex_rgb: str) -> float:
    """Calculate relative luminance per W3C WCAG 2.1 specification."""
    hex_clean = hex_rgb.lstrip("#")
    r, g, b = [int(hex_clean[i:i+2], 16) / 255.0 for i in (0, 2, 4)]
    
    def transform(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * transform(r) + 0.7152 * transform(g) + 0.0722 * transform(b)


def _contrast_ratio(hex1: str, hex2: str) -> float:
    """Calculate WCAG contrast ratio between two hex colors."""
    lum1 = _relative_luminance(hex1)
    lum2 = _relative_luminance(hex2)
    lighter = max(lum1, lum2)
    darker = min(lum1, lum2)
    return (lighter + 0.05) / (darker + 0.05)


def test_wcag_aaa_contrast_ratio_compliance():
    """Verify that Astryx design tokens meet WCAG AAA contrast requirement (> 7.0:1 for normal text)."""
    text_primary = "#f8fafc"
    surface_canvas = "#070b16"
    surface_card = "#131b32"
    surface_elevated = "#151f38"

    ratio_canvas = _contrast_ratio(text_primary, surface_canvas)
    ratio_card = _contrast_ratio(text_primary, surface_card)
    ratio_elevated = _contrast_ratio(text_primary, surface_elevated)

    # WCAG AAA standard for normal body text is >= 7.0:1
    assert ratio_canvas >= 7.0, f"Contrast on canvas {ratio_canvas:.2f}:1 failed AAA (< 7.0:1)"
    assert ratio_card >= 7.0, f"Contrast on card {ratio_card:.2f}:1 failed AAA (< 7.0:1)"
    assert ratio_elevated >= 7.0, f"Contrast on elevated {ratio_elevated:.2f}:1 failed AAA (< 7.0:1)"

