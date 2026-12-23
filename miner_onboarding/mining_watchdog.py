"""M5 — Autonomous Mining Watchdog with Bounded Recovery & Human Escalation.

Evaluates MiningStateSnapshot + host resource telemetry against 9 explicit
failure conditions:
  1. MINER_STOPPED
  2. ZERO_HASHRATE (unexpected 0 H/s while active for >= 3 consecutive cycles)
  3. STALE_JOBS (ZMQ silent > 180s or VPS telemetry stale > 300s)
  4. HIGH_REJECT_RATE (rejected delta / total delta > 5% with >= 20 shares)
  5. P2POOL_DISCONNECTED (VPS P2Pool offline or 0 P2P peers)
  6. MONEROD_UNSYNCED (local monerod unsynced > 5 blocks when online)
  7. MEMORY_EXHAUSTION (available RAM < 1500 MB for >= 3 cycles)
  8. EXCESSIVE_TEMPERATURE (CPU temp > 85.0 C when sensor available)
  9. RESTART_LOOP (circuit breaker: max 3 restarts per 3600s -> HALTED_NEEDS_HUMAN)

Security invariants:
  - NEVER modifies wallet addresses, pool URLs, or signer/treasury credentials.
  - Only emits actions from ALLOWED_ACTIONS.
  - Opt-in via CONWAY_MINING_WATCHDOG_ENABLED=true (fail-safe disabled by default).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

ALLOWED_ACTIONS = frozenset({
    "NOOP",
    "PAUSE_XMRIG",
    "RESTART_XMRIG",
    "ALERT_HUMAN",
    "HALT_NEEDS_HUMAN",
})

BACKOFF_SECONDS = (30, 120, 300)


def is_mining_watchdog_enabled() -> bool:
    return (os.getenv("CONWAY_MINING_WATCHDOG_ENABLED", "false") or "").strip().lower() == "true"


@dataclass
class WatchdogConfig:
    max_restarts_per_hour: int = 3
    zero_hashrate_streak_limit: int = 3
    low_ram_mb_threshold: int = 1500
    low_ram_streak_limit: int = 3
    max_temp_c: float = 85.0
    max_zmq_silent_sec: int = 180
    max_vps_age_sec: int = 300
    max_reject_ratio: float = 0.05
    min_shares_for_reject_check: int = 20
    max_monerod_lag_blocks: int = 5


@dataclass
class WatchdogState:
    restart_timestamps: List[float] = field(default_factory=list)
    zero_hashrate_streak: int = 0
    low_ram_streak: int = 0
    prev_accepted: Optional[int] = None
    prev_rejected: Optional[int] = None
    halted_needs_human: bool = False
    last_restart_ts: float = 0.0


class AutonomousMiningWatchdog:
    """Bounded finite-state watchdog for ConwayAI's Monero mining stack."""

    def __init__(self, config: Optional[WatchdogConfig] = None) -> None:
        self.config = config or WatchdogConfig()
        self.state = WatchdogState()

    def _prune_restarts(self, now: float) -> None:
        cutoff = now - 3600.0
        self.state.restart_timestamps = [ts for ts in self.state.restart_timestamps if ts >= cutoff]

    def _request_restart(self, now: float, anomalies: List[str]) -> Dict[str, Any]:
        self._prune_restarts(now)
        if len(self.state.restart_timestamps) >= self.config.max_restarts_per_hour:
            self.state.halted_needs_human = True
            anomalies.append("RESTART_LOOP")
            return self._decision(
                action="HALT_NEEDS_HUMAN",
                severity="CRITICAL",
                anomalies=anomalies,
                escalate_human=True,
                backoff_sec=0,
                reason=f"Circuit breaker tripped: >= {self.config.max_restarts_per_hour} restarts within 1h.",
            )
        attempt_idx = len(self.state.restart_timestamps)
        backoff = BACKOFF_SECONDS[min(attempt_idx, len(BACKOFF_SECONDS) - 1)]
        if self.state.last_restart_ts > 0 and (now - self.state.last_restart_ts) < backoff:
            return self._decision(
                action="ALERT_HUMAN",
                severity="WARNING",
                anomalies=anomalies,
                escalate_human=False,
                backoff_sec=int(backoff - (now - self.state.last_restart_ts)),
                reason="Restart deferred due to exponential backoff cooldown.",
            )
        self.state.restart_timestamps.append(now)
        self.state.last_restart_ts = now
        return self._decision(
            action="RESTART_XMRIG",
            severity="WARNING",
            anomalies=anomalies,
            escalate_human=False,
            backoff_sec=backoff,
            reason=f"Bounded recovery restart {len(self.state.restart_timestamps)}/{self.config.max_restarts_per_hour}.",
        )

    @staticmethod
    def _decision(
        *,
        action: str,
        severity: str,
        anomalies: List[str],
        escalate_human: bool,
        backoff_sec: int,
        reason: str,
    ) -> Dict[str, Any]:
        assert action in ALLOWED_ACTIONS, f"Disallowed watchdog action: {action}"
        return {
            "action": action,
            "severity": severity,
            "anomalies": sorted(set(anomalies)),
            "escalate_human": escalate_human,
            "backoff_sec": backoff_sec,
            "reason": reason,
            "wallet_mutation_allowed": False,
        }

    def evaluate(
        self,
        snapshot: Dict[str, Any],
        *,
        avail_ram_mb: Optional[int] = None,
        cpu_temp_c: Optional[float] = None,
        now_ts: Optional[float] = None,
    ) -> Dict[str, Any]:
        now = float(now_ts if now_ts is not None else time.time())
        if self.state.halted_needs_human:
            return self._decision(
                action="HALT_NEEDS_HUMAN",
                severity="CRITICAL",
                anomalies=["RESTART_LOOP"],
                escalate_human=True,
                backoff_sec=0,
                reason="Watchdog halted after restart loop; manual operator reset required.",
            )

        anomalies: List[str] = []
        pc1 = snapshot.get("pc1_miner") or {}
        vps = snapshot.get("vps_p2pool") or {}
        sc = snapshot.get("p2pool_sidechain") or {}
        monerod = snapshot.get("local_monerod") or {}
        shares = snapshot.get("shares") or {}

        # 1. Excessive temperature (highest hardware safety priority)
        if cpu_temp_c is not None and cpu_temp_c > self.config.max_temp_c:
            anomalies.append("EXCESSIVE_TEMPERATURE")
            return self._decision(
                action="PAUSE_XMRIG",
                severity="CRITICAL",
                anomalies=anomalies,
                escalate_human=True,
                backoff_sec=600,
                reason=f"CPU temperature {cpu_temp_c:.1f}C exceeded {self.config.max_temp_c:.1f}C safety limit.",
            )

        # 2. Memory exhaustion (3-cycle hysteresis)
        if avail_ram_mb is not None and avail_ram_mb > 0 and avail_ram_mb < self.config.low_ram_mb_threshold:
            self.state.low_ram_streak += 1
            if self.state.low_ram_streak >= self.config.low_ram_streak_limit:
                anomalies.append("MEMORY_EXHAUSTION")
                return self._decision(
                    action="PAUSE_XMRIG",
                    severity="WARNING",
                    anomalies=anomalies,
                    escalate_human=True,
                    backoff_sec=300,
                    reason=f"Available RAM {avail_ram_mb} MB < {self.config.low_ram_mb_threshold} MB for {self.state.low_ram_streak} cycles.",
                )
        else:
            self.state.low_ram_streak = 0

        # 3. P2Pool disconnected
        if vps.get("host_configured") and vps.get("status") == "OFFLINE":
            anomalies.append("P2POOL_DISCONNECTED")
        if sc.get("peers_total") is not None and int(sc.get("peers_total")) == 0:
            anomalies.append("P2POOL_DISCONNECTED")

        # 4. Monero daemon unsynced (only when local daemon is running/degraded)
        if monerod.get("source") not in (None, "unavailable"):
            h = monerod.get("height")
            th = monerod.get("target_height")
            if monerod.get("synced") is False and h is not None and th is not None and (int(th) - int(h)) > self.config.max_monerod_lag_blocks:
                anomalies.append("MONEROD_UNSYNCED")

        # 5. Stale mining jobs / ZMQ silence
        zmq_age = sc.get("zmq_last_active_s")
        if zmq_age is not None and int(zmq_age) > self.config.max_zmq_silent_sec:
            anomalies.append("STALE_JOBS")
        vps_age = vps.get("age_sec")
        if vps_age is not None and float(vps_age) > self.config.max_vps_age_sec:
            anomalies.append("STALE_JOBS")

        # 6. Rejected shares spike
        acc = int(shares.get("accepted") or 0)
        rej = int(shares.get("rejected") or 0)
        if self.state.prev_accepted is not None and self.state.prev_rejected is not None:
            d_acc = max(0, acc - self.state.prev_accepted)
            d_rej = max(0, rej - self.state.prev_rejected)
            d_tot = d_acc + d_rej
            if d_tot >= self.config.min_shares_for_reject_check and (d_rej / d_tot) > self.config.max_reject_ratio:
                anomalies.append("HIGH_REJECT_RATE")
        self.state.prev_accepted = acc
        self.state.prev_rejected = rej

        if "P2POOL_DISCONNECTED" in anomalies or "MONEROD_UNSYNCED" in anomalies:
            return self._decision(
                action="PAUSE_XMRIG",
                severity="WARNING",
                anomalies=anomalies,
                escalate_human=True,
                backoff_sec=120,
                reason="Upstream P2Pool or Monero daemon unavailable/unsynced; pausing miner to avoid invalid work.",
            )

        # 7. Miner stopped
        pc1_status = str(pc1.get("status") or "UNKNOWN")
        if pc1_status == "OFFLINE":
            anomalies.append("MINER_STOPPED")
            return self._request_restart(now, anomalies)

        # 8. Unexpected zero hashrate while active
        hps = float(pc1.get("hashrate_hps") or 0.0)
        if hps <= 0.0:
            self.state.zero_hashrate_streak += 1
            if self.state.zero_hashrate_streak >= self.config.zero_hashrate_streak_limit:
                anomalies.append("ZERO_HASHRATE")
                self.state.zero_hashrate_streak = 0
                return self._request_restart(now, anomalies)
        else:
            self.state.zero_hashrate_streak = 0

        if anomalies:
            return self._decision(
                action="ALERT_HUMAN",
                severity="WARNING",
                anomalies=anomalies,
                escalate_human=True,
                backoff_sec=0,
                reason="Non-fatal mining anomaly detected; alerting operator without restarting.",
            )

        return self._decision(
            action="NOOP",
            severity="OK",
            anomalies=[],
            escalate_human=False,
            backoff_sec=0,
            reason="Mining subsystem healthy.",
        )

