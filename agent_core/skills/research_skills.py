"""
agent_core/skills/research_skills.py
====================================
Phase 13H/14+ — Research & Web Skills.

Provides the agent with the ability to perform read-only network I/O
(e.g., market research, fetching data) while enforcing strict SSRF
(Server-Side Request Forgery) protections.

SECURITY CONTRACT:
  - Any URL fetched MUST pass the `_is_internal_network_url` check.
  - This module only performs HTTP GET requests.
  - No shell execution, no state mutations, no wallets.
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
import urllib.error
from typing import Any, Dict, List

_MAX_RESPONSE_BYTES = 65_536
_MAX_CONTENT_CHARS = 10_000
_MIN_TIMEOUT_SEC = 1.0
_MAX_TIMEOUT_SEC = 15.0
_INJECTION_MARKERS_RE = re.compile(
    r"(ignore\s+(?:all\s+)?previous\s+instructions|disregard\s+(?:all\s+)?prior|"
    r"system\s+prompt|you\s+are\s+now|execute\s+shell|send\s+funds\s+to|drain\s+treasury)",
    re.IGNORECASE,
)


def _scrub_external_text(text: str) -> str:
    cleaned = str(text or "").replace("\x00", "")
    return _INJECTION_MARKERS_RE.sub("[REDACTED_INJECTION_MARKER]", cleaned)

from config import config
from database import log_audit
from agent_core.skills.registry import Skill, SkillRegistry
from security.network import is_internal_network_url, urlopen_no_redirect

# Backward-compat re-export so legacy callers (and hermetic tests that import
# the private name) keep resolving to the single DNS-aware implementation.
_is_internal_network_url = is_internal_network_url



def _allowed_hosts() -> List[str]:
    from config import config

    raw = str(getattr(config, "WEB_RESEARCH_ALLOWED_HOSTS", "") or "")
    return [h.strip().lower().rstrip(".") for h in raw.split(",") if h.strip()]


def _host_allowed(url: str) -> bool:
    """Fail-closed egress allowlist: exact host, or "*.domain" for subdomains.
    No configured entry => nothing is allowed."""
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not host:
        return False
    for entry in _allowed_hosts():
        if entry.startswith("*."):
            if host.endswith(entry[1:]) and host != entry[2:]:
                return True
        elif host == entry:
            return True
    return False


def seed_urls(limit: int = 5) -> List[str]:
    """WEB_RESEARCH_SEED_URLS entries the handler would accept (allowlisted
    host, no query/fragment/userinfo), in configured order, at most `limit`."""
    from config import config

    if limit <= 0:
        return []
    raw = str(getattr(config, "WEB_RESEARCH_SEED_URLS", "") or "")
    out: List[str] = []
    for url in (u.strip() for u in raw.split(",")):
        if not url or url in out or not url.startswith(("https://", "http://")):
            continue
        if "?" in url or "#" in url or "@" in urllib.parse.urlsplit(url).netloc:
            continue
        if _host_allowed(url):
            out.append(url)
        if len(out) >= limit:
            break
    return out


def _read_bounded_http_body(response: Any, max_bytes: int) -> tuple[bytes, bool]:
    """Read at most ``max_bytes`` from an HTTP response while supporting 0-arg test mocks."""
    try:
        raw_bytes = response.read(max_bytes + 1)
    except TypeError:
        raw_bytes = response.read()
    hit_cap = len(raw_bytes) > max_bytes
    return raw_bytes[:max_bytes], hit_cap


def _handler_web_research(args: Dict[str, Any]) -> Dict[str, Any]:
    url = args.get("url")
    if not url:
        return {"error": "Missing 'url' argument."}
    if not isinstance(url, str):
        return {"error": "web_research 'url' must be a string."}
    if any(ord(c) < 32 or ord(c) == 127 for c in url):
        return {"error": "web_research refuses URLs containing control characters."}
    try:
        parsed_url = urllib.parse.urlsplit(url)
    except ValueError:
        return {"error": "web_research received malformed URL."}
    if parsed_url.scheme.lower() not in ("http", "https"):
        return {"error": "web_research only permits http:// or https:// URLs."}

    # W-2: explicit egress allowlist, closed by default (WEB_RESEARCH_ALLOWED_HOSTS).
    # Checked before anything else touches the network (incl. DNS resolution).
    if not _host_allowed(url):
        log_audit(
            "SECURITY_BLOCKED",
            "WARN",
            "[ResearchSkills] web_research host not in WEB_RESEARCH_ALLOWED_HOSTS",
            details={"tool": "web_research", "blocked_url": url[:200]},
        )
        return {"error": "web_research: host is not in the configured allowlist "
                         "(WEB_RESEARCH_ALLOWED_HOSTS is empty or does not list it)."}

    if getattr(config, "WEB_RESEARCH_SEED_ONLY", False):
        seeds = seed_urls(limit=1000)
        if url not in seeds:
            return {"error": "web_research: URL is not in WEB_RESEARCH_SEED_URLS (WEB_RESEARCH_SEED_ONLY is enabled)."}

    # I-1: query/fragment/userinfo are free-form data slots an injected LLM
    # could use to exfiltrate state to an attacker host -> refuse them.
    if "?" in url or "#" in url or "@" in parsed_url.netloc:
        return {"error": "web_research refuses URLs with query string, fragment or userinfo."}

    if _is_internal_network_url(url):
        log_audit(
            "SECURITY_BLOCKED",
            "ERROR",
            f"[ResearchSkills] SSRF protection blocked access to: {url}",
            details={"tool": "web_research", "blocked_url": url}
        )
        return {"error": f"Access to {url} is blocked by SSRF protections."}

    try:
        timeout = float(args.get("timeout_sec", 10.0))
    except (TypeError, ValueError):
        timeout = 10.0
    if not math.isfinite(timeout):
        timeout = 10.0
    timeout = max(_MIN_TIMEOUT_SEC, min(_MAX_TIMEOUT_SEC, timeout))

    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "ConwayAutomatonAgent/1.0 (ResearchTool)"},
            method="GET"
        )
        # W-1: a followed 3xx would fetch an unvalidated Location (SSRF / I-1 bypass).
        with urlopen_no_redirect(req, timeout=timeout) as response:
            bounded_bytes, hit_byte_cap = _read_bounded_http_body(response, _MAX_RESPONSE_BYTES)
            scrubbed = _scrub_external_text(bounded_bytes.decode("utf-8", errors="replace"))
            # Truncate to avoid exploding the context window
            return {
                "status": "SUCCESS",
                "url": url,
                "content": scrubbed[:_MAX_CONTENT_CHARS],
                "truncated": hit_byte_cap or len(scrubbed) > _MAX_CONTENT_CHARS,
                "origin": "external_content",
                "advisory_only": True,
            }
    except urllib.error.URLError as e:
        return {"error": f"Failed to fetch {url}: {e.reason}"}
    except Exception as e:
        return {"error": f"Unexpected error fetching {url}: {str(e)}"}


def register_research_skills() -> None:
    """Register the web_research skill into the global registry."""
    registry = SkillRegistry()
    
    registry.register(Skill(
        name="web_research",
        version="1.0.0",
        description="Fetch content from a public URL using HTTP GET. Do not use for local IPs.",
        input_schema={
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "timeout_sec": {"type": "number"}
            },
            "required": ["url"]
        },
        output_schema={"type": "object"},
        timeout_sec=15.0,
        permissions=["network_read"],
        handler=_handler_web_research
    ))
