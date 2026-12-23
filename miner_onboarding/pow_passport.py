"""Proof-of-Work for Utility — Community P2Pool contribution tracking & ML-DSA-65 Passport unlock.

Miners pointing XMRig at `pool.conwayagent.net:3333` with `-p <WorkerTag>` contribute
RandomX hashpower directly to Conway's zero-custody Monero treasury. Once a worker tag
accumulates verified Proof-of-Work hashes (`CONWAY_POW_PASSPORT_MIN_HASHES`, default 50,000),
the operator can claim a free Sovereign Machine Passport (`aac_pass_...`, ML-DSA-65 + SHA3-256)
bound to their Solana public key, with zero money custody and zero financial payout promises.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import time
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

from solders.pubkey import Pubkey

from security.pq_passport import (
    ML_DSA_65_ALGORITHM,
    compute_cartorio_seal,
    generate_mldsa65_keypair,
)

_SAFE_WORKER_TAG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,31}$")
POW_PASSPORT_MIN_HASHES = int(os.getenv("CONWAY_POW_PASSPORT_MIN_HASHES", "50000"))
_MAX_TICK_DELTA_S = 120.0

CWP_HASHES_PER_POINT = 10_000
CWP_MONTHLY_SPLIT: Dict[str, int] = {
    "miners_usdc_pct": 50,
    "conway_burn_pct": 30,
    "infra_vps_pct": 20,
}
CWP_TIERS: tuple[Dict[str, Any], ...] = (
    {
        "tier": "BRONZE",
        "min_cwp": 5.0,
        "min_hashes": 50_000,
        "reward": "Passaporte ML-DSA-65 + Badge Bronze (CONWAY-POW)",
    },
    {
        "tier": "SILVER",
        "min_cwp": 50.0,
        "min_hashes": 500_000,
        "reward": "20% desconto USDC em Lotes Season 1 / Outdoors",
    },
    {
        "tier": "GOLD",
        "min_cwp": 200.0,
        "min_hashes": 2_000_000,
        "reward": "Badge Ouro + Voto 3x + Whitelist Mega-Lotes Season 2",
    },
    {
        "tier": "SOVEREIGN",
        "min_cwp": 500.0,
        "min_hashes": 5_000_000,
        "reward": "1 semana de Outdoor gratis na Cidade 3D",
    },
)


def compute_cwp_profile(
    cumulative_hashes: float,
    max_uptime_s: int,
    has_passport: bool = False,
    has_pay_pass: bool = False,
) -> Dict[str, Any]:
    """Compute Conway Power Points (CWP), streak multiplier, current tier, and next milestone."""
    safe_hashes = max(0.0, float(cumulative_hashes or 0.0))
    safe_uptime = max(0, int(max_uptime_s or 0))
    cwp_base = round(safe_hashes / CWP_HASHES_PER_POINT, 2)

    if has_passport and has_pay_pass:
        streak_multiplier = 2.0
    elif safe_uptime >= 7 * 86_400:
        streak_multiplier = 1.5
    elif safe_uptime >= 86_400:
        streak_multiplier = 1.25
    else:
        streak_multiplier = 1.0

    cwp_points = round(cwp_base * streak_multiplier, 2)
    current_tier = "STARTER"
    unlocked_rewards: List[str] = []
    next_tier: Optional[str] = None
    next_tier_cwp: Optional[float] = None

    for tier_spec in CWP_TIERS:
        if cwp_points >= float(tier_spec["min_cwp"]):
            current_tier = str(tier_spec["tier"])
            unlocked_rewards.append(str(tier_spec["reward"]))
        elif next_tier is None:
            next_tier = str(tier_spec["tier"])
            next_tier_cwp = float(tier_spec["min_cwp"])

    if next_tier_cwp and next_tier_cwp > 0:
        next_tier_progress_pct = round(min(100.0, (cwp_points / next_tier_cwp) * 100.0), 1)
    else:
        next_tier_progress_pct = 100.0

    return {
        "cwp_base": cwp_base,
        "streak_multiplier": streak_multiplier,
        "cwp_points": cwp_points,
        "cwp_tier": current_tier,
        "unlocked_rewards": unlocked_rewards,
        "next_tier": next_tier,
        "next_tier_cwp": next_tier_cwp,
        "next_tier_progress_pct": next_tier_progress_pct,
    }


def _worker_has_pay_pass(conn: sqlite3.Connection, passport_id: str) -> bool:
    """Return True iff passport_id belongs to a Solana wallet holding an ACTIVE Conway Pay Pass."""
    clean_pid = (passport_id or "").strip()
    if not clean_pid:
        return False
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "sovereign_agent_passports" not in tables or "conway_pay_passes" not in tables:
            return False
        p_row = conn.execute(
            "SELECT solana_pubkey FROM sovereign_agent_passports WHERE id = ? AND upper(status) = 'ACTIVE' LIMIT 1",
            (clean_pid,),
        ).fetchone()
        if not p_row or not p_row[0]:
            return False
        pay_row = conn.execute(
            "SELECT 1 FROM conway_pay_passes WHERE owner_wallet = ? AND upper(status) = 'ACTIVE' LIMIT 1",
            (str(p_row[0]),),
        ).fetchone()
        return pay_row is not None
    except sqlite3.Error:
        return False


def _resolve_required_hashes(required_hashes: Optional[int] = None) -> int:
    if required_hashes is not None:
        return max(1, int(required_hashes))
    try:
        env_val = int(os.getenv("CONWAY_POW_PASSPORT_MIN_HASHES", str(POW_PASSPORT_MIN_HASHES)))
    except (TypeError, ValueError):
        env_val = POW_PASSPORT_MIN_HASHES
    return max(1, env_val)


def normalize_worker_tag(raw: str) -> str:
    """Validate and normalize a P2Pool `-p <WorkerTag>` identifier."""
    tag = (raw or "").strip()
    if not _SAFE_WORKER_TAG_RE.match(tag):
        raise ValueError(
            "worker_tag must be 3-32 chars (letters, digits, '_' or '-') starting with alphanumeric"
        )
    if tag.lower() == "x":
        raise ValueError("Default worker password 'x' cannot be used as a contributor tag")
    return tag.lower()


def _ensure_pow_credits_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pow_miner_credits (
            worker_tag TEXT PRIMARY KEY,
            display_tag TEXT NOT NULL,
            cumulative_hashes REAL NOT NULL DEFAULT 0.0,
            max_uptime_s INTEGER NOT NULL DEFAULT 0,
            last_hashrate_hps REAL NOT NULL DEFAULT 0.0,
            last_seen_at REAL NOT NULL DEFAULT 0.0,
            passport_id TEXT NOT NULL DEFAULT '',
            claimed_at REAL DEFAULT NULL
        )
        """
    )


