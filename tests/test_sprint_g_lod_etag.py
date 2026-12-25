"""
tests/test_sprint_g_lod_etag.py
Sprint G — Telegram LOD auto-detect + wallet ETag delta-cache
All tests hermetic: no live server, no live DB, no imports from api/ that need SQLite.
"""
import ast
import pathlib
import re

REPO = pathlib.Path(__file__).parent.parent
RENDERER_JS = REPO / "frontend" / "city" / "renderer.js"
WALLET_JS = REPO / "frontend" / "city" / "wallet.js"


# ──────────────────────────────────────────────────────────────────────────────
# renderer.js — detectQualityProfile()
# ──────────────────────────────────────────────────────────────────────────────

class TestRendererQualityProfile:
    def _src(self):
        return RENDERER_JS.read_text(encoding="utf-8")

    def test_file_exists(self):
        assert RENDERER_JS.exists(), "renderer.js not found"

    def test_detect_quality_profile_exported(self):
        src = self._src()
        assert "export function detectQualityProfile" in src

    def test_telegram_webapp_detection_present(self):
        """Must reference window.Telegram.WebApp for Telegram-aware LOD."""
        src = self._src()
        assert "window.Telegram" in src and "WebApp" in src

    def test_istelegram_flag_in_return(self):
        """qualityProfile object must expose isTelegram flag."""
        src = self._src()
        assert "isTelegram" in src, "isTelegram flag must be part of detectQualityProfile return"

    def test_telegram_forces_low_graphics(self):
        """When isTelegram, lowGraphics must be true regardless of lowCores."""
        src = self._src()
        # The expression must include || isTelegram inside the lowGraphics Boolean(...)
        assert re.search(r"lowGraphics.*Boolean.*isTelegram|isTelegram.*lowGraphics", src), \
            "isTelegram must force lowGraphics=true"

    def test_telegram_included_in_ismobile(self):
        """isMobile must include isTelegram as a factor."""
        src = self._src()
        # Look for the isMobile assignment line containing isTelegram
        lines = src.splitlines()
        ismobile_line = next((l for l in lines if "isMobile" in l and "=" in l and "isTelegram" in l), None)
        assert ismobile_line is not None, "isMobile must include isTelegram"

    def test_platform_guard_excludes_unknown(self):
        """Must guard against Telegram.WebApp.platform === 'unknown' (old API stub)."""
        src = self._src()
        assert "unknown" in src, "Must filter out platform === 'unknown' to avoid false positives"


# ──────────────────────────────────────────────────────────────────────────────
# wallet.js — ETag / 304 delta cache
# ──────────────────────────────────────────────────────────────────────────────

class TestWalletETagDeltaCache:
    def _src(self):
        return WALLET_JS.read_text(encoding="utf-8")

    def test_file_exists(self):
        assert WALLET_JS.exists(), "wallet.js not found"

    def test_etag_state_variable_declared(self):
        """Must declare _cityStateETag variable for ETag caching."""
        src = self._src()
        assert "_cityStateETag" in src

    def test_city_state_last_variable_declared(self):
        """Must declare _cityStateLast to hold last parsed state for 304 reuse."""
        src = self._src()
        assert "_cityStateLast" in src

    def test_if_none_match_header_sent(self):
        """Must send If-None-Match header with the cached ETag."""
        src = self._src()
        assert "If-None-Match" in src

    def test_304_handled_without_re_parsing(self):
        """Must detect res.status === 304 and reuse _cityStateLast."""
        src = self._src()
        assert "res.status === 304" in src or "res.status==304" in src
        assert "_cityStateLast" in src

    def test_etag_stored_from_response(self):
        """Must extract ETag from response header and cache it."""
        src = self._src()
        assert 'res.headers.get("ETag")' in src or "res.headers.get('ETag')" in src

    def test_no_bare_fetch_city_state(self):
        """Must NOT have bare fetch('/api/city/state') without ETag headers."""
        src = self._src()
        # Allow fetch with headers object (ETag path), forbid the old bare call
        bare_fetch = re.findall(r'fetch\s*\(\s*["\']\/api\/city\/state["\'](?!\s*,)', src)
        assert len(bare_fetch) == 0, \
            f"Found bare fetch('/api/city/state') without headers: {bare_fetch}"

    def test_sprint_g_comment_in_jsdoc(self):
        """Sprint G should be noted in the file docblock."""
        src = self._src()
        assert "Sprint G" in src


# ──────────────────────────────────────────────────────────────────────────────
# Cross-check: existing features not broken
# ──────────────────────────────────────────────────────────────────────────────

class TestNoRegression:
    def test_renderer_still_exports_create_city_renderer(self):
        src = RENDERER_JS.read_text(encoding="utf-8")
        assert "export function createCityRenderer" in src

    def test_renderer_still_has_bloom_pass_guard(self):
        src = RENDERER_JS.read_text(encoding="utf-8")
        assert "UnrealBloomPass" in src

    def test_wallet_still_exports_create_read_only_wallet_controller(self):
        src = WALLET_JS.read_text(encoding="utf-8")
        assert "export function createReadOnlyWalletController" in src

    def test_wallet_still_supports_phantom(self):
        src = WALLET_JS.read_text(encoding="utf-8")
        assert "isPhantom" in src

    def test_wallet_still_supports_solflare(self):
        src = WALLET_JS.read_text(encoding="utf-8")
        assert "isSolflare" in src

    def test_wallet_still_supports_evm_fallback(self):
        src = WALLET_JS.read_text(encoding="utf-8")
        assert "eth_accounts" in src
