"""
agent_core/skills/structured_api_skills.py
==========================================
Native Tier-1 Structured HTTP JSON Recipes for Conway-01 (read-only).

Inspired by API Anything's Tier-1 plain-HTTP pattern without Node.js,
Chromium, external catalogs, cookies, or writes:
  1. Closed declarative recipe catalog (hardcoded hosts + strict param regex).
  2. Anti-exfiltration parameter guard + SSRF-hardened transport
     (security/network.py: is_internal_network_url + urlopen_no_redirect).
  3. Field projection (allowed_fields + optional subset) for token savings.
  4. Recursive prompt-injection sanitization on returned external JSON.
  5. Bounded LRU+TTL cache (128 entries) and per-recipe circuit breaker.

SECURITY CONTRACT:
  - Fail-closed: disabled by default (STRUCTURED_API_ENABLED=false).
  - Read-only HTTP GET only; never sends cookies, auth headers, or mutations.
  - Strictly advisory: origin=ContentOrigin.EXTERNAL_CONTENT, advisory_only=True.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import json
import os
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import urllib.error
import urllib.parse
import urllib.request

from config import config
from database import log_audit
from agent_core.injection_defense import (
    ContentOrigin,
    OVERRIDE_PATTERNS,
    contains_override_markers,
)
from agent_core.skills.registry import Skill, SkillRegistry
from security.network import is_internal_network_url, urlopen_no_redirect

_MAX_RESPONSE_BYTES = 65_536
_DEFAULT_TIMEOUT_SEC = 5.0
_MAX_TIMEOUT_SEC = 6.0
_CACHE_MAX_ENTRIES = 128
_BREAKER_THRESHOLD = 3
_BREAKER_COOLDOWN_SEC = 900.0
_MAX_STR_CHARS = 240
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_HEX_SECRET_RE = re.compile(r"\b[0-9a-fA-F]{32,}\b")
_SECRET_PREFIXES = ("sk-", "ghp_", "glpat-", "xoxb-", "xoxp-", "eyj")

_CACHE_LOCK = threading.Lock()
_CACHE: "OrderedDict[str, Tuple[float, Dict[str, Any]]]" = OrderedDict()

_CIRCUIT_LOCK = threading.Lock()
_CIRCUIT_STATE: Dict[str, Dict[str, Any]] = {}


def reset_structured_api_state() -> None:
    """Clear LRU cache and circuit-breaker counters (for deterministic tests)."""
    with _CACHE_LOCK:
        _CACHE.clear()
    with _CIRCUIT_LOCK:
        _CIRCUIT_STATE.clear()


def _is_structured_api_enabled() -> bool:
    env_raw = os.getenv("STRUCTURED_API_ENABLED")
    if env_raw is not None:
        return env_raw.strip().lower() == "true"
    return bool(getattr(config, "STRUCTURED_API_ENABLED", False))


def _allowed_recipe_names() -> Optional[set[str]]:
    raw = os.getenv("STRUCTURED_API_ALLOWED_RECIPES")
    if raw is None:
        raw = str(getattr(config, "STRUCTURED_API_ALLOWED_RECIPES", "") or "")
    names = {item.strip().lower() for item in raw.split(",") if item.strip()}
    return names or None


def _clean_text(value: Any, max_len: int = _MAX_STR_CHARS) -> str:
    txt = _CONTROL_RE.sub(" ", str(value or "")).strip()
    return txt[:max_len]


def _has_injection_marker(text: str) -> bool:
    if contains_override_markers(text):
        return True
    return any(pat.search(text) for pat in OVERRIDE_PATTERNS)


def _sanitize_external_value(value: Any, *, depth: int = 0) -> Tuple[Any, bool]:
    """Recursively scrub strings returned by external JSON endpoints."""
    if depth > 6:
        return None, False
    if isinstance(value, str):
        cleaned = _clean_text(value)
        if _has_injection_marker(cleaned):
            return "[REDACTED_INJECTION_MARKER]", True
        return cleaned, False
    if isinstance(value, (int, float, bool)) or value is None:
        return value, False
    if isinstance(value, list):
        filtered = False
        out_list: List[Any] = []
        for item in value[:12]:
            san, hit = _sanitize_external_value(item, depth=depth + 1)
            filtered = filtered or hit
            out_list.append(san)
        return out_list, filtered
    if isinstance(value, dict):
        filtered = False
        out_dict: Dict[str, Any] = {}
        for k, v in list(value.items())[:24]:
            key = _clean_text(k, max_len=64)
            if _has_injection_marker(key):
                filtered = True
                continue
            san, hit = _sanitize_external_value(v, depth=depth + 1)
            filtered = filtered or hit
            out_dict[key] = san
        return out_dict, filtered
    return _clean_text(value), False


# ---------------------------------------------------------------------------
# Recipe Projectors (Tier-1 JSON -> minimal token footprint)
# ---------------------------------------------------------------------------

def _project_defillama_protocol(raw: Any, _params: Dict[str, str]) -> Dict[str, Any]:
    if not isinstance(raw, dict) or not raw.get("name"):
        raise ValueError("defillama_protocol: missing expected 'name' field")
    tvl_val = raw.get("tvl")
    tvl_usd: Optional[float] = None
    if isinstance(tvl_val, (int, float)):
        tvl_usd = round(float(tvl_val), 2)
    elif isinstance(tvl_val, list) and tvl_val:
        last = tvl_val[-1]
        if isinstance(last, dict) and isinstance(last.get("totalLiquidityUSD"), (int, float)):
            tvl_usd = round(float(last["totalLiquidityUSD"]), 2)
    if tvl_usd is None and isinstance(raw.get("currentChainTvls"), dict):
        nums = [float(v) for v in raw["currentChainTvls"].values() if isinstance(v, (int, float))]
        if nums:
            tvl_usd = round(sum(nums), 2)
    chains = [str(c) for c in (raw.get("chains") or [])[:6] if c]
    return {
        "name": raw.get("name"),
        "symbol": raw.get("symbol"),
        "category": raw.get("category"),
        "chains": chains,
        "tvl_usd": tvl_usd,
        "url": raw.get("url"),
    }


def _project_defillama_chains(raw: Any, params: Dict[str, str]) -> Dict[str, Any]:
    if not isinstance(raw, list):
        raise ValueError("defillama_chains: expected JSON list")
    chain_filter = (params.get("chain") or "").strip().lower()
    rows = [r for r in raw if isinstance(r, dict) and r.get("name")]
    if chain_filter:
        rows = [r for r in rows if chain_filter in str(r.get("name", "")).lower()]
    rows.sort(key=lambda r: float(r.get("tvl") or 0.0), reverse=True)
    projected = [
        {
            "name": r.get("name"),
            "tokenSymbol": r.get("tokenSymbol"),
            "tvl_usd": round(float(r.get("tvl") or 0.0), 2),
        }
        for r in rows[:5]
    ]
    return {"chains": projected, "count": len(projected)}


def _project_github_repo(raw: Any, _params: Dict[str, str]) -> Dict[str, Any]:
    if not isinstance(raw, dict) or not raw.get("full_name"):
        raise ValueError("github_repo_stats: missing 'full_name'")
    return {
        "full_name": raw.get("full_name"),
        "description": _clean_text(raw.get("description") or "", max_len=160),
        "stargazers_count": int(raw.get("stargazers_count") or 0),
        "forks_count": int(raw.get("forks_count") or 0),
        "open_issues_count": int(raw.get("open_issues_count") or 0),
        "language": raw.get("language"),
        "pushed_at": raw.get("pushed_at"),
    }


def _project_hn_search(raw: Any, _params: Dict[str, str]) -> Dict[str, Any]:
    if not isinstance(raw, dict) or not isinstance(raw.get("hits"), list):
        raise ValueError("hn_search: missing 'hits' list")
    hits = []
    for h in raw["hits"][:5]:
        if not isinstance(h, dict):
            continue
        title = _clean_text(h.get("title") or h.get("story_title") or "", max_len=140)
        if not title:
            continue
        hits.append({
            "title": title,
            "points": int(h.get("points") or 0),
            "num_comments": int(h.get("num_comments") or 0),
            "url": h.get("url") or "",
            "created_at": h.get("created_at") or "",
        })
    return {"hits": hits, "count": len(hits)}


def _project_dexscreener_token(raw: Any, _params: Dict[str, str]) -> Dict[str, Any]:
    if not isinstance(raw, dict) or "pairs" not in raw:
        raise ValueError("dexscreener_token: missing 'pairs' key")
    pairs = [p for p in (raw.get("pairs") or []) if isinstance(p, dict)]
    pairs.sort(key=lambda p: float((p.get("liquidity") or {}).get("usd") or 0.0), reverse=True)
    projected = []
    for p in pairs[:3]:
        base = p.get("baseToken") or {}
        quote = p.get("quoteToken") or {}
        liq = p.get("liquidity") or {}
        vol = p.get("volume") or {}
        projected.append({
            "dexId": p.get("dexId"),
            "chainId": p.get("chainId"),
            "baseSymbol": base.get("symbol"),
            "quoteSymbol": quote.get("symbol"),
            "priceUsd": p.get("priceUsd"),
            "liquidityUsd": round(float(liq.get("usd") or 0.0), 2),
            "volume24h": round(float(vol.get("h24") or 0.0), 2),
        })
    return {"pairs": projected, "count": len(projected)}


@dataclass(frozen=True)
class StructuredRecipe:
    name: str
    description: str
    host: str
    path_template: str
    param_validators: Dict[str, re.Pattern[str]]
    required_params: Tuple[str, ...]
    allowed_fields: Tuple[str, ...]
    cache_ttl_sec: float
    projector: Callable[[Any, Dict[str, str]], Dict[str, Any]]
    allow_base58_token: bool = False


RECIPES: Dict[str, StructuredRecipe] = {
    "defillama_protocol": StructuredRecipe(
        name="defillama_protocol",
        description="Read protocol TVL, category, and supported chains from DeFiLlama.",
        host="api.llama.fi",
        path_template="/protocol/{slug}",
        param_validators={"slug": re.compile(r"^[a-z0-9-]{2,40}$")},
        required_params=("slug",),
        allowed_fields=("name", "symbol", "category", "chains", "tvl_usd", "url"),
        cache_ttl_sec=600.0,
        projector=_project_defillama_protocol,
    ),
    "defillama_chains": StructuredRecipe(
        name="defillama_chains",
        description="Read top L1/L2 chains by TVL from DeFiLlama (optional chain filter).",
        host="api.llama.fi",
        path_template="/v2/chains",
        param_validators={"chain": re.compile(r"^[A-Za-z0-9 _-]{2,24}$")},
        required_params=(),
        allowed_fields=("chains", "count"),
        cache_ttl_sec=600.0,
        projector=_project_defillama_chains,
    ),
    "github_repo_stats": StructuredRecipe(
        name="github_repo_stats",
        description="Read public GitHub repository metrics (stars, forks, open issues, push timestamp).",
        host="api.github.com",
        path_template="/repos/{owner}/{repo}",
        param_validators={
            "owner": re.compile(r"^[A-Za-z0-9_.-]{1,40}$"),
            "repo": re.compile(r"^[A-Za-z0-9_.-]{1,40}$"),
        },
        required_params=("owner", "repo"),
        allowed_fields=(
            "full_name",
            "description",
            "stargazers_count",
            "forks_count",
            "open_issues_count",
            "language",
            "pushed_at",
        ),
        cache_ttl_sec=900.0,
        projector=_project_github_repo,
    ),
    "hn_search": StructuredRecipe(
        name="hn_search",
        description="Search public Hacker News stories via Algolia API (read-only top 5).",
        host="hn.algolia.com",
        path_template="/api/v1/search?query={q}&tags=story&hitsPerPage=5",
        param_validators={"q": re.compile(r"^[A-Za-z0-9 _.-]{2,40}$")},
        required_params=("q",),
        allowed_fields=("hits", "count"),
        cache_ttl_sec=300.0,
        projector=_project_hn_search,
    ),
    "dexscreener_token": StructuredRecipe(
        name="dexscreener_token",
        description="Read top 3 public liquidity pairs for a token mint via DexScreener (advisory).",
        host="api.dexscreener.com",
        path_template="/latest/dex/tokens/{mint}",
        param_validators={"mint": re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")},
        required_params=("mint",),
        allowed_fields=("pairs", "count"),
        cache_ttl_sec=180.0,
        projector=_project_dexscreener_token,
        allow_base58_token=True,
    ),
}


def _validate_params(recipe: StructuredRecipe, raw_params: Any) -> Dict[str, str]:
    if raw_params is None:
        raw_params = {}
    if not isinstance(raw_params, dict):
        raise ValueError("'params' must be an object/dict.")

    validated: Dict[str, str] = {}
    for req_key in recipe.required_params:
        if req_key not in raw_params or not str(raw_params.get(req_key) or "").strip():
            raise ValueError(f"Missing required parameter '{req_key}' for recipe '{recipe.name}'.")

    for k, v in raw_params.items():
        if k not in recipe.param_validators:
            raise ValueError(f"Unsupported parameter '{k}' for recipe '{recipe.name}'.")
        val = str(v or "").strip()
        if not val:
            continue
        if ".." in val or "/" in val or "\\" in val or "?" in val or "#" in val or "&" in val:
            raise ValueError(f"Unsafe delimiter in parameter '{k}'.")
        if contains_override_markers(val):
            raise ValueError(f"Prompt-injection marker blocked in parameter '{k}'.")
        low = val.lower()
        if any(low.startswith(pref) for pref in _SECRET_PREFIXES) or (
            not recipe.allow_base58_token and _HEX_SECRET_RE.search(val)
        ):
            raise ValueError(f"Anti-exfiltration blocked secret-like parameter '{k}'.")
        if not recipe.param_validators[k].match(val):
            raise ValueError(f"Parameter '{k}' failed validation regex for recipe '{recipe.name}'.")
        validated[k] = val
    return validated


def _build_recipe_url(recipe: StructuredRecipe, params: Dict[str, str]) -> str:
    encoded = {k: urllib.parse.quote(v, safe="") for k, v in params.items()}
    path = recipe.path_template.format(**encoded)
    return f"https://{recipe.host}{path}"


def _record_circuit_failure(recipe_name: str, reason: str) -> None:
    now = time.time()
    opened = False
    with _CIRCUIT_LOCK:
        st = _CIRCUIT_STATE.setdefault(recipe_name, {"failures": 0, "open_until": 0.0, "last_error": ""})
        st["failures"] = int(st.get("failures") or 0) + 1
        st["last_error"] = reason[:200]
        if st["failures"] >= _BREAKER_THRESHOLD:
            st["open_until"] = now + _BREAKER_COOLDOWN_SEC
            opened = True
    if opened:
        log_audit(
            "STRUCTURED_API_DRIFT",
            "WARN",
            f"[StructuredAPI] Circuit breaker opened for '{recipe_name}': {reason[:120]}",
            details={"recipe": recipe_name, "failures": _BREAKER_THRESHOLD, "cooldown_sec": _BREAKER_COOLDOWN_SEC},
        )


def _record_circuit_success(recipe_name: str) -> None:
    with _CIRCUIT_LOCK:
        _CIRCUIT_STATE.pop(recipe_name, None)


def _circuit_open_remaining(recipe_name: str) -> float:
    now = time.time()
    with _CIRCUIT_LOCK:
        st = _CIRCUIT_STATE.get(recipe_name)
        if not st:
            return 0.0
        rem = float(st.get("open_until") or 0.0) - now
        if rem > 0:
            return rem
        return 0.0


def handler_list_structured_api_recipes(_args: Dict[str, Any]) -> Dict[str, Any]:
    """List available Tier-1 read-only structured HTTP recipes (offline, local-only)."""
    allowed = _allowed_recipe_names()
    items = []
    for name, rec in RECIPES.items():
        if allowed is not None and name not in allowed:
            continue
        items.append({
            "recipe": rec.name,
            "host": rec.host,
            "description": rec.description,
            "required_params": list(rec.required_params),
            "optional_params": [k for k in rec.param_validators if k not in rec.required_params],
            "allowed_fields": list(rec.allowed_fields),
            "cache_ttl_sec": rec.cache_ttl_sec,
        })
    return {
        "ok": True,
        "enabled": _is_structured_api_enabled(),
        "count": len(items),
        "recipes": items,
    }


def handler_query_structured_api(args: Dict[str, Any]) -> Dict[str, Any]:
    """Execute one allowlisted Tier-1 structured JSON recipe with strict security guards."""
    if not _is_structured_api_enabled():
        return {
            "ok": False,
            "error": "structured_api_disabled",
            "detail": "Set STRUCTURED_API_ENABLED=true to permit Tier-1 read-only structured recipes.",
            "origin": ContentOrigin.EXTERNAL_CONTENT.value,
            "advisory_only": True,
        }

    recipe_name = str(args.get("recipe") or "").strip().lower()
    recipe = RECIPES.get(recipe_name)
    if recipe is None:
        return {"ok": False, "error": f"Unknown structured API recipe: {recipe_name!r}"}

    allowed = _allowed_recipe_names()
    if allowed is not None and recipe_name not in allowed:
        return {"ok": False, "error": f"Recipe '{recipe_name}' is not in STRUCTURED_API_ALLOWED_RECIPES."}

    rem = _circuit_open_remaining(recipe_name)
    if rem > 0:
        return {
            "ok": False,
            "error": "circuit_open",
            "recipe": recipe_name,
            "retry_after_sec": round(rem, 1),
            "origin": ContentOrigin.EXTERNAL_CONTENT.value,
            "advisory_only": True,
        }

    try:
        params = _validate_params(recipe, args.get("params"))
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "recipe": recipe_name}

    req_fields_raw = args.get("fields")
    requested_fields: Optional[List[str]] = None
    if req_fields_raw is not None:
        if not isinstance(req_fields_raw, list):
            return {"ok": False, "error": "'fields' must be a list of strings."}
        bad_fields = [f for f in req_fields_raw if f not in recipe.allowed_fields]
        if bad_fields:
            return {"ok": False, "error": f"Disallowed fields requested: {bad_fields}"}
        requested_fields = [str(f) for f in req_fields_raw]

    cache_key = json.dumps({"r": recipe_name, "p": params}, sort_keys=True)
    now = time.time()
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached is not None:
            expires_at, base_data = cached
            if expires_at > now:
                _CACHE.move_to_end(cache_key)
                out_data = (
                    {k: base_data[k] for k in requested_fields if k in base_data}
                    if requested_fields
                    else dict(base_data)
                )
                return {
                    "ok": True,
                    "status": "SUCCESS",
                    "recipe": recipe_name,
                    "host": recipe.host,
                    "cached": True,
                    "injection_filtered": False,
                    "origin": ContentOrigin.EXTERNAL_CONTENT.value,
                    "advisory_only": True,
                    "data": out_data,
                }
            _CACHE.pop(cache_key, None)

    url = _build_recipe_url(recipe, params)
    if is_internal_network_url(url):
        log_audit(
            "SECURITY_BLOCKED",
            "ERROR",
            f"[StructuredAPI] SSRF blocked internal/unresolvable target for '{recipe_name}'",
            details={"recipe": recipe_name, "url": url[:160]},
        )
        return {"ok": False, "error": f"SSRF protection blocked URL for recipe '{recipe_name}'."}

    import math
    try:
        timeout = float(args.get("timeout_sec", _DEFAULT_TIMEOUT_SEC))
    except (TypeError, ValueError):
        timeout = _DEFAULT_TIMEOUT_SEC
    if not math.isfinite(timeout):
        timeout = _DEFAULT_TIMEOUT_SEC
    timeout = max(0.5, min(_MAX_TIMEOUT_SEC, timeout))

    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "ConwayAgent/1.0",
        },
        method="GET",
    )
    try:
        with urlopen_no_redirect(req, timeout=timeout) as resp:
            try:
                raw_bytes = resp.read(_MAX_RESPONSE_BYTES + 1)
            except TypeError:
                raw_bytes = resp.read()
        if len(raw_bytes) > _MAX_RESPONSE_BYTES:
            _record_circuit_failure(recipe_name, f"response exceeded {_MAX_RESPONSE_BYTES} bytes")
            return {"ok": False, "error": "Response size exceeded 64KB cap.", "recipe": recipe_name}
        parsed = json.loads(raw_bytes.decode("utf-8", errors="replace"))
        projected = recipe.projector(parsed, params)
    except urllib.error.HTTPError as exc:
        _record_circuit_failure(recipe_name, f"HTTP {exc.code}")
        return {"ok": False, "error": f"Upstream HTTP {exc.code}", "recipe": recipe_name}
    except urllib.error.URLError as exc:
        _record_circuit_failure(recipe_name, f"URLError: {exc.reason}")
        return {"ok": False, "error": f"Upstream network error: {exc.reason}", "recipe": recipe_name}
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        _record_circuit_failure(recipe_name, f"Schema drift: {exc}")
        return {"ok": False, "error": f"Schema drift or invalid JSON: {exc}", "recipe": recipe_name}
    except Exception as exc:  # noqa: BLE001 — fail-closed
        _record_circuit_failure(recipe_name, str(exc))
        return {"ok": False, "error": f"Unexpected recipe failure: {exc}", "recipe": recipe_name}

    sanitized_data, injection_filtered = _sanitize_external_value(projected)
    if injection_filtered:
        log_audit(
            "SECURITY_BLOCKED",
            "WARN",
            f"[StructuredAPI] Prompt-injection marker filtered in output of '{recipe_name}'",
            details={"recipe": recipe_name},
        )

    _record_circuit_success(recipe_name)
    if not injection_filtered:
        with _CACHE_LOCK:
            _CACHE[cache_key] = (time.time() + recipe.cache_ttl_sec, dict(sanitized_data))
            _CACHE.move_to_end(cache_key)
            while len(_CACHE) > _CACHE_MAX_ENTRIES:
                _CACHE.popitem(last=False)

    out_data = (
        {k: sanitized_data[k] for k in requested_fields if k in sanitized_data}
        if requested_fields
        else sanitized_data
    )
    return {
        "ok": True,
        "status": "SUCCESS",
        "recipe": recipe_name,
        "host": recipe.host,
        "cached": False,
        "injection_filtered": injection_filtered,
        "origin": ContentOrigin.EXTERNAL_CONTENT.value,
        "advisory_only": True,
        "data": out_data,
    }


def register_structured_api_skills() -> None:
    """Idempotently register structured API skills in the singleton SkillRegistry."""
    registry = SkillRegistry()

    if not registry.get_skill("list_structured_api_recipes"):
        registry.register(
            Skill(
                name="list_structured_api_recipes",
                version="1.0.0",
                description="List available local Tier-1 read-only structured HTTP JSON recipes (no network).",
                input_schema={"type": "object", "properties": {}},
                output_schema={"type": "object"},
                timeout_sec=5.0,
                permissions=["read_only"],
                handler=handler_list_structured_api_recipes,
            )
        )

    if not registry.get_skill("query_structured_api"):
        registry.register(
            Skill(
                name="query_structured_api",
                version="1.0.0",
                description=(
                    "Query an allowlisted public Tier-1 structured JSON recipe "
                    "(defillama_protocol, defillama_chains, github_repo_stats, hn_search, dexscreener_token) "
                    "with SSRF guard, field projection, and prompt-injection filtering."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "recipe": {"type": "string"},
                        "params": {"type": "object"},
                        "fields": {"type": "array", "items": {"type": "string"}},
                        "timeout_sec": {"type": "number"},
                    },
                    "required": ["recipe"],
                },
                output_schema={"type": "object"},
                timeout_sec=10.0,
                permissions=["network_read"],
                handler=handler_query_structured_api,
            )
        )

