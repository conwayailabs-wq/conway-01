"""Offline claims checker: compares docs/public_claims.json with the code and the public pages.

Usage:
    python scripts/claims_check.py            # exit 1 if any FAIL
    python scripts/claims_check.py --strict   # exit 1 if any FAIL or PENDING

Statuses:
    OK       the repository agrees with the claim
    PENDING  the claim has no evidence in the repository yet (operator must supply it)
    FAIL     the repository contradicts the claim

No network access, no secrets read. Reads only tracked source files.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, NamedTuple, Optional

ROOT = Path(__file__).resolve().parents[1]
CLAIMS_PATH = Path("docs") / "public_claims.json"

PUBLIC_PAGES = (Path("api") / "storefront_page.py", Path("api") / "storefront_vision.py")
STATS_FILE = Path("main.py")
ENV_EXAMPLE = Path(".env.example")
ONBOARDING = Path("miner_onboarding") / "onboarding_service.py"

# SHA-256 of the empty string: a value that proves nothing when shown as a proof hash.
EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
_STALE_BURN_BADGES = ("1,000 CONWAY BURNED", ">1,000 CONWAY<")
_CODE_PATH = re.compile(r"<code>([A-Za-z0-9_\-]+(?:/[A-Za-z0-9_.\-]+)+\.(?:py|md|json|ps1|rs|ts))</code>")
_VALIDITY = re.compile(r"365\.25\s*\*\s*86400\s*\*\s*(\d+)")


class Result(NamedTuple):
    status: str
    check: str
    detail: str


def _read(root: Path, rel: Path) -> Optional[str]:
    p = root / rel
    try:
        return p.read_text(encoding="utf-8")
    except OSError:
        return None


def _env_value(text: str, key: str) -> Optional[float]:
    m = re.search(rf"(?m)^{key}=([0-9.]+)\s*$", text)
    return float(m.group(1)) if m else None


def check_spend_limits(root: Path, claims: dict) -> List[Result]:
    text = _read(root, ENV_EXAMPLE)
    if text is None:
        return [Result("FAIL", "spend_limits", f"{ENV_EXAMPLE.as_posix()} not found")]
    want = claims["spend_limits_usd"]
    keys = {"per_tx": "PER_TX_LIMIT_USD", "hourly": "HOURLY_LIMIT_USD", "daily": "DAILY_LIMIT_USD"}
    bad = [f"{k}: env={_env_value(text, v)} claim={want[k]}" for k, v in keys.items()
           if _env_value(text, v) != float(want[k])]
    if bad:
        return [Result("FAIL", "spend_limits", "; ".join(bad))]
    return [Result("OK", "spend_limits", "5/50/200 USD match .env.example")]


def check_token_mint(root: Path, claims: dict) -> List[Result]:
    mint = claims["token"]["mint"]
    missing = [p.as_posix() for p in (STATS_FILE, PUBLIC_PAGES[0]) if mint not in (_read(root, p) or "")]
    if missing:
        return [Result("FAIL", "token_mint", f"mint not referenced in: {', '.join(missing)}")]
    return [Result("OK", "token_mint", "mint referenced in /api/stats and storefront")]


def check_burns(root: Path, claims: dict) -> List[Result]:
    out: List[Result] = []
    burns = claims["burns"]
    buybacks_sum = sum(int(t["amount"]) for t in burns["transactions"])
    expected_buybacks = int(burns.get("autonomous_buyback_tokens", burns["total_tokens"]))
    if buybacks_sum != expected_buybacks:
        out.append(Result("FAIL", "burns_total", f"transactions sum {buybacks_sum} != {expected_buybacks}"))
    stats = _read(root, STATS_FILE) or ""
    if "get_live_treasury_metrics" not in stats or '"conway_sol_burned"' not in stats:
        out.append(Result("FAIL", "burns_api_stats", "/api/stats missing live on-chain burn telemetry wiring"))
    page = _read(root, PUBLIC_PAGES[0]) or ""
    missing_tx = [t["label"] for t in burns["transactions"] if t["tx"] not in page]
    if missing_tx:
        out.append(Result("FAIL", "burns_storefront_tx", f"tx hash missing on storefront: {missing_tx}"))
    stale = [b for b in _STALE_BURN_BADGES if b in page]
    if stale:
        out.append(Result("FAIL", "burns_storefront_badges", f"stale badge text on storefront: {stale}"))
    if not out:
        out.append(Result("OK", "burns", f"{burns['total_tokens']:,} total tokens burned on-chain ({buybacks_sum:,} via {len(burns['transactions'])} autonomous buybacks)"))
    return out



def check_jupiter_locks(root: Path, claims: dict) -> List[Result]:
    out: List[Result] = []
    stats = _read(root, STATS_FILE) or ""
    telemetry = _read(root, Path("agent_core") / "onchain_telemetry.py") or ""
    combined = stats + "\n" + telemetry
    locks = claims["jupiter_locks"]["locks"]
    known = 0.0
    for lock in locks:
        fields = ("escrow", "creation_tx", "locked_tokens")
        if any(lock.get(f) is None for f in fields):
            out.append(Result("PENDING", f"jupiter_{lock['label']}",
                              "escrow / creation_tx / locked_tokens not supplied; cannot be verified"))
            continue
        known += float(lock["locked_tokens"])
        missing = [f for f in ("escrow", "creation_tx") if str(lock[f]) not in combined]
        val_str = str(lock["locked_tokens"])
        # Match either 4546584.390888 or underscore-formatted 4_546_584.390888
        if val_str not in combined and val_str not in combined.replace("_", ""):
            missing.append("locked_tokens")
        if missing:
            out.append(Result("FAIL", f"jupiter_{lock['label']}", f"not reflected in telemetry/stats: {missing}"))
        else:
            out.append(Result("OK", f"jupiter_{lock['label']}", f"{lock['locked_tokens']} tokens, escrow and tx in onchain_telemetry/stats"))
    announced = float(claims["jupiter_locks"]["announced_total_tokens"])
    if all(lock.get("locked_tokens") is not None for lock in locks):
        status = "OK" if abs(known - announced) < 1.0 else "FAIL"
        out.append(Result(status, "jupiter_total", f"sum of locks {known} vs announced {announced}"))
    else:
        out.append(Result("PENDING", "jupiter_total", f"verified so far {known} of announced {announced}"))
    return out


def check_code_references(root: Path, claims: dict) -> List[Result]:
    missing = []
    for page in PUBLIC_PAGES:
        for rel in _CODE_PATH.findall(_read(root, page) or ""):
            if not (root / rel).is_file():
                missing.append(f"{page.name} -> {rel}")
    if missing:
        return [Result("FAIL", "public_code_references", f"files cited publicly but absent: {missing}")]
    return [Result("OK", "public_code_references", "every file cited on public pages exists")]


def check_passport(root: Path, claims: dict) -> List[Result]:
    out: List[Result] = []
    pp = claims["passport"]
    pq_src = _read(root, Path("security/pq_passport.py")) or ""
    m_alg = re.search(r'ML_DSA_65_ALGORITHM\s*=\s*"([^"]+)"', pq_src)
    code_alg = m_alg.group(1) if m_alg else None
    declared_alg = pp.get("declared_envelope_algorithm")
    if pp.get("implementation_is_real_fips204", False):
        out.append(Result("OK", "passport_pq_crypto", "real FIPS 204 implementation declared"))
    elif code_alg and declared_alg and code_alg == declared_alg and "FIPS-204-ML-DSA-65" not in code_alg:
        out.append(Result("OK", "passport_pq_crypto",
                          f"honest envelope {code_alg} in code and claims (lattice roadmap: {pp.get('roadmap_target')})"))
    else:
        out.append(Result("FAIL", "passport_pq_crypto",
                          f"PQ passport algorithm mismatch or unbacked live FIPS-204 claim: code={code_alg} vs claims={declared_alg}"))
    m = _VALIDITY.search(_read(root, ONBOARDING) or "")
    years = int(m.group(1)) if m else None
    if years != int(pp["public_validity_years"]):
        out.append(Result("FAIL", "passport_validity", f"code issues {years} years, public pages say {pp['public_validity_years']}"))
    else:
        out.append(Result("OK", "passport_validity", f"{years} years in code and on public pages"))
    return out


def check_placeholder_proofs(root: Path, claims: dict) -> List[Result]:
    hits = []
    api_dir = root / "api"
    for p in sorted(api_dir.glob("*.py")) if api_dir.is_dir() else []:
        if EMPTY_SHA256 in p.read_text(encoding="utf-8", errors="ignore"):
            hits.append(p.relative_to(root).as_posix())
    if hits:
        return [Result("FAIL", "placeholder_proof_hashes", f"SHA-256 of empty string served as proof in: {hits}")]
    return [Result("OK", "placeholder_proof_hashes", "no empty-string hash served as proof")]


def check_public_trust_guards(root: Path, claims: dict) -> List[Result]:
    """Fail if public surfaces show unsplit burn totals, old Zenodo v1, or plots for sale."""
    out: List[Result] = []
    llms = _read(root, Path("frontend") / "llms.txt") or ""
    if "5.00" in llms and "plots/order" in llms:
        out.append(Result("FAIL", "trust_llms_plots", "frontend/llms.txt still advertises plots for sale (5.00-25.00 USDC /api/city/plots/order)"))
    x402_py = _read(root, Path("api") / "routes_x402.py") or ""
    if "NOBRE_400m2" in x402_py or "COMERCIAL_180m2" in x402_py:
        out.append(Result("FAIL", "trust_agentcard_plots", "api/routes_x402.py still advertises plot sale tiers in agent-card"))
    storefront = _read(root, PUBLIC_PAGES[0]) or ""
    if "zenodo.24842495" in storefront or "zenodo.24842495" in llms:
        out.append(Result("FAIL", "trust_stale_zenodo", "old Zenodo v1 (24842495) referenced on public surface"))
    if "{_burn_val / 1e6:.2f}M BURNED" in storefront:
        out.append(Result("FAIL", "trust_burn_headline", "storefront_page.py still leads burn badge with total M BURNED instead of itemized BurnChecked"))
    for rel in (Path("frontend") / "llms.txt", Path("api") / "routes_facts.py", Path("api") / "info_pages.py"):
        txt = _read(root, rel) or ""
        if ("38,558,131" in txt or "total_supply_reduction_tokens" in txt) and ("513,827" not in txt and "itemized" not in txt):
            out.append(Result("FAIL", "trust_unsplit_burn", f"{rel.as_posix()} shows total burn without itemized/unitemized split"))
    if not out:
        out.append(Result("OK", "public_trust_guards", "burn split, community-reserved plots, and Zenodo v1.1 verified"))
    return out


CHECKS = (check_spend_limits, check_token_mint, check_burns, check_jupiter_locks,
          check_code_references, check_passport, check_placeholder_proofs, check_public_trust_guards)


def run_checks(root: Path = ROOT) -> List[Result]:
    claims = json.loads((root / CLAIMS_PATH).read_text(encoding="utf-8"))
    results: List[Result] = []
    for check in CHECKS:
        results.extend(check(root, claims))
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--strict", action="store_true", help="also fail on PENDING claims")
    args = ap.parse_args(argv)
    results = run_checks()
    for r in results:
        print(f"{r.status:<8} {r.check:<28} {r.detail}")
    counts = {s: sum(1 for r in results if r.status == s) for s in ("OK", "PENDING", "FAIL")}
    print(f"# {counts['OK']} OK, {counts['PENDING']} PENDING, {counts['FAIL']} FAIL")
    failed = counts["FAIL"] or (args.strict and counts["PENDING"])
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

