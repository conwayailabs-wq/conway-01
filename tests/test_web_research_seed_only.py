"""WEB_RESEARCH_SEED_ONLY (2026-10-14): web_research fetches only the exact
WEB_RESEARCH_SEED_URLS, closing the path channel an injected model could use to
write agent state into an allowlisted host's access logs. Off by default."""
import pytest

from agent_core.skills import research_skills as rs
from config import config


class _Resp:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return b"page"


@pytest.fixture
def fetched(monkeypatch):
    calls = []
    monkeypatch.setattr(rs, "urlopen_no_redirect",
                        lambda req, timeout=None: calls.append(req.full_url) or _Resp())
    monkeypatch.setattr(rs, "_is_internal_network_url", lambda u: False)
    monkeypatch.setattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "docs.solana.com")
    monkeypatch.setattr(config, "WEB_RESEARCH_SEED_URLS",
                        "https://docs.solana.com/x,https://docs.solana.com/y")
    return calls


@pytest.mark.parametrize("url,ok", [
    ("https://docs.solana.com/x", True),
    ("https://docs.solana.com/y", True),
    ("https://docs.solana.com/x/", False),
    ("https://docs.solana.com/balance-12.3-SOL", False),
    (" https://docs.solana.com/x", False),
    ("https://evil.example/x", False),
])
def test_seed_only_fetches_exact_seeds(monkeypatch, fetched, url, ok):
    monkeypatch.setattr(config, "WEB_RESEARCH_SEED_ONLY", True)
    out = rs._handler_web_research({"url": url})
    assert (out.get("status") == "SUCCESS") is ok
    assert bool(fetched) is ok


def test_seed_only_off_keeps_host_allowlist(monkeypatch, fetched):
    monkeypatch.setattr(config, "WEB_RESEARCH_SEED_ONLY", False)
    assert rs._handler_web_research({"url": "https://docs.solana.com/other"}).get("status") == "SUCCESS"


def test_seed_only_without_seeds_allows_nothing(monkeypatch, fetched):
    monkeypatch.setattr(config, "WEB_RESEARCH_SEED_ONLY", True)
    monkeypatch.setattr(config, "WEB_RESEARCH_SEED_URLS", "")
    assert "error" in rs._handler_web_research({"url": "https://docs.solana.com/x"})
    assert not fetched


def test_default_is_off():
    assert type(config).__dict__.get("WEB_RESEARCH_SEED_ONLY", False) in (False, True)
    import os
    if not os.getenv("WEB_RESEARCH_SEED_ONLY"):
        assert config.WEB_RESEARCH_SEED_ONLY is False