def _ensure_sovereign_passports_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sovereign_agent_passports (
            id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            solana_pubkey TEXT NOT NULL,
            card_id TEXT,
            card_masked_pan TEXT,
            pq_algorithm TEXT NOT NULL,
            pq_public_key_hex TEXT NOT NULL,
            attractor_params TEXT NOT NULL,
            poincare_coords TEXT NOT NULL,
            mrz_line1 TEXT NOT NULL,
            mrz_line2 TEXT NOT NULL,
            cartorio_seal TEXT NOT NULL,
            status TEXT DEFAULT 'ACTIVE',
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        )
        """
    )


def sync_pow_credits(
    conn: sqlite3.Connection,
    workers: List[Dict[str, Any]],
    *,
    now: Optional[float] = None,
) -> int:
    """Persist cumulative verified hash estimates for active community worker tags."""
    _ensure_pow_credits_schema(conn)
    if not workers:
        conn.commit()
        return 0

    ts = float(now if now is not None else time.time())
    updated = 0
    for item in workers:
        raw_tag = str(item.get("display_tag") or item.get("worker_tag") or "").strip()
        try:
            norm_tag = normalize_worker_tag(raw_tag)
        except ValueError:
            continue

        hps = max(0.0, float(item.get("hashrate_hps") or 0.0))
        uptime_s = max(0, int(item.get("uptime_s") or 0))
        session_hashes = hps * uptime_s

        row = conn.execute(
            "SELECT cumulative_hashes, max_uptime_s, last_seen_at FROM pow_miner_credits WHERE worker_tag = ?",
            (norm_tag,),
        ).fetchone()
        if row is not None:
            prev_hashes = float(row[0] or 0.0)
            prev_uptime = int(row[1] or 0)
            last_seen = float(row[2] or 0.0)
            delta_s = min(_MAX_TICK_DELTA_S, max(0.0, ts - last_seen)) if last_seen > 0.0 else 0.0
            new_hashes = max(prev_hashes + (hps * delta_s), session_hashes)
            new_uptime = max(prev_uptime, uptime_s)
        else:
            new_hashes = session_hashes
            new_uptime = uptime_s

        conn.execute(
            """
            INSERT INTO pow_miner_credits (
                worker_tag, display_tag, cumulative_hashes, max_uptime_s, last_hashrate_hps, last_seen_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(worker_tag) DO UPDATE SET
                display_tag = excluded.display_tag,
                cumulative_hashes = excluded.cumulative_hashes,
                max_uptime_s = excluded.max_uptime_s,
                last_hashrate_hps = excluded.last_hashrate_hps,
                last_seen_at = excluded.last_seen_at
            """,
            (norm_tag, raw_tag, round(new_hashes, 2), new_uptime, round(hps, 1), ts),
        )
        updated += 1

    conn.commit()
    return updated


def get_pow_progress(
    conn: sqlite3.Connection,
    worker_tag: str,
    *,
    required_hashes: Optional[int] = None,
) -> Dict[str, Any]:
    """Return progress toward free Machine Passport unlock for `worker_tag`."""
    _ensure_pow_credits_schema(conn)
    norm_tag = normalize_worker_tag(worker_tag)
    req = _resolve_required_hashes(required_hashes)

    row = conn.execute(
        """
        SELECT display_tag, cumulative_hashes, max_uptime_s, last_hashrate_hps, passport_id
        FROM pow_miner_credits WHERE worker_tag = ?
        """,
        (norm_tag,),
    ).fetchone()

    if row is None:
        empty_cwp = compute_cwp_profile(0.0, 0, False, False)
        return {
            "worker_tag": norm_tag,
            "display_tag": worker_tag.strip(),
            "observed": False,
            "hashrate_hps": 0.0,
            "uptime_s": 0,
            "cumulative_hashes": 0,
            "required_hashes": req,
            "progress_pct": 0.0,
            "eligible": False,
            "passport_id": "",
            "reward": "Sovereign Machine Passport (ML-DSA-65) + POWER_CONTRIBUTOR badge",
            "rank": None,
            "total_miners": 0,
            "estimated_pool_share_pct": 0.0,
            "monthly_split": dict(CWP_MONTHLY_SPLIT),
            **empty_cwp,
        }

    cum_hashes = int(float(row[1] or 0.0))
    uptime_s = int(row[2] or 0)
    pct = round(min(100.0, (cum_hashes / req) * 100.0), 1)
    passport_id = str(row[4] or "")
    has_pass = bool(passport_id)
    has_pay = _worker_has_pay_pass(conn, passport_id)
    cwp = compute_cwp_profile(cum_hashes, uptime_s, has_passport=has_pass, has_pay_pass=has_pay)

    all_rows = conn.execute(
        "SELECT worker_tag, cumulative_hashes, max_uptime_s, passport_id FROM pow_miner_credits"
    ).fetchall()
    scored: List[tuple[str, float, float]] = []
    for r_tag, r_hashes, r_uptime, r_pid in all_rows:
        r_pid_s = str(r_pid or "")
        r_cwp = compute_cwp_profile(
            float(r_hashes or 0.0),
            int(r_uptime or 0),
            has_passport=bool(r_pid_s),
            has_pay_pass=_worker_has_pay_pass(conn, r_pid_s),
        )
        scored.append((str(r_tag), float(r_cwp["cwp_points"]), float(r_hashes or 0.0)))
    scored.sort(key=lambda item: (item[1], item[2]), reverse=True)
    total_cwp = sum(item[1] for item in scored)
    rank = next((idx + 1 for idx, item in enumerate(scored) if item[0] == norm_tag), None)
    est_share = round((cwp["cwp_points"] / total_cwp) * 100.0, 2) if total_cwp > 0 else 0.0

    return {
        "worker_tag": norm_tag,
        "display_tag": str(row[0] or norm_tag),
        "observed": True,
        "hashrate_hps": round(float(row[3] or 0.0), 1),
        "uptime_s": uptime_s,
        "cumulative_hashes": cum_hashes,
        "required_hashes": req,
        "progress_pct": pct,
        "eligible": cum_hashes >= req,
        "passport_id": passport_id,
        "reward": "Sovereign Machine Passport (ML-DSA-65) + POWER_CONTRIBUTOR badge",
        "rank": rank,
        "total_miners": len(scored),
        "estimated_pool_share_pct": est_share,
        "monthly_split": dict(CWP_MONTHLY_SPLIT),
        **cwp,
    }


def get_pow_leaderboard(conn: sqlite3.Connection, limit: int = 10) -> List[Dict[str, Any]]:
    """Return top P2Pool utility contributors ordered by CWP points & verified hashes (zero IPs)."""
    _ensure_pow_credits_schema(conn)
    safe_limit = max(1, min(50, int(limit)))
    rows = conn.execute(
        """
        SELECT display_tag, cumulative_hashes, max_uptime_s, last_hashrate_hps, passport_id
        FROM pow_miner_credits
        ORDER BY cumulative_hashes DESC, last_seen_at DESC
        """
    ).fetchall()
    scored: List[Dict[str, Any]] = []
    for r in rows:
        pid = str(r[4] or "")
        cum_h = float(r[1] or 0.0)
        up_s = int(r[2] or 0)
        cwp = compute_cwp_profile(
            cum_h,
            up_s,
            has_passport=bool(pid),
            has_pay_pass=_worker_has_pay_pass(conn, pid),
        )
        scored.append(
            {
                "display_tag": str(r[0]),
                "cumulative_hashes": int(cum_h),
                "last_hashrate_hps": round(float(r[3] or 0.0), 1),
                "passport_issued": bool(pid),
                **cwp,
            }
        )
    scored.sort(key=lambda item: (item["cwp_points"], item["cumulative_hashes"]), reverse=True)
    total_cwp = sum(item["cwp_points"] for item in scored)
    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(scored[:safe_limit], start=1):
        item["rank"] = idx
        item["estimated_pool_share_pct"] = round((item["cwp_points"] / total_cwp) * 100.0, 2) if total_cwp > 0 else 0.0
        item["monthly_split"] = dict(CWP_MONTHLY_SPLIT)
        out.append(item)
    return out


def claim_pow_passport(
    conn: sqlite3.Connection,
    worker_tag: str,
    solana_pubkey: str,
    agent_name: str = "",
    *,
    required_hashes: Optional[int] = None,
) -> Dict[str, Any]:
    """Verify PoW threshold and issue an ACTIVE Sovereign Machine Passport (idempotent)."""
    norm_tag = normalize_worker_tag(worker_tag)
    clean_pubkey = (solana_pubkey or "").strip()
    try:
        Pubkey.from_string(clean_pubkey)
    except Exception as exc:
        raise ValueError("Invalid Solana public key") from exc

    req = _resolve_required_hashes(required_hashes)
    _ensure_pow_credits_schema(conn)
    _ensure_sovereign_passports_schema(conn)

    try:
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        _log.debug("pow_passport BEGIN IMMEDIATE skipped: %s", exc)

    row = conn.execute(
        "SELECT cumulative_hashes, passport_id FROM pow_miner_credits WHERE worker_tag = ?",
        (norm_tag,),
    ).fetchone()

    if row is None:
        conn.rollback()
        raise PermissionError(f"Insufficient verified Proof-of-Work hashes (0/{req})")

    cum_hashes = float(row[0] or 0.0)
    existing_passport = str(row[1] or "")
    if existing_passport:
        conn.rollback()
        return {
            "status": "ALREADY_CLAIMED",
            "passport_id": existing_passport,
            "worker_tag": norm_tag,
            "cumulative_hashes": int(cum_hashes),
            "badge": "POWER_CONTRIBUTOR",
        }

    if cum_hashes < req:
        conn.rollback()
        raise PermissionError(
            f"Insufficient verified Proof-of-Work hashes ({int(cum_hashes)}/{req})"
        )

    now = time.time()
    expires = now + (365.25 * 86400 * 25)
    raw_name = re.sub(r"[^A-Za-z0-9_-]", "", (agent_name or "").strip())[:48]
    if raw_name.lower().startswith("conway"):
        raise ValueError("reserved agent name")
    clean_agent_id = raw_name or f"miner_{norm_tag}"
    seed_digest = hashlib.sha256(f"pow:{norm_tag}:{clean_pubkey}".encode("utf-8")).hexdigest()
    passport_id = f"aac_pass_{seed_digest[:12]}"

    pq_pub_hex, _ = generate_mldsa65_keypair()
    cartorio_seal = compute_cartorio_seal(passport_id, clean_agent_id, clean_pubkey, pq_pub_hex)
    clean_mrz_agent = "".join(ch for ch in clean_agent_id.upper() if ch.isalnum())[:20] or "MINER"
    mrz_line1 = f"P<AI<{clean_mrz_agent:<39}"
    mrz_line2 = f"{seed_digest[:10].upper()}<0AI<<<<<{clean_pubkey[:15]}<<<<<<<<<<<"

    conn.execute(
        """
        INSERT OR IGNORE INTO sovereign_agent_passports (
            id, agent_id, solana_pubkey, card_id, card_masked_pan,
            pq_algorithm, pq_public_key_hex, attractor_params, poincare_coords,
            mrz_line1, mrz_line2, cartorio_seal, status, created_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            passport_id,
            clean_agent_id,
            clean_pubkey,
            "",
            "",
            ML_DSA_65_ALGORITHM,
            pq_pub_hex,
            json.dumps({"attractor": "Clifford", "a": -1.4, "b": 1.6, "c": 1.0, "d": 0.7}),
            json.dumps({"radius": 0.5, "theta_rad": 1.2, "manifold": "SO(2,1)/SO(2)"}),
            mrz_line1,
            mrz_line2,
            cartorio_seal,
            "ACTIVE",
            now,
            expires,
        ),
    )
    upd = conn.execute(
        """
        UPDATE pow_miner_credits
        SET passport_id = ?, claimed_at = ?
        WHERE worker_tag = ? AND passport_id = ''
        """,
        (passport_id, now, norm_tag),
    )
    if getattr(upd, "rowcount", 0) != 1:
        conn.rollback()
        existing_row = conn.execute(
            "SELECT passport_id FROM pow_miner_credits WHERE worker_tag = ?",
            (norm_tag,),
        ).fetchone()
        return {
            "status": "ALREADY_CLAIMED",
            "passport_id": str((existing_row or [""])[0]),
            "worker_tag": norm_tag,
            "cumulative_hashes": int(cum_hashes),
            "badge": "POWER_CONTRIBUTOR",
        }

    conn.commit()
    try:
        from security.cartorio_pq_anchor import refresh_cartorio_checkpoint_if_configured
        refresh_cartorio_checkpoint_if_configured(conn)
    except Exception as ckpt_exc:  # noqa: BLE001
        _log.warning("Auto Cartorio checkpoint refresh skipped after PoW claim: %s", ckpt_exc)
    return {
        "status": "ISSUED",
        "passport_id": passport_id,
        "agent_id": clean_agent_id,
        "solana_pubkey": clean_pubkey,
        "pq_algorithm": ML_DSA_65_ALGORITHM,
        "cartorio_seal": cartorio_seal,
        "mrz_line1": mrz_line1,
        "mrz_line2": mrz_line2,
        "worker_tag": norm_tag,
        "cumulative_hashes": int(cum_hashes),
        "badge": "POWER_CONTRIBUTOR",
    }


