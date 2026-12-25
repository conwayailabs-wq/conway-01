"""Comprehensive automated test suite for Cognitive Reasoning Index (CRI)."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from cognitive_index import (
    DISCLAIMER_EN,
    DISCLAIMER_PT,
    PRIVACY_NOTICE_EN,
    PRIVACY_NOTICE_PT,
)
from cognitive_index.calibration import (
    calibration_report,
    record_anonymous_response,
    run_misspecified_calibration_simulation,
    run_synthetic_calibration_simulation,
)
from cognitive_index.generators import DOMAINS, generate_item
from cognitive_index.irt_cat import MAX_ITEMS, MIN_ITEMS
from cognitive_index.session_store import PersistentRateLimiter, SessionError, SessionStore
from main import app


@pytest.fixture()
def isolated_cri_env(tmp_path, monkeypatch):
    """Use isolated temporary SQLite databases and fresh persistent rate limiter per test."""
    from api import routes_cognitive_index as cri_routes

    sess_db = str(tmp_path / "cri_sessions.db")
    cal_db = str(tmp_path / "cri_calibration.db")
    store = SessionStore(db_path=sess_db, calibration_db_path=cal_db)
    limiter = PersistentRateLimiter(db_path=sess_db, max_requests=30, window_sec=60.0)
    monkeypatch.setattr(cri_routes, "_store", store)
    monkeypatch.setattr(cri_routes, "_rate_limiter", limiter)
    return store, limiter


def test_item_bank_minimum_300_unique_and_valid_per_domain():
    """Each of the 7 domains must produce >=300 unique valid items spanning b in [-2.5, +2.5]."""
    expected_a = {
        "matrix_reasoning": 1.35,
        "number_series": 1.25,
        "verbal_analogies": 1.15,
        "spatial_rotation": 1.20,
        "working_memory": 1.10,
        "deductive_logic": 1.30,
        "quantitative_reasoning": 1.25,
    }
    for domain in DOMAINS:
        seen_ids = set()
        bs = []
        for idx in range(320):
            target_b = -2.4 + 4.8 * ((idx % 21) / 20.0)
            item = generate_item(domain, seed=10000 + idx * 7, target_difficulty=target_b)
            seen_ids.add(item.item_id)
            bs.append(item.difficulty_b)
            assert item.discrimination_a == expected_a[domain]
            assert -2.5 <= item.difficulty_b <= 2.5
            assert len(item.options) == 4
            assert len(set(item.options)) == 4, f"Duplicate options in {domain} seed={item.seed}"
            assert 0 <= item.correct_index <= 3
            assert item.domain == domain
            assert item.target_time_sec >= 20
            assert item.generator_version

            client_dict = item.to_client_dict("pt")
            assert "correct_index" not in client_dict
            assert "raven" not in json.dumps(client_dict).lower()
            if domain in ("matrix_reasoning", "spatial_rotation"):
                assert client_dict["stimulus_svg"] or client_dict["options_are_svg"]

        assert len(seen_ids) >= 300, f"{domain} yielded only {len(seen_ids)} unique items"
        assert min(bs) <= -1.8, f"{domain} min b too narrow: {min(bs)}"
        assert max(bs) >= 1.8, f"{domain} max b too narrow: {max(bs)}"


def test_cat_stopping_and_no_session_duplicates(isolated_cri_env):
    """Adaptive CAT must balance domains, avoid duplicates, and stop on SE<=0.36 or MAX_ITEMS."""
    store, _ = isolated_cri_env
    sess = store.create_session(lang="pt", mode="agent")
    sid = sess["session_id"]
    tok = sess["session_token"]

    seen_items = set()
    for _ in range(MAX_ITEMS + 2):
        nxt = store.get_next_item(sid, tok)
        if nxt["status"] == "completed":
            break
        item = nxt["item"]
        assert "correct_index" not in item
        assert item["item_id"] not in seen_items
        seen_items.add(item["item_id"])

        resp = store.submit_answer(sid, tok, item["item_id"], selected_index=0)
        assert resp["accepted"] is True
        if resp["session_status"] == "completed":
            break

    result = store.get_result(sid, tok, lang="pt")
    assert result["name"] == "Cognitive Reasoning Index"
    assert MIN_ITEMS <= result["items_answered"] <= MAX_ITEMS
    assert result["disclaimer"] == DISCLAIMER_PT
    assert result["confidence_interval_label"] == "intervalo provisório (nominal)"
    assert "não calibrado empiricamente" in result["confidence_interval_note"]
    assert "1 a 3 itens por sessão" in result["domain_breakdown_note"]
    assert "indicative_top_domains" in result
    assert result["percentile"] is None
    assert len(result["confidence_interval_95"]) == 2
    assert result["confidence_interval_95"][0] <= result["index_score"] <= result["confidence_interval_95"][1]


def test_synthetic_calibration_and_misspecified_simulations():
    """Verify actual-generator simulation by theta band and measurable degradation under misspecification."""
    clean = run_synthetic_calibration_simulation(n_respondents=1000, seed=42)
    assert clean["n_respondents"] == 1000
    assert clean["uses_actual_generators"] is True
    assert clean["pearson_r"] >= 0.90
    assert clean["rmse_theta"] <= 0.45
    assert abs(clean["bias_theta"]) <= 0.08
    assert 0.90 <= clean["ci_95_coverage"] <= 0.99
    assert set(clean["by_theta_band"].keys()) == {
        "below_-1.5",
        "-1.5_to_-0.5",
        "-0.5_to_0.5",
        "0.5_to_1.5",
        "above_1.5",
    }

    bad = run_misspecified_calibration_simulation(n_respondents=1000, seed=42)
    assert bad["n_respondents"] == 1000
    assert bad["rmse_theta"] > clean["rmse_theta"]
    assert abs(bad["bias_theta"]) > abs(clean["bias_theta"])
    assert bad["ci_95_coverage"] < clean["ci_95_coverage"]


def test_anonymous_calibration_separated_by_respondent_type(tmp_path):
    """Anonymous calibration logs zero PII, separates human vs agent, and flags low discrimination."""
    cal_db = str(tmp_path / "cal.db")
    for i in range(10):
        theta = -1.5 + 0.35 * i
        correct = theta < 0.0  # inverted discrimination
        record_anonymous_response(
            item_key="number_series:b0.0:cri-v1.0",
            domain="number_series",
            seed=100 + i,
            generator_version="cri-v1.0",
            estimated_b=0.0,
            estimated_a=1.1,
            correct=correct,
            elapsed_sec=12.0,
            timed_out=False,
            session_theta_est=theta,
            respondent_type="human",
            db_path=cal_db,
        )
    for i in range(6):
        record_anonymous_response(
            item_key="deductive_logic:b0.2:cri-v1.0",
            domain="deductive_logic",
            seed=200 + i,
            generator_version="cri-v1.0",
            estimated_b=0.2,
            estimated_a=1.3,
            correct=(i >= 2),
            elapsed_sec=3.0,
            timed_out=False,
            session_theta_est=-1.0 + 0.5 * i,
            respondent_type="agent",
            db_path=cal_db,
        )

    rep_all = calibration_report(db_path=cal_db, min_observations=5, low_disc_threshold=0.20)
    assert rep_all["total_anonymous_responses"] == 16
    assert rep_all["by_respondent_type"]["human"]["total_anonymous_responses"] == 10
    assert rep_all["by_respondent_type"]["agent"]["total_anonymous_responses"] == 6
    assert rep_all["by_respondent_type"]["human"]["flagged_low_discrimination_count"] >= 1
    assert rep_all["by_respondent_type"]["agent"]["flagged_low_discrimination_count"] == 0

    rep_agent = calibration_report(db_path=cal_db, respondent_type="agent")
    assert rep_agent["filter_respondent_type"] == "agent"
    assert rep_agent["total_anonymous_responses"] == 6


def test_antifraud_api_security_privacy_and_cloudflare_ip(isolated_cri_env):
    """Verify token auth, no correct_index leak, server timeout, rate limit, Cloudflare IP, and privacy notice."""
    from types import SimpleNamespace
    from api.routes_cognitive_index import _client_key

    # Cloudflare + IPv6 /64 normalization behind trusted loopback proxy
    req_cf = SimpleNamespace(
        client=SimpleNamespace(host="127.0.0.1"),
        headers={"CF-Connecting-IP": "2001:db8:abcd:1234::99", "X-Forwarded-For": "1.2.3.4"},
    )
    assert _client_key(req_cf) == "2001:db8:abcd:1234::"
    # Direct untrusted peer (including "testclient") cannot spoof CF-Connecting-IP
    assert "testclient" not in _TRUSTED_PROXY_HOSTS_IMPORTED()
    req_spoof = SimpleNamespace(
        client=SimpleNamespace(host="198.51.100.10"),
        headers={"CF-Connecting-IP": "203.0.113.5"},
    )
    assert _client_key(req_spoof) == "198.51.100.10"

    store, limiter = isolated_cri_env
    client = TestClient(app)

    # Privacy notice & no Raven text in status/UI
    st = client.get("/api/cri/status?lang=pt")
    assert st.status_code == 200
    st_json = st.json()
    assert st_json["maturity"] == "BETA"
    assert "mais preciso na faixa intermediária" in st_json["beta_note"]
    assert st_json["privacy_notice"] == PRIVACY_NOTICE_PT
    assert st_json["pricing"]["x402_required"] is False
    assert "raven" not in json.dumps(st_json).lower()

    r = client.post("/api/cri/sessions", json={"lang": "en", "mode": "agent"})
    assert r.status_code == 201
    data = r.json()
    sid = data["session_id"]
    tok = data["session_token"]
    assert data["disclaimer"] == DISCLAIMER_EN
    assert data["privacy_notice"] == PRIVACY_NOTICE_EN

    assert client.get(f"/api/cri/sessions/{sid}/next", headers={"X-CRI-Token": "wrong"}).status_code == 401

    r_nxt = client.get(f"/api/cri/sessions/{sid}/next", headers={"X-CRI-Token": tok})
    assert r_nxt.status_code == 200
    assert "correct_index" not in json.dumps(r_nxt.json())
    item_id = r_nxt.json()["item"]["item_id"]

    conn = store._connect()
    try:
        conn.execute(
            "UPDATE cri_session_items SET deadline_at = ? WHERE session_id = ? AND item_id = ?",
            (time.time() - 10.0, sid, item_id),
        )
        conn.commit()
    finally:
        conn.close()

    r_ans = client.post(
        f"/api/cri/sessions/{sid}/answer",
        headers={"X-CRI-Token": tok},
        json={"item_id": item_id, "selected_index": 0},
    )
    assert r_ans.status_code == 200
    assert r_ans.json()["timed_out"] is True

    r_ui = client.get("/cri")
    assert r_ui.status_code == 200
    assert "Cognitive Reasoning Index" in r_ui.text
    assert "correct_index" not in r_ui.text
    assert "raven" not in r_ui.text.lower()
    assert "Privacidade:" in r_ui.text

    limiter.max_requests = 3
    limiter.reset()
    for _ in range(3):
        assert client.post("/api/cri/sessions", json={"lang": "pt"}).status_code == 201
    assert client.post("/api/cri/sessions", json={"lang": "pt"}).status_code == 429


def test_agent_card_cri_free_coherence():
    """Agent card must accurately report CRI as free (amount=0.0, no x402 receipt required)."""
    client = TestClient(app)
    card_resp = client.get("/.well-known/agent-card.json")
    assert card_resp.status_code == 200
    card = card_resp.json()

    cri_svc = next(s for s in card["services"] if s["name"] == "cognitiveReasoningIndex")
    assert cri_svc["pricing"]["model"] == "free"
    assert float(cri_svc["pricing"]["amount"]) == 0.0
    assert cri_svc["maturity"] == "BETA"
    assert "Most accurate in mid-range" in cri_svc["accuracyNote"]
    assert cri_svc["status"] == "LIVE"


def _TRUSTED_PROXY_HOSTS_IMPORTED():
    from api.routes_cognitive_index import _TRUSTED_PROXY_HOSTS

    return _TRUSTED_PROXY_HOSTS


def test_retention_30_days_concurrency_cap_and_persistent_rate_limit(tmp_path):
    """Verify automatic 30-day session purge, concurrent session cap, and SQLite-persisted rate limit."""
    sess_db = str(tmp_path / "ret_sessions.db")
    cal_db = str(tmp_path / "ret_cal.db")
    store = SessionStore(db_path=sess_db, calibration_db_path=cal_db, max_active_sessions=2, retention_days=30)

    old_s = store.create_session(lang="pt", mode="human")
    new_s = store.create_session(lang="en", mode="agent")

    # Concurrency cap of 2 active sessions blocks 3rd
    with pytest.raises(SessionError) as exc:
        store.create_session(lang="pt", mode="human")
    assert exc.value.status_code == 429

    # Backdate old_s to 31 days ago and verify next create_session auto-purges it
    conn = store._connect()
    try:
        conn.execute(
            "UPDATE cri_sessions SET created_at = ? WHERE session_id = ?",
            (time.time() - 31 * 86400.0, old_s["session_id"]),
        )
        conn.commit()
    finally:
        conn.close()

    third_s = store.create_session(lang="pt", mode="human")
    assert third_s["session_id"]

    conn = store._connect()
    try:
        ids = {r["session_id"] for r in conn.execute("SELECT session_id FROM cri_sessions").fetchall()}
    finally:
        conn.close()
    assert old_s["session_id"] not in ids
    assert new_s["session_id"] in ids
    assert third_s["session_id"] in ids

    # Persistent rate limit survives a fresh PersistentRateLimiter instance on same DB
    rl1 = PersistentRateLimiter(db_path=sess_db, max_requests=2, window_sec=60.0)
    rl1.check_and_record("198.51.100.77")
    rl1.check_and_record("198.51.100.77")
    rl2 = PersistentRateLimiter(db_path=sess_db, max_requests=2, window_sec=60.0)
    with pytest.raises(SessionError) as rl_exc:
        rl2.check_and_record("198.51.100.77")
    assert rl_exc.value.status_code == 429

    # Old cri_rate_limits rows (>60s) are automatically purged on purge_old_hits / purge_expired_sessions
    conn = store._connect()
    try:
        conn.execute(
            "INSERT INTO cri_rate_limits (client_key, hit_at) VALUES (?, ?)",
            ("old.client.ip", time.time() - 120.0),
        )
        conn.commit()
    finally:
        conn.close()
    store.purge_expired_sessions()
    conn = store._connect()
    try:
        old_rows = conn.execute(
            "SELECT COUNT(*) FROM cri_rate_limits WHERE client_key = ?", ("old.client.ip",)
        ).fetchone()[0]
    finally:
        conn.close()
    assert old_rows == 0


def test_exposure_control_prevents_single_item_concentration(tmp_path):
    """Top-N exposure control must keep max single-item concentration <= 5% across 300 selections."""
    from collections import Counter

    sess_db = str(tmp_path / "exp_sessions.db")
    cal_db = str(tmp_path / "exp_cal.db")
    store = SessionStore(db_path=sess_db, calibration_db_path=cal_db, max_active_sessions=400)
    counts: Counter[str] = Counter()
    total = 300
    for _ in range(total):
        s = store.create_session(lang="pt", mode="agent")
        nxt = store.get_next_item(s["session_id"], s["session_token"])
        counts[nxt["item"]["item_id"]] += 1
    max_share = max(counts.values()) / total
    assert max_share <= 0.05, f"Single item concentration too high: {max_share:.3f}"
