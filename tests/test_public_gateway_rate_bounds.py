"""Gateway rate-limit table stays bounded (pre-exposure hardening, 2026-10-14).

Every new client key added an entry to _rate forever, so a client rotating
addresses (an IPv6 /64 holds 2**64) grew gateway memory without limit and
also escaped the per-IP limit."""
from __future__ import annotations

import importlib.util
import pathlib
from types import SimpleNamespace

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("public_gateway_rb", _ROOT / "scripts" / "public_gateway.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _handler(edge_ip):
    return SimpleNamespace(client_address=("127.0.0.1", 1), headers={"CF-Connecting-IP": edge_ip})


def test_rate_table_never_exceeds_its_cap():
    pg = _load()
    pg._RATE_MAX_KEYS = 50
    for i in range(500):
        assert pg._rate_ok(f"10.0.{i // 256}.{i % 256}")
    assert len(pg._rate) <= 50


def test_eviction_keeps_the_most_recent_clients():
    pg = _load()
    pg._RATE_MAX_KEYS = 10
    for i in range(30):
        pg._rate_ok(f"10.0.0.{i}")
    assert "10.0.0.29" in pg._rate and "10.0.0.0" not in pg._rate


def test_ipv6_clients_are_keyed_by_their_64_prefix():
    pg = _load()
    a = pg._client_ip(_handler("2001:db8:1:2::1"))
    b = pg._client_ip(_handler("2001:db8:1:2:ffff:ffff:ffff:ffff"))
    c = pg._client_ip(_handler("2001:db8:1:3::1"))
    assert a == b != c


def test_rotating_ipv6_addresses_share_one_limit():
    pg = _load()
    pg.RATE_PER_MIN = 3
    keys = [pg._client_ip(_handler(f"2001:db8:1:2::{i:x}")) for i in range(1, 6)]
    assert [pg._rate_ok(k) for k in keys] == [True, True, True, False, False]


def test_ipv4_key_is_unchanged():
    pg = _load()
    assert pg._client_ip(_handler("203.0.113.7")) == "203.0.113.7"
