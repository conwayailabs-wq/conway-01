"""M1 (audit 2026-10-13): the API binds 127.0.0.1 but never checked Host, so a
DNS-rebinding page (evil.example -> 127.0.0.1) could drive it from a browser.
Hermetic: TestClient only, isolated DB from tests/conftest.py."""
from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_foreign_host_is_rejected():
    for host in ("evil.example", "evil.example:8000", "127.0.0.1.evil.example"):
        r = client.get("/api/version", headers={"Host": host})
        assert r.status_code == 400, host


def test_loopback_hosts_are_accepted():
    for host in ("127.0.0.1:8000", "localhost:8000", "127.0.0.1", "localhost"):
        r = client.get("/api/version", headers={"Host": host})
        assert r.status_code != 400, host


def test_allowlist_parsing_is_loopback_by_default_and_never_wildcard():
    from config import _parse_allowed_hosts
    assert _parse_allowed_hosts("") == ["127.0.0.1", "localhost"]
    assert _parse_allowed_hosts(" a.b , ,c ") == ["a.b", "c"]
    # "*" would switch the check off; it is dropped (fail closed).
    assert _parse_allowed_hosts("*") == ["127.0.0.1", "localhost"]
    assert _parse_allowed_hosts("*,x.y") == ["x.y"]
