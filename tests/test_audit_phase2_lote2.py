"""Security audit Phase 2 (Lote 2) regression & reproduction test suite."""

from __future__ import annotations

import ast
from collections import OrderedDict
from pathlib import Path
import sqlite3
import time

import pytest


def test_a02_ffi_rejects_short_query_and_invalid_dims():
    import agent_core.simd_accel as sa

    with pytest.raises(ValueError, match="dim must be > 0"):
        sa.fast_batch_vector_search(b"\x01\x02", b"\x01" * 16, dim=0)

    with pytest.raises(ValueError, match="Query length mismatch"):
        sa.fast_batch_vector_search(b"\x01\x02", b"\x01" * 16, dim=8)

    with pytest.raises(ValueError, match="multiple of dim"):
        sa.fast_batch_vector_search(b"\x01" * 8, b"\x01" * 10, dim=8)

    assert sa.fast_dot_product(b"", b"") == 0
    assert sa.fast_nn_128_inference(b"", list(range(128)), b"") == list(range(128))


def test_a02_avx512_vnni_source_uses_row_major_and_rust_has_tests():
    lib_rs = (Path(__file__).resolve().parents[1] / "native" / "conway_simd_accel" / "src" / "lib.rs").read_text(
        encoding="utf-8"
    )
    assert "#[cfg(test)]" in lib_rs
    assert "while g < dim / 4" not in lib_rs


def test_a06_vps_deploy_scripts_do_not_install_crash_looping_conway_agent():
    root = Path(__file__).resolve().parents[1]
    for rel in ("scripts/deploy_vps_ubuntu_24x7.sh", "scripts/vps_weaselcloud_setup.sh"):
        src = (root / rel).read_text(encoding="utf-8")
        assert "-m agent_core.production_runner" not in src
        assert "enable conway-web conway-gateway conway-agent" not in src
        assert "disable --now conway-agent" in src
        assert "rm -f /etc/systemd/system/conway-agent.service" in src


def test_m01_pq_passport_docstrings_are_honest():
    import security.pq_passport as pq

    root = Path(__file__).resolve().parents[1]
    src = (root / "security" / "pq_passport.py").read_text(encoding="utf-8")
    assert "lattice matrix expansion" not in src
    assert "NIST FIPS 204 ML-DSA-65 compliant keypair" not in src
    for fn in (pq.generate_mldsa65_keypair, pq.sign_mldsa65, pq.verify_mldsa65):
        doc = (fn.__doc__ or "").lower()
        assert "ed25519" in doc
        assert "envelope" in doc


def test_m02_in_memory_caches_are_bounded(tmp_path, monkeypatch):
    import agent_core.community_bot as cb
    import agent_core.notifier as nt
    import database
    import economic_core.jupiter_preflight as jp
    import payment_service.x402_exact as xe
    import skills.memecoins.real_risk as rr

    # 1. x402_exact._SETTLED
    dbp = str(tmp_path / "m02_x402.db")
    monkeypatch.setattr(database, "get_db", lambda: sqlite3.connect(dbp))
    monkeypatch.setattr(xe, "_SETTLED_MAX_ENTRIES", 5)
    xe._SETTLED.clear()
    for i in range(15):
        xe._settled_put(f"k_{i}", f"sig_{i}")
    assert len(xe._SETTLED) <= 5

    # 2. community_bot._USER_COMMAND_COOLDOWNS
    monkeypatch.setattr(cb, "_MAX_USER_STATE_ENTRIES", 5)
    cb._USER_COMMAND_COOLDOWNS.clear()
    for uid in range(100, 115):
        cb.is_user_rate_limited(uid)
    assert len(cb._USER_COMMAND_COOLDOWNS) <= 5

    # 3. jupiter_preflight._route_cache
    monkeypatch.setattr(jp, "_ROUTE_CACHE_MAX_ENTRIES", 5)
    jp._route_cache.clear()
    for i in range(15):
        jp._cache_bad_route(f"MintBad{i}")
    assert len(jp._route_cache) <= 5

    # 4. real_risk._MINT_FACTS_CACHE
    monkeypatch.setattr(rr, "_MINT_FACTS_MAX_ENTRIES", 5)
    rr._MINT_FACTS_CACHE.clear()
    for i in range(15):
        rr._store_mint_facts(f"MintFact{i}", {"ok": True, "supply": i}, time.time())
    assert len(rr._MINT_FACTS_CACHE) <= 5

    # 5. notifier._NOTIFICATION_COOLDOWNS
    monkeypatch.setattr(nt, "_NOTIFICATION_COOLDOWNS_MAX_ENTRIES", 5)
    nt._NOTIFICATION_COOLDOWNS.clear()
    for i in range(15):
        nt._is_rate_limited(f"cat_{i}", cooldown_s=60.0)
    assert len(nt._NOTIFICATION_COOLDOWNS) <= 5


def test_m04_zero_silent_except_pass_in_core_modules():
    root = Path(__file__).resolve().parents[1]
    findings = []
    for folder in ("api", "economic_core", "payment_service", "security", "finance", "miner_onboarding"):
        base = root / folder
        if not base.exists():
            continue
        for py in sorted(base.rglob("*.py")):
            tree = ast.parse(py.read_text(encoding="utf-8", errors="ignore"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ExceptHandler):
                    if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                        findings.append(f"{py.relative_to(root)}:{node.lineno}")
    assert findings == [], f"Found silent except:pass blocks: {findings}"

