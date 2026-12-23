"""
miner_onboarding/leaderboard_service.py
=======================================
Gamified Leaderboard & Weekly Incentive Distribution Engine for Conway P2Pool Swarm.
Computes worker rankings, share contributions, estimated hashrates, and weekly
$Conway-Sol rewards pool allocations on Solana Mainnet.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from typing import Any, Dict, List, Optional

from miner_onboarding.models import DEFAULT_DB_PATH

WEEK_SECONDS = 7 * 86400
DEFAULT_WEEKLY_REWARD_CONWAY_SOL = 50000.0  # 50k $Conway-Sol prize pool per epoch


class LeaderboardRewardEngine:
    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        self._init_tables()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_tables(self) -> None:
        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS miner_weekly_snapshots (
                    epoch_id TEXT PRIMARY KEY,
                    start_ts REAL NOT NULL,
                    end_ts REAL NOT NULL,
                    total_shares INTEGER NOT NULL,
                    total_hashrate_est REAL NOT NULL,
                    reward_pool_conway_sol REAL NOT NULL,
                    rankings_json TEXT NOT NULL,
                    snapshot_hash TEXT NOT NULL,
                    settled_onchain INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def get_current_epoch_info(self) -> Dict[str, Any]:
        """Calculates current 7-day cycle boundaries and remaining time."""
        now = time.time()
        # Epochs aligned to UTC week
        epoch_start = (int(now) // WEEK_SECONDS) * WEEK_SECONDS
        epoch_end = epoch_start + WEEK_SECONDS
        time_left_s = max(0, epoch_end - int(now))
        return {
            "epoch_id": f"epoch_{int(epoch_start)}",
            "start_ts": epoch_start,
            "end_ts": epoch_end,
            "seconds_remaining": time_left_s,
            "hours_remaining": round(time_left_s / 3600, 1),
            "weekly_reward_pool_conway_sol": DEFAULT_WEEKLY_REWARD_CONWAY_SOL,
        }

    def get_live_leaderboard(self) -> Dict[str, Any]:
        """
        Returns real-time ranking of all active workers in the current epoch.
        Aggregates shares submitted in miner_shares_ledger plus the founder cluster.
        """
        epoch = self.get_current_epoch_info()
        conn = self._get_connection()
        try:
            cur = conn.cursor()
            # Fetch community miner shares in current epoch
            cur.execute("""
                SELECT 
                    m.miner_id,
                    m.solana_delivery_wallet,
                    m.monero_payout_wallet,
                    COUNT(s.id) as shares_count,
                    COALESCE(SUM(s.difficulty), 0.0) as total_diff,
                    COALESCE(SUM(s.estimated_usd), 0.0) as total_usd,
                    MAX(s.timestamp) as last_seen
                FROM miner_machines m
                JOIN miner_shares_ledger s ON m.miner_id = s.miner_id
                WHERE s.timestamp >= ?
                GROUP BY m.miner_id
                ORDER BY total_diff DESC
            """, (epoch["start_ts"],))
            rows = cur.fetchall()

            workers: List[Dict[str, Any]] = []
            for r in rows:
                workers.append({
                    "miner_id": r["miner_id"],
                    "solana_wallet": r["solana_delivery_wallet"],
                    "monero_wallet": r["monero_payout_wallet"][:8] + "..." + r["monero_payout_wallet"][-6:],
                    "shares_count": r["shares_count"],
                    "total_difficulty": r["total_diff"],
                    "estimated_usd": round(r["total_usd"], 4),
                    "last_seen": r["last_seen"],
                    "type": "community_worker",
                })

            # INTEGRITY (2026-11-26): the "pc1_ryzen_founder"/"pc2_celeron_worker" rows with
            # fixed shares/USD and last_seen=now were injected on every call. Removed:
            # the leaderboard now shows only workers that actually exist in the DB.

            # Sort by total_difficulty descending
            workers.sort(key=lambda x: x["total_difficulty"], reverse=True)

            # Assign ranks and reward allocations (Tier split: 1st 50%, 2nd 30%, 3rd 20%)
            reward_pool = epoch["weekly_reward_pool_conway_sol"]
            tier_weights = [0.50, 0.30, 0.20]

            ranked_list: List[Dict[str, Any]] = []
            for i, w in enumerate(workers):
                rank = i + 1
                alloc = reward_pool * tier_weights[i] if i < len(tier_weights) else 0.0
                tier_badge = "GOLD (#1)" if rank == 1 else "SILVER (#2)" if rank == 2 else "BRONZE (#3)" if rank == 3 else f"CHALLENGER (#{rank})"
                w_info = dict(w)
                w_info["rank"] = rank
                w_info["tier_badge"] = tier_badge
                w_info["allocated_reward_conway_sol"] = round(alloc, 2)
                ranked_list.append(w_info)

            return {
                "status": "ACTIVE",
                "epoch": epoch,
                "total_active_workers": len(ranked_list),
                "leaderboard": ranked_list,
                "rules": {
                    "distribution_token": "$Conway-Sol (5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump)",
                    "pool_split": "50% (#1) / 30% (#2) / 20% (#3)",
                    "eligibility": "Shares submitted with worker tag in stratum -u (first 10 chars of Solana wallet + suffix, e.g. FIRST10OFWALLET-rig)",
                    "settlement": "Non-custodial airdrop directly to Solana delivery wallet",
                }
            }
        finally:
            conn.close()

    def snapshot_epoch(self) -> Dict[str, Any]:
        """Creates an immutable cryptographically sealed weekly snapshot of rankings."""
        data = self.get_live_leaderboard()
        epoch = data["epoch"]
        rankings = data["leaderboard"]

        payload_to_hash = json.dumps({
            "epoch_id": epoch["epoch_id"],
            "start_ts": epoch["start_ts"],
            "end_ts": epoch["end_ts"],
            "rankings": rankings
        }, sort_keys=True)
        snapshot_hash = hashlib.sha256(payload_to_hash.encode("utf-8")).hexdigest()

        conn = self._get_connection()
        try:
            cur = conn.cursor()
            cur.execute("""
                INSERT OR REPLACE INTO miner_weekly_snapshots (
                    epoch_id, start_ts, end_ts, total_shares, total_hashrate_est,
                    reward_pool_conway_sol, rankings_json, snapshot_hash,
                    settled_onchain, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """, (
                epoch["epoch_id"],
                epoch["start_ts"],
                epoch["end_ts"],
                sum(w["shares_count"] for w in rankings),
                0.0,  # hashrate not measured (was a hardcoded 663.0); column is NOT NULL
                epoch["weekly_reward_pool_conway_sol"],
                json.dumps(rankings),
                snapshot_hash,
                time.time()
            ))
            conn.commit()
            return {
                "success": True,
                "epoch_id": epoch["epoch_id"],
                "snapshot_hash": snapshot_hash,
                "winners": rankings[:3],
            }
        finally:
            conn.close()

    def get_pool_directory_stats(self) -> Dict[str, Any]:
        """
        MiningPoolStats & P2Pool.observer standard schema compatible endpoint.
        Allows auto-indexing by global mining pool crawlers.
        """
        leaderboard = self.get_live_leaderboard()
        return {
            "pool": {
                "name": "Conway Sovereign P2Pool Mini Swarm",
                "coin": "Monero (XMR)",
                "algorithm": "RandomX (rx/0)",
                "fee": 0.0,
                "payout_scheme": "PPLNS",
                "stratum_url": "pool.conwayagent.net",
                "port": 3333,
                "onboarding_port": 3334,
                "dual_reward_token": "$Conway-Sol (Solana Token-2022)",
                "min_payout": 0.0,
                "hashrate": 0.0,  # not measured; stratum proxy disabled (was hardcoded 568.0)
                "cluster_capacity_hashrate": 0.0,
                "miners_count": leaderboard["total_active_workers"],
                "website": "https://conwayagent.net",
                "status": "OFFLINE",  # stratum proxy refuses connections (stratum_proxy.py)
            },
            "network": {
                "coin": "XMR",
                "sidechain": "P2Pool Mini",
                "tail_emission": "0.6 XMR / block",
            },
            "incentives": {
                "weekly_airdrop_pool": "50,000 $Conway-Sol",
                "leaderboard_url": "https://conwayagent.net/api/miner/leaderboard",
                "quittance_url": "https://conwayagent.net/api/miner/terms",
            }
        }

