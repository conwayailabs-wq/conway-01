"""
miner_onboarding/routes_miner.py
================================
FastAPI routes exposing the complete machine onboarding flow, transparency dashboard,
terms of service, and variance reconciliation reports.
"""
from __future__ import annotations

from collections import OrderedDict
import threading
import time
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from miner_onboarding.onboarding_service import OnboardingService, OnboardingError, CONWAY_AGENT_MONERO_WALLET
from security.auth import require_operator
from miner_onboarding.pricing_policy import (
    DEFAULT_TEST_FEE_USD,
    DEFAULT_PASSPORT_PRICE_USD,
    DEFAULT_CARD_PRICE_USD,
    DEFAULT_TARGET_QUOTA_USD,
    MINIMUM_HASHRATE_HPS
)

router = APIRouter(prefix="/api/miner", tags=["Machine Onboarding & Mining Payment"])
service = OnboardingService()

_MINER_REG_RATE_LOCK = threading.Lock()
_MINER_REG_IP_HISTORY: OrderedDict[str, list[float]] = OrderedDict()
_MINER_REG_MAX_IPS = 4096
_MINER_REG_RATE_WINDOW_SEC = 3600.0
_MINER_REG_RATE_MAX_PER_WINDOW = 20


def _check_miner_register_rate_limit(request: Request = None) -> None:
    if request is None:
        return
    ip = getattr(getattr(request, "client", None), "host", None) or "unknown"
    now = time.time()
    cutoff = now - _MINER_REG_RATE_WINDOW_SEC
    with _MINER_REG_RATE_LOCK:
        hist = [ts for ts in _MINER_REG_IP_HISTORY.get(ip, []) if ts >= cutoff]
        if len(hist) >= _MINER_REG_RATE_MAX_PER_WINDOW:
            raise HTTPException(
                status_code=429,
                detail="Too many machine registration attempts from this IP. Please retry later.",
            )
        hist.append(now)
        _MINER_REG_IP_HISTORY[ip] = hist
        _MINER_REG_IP_HISTORY.move_to_end(ip)
        while len(_MINER_REG_IP_HISTORY) > _MINER_REG_MAX_IPS:
            _MINER_REG_IP_HISTORY.popitem(last=False)


class MachineRegistrationRequest(BaseModel):
    monero_payout_wallet: str = Field(..., min_length=10, max_length=160, description="Endereço de recebimento Monero do minerador")
    solana_delivery_wallet: str = Field(..., min_length=10, max_length=80, description="Chave pública Solana para receber o Passaporte e Cartão")


class TestBatterySubmissionRequest(BaseModel):
    miner_id: str = Field(..., min_length=3, max_length=80)
    hashrate_hps: float = Field(..., ge=0.0, le=1e12, description="Hashrate médio demonstrado no benchmark (H/s)")
    client_version: str = Field(..., min_length=1, max_length=120, description="Versão do software minerador (ex: XMRig 6.22.2)")
    latency_ms: float = Field(..., ge=0.0, le=60000.0, description="Latência média de rede medida em ms")
    payment_signature: str = Field(..., min_length=1, max_length=256, description="Assinatura da transação x402 de pagamento da taxa de teste (USDC)")


@router.get("/terms")
def get_onboarding_terms() -> Dict[str, Any]:
    """Return institutional transparency terms accepted by miners prior to onboarding."""
    return {
        "title": "Machine Onboarding and Mining Terms · Conway Autonomous Sovereign Agent",
        "version": "1.1.0-p2pool",
        "published_at": "2026-12-14T00:00:00Z",
        "clauses": [
            {
                "clause_id": 1,
                "title": "Pre-Onboarding Hardware and Connectivity Check",
                "content": f"Each machine executes a capacity and connectivity check. Verification fee ({DEFAULT_TEST_FEE_USD:.2f} USDC) is settled via the x402 protocol."
            },
            {
                "clause_id": 2,
                "title": "Mining Credit Accounting (Roadmap / Disabled Proxy)",
                "content": f"When the Stratum onboarding proxy is enabled, contributed hashrate is directed to the Conway Agent operator address ({CONWAY_AGENT_MONERO_WALLET[:16]}...) on P2Pool. Stratum shares are not confirmed XMR payouts."
            },
            {
                "clause_id": 3,
                "title": "Target Quota Reference",
                "content": f"Reference onboarding target: Sovereign Passport ({DEFAULT_PASSPORT_PRICE_USD:.2f} USDC) and Agent Card ({DEFAULT_CARD_PRICE_USD:.2f} USDC), totaling {DEFAULT_TARGET_QUOTA_USD:.2f} USDC (subject to active PoW Passport policy)."
            },
            {
                "clause_id": 4,
                "title": "Self-Directed Mining",
                "content": "Miners always retain full control over their own mining software and payout destinations outside any opt-in onboarding flow."
            },
            {
                "clause_id": 5,
                "title": "Variance Disclosure",
                "content": "P2Pool PPLNS payouts depend on both sidechain share discovery and Monero mainchain block discovery. No fixed return or profitability is promised."
            }
        ]
    }