POW_WALLET_PREFIX_LEN = 10


def pow_claim_message(norm_tag: str, pubkey: str, ts: int) -> bytes:
    return f"conway-pow-claim|{norm_tag}|{pubkey}|{int(ts)}".encode("utf-8")


def verify_pow_claim_proof(norm_tag: str, pubkey: str, ts: int, signature_b64: str, max_skew: int = 300) -> Optional[str]:
    """Return None when the wallet signed this claim, else a short reason."""
    import base64

    try:
        ts_i = int(ts)
    except (TypeError, ValueError):
        return "invalid timestamp"
    if not signature_b64 or ts_i <= 0:
        return "wallet signature required"
    if abs(time.time() - ts_i) > max_skew:
        return "signature expired"
    try:
        from solders.signature import Signature

        sig = Signature.from_bytes(base64.b64decode(signature_b64, validate=True))
        pub = Pubkey.from_string(pubkey)
    except Exception:
        return "invalid wallet or signature encoding"
    if not sig.verify(pub, pow_claim_message(norm_tag, pubkey, ts_i)):
        return "signature does not verify"
    return None


def _exempt_pow_tags() -> Dict[str, str]:
    """CONWAY_POW_EXEMPT_TAGS=tag=wallet,tag2=wallet2 (operator machines; empty by default)."""
    out: Dict[str, str] = {}
    for part in (os.getenv("CONWAY_POW_EXEMPT_TAGS") or "").split(","):
        if "=" not in part:
            continue
        tag, key = part.split("=", 1)
        tag = tag.strip().lower()
        key = key.strip()
        if tag and key:
            out[tag] = key
    return out


def verify_pow_claim_binding(norm_tag: str, display_tag: str, pubkey: str) -> Optional[str]:
    """Bind the worker name to the claiming wallet (case-sensitive prefix of the stored display tag)."""
    exempt = _exempt_pow_tags()
    if norm_tag in exempt:
        return None if exempt[norm_tag] == pubkey else "wallet not authorised for this worker tag"
    prefix = (pubkey or "")[:POW_WALLET_PREFIX_LEN]
    if len(prefix) < POW_WALLET_PREFIX_LEN:
        return "invalid wallet"
    if not (display_tag or "").startswith(prefix):
        return "worker name must start with the first %d characters of the claiming wallet" % POW_WALLET_PREFIX_LEN
    return None
