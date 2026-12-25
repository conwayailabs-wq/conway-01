"""
Tests for authentication enforcement in scripts/remote_signer_server.py.

Uses a completely FAKE signer (synthetic in-memory SignerDeps, no real key,
no network sockets, no real database). Proves that:
  1. POST without Authorization token returns 401 and never signs.
  2. POST with wrong Authorization token returns 401 and never signs.
  3. POST with valid token and unsupported JSON-RPC method returns 400.
  4. POST to unknown path returns 404 with valid token, and 401 without token.
  5. SignerHandler only implements do_POST (no do_GET/do_PUT/do_DELETE).
"""
import json
from unittest.mock import patch

import scripts.remote_signer_server as rss


def _make_fake_deps(sign_tracker: list):
    """Build SignerDeps with a synthetic token and a keypair loader that records calls."""
    def _fake_load_keypair():
        sign_tracker.append("load_keypair_called")
        raise AssertionError("load_keypair must NEVER be called on unauthenticated requests")

    def _fake_load_policy():
        raise AssertionError("load_policy must NEVER be called on unauthenticated requests")

    return rss.SignerDeps(
        auth_token="synthetic-unit-test-token-do-not-use",
        load_policy=_fake_load_policy,
        replay_store=None,
        load_keypair=_fake_load_keypair,
        rate_limited=lambda _ip: False,
        key_acl_ok=lambda: False,
    )


def _sign_payload() -> bytes:
    return json.dumps({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "sign_raw_transaction",
        "params": ["AAAA", {"operation_id": "op-1", "operation_type": "test"}],
    }).encode("utf-8")


def test_post_without_token_returns_401_and_never_signs():
    tracker = []
    deps = _make_fake_deps(tracker)

    with patch.object(rss, "sign_message_bytes", side_effect=lambda *a, **kw: tracker.append("signed")):
        status, raw = rss.process_sign_request(
            headers={},
            body=_sign_payload(),
            client_ip="127.0.0.1",
            deps=deps,
            path="/",
        )

    assert status in (401, 403), f"Expected 401/403, got {status}"
    assert status == 401
    assert json.loads(raw) == {"error": "unauthorized"}
    assert tracker == [], f"Signer was invoked despite missing token: {tracker}"


def test_post_with_wrong_token_returns_401_and_never_signs():
    tracker = []
    deps = _make_fake_deps(tracker)

    for bad_header in ("Bearer wrong-token", "synthetic-unit-test-token-do-not-use", "Basic dXNlcjpwYXNz"):
        with patch.object(rss, "sign_message_bytes", side_effect=lambda *a, **kw: tracker.append("signed")):
            status, raw = rss.process_sign_request(
                headers={"Authorization": bad_header},
                body=_sign_payload(),
                client_ip="127.0.0.1",
                deps=deps,
                path="/",
            )

        assert status in (401, 403), f"Expected 401/403 for {bad_header!r}, got {status}"
        assert status == 401
        assert json.loads(raw) == {"error": "unauthorized"}
        assert tracker == [], f"Signer was invoked despite wrong token: {tracker}"


def test_post_auth_checked_before_path_and_unsupported_method():
    tracker = []
    deps = _make_fake_deps(tracker)
    valid_headers = {"Authorization": f"Bearer {deps.auth_token}"}

    # Without token on unknown path -> still 401 (auth runs before routing)
    status_unauth, _ = rss.process_sign_request(
        headers={},
        body=b'{"method": "health"}',
        client_ip="127.0.0.1",
        deps=deps,
        path="/unknown",
    )
    assert status_unauth == 401

    # With valid token on unknown path -> 404
    status_404, raw_404 = rss.process_sign_request(
        headers=valid_headers,
        body=b'{"method": "health"}',
        client_ip="127.0.0.1",
        deps=deps,
        path="/unknown",
    )
    assert status_404 == 404
    assert json.loads(raw_404) == {"error": "not found"}

    # With valid token and unsupported JSON-RPC method -> 400
    with patch.object(rss, "sign_message_bytes", side_effect=lambda *a, **kw: tracker.append("signed")):
        status_400, raw_400 = rss.process_sign_request(
            headers=valid_headers,
            body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "unsupported_op", "params": []}).encode("utf-8"),
            client_ip="127.0.0.1",
            deps=deps,
            path="/",
        )
    assert status_400 == 400
    assert json.loads(raw_400) == {"error": "unsupported method"}
    assert tracker == []


def test_signer_handler_only_implements_post():
    assert hasattr(rss.SignerHandler, "do_POST")
    for http_method in ("do_GET", "do_PUT", "do_DELETE", "do_PATCH", "do_HEAD"):
        assert not hasattr(rss.SignerHandler, http_method), f"Unexpected handler {http_method}"