@router.post("/register")
def register_machine(req: MachineRegistrationRequest, request: Request = None) -> Dict[str, Any]:
    """Registra uma nova máquina e gera o ID único de minerador."""
    _check_miner_register_rate_limit(request)
    try:
        return service.register_machine(
            monero_payout_wallet=req.monero_payout_wallet,
            solana_delivery_wallet=req.solana_delivery_wallet
        )
    except OnboardingError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/test-battery")
def submit_test_battery(req: TestBatterySubmissionRequest) -> Dict[str, Any]:
    """Submete a bateria de testes e verifica o pagamento x402 da taxa de teste."""
    try:
        res = service.submit_test_battery(
            miner_id=req.miner_id,
            hashrate_hps=req.hashrate_hps,
            client_version=req.client_version,
            latency_ms=req.latency_ms,
            payment_signature=req.payment_signature
        )
        if not res.get("success"):
            raise HTTPException(status_code=422, detail=res.get("rejection_reason"))
        return res
    except OnboardingError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/status/{miner_id}")
def get_miner_status(miner_id: str) -> Dict[str, Any]:
    """Dashboard transparente do minerador: status, progresso para quitação e destino atual do hashrate."""
    try:
        return service.get_miner_public_status(miner_id)
    except OnboardingError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/variance")
def get_variance_report() -> Dict[str, Any]:
    """Public variance reconciliation status derived from the authoritative MiningStateSnapshot."""
    from miner_onboarding.p2pool_telemetry import get_mining_state_snapshot

    snap = get_mining_state_snapshot(use_cache=True)
    sc = snap.get("p2pool_sidechain") or {}
    recon = snap.get("reconciliation") or {}
    return {
        "status": snap.get("overall_status", "UNKNOWN"),
        "source_confidence": (snap.get("source_health") or {}).get("confidence", "LOW"),
        "p2pool_sidechain": sc.get("name", "UNKNOWN"),
        "sidechain_difficulty": sc.get("sidechain_difficulty"),
        "pplns_window_size": sc.get("pplns_window_size"),
        "tail_emission_reward_reference": "0.6 XMR",
        "reconciliation_lag_blocks": recon.get("lag_blocks"),
        "reconciliation_stale": recon.get("stale"),
        "timestamp": time.time(),
    }


@router.get("/reconciliation/daily")
def get_daily_financial_reconciliation(
    date: Optional[str] = None,
    recompute: bool = False
) -> Dict[str, Any]:
    """
    Retorna o relatório diário auditável consolidado de mineração, variância P2Pool,
    vendas x402 e buyback com selo criptográfico SHA-256.
    Formato da data: YYYY-MM-DD (padrão: hoje em UTC).
    """
    from finance.daily_reconciliation_ledger import DailyReconciliationLedger
    ledger = DailyReconciliationLedger()
    try:
        if date and not recompute:
            persisted = ledger.get_persisted_day(date)
            if persisted:
                return persisted
        return ledger.compute_daily_reconciliation(target_date=date, persist=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/leaderboard")
def get_miner_leaderboard() -> Dict[str, Any]:
    """
    Leaderboard público gamificado dos mineradores ativos.
    Exibe ranking, shares aceitos, badges de tier e distribuição semanal de $Conway-Sol.
    """
    from miner_onboarding.leaderboard_service import LeaderboardRewardEngine
    engine = LeaderboardRewardEngine()
    return engine.get_live_leaderboard()


@router.get("/pool-stats")
def get_pool_directory_stats() -> Dict[str, Any]:
    """
    Estatísticas padronizadas da pool para indexadores como MiningPoolStats e P2Pool.observer.
    """
    from miner_onboarding.leaderboard_service import LeaderboardRewardEngine
    engine = LeaderboardRewardEngine()
    return engine.get_pool_directory_stats()


@router.post("/snapshot")
def trigger_leaderboard_snapshot(_auth: None = Depends(require_operator)) -> Dict[str, Any]:
    """
    Sela o snapshot criptográfico da época semanal com os ganhadores do airdrop.
    """
    from miner_onboarding.leaderboard_service import LeaderboardRewardEngine
    engine = LeaderboardRewardEngine()
    return engine.snapshot_epoch()



