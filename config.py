import os
import sys
from pathlib import Path
from dotenv import load_dotenv

from security.network import assert_network_allowed, is_mainnet

# Phase R2B security: read secrets EXCLUSIVELY from the repo's .secrets/.env,
# pinned to an absolute path derived from this file.
#   * A bare load_dotenv() would search CWD and parent dirs (CWD-injection:
#     a stray .env elsewhere could inject credentials).
#   * override=False (load_dotenv default): existing OS env vars always win, so
#     test harnesses (tests/conftest.py) may still pin hermetic values.
_SECRETS_ENV = Path(__file__).resolve().parent / ".secrets" / ".env"

# LLM overlay (2026-09-29): non-secret LLM configuration lives in <repo>/llm.env,
# loaded BEFORE .secrets/.env so its values win (load_dotenv never overrides an
# existing key). Only an ALLOWLIST of LLM keys is honoured — anything else in the
# file (e.g. a secret pasted by mistake) is ignored — and the self-modification
# flags can only be switched OFF here, never on. Process env still wins over both.
_LLM_ENV = Path(__file__).resolve().parent / "llm.env"
_LLM_OVERLAY_KEYS = frozenset({
    "LLM_PROVIDER", "LLM_MODEL_NAME", "OLLAMA_BASE_URL", "OLLAMA_MODEL",
    "OLLAMA_TIMEOUT_SEC", "OLLAMA_CONTEXT_CHARS",
    "SELF_CODING_ENABLED", "SELF_IMPROVE_ENABLED", "SOLANA_RADAR_USE_LLM",
    # Non-secret local model names for paid x402 work (2026-11-27).
    "WORK_FULFILLMENT_MODEL", "WORK_FULFILLMENT_FALLBACK_MODEL",
})
_LLM_OVERLAY_DISABLE_ONLY = frozenset({"SELF_CODING_ENABLED", "SELF_IMPROVE_ENABLED", "SOLANA_RADAR_USE_LLM"})


def apply_llm_overlay(path: Path, environ=os.environ) -> list:
    """Apply the allowlisted, non-secret LLM overlay. Returns the keys applied."""
    applied = []
    if not path.is_file():
        return applied
    from dotenv import dotenv_values as _dotenv_values

    for k, v in _dotenv_values(path).items():
        if k not in _LLM_OVERLAY_KEYS or v is None or k in environ:
            continue
        if k in _LLM_OVERLAY_DISABLE_ONLY and v.strip().lower() != "false":
            continue
        environ[k] = v
        applied.append(k)
    return applied


# SANDBOX profile (2026-09-29): <repo>/sandbox.env forces the project's existing
# mock profile and every autonomous money path OFF. Safe values override inherited
# process variables. While this file exists, production .secrets/.env is NOT loaded;
# remove sandbox.env deliberately to leave sandbox mode (Mainnet still requires its
# independent explicit gates).
_SANDBOX_ENV = Path(__file__).resolve().parent / "sandbox.env"
SANDBOX_SAFE_VALUES = {
    "NETWORK": "solana-devnet",
    "SOLANA_RPC_URL": "https://api.devnet.solana.com",
    "FINANCE_BACKEND": "mock_ledger",
    "SIMULATION_MODE": "true",
    "ALLOW_ONCHAIN_BROADCAST": "false",
    "MAINNET_AUTOMATON_MODE": "false",
    "MAINNET_EXPLICITLY_APPROVED": "false",
    "MAINNET_SIGNER_URL": "",
    "REQUIRE_HUMAN_APPROVAL": "true",
    "SURVIVAL_USE_REAL_BALANCE": "false",
    "DEVNET_AUTONOMOUS_EXECUTION": "false",
    "TRADING_ENGINE_ENABLED": "false",
    "TRADING_AUTO_EXECUTE": "false",
    "TRADING_SPECULATIVE_BUYS_ENABLED": "false",
    "ARBITRAGE_AUTO_EXECUTE": "false",
    "PROFIT_AUTO_REMIT_ENABLED": "false",
    "PROFIT_REMIT_AUTONOMOUS": "false",
    "MEMECOIN_LAUNCH_ENABLED": "false",
    "MEMECOIN_LAUNCH_ALLOW_ONCHAIN": "false",
    "GAS_REFILL_ENABLED": "false",
    "GAS_REFILL_ALLOW_REAL_SWAP": "false",
    "OWN_TOKEN_ENABLED": "false",
    "SELF_CODING_ENABLED": "false",
    "SELF_IMPROVE_ENABLED": "false",
}


def apply_sandbox_profile(path: Path, environ=os.environ) -> list:
    """Apply sandbox.env: only known keys, only with their SAFE value."""
    applied = []
    if not path.is_file():
        return applied
    from dotenv import dotenv_values as _dotenv_values

    for k, v in _dotenv_values(path).items():
        safe = SANDBOX_SAFE_VALUES.get(k)
        if safe is None or v is None:
            continue
        if v.strip().lower() != safe.lower():
            continue  # a sandbox file can never select a non-sandbox value
        environ[k] = safe
        applied.append(k)
    return applied


PRODUCTION_DB_PATH = Path(__file__).resolve().parent / "data" / "conway_agent.db"


SANDBOX_STRIP_PREFIXES = ("SIGNER_", "MAINNET_SIGNER_")


def strip_production_signer_environment(environ=os.environ) -> list:
    """Remove signer-related settings from a sandbox process without binding
    agent configuration to names owned by the separate signer control plane."""
    removed = []
    for key in tuple(environ):
        if key.startswith(SANDBOX_STRIP_PREFIXES):
            environ.pop(key, None)
            removed.append(key)
    return removed


def sandbox_profile_active(environ=None) -> bool:
    """True if the effective runtime is forced into a sandbox profile.

    A sandbox is defined as mock ledger + simulation mode + no broadcast.
    """
    if environ is None:
        import os
        environ = os.environ
    is_mock = environ.get("FINANCE_BACKEND", "mock_ledger").lower() == "mock_ledger"
    is_sim = environ.get("SIMULATION_MODE", "true").lower() == "true"
    is_no_broadcast = environ.get("ALLOW_ONCHAIN_BROADCAST", "false").lower() == "false"
    return is_mock and is_sim and is_no_broadcast


class SandboxIsolationError(RuntimeError):
    pass


def assert_sandbox_db_isolation(environ=os.environ) -> None:
    """Fail closed: a sandbox runtime must run on an explicit, non-production DB.

    A sandbox boot against the production DB rewrites live state (e.g. the
    registered primary wallet), so it is refused before anything opens the DB.
    """
    if not sandbox_profile_active(environ):
        return
    raw = (environ.get("CONWAY_DB_PATH") or "").strip()
    if not raw:
        raise SandboxIsolationError(
            "Sandbox active (sandbox.env) but CONWAY_DB_PATH is not set: refusing to "
            "start on the production DB. Point CONWAY_DB_PATH at an isolated copy."
        )
    target = os.path.normcase(os.path.realpath(raw))
    prod = os.path.normcase(os.path.realpath(str(PRODUCTION_DB_PATH)))
    same = target == prod
    if not same and os.path.exists(target) and os.path.exists(prod):
        try:
            same = os.path.samefile(target, prod)
        except OSError:
            same = True  # cannot prove they differ -> fail closed
    if same:
        raise SandboxIsolationError(
            f"Sandbox active but CONWAY_DB_PATH points at the production DB ({raw}): "
            "refusing to start. Use an isolated copy."
        )


# Pytest loads its module before importing application code. In that trusted
# test harness, validate the checked-in sandbox profile without overwriting
# conftest's explicit hermetic settings; tests that exercise the profile call
# apply_sandbox_profile() directly and verify that unsafe values are overridden.
# Require both the loaded module and a pytest runner entry point: merely importing
# pytest from a production application must never bypass sandbox enforcement.
_pytest_entry = Path(sys.argv[0])
_SANDBOX_TEST_HARNESS = (
    "pytest" in sys.modules
    and (
        _pytest_entry.name in {"pytest", "py.test"}
        or (
            _pytest_entry.name == "__main__.py"
            and _pytest_entry.parent.name == "pytest"
        )
    )
)
if _SANDBOX_ENV.is_file() and _SANDBOX_TEST_HARNESS:
    _SANDBOX_APPLIED = apply_sandbox_profile(_SANDBOX_ENV, environ={})
else:
    _SANDBOX_APPLIED = apply_sandbox_profile(_SANDBOX_ENV)
if _SANDBOX_ENV.is_file() and set(_SANDBOX_APPLIED) != set(SANDBOX_SAFE_VALUES):
    raise SandboxIsolationError(
        "sandbox.env is incomplete or contains non-safe values; refusing startup."
    )
if _SANDBOX_ENV.is_file() and not _SANDBOX_TEST_HARNESS:
    strip_production_signer_environment()
apply_llm_overlay(_LLM_ENV)
if not _SANDBOX_ENV.is_file():
    load_dotenv(_SECRETS_ENV)

def _parse_allowed_hosts(raw: str) -> list:
    """Host-header allowlist for the API (audit M1, DNS rebinding). "*" would
    disable the check, so it is dropped; empty means loopback only."""
    hosts = [h.strip() for h in (raw or "").split(",") if h.strip() and h.strip() != "*"]
    return hosts or ["127.0.0.1", "localhost"]


class Config:
    APP_VERSION: str = os.getenv("APP_VERSION", "1.0.0-mainnet")
    AGENT_NAME: str = os.getenv("AGENT_NAME", "Conway-01")
    NETWORK: str = os.getenv("NETWORK", "solana-devnet")
    SOLANA_RPC_URL: str = os.getenv("SOLANA_RPC_URL", "https://api.devnet.solana.com")
    # Optional comma-separated read-only fallback RPC URLs (e.g. Helius/QuickNode/Alchemy).
    # Every fallback URL is validated against security.network allowlist + HTTPS + no-redirect.
    SOLANA_RPC_FALLBACK_URLS: tuple[str, ...] = tuple(
        u.strip()
        for u in os.getenv("SOLANA_RPC_FALLBACK_URLS", "").split(",")
        if u.strip()
    )

    DAILY_LIMIT_USD: float = float(os.getenv("DAILY_LIMIT_USD", "10.00"))
    HOURLY_LIMIT_USD: float = float(os.getenv("HOURLY_LIMIT_USD", "3.00"))
    PER_TX_LIMIT_USD: float = float(os.getenv("PER_TX_LIMIT_USD", "5.00"))
    MONTHLY_LIMIT_USD: float = float(os.getenv("MONTHLY_LIMIT_USD", "100.00"))

    SIMULATION_MODE: bool = os.getenv("SIMULATION_MODE", "true").lower() == "true"
    REQUIRE_HUMAN_APPROVAL: bool = os.getenv("REQUIRE_HUMAN_APPROVAL", "true").lower() == "true"
    REQUIRE_OPERATOR_AUTH: bool = os.getenv("REQUIRE_OPERATOR_AUTH", "true").lower() == "true"
    ALLOW_ONCHAIN_BROADCAST: bool = os.getenv("ALLOW_ONCHAIN_BROADCAST", "false").lower() == "true"
    ALLOW_PUBLIC_BIND: bool = os.getenv("ALLOW_PUBLIC_BIND", "false").lower() == "true"

    # Devnet Autonomy Controlled Flags
    DEVNET_AUTONOMY_ENABLED: bool = os.getenv("DEVNET_AUTONOMY_ENABLED", "false").lower() == "true"
    DEVNET_AUTONOMY_LIMITS_SOL = {
        "PER_TX": 0.001,
        "HOURLY": 0.005,
        "DAILY": 0.01
    }
    DEVNET_AUTONOMY_LIMITS_USDC = {
        "PER_TX": 0.10,
        "HOURLY": 0.50,
        "DAILY": 1.00
    }

    # Phase 35 — Continuous Autonomy (Solana-devnet-only). OFF by default.
    AUTONOMY_ENABLED: bool = os.getenv("AUTONOMY_ENABLED", "false").lower() == "true"
    AUTONOMY_INTERVAL_SECONDS: float = float(os.getenv("AUTONOMY_INTERVAL_SECONDS", "60"))
    AUTONOMY_MAX_TURNS_PER_WAKE: int = int(os.getenv("AUTONOMY_MAX_TURNS_PER_WAKE", "5"))
    AUTONOMY_MAX_CONSECUTIVE_ERRORS: int = int(os.getenv("AUTONOMY_MAX_CONSECUTIVE_ERRORS", "5"))
    AUTONOMY_TASK_TYPE: str = os.getenv("AUTONOMY_TASK_TYPE", "autonomy_tick")
    AUTONOMY_TICK_BUDGET_USD: float = float(os.getenv("AUTONOMY_TICK_BUDGET_USD", "0.005"))

    # Phase 2G — Durable Scheduler. OFF by default.
    DURABLE_SCHEDULER_ENABLED: bool = os.getenv("DURABLE_SCHEDULER_ENABLED", "false").lower() == "true"

    # Phase 2G Step 7 — Scheduling mode switch.
    # LEGACY (default): AutonomyLoop is sole scheduling source (existing behavior).
    # DURABLE: DurableScheduler takes over; AutonomyLoop enters passive idle mode.
    # This is the single configuration fence for cutover. Never changes at runtime.
    AUTONOMY_SCHEDULING_MODE: str = os.getenv("AUTONOMY_SCHEDULING_MODE", "LEGACY").upper()

    # Agent identity — used by ecosystem sight and other modules
    AGENT_ID: str = os.getenv("AGENT_ID", AGENT_NAME.lower().replace(" ", "-"))

    # Phase R-OBSERVER — keyless read-only devnet watcher. When the accounting
    # backend is the mock ledger, the autonomy loop still observes REAL devnet
    # balances via JSON-RPC (never signs, never broadcasts). OFF by default so
    # tests/CI stay network-free; enable in .env for the live observer.
    DEVNET_OBSERVER_ENABLED: bool = os.getenv("DEVNET_OBSERVER_ENABLED", "false").lower() == "true"

    # Phase R-SURVIVAL — Automaton-style survival tied to the REAL wallet.
    # When enabled (and the finance backend is real money), the cognitive
    # survival tier is computed from the agent's REAL on-chain liquidity
    # (USDC + SOL priced at SOL_USD_PRICE) instead of the mock ledger —
    # the agent "earns its existence" from the wallet, like the TS automaton.
    # OFF by default (fail-closed): tests/CI stay deterministic.
    SURVIVAL_USE_REAL_BALANCE: bool = os.getenv("SURVIVAL_USE_REAL_BALANCE", "false").lower() == "true"
    SOL_USD_PRICE: float = float(os.getenv("SOL_USD_PRICE", "105.00"))

    # Phase PRICE-1 — Live SOL/USD oracle for money math (single source of truth).
    # SOL_USD_PRICE above is a HARDCODED, aging default: every liquidity/runway/
    # gas computation multiplies SOL by it. Measured 2026-09-14 the real market
    # price was $101.95 while this default said $150.00 (+47% overstatement of
    # the agent's own runway). When enabled, economic_core.sol_price resolves
    # the live price from the SAME oracle already used for every other token
    # (Jupiter v3 -> DexScreener fallback) and caches it. OFF by default so
    # tests/CI stay deterministic and network-free; a fetch failure degrades to
    # SOL_USD_PRICE, never raises.
    SOL_PRICE_LIVE_ENABLED: bool = os.getenv("SOL_PRICE_LIVE_ENABLED", "true").lower() == "true"
    SOL_PRICE_CACHE_TTL_SECONDS: float = float(os.getenv("SOL_PRICE_CACHE_TTL_SECONDS", "300"))
    # Spend authorization (caps, multisig threshold) never uses the degraded
    # price above: only a Jupiter quote at most this old (finance.spend_valuation).
    SPEND_PRICE_MAX_AGE_SECONDS: float = float(os.getenv("SPEND_PRICE_MAX_AGE_SECONDS", "60"))

    # Phase 36 — Autonomous execution (Degrau B). Fail-closed: OFF by default.
    # Executes staged txs WITHOUT a human click, but only for allowlisted
    # types, within per-asset caps aligned with DEVNET_AUTONOMY_LIMITS_*.
    # OWNER_PROFIT_WITHDRAWAL is intentionally never eligible — creator money
    # is ALWAYS human-approved (defense in depth on top of guardrails).
    DEVNET_AUTONOMOUS_EXECUTION: bool = os.getenv("DEVNET_AUTONOMOUS_EXECUTION", "false").lower() == "true"
    AUTONOMOUS_TX_TYPES: str = os.getenv("AUTONOMOUS_TX_TYPES", "USDC_TRANSFER,SOL_TRANSFER,FUND_CHILD")
    AUTONOMOUS_EXECUTION_BATCH_USDC: float = float(os.getenv("AUTONOMOUS_EXECUTION_BATCH_USDC", "0.25"))
    AUTONOMOUS_EXECUTION_BATCH_SOL: float = float(os.getenv("AUTONOMOUS_EXECUTION_BATCH_SOL", "0.002"))
    # Phase R-Autonomo: soft autonomy limits (mirrors the TS automaton's
    # "quarantine" pattern — a threshold above which even autonomous execution
    # falls back to human approval instead of a hard deny).
    #   - Above AUTONOMOUS_QUARANTINE_USDC the auto-executor leaves the tx
    #     in PENDING_APPROVAL (human) instead of executing it.
    #   - AUTONOMOUS_TURN_TRANSFER_LIMIT caps how many transfers ONE cycle
    #     may execute (anti iterative-drain, cf. automaton's turn limit).
    AUTONOMOUS_QUARANTINE_USDC: float = float(os.getenv("AUTONOMOUS_QUARANTINE_USDC", "0.02"))
    AUTONOMOUS_TURN_TRANSFER_LIMIT: int = int(os.getenv("AUTONOMOUS_TURN_TRANSFER_LIMIT", "3"))
    # Optional operational webhook (e.g. a Slack/Telegram/Discord URL). When set,
    # APPROVE / KILL / RESET / autonomous-spend events POST a tiny JSON payload.
    # Empty by default → no network calls, all security-critical paths still work.
    AUTONOMOUS_NOTIFY_WEBHOOK: str = os.getenv("AUTONOMOUS_NOTIFY_WEBHOOK", "")

    # Deprecated name: used only as mock seed material — NEVER a real Solana signing key in this phase.
    SOLANA_PRIVATE_KEY: str = os.getenv("SOLANA_PRIVATE_KEY", "")
    OPERATOR_TOKEN: str = os.getenv("OPERATOR_TOKEN", "")
    # Phase 5 — multi-user dashboard: read-only token for viewer role.
    VIEWER_TOKEN: str = os.getenv("VIEWER_TOKEN", "")
    DEV_RESET_TOKEN: str = os.getenv("DEV_RESET_TOKEN", "")
    MOCK_INFRA_COST_USD: float = float(os.getenv("MOCK_INFRA_COST_USD", "20.00"))
    PLATFORM_FEE_RATIO: float = float(os.getenv("PLATFORM_FEE_RATIO", "0.10"))
    FINANCE_BACKEND: str = os.getenv("FINANCE_BACKEND", "mock_ledger")
    MARGIN_MULTIPLIER: float = float(os.getenv("MARGIN_MULTIPLIER", "2.0"))

    INITIAL_SOL_BALANCE: float = 2.50
    INITIAL_USDC_BALANCE: float = 50.00
    INITIAL_ENERGY: float = 100.0

    TREASURY_OWNER_WALLET: str = os.getenv("TREASURY_OWNER_WALLET", "")
    CARTORIO_WALLET: str = os.getenv("CARTORIO_WALLET", "")
    X402_RECEIVER_WALLET: str = os.getenv("X402_RECEIVER_WALLET", "")
    CARTORIO_VAULT_LIQUIDITY_RATIO: float = float(os.getenv("CARTORIO_VAULT_LIQUIDITY_RATIO", "0.30"))
    CARTORIO_VAULT_OPERATIONAL_RATIO: float = float(os.getenv("CARTORIO_VAULT_OPERATIONAL_RATIO", "0.70"))
    DEVNET_USDC_MINT: str = os.getenv("DEVNET_USDC_MINT", "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU")
    # Official Mainnet USDC mint — the counterpart of DEVNET_USDC_MINT.
    MAINNET_USDC_MINT: str = os.getenv(
        "MAINNET_USDC_MINT", "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    )

    # ────────────────────────────────────────────────────────────────────
    # SINGLE SOURCE OF TRUTH for the devnet/mainnet split (audit 2026-09-14).
    #
    # The live deployment runs on MAINNET (NETWORK=solana-mainnet,
    # FINANCE_BACKEND=solana_adapter, MAINNET_AUTOMATON_MODE=true) while
    # several modules still resolved the *devnet* mint and hard-refused any
    # RPC URL containing "mainnet". Consequences found in the audit:
    #   * invoices were priced in a devnet mint that does not exist on Mainnet
    #     (clients could never pay them);
    #   * the balance observer always read 0 USDC (false near-death signal);
    #   * payment reconciliation was hard-blocked on the live server.
    # Everything network-derived now resolves through the properties below.
    # tests/conftest.py pins NETWORK=solana-devnet, so devnet behavior — and
    # therefore the whole test suite — is byte-for-byte unchanged.
    # ────────────────────────────────────────────────────────────────────
    @property
    def IS_MAINNET(self) -> bool:
        """True when NETWORK/SOLANA_RPC_URL point at Solana Mainnet."""
        return is_mainnet(self.NETWORK, self.SOLANA_RPC_URL)

    @property
    def USDC_MINT(self) -> str:
        """The USDC mint that actually exists on the configured network."""
        return self.MAINNET_USDC_MINT if self.IS_MAINNET else self.DEVNET_USDC_MINT

    @property
    def CAIP2_NETWORK(self) -> str:
        """CAIP-2-ish network reference used by the x402 wire format."""
        return "solana:mainnet" if self.IS_MAINNET else "solana:devnet"

    @property
    def PAYMENT_NETWORK(self) -> str:
        """Invoice/DB network label (mirrors payment_service.models.NetworkValidation)."""
        return "solana-mainnet" if self.IS_MAINNET else "solana-devnet"

    # Creator profit payout destination (Solana base58 address).
    # When set and valid, OWNER_PROFIT_WITHDRAWAL targets this wallet instead
    # of the mock placeholder. Fail-closed: invalid/missing values keep the
    # mock placeholder so no funds can be routed to an untrusted address.
    CREATOR_PAYOUT_WALLET: str = os.getenv("CREATOR_PAYOUT_WALLET", "")
    # Phase R3b-SURVIVAL: Minimum USDC the agent must keep in wallet before
    # any profit remittance (working capital protection). If live balance
    # (USDC + SOL priced) falls below this, remittance is SKIPPED even if
    # profit ledger says otherwise. Prevents the agent from sending its last
    # dollars to the creator and then dying.
    PROFIT_REMIT_MIN_WALLET_USDC: float = float(os.getenv("PROFIT_REMIT_MIN_WALLET_USDC", "1.00"))

    # Phase M2.5-B — Autonomous trading engine (mainnet-autonomous mode).
    # TRADING_ENGINE_ENABLED: master switch (must be true for any trade to execute).
    # TRADING_AUTO_EXECUTE: when true, READY proposals execute without human click.
    # TRADING_MAX_PROPOSE_USDC: hard per-trade cap (agent may never spend more than this).
    # TRADING_MIN_PROPOSE_USDC: minimum viable trade size (below this, skip scan).
    # TRADING_BALANCE_CLAMP_FRACTION: fraction of live USDC balance available to trade.
    # TRADING_ALLOWED_VERDICTS: comma-sep list of risk verdicts eligible for auto-exec.
    # TRADING_MINT_COOLDOWN_SECONDS: re-entry cooldown per mint after a buy/sell.
    # TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS: min seconds between autonomous proposals.
    # CF-1: TRADING_ENGINE_ENABLED, TRADING_AUTO_EXECUTE and the SOL sizing /
    # verdict / cooldown settings are declared ONCE, in the Phase M2.5-B block
    # below (a second declaration here was dead code: the last one wins).
    # Per-trade USDC spend cap. trade_execution / trading_engine already enforced a
    # HIDDEN 0.25 default via getattr(); declaring it makes the enforced cap the
    # configured one (same value => no behaviour change). self_improve may tune it
    # only inside its hard bounds [0.05, 2.00].
    TRADING_MAX_PROPOSE_USDC: float = float(os.getenv("TRADING_MAX_PROPOSE_USDC", "0.25"))
    # TRADING_SPECULATIVE_BUYS_ENABLED: the explicit, auditable way to open
    # speculative/casino buys. FAIL-CLOSED: while false (default) no speculative
    # buy can be proposed — arbitrage and paid services stay the earning paths,
    # exactly as the policy tests assert. Flipping this is a POLICY DECISION and
    # requires rewriting tests/test_proposal_policy_* + test_phase38 on purpose.
    TRADING_SPECULATIVE_BUYS_ENABLED: bool = os.getenv(
        "TRADING_SPECULATIVE_BUYS_ENABLED", "false").lower() == "true"
    # Position exits (SURVIVAL-3) — anti-storm + dust guards:
    # SELL_RETRY_BACKOFF_SECONDS: minimum gap between SELL attempts for the same
    # mint regardless of outcome. Forensic 2026-09-19: FAILED/REJECTED sells were
    # re-staged every ~5 min forever (27 attempts/day on the same 2 mints).
    # TRADING_MIN_SELL_USDC: a position worth less than this cannot pay for its
    # own exit — staging the sale only burns quotes and audit churn.
    SELL_RETRY_BACKOFF_SECONDS: float = float(os.getenv("SELL_RETRY_BACKOFF_SECONDS", "3600"))
    TRADING_MIN_SELL_SOL: float = float(os.getenv("TRADING_MIN_SELL_SOL", "0.005"))
    TRADING_MIN_SELL_USDC: float = float(os.getenv("TRADING_MIN_SELL_USDC", "0.50"))
    # TP / SL % bands — used by position_monitor.check_position
    TAKE_PROFIT_PCT: float = float(os.getenv("TAKE_PROFIT_PCT", "8.0"))
    STOP_LOSS_PCT: float = float(os.getenv("STOP_LOSS_PCT", "-15.0"))
    # TAKE_PROFIT_MIN_USD — exit early if absolute profit (value_usdc - cost_usdc)
    # exceeds this amount even if % threshold not yet reached.
    # Enables micro-scalping: a $0.50 buy only needs +$0.80 to exit, not +200%.
    # Set to 0.0 to disable (pure % mode).
    TAKE_PROFIT_MIN_USD: float = float(os.getenv("TAKE_PROFIT_MIN_USD", "0.80"))

    # Trailing sells — capture a real pump before it evaporates.
    # FAIL-CLOSED: OFF by default. Two independent defects were found here
    # (forensic 2026-09-19) and both are fixed next to these keys:
    #   1. these three knobs did NOT exist on Config, so
    #      `getattr(config, "TRAILING_SELL_ENABLED", False)` was permanently
    #      False and the whole trailing block in
    #      economic_core/position_monitor.py was unreachable dead code an
    #      operator could not turn on;
    #   2. the actions it returns (TRAILING_SELL_FULL / _PARTIAL) were not in the
    #      exit driver's allow-list, so enabling it would have silently
    #      suppressed the 8% TAKE_PROFIT exit for any position between the
    #      trailing band and the partial threshold — a foot-gun, not a feature.
    # Band: full exit at >= TRAILING_SELL_PARTIAL_THRESHOLD_PCT, partial exit of
    # TRAILING_SELL_PARTIAL_FRACTION at >= TRAILING_SELL_MIN_GAIN_PCT.
    TRAILING_SELL_ENABLED: bool = os.getenv("TRAILING_SELL_ENABLED", "false").lower() == "true"
    TRAILING_SELL_MIN_GAIN_PCT: float = float(os.getenv("TRAILING_SELL_MIN_GAIN_PCT", "20.0"))
    TRAILING_SELL_PARTIAL_THRESHOLD_PCT: float = float(
        os.getenv("TRAILING_SELL_PARTIAL_THRESHOLD_PCT", "50.0"))
    # Fraction of the position liquidated by a TRAILING_SELL_PARTIAL (0..1).
    # Bounded on purpose: 0 would stage nothing and >1 would try to sell more
    # than the read balance. Clamped again at staging time.
    TRAILING_SELL_PARTIAL_FRACTION: float = float(
        os.getenv("TRAILING_SELL_PARTIAL_FRACTION", "0.5"))

    # Phase M3 — Autonomous memecoin launch. Fail-closed: OFF unless explicitly
    # enabled + operator approved. Two flags required:
    #   MEMECOIN_LAUNCH_ENABLED (overall switch)
    #   MEMECOIN_LAUNCH_ALLOW_ONCHAIN (allows the agent to actually broadcast a
    #     launch tx on chain — survival income engine on mainnet).
    MEMECOIN_LAUNCH_ALLOW_ONCHAIN: bool = os.getenv(
        "MEMECOIN_LAUNCH_ALLOW_ONCHAIN", "false"
    ).lower() == "true"

    # Replication (logical, same-DB) — Phase R1
    REPLICATION_MAX_CHILDREN: int = int(os.getenv("REPLICATION_MAX_CHILDREN", "3"))
    REPLICATION_MAX_GENERATION: int = int(os.getenv("REPLICATION_MAX_GENERATION", "2"))
    REPLICATION_DEFAULT_INITIAL_USDC: float = float(os.getenv("REPLICATION_DEFAULT_INITIAL_USDC", "10.00"))

    # Phase R2B — colony governance (fail-closed). These gates are STRICTER than
    # the minimum child seed: opening a branch must leave the family with a real
    # runway and must never gamble the producer's liquidity on a single decision.
    # Defaults are conservative; operators may tighten further via .env. Loosening
    # these is discouraged — the whole point is "the colony never runs dry".
    # COLONY_GOVERNANCE_ENABLED is DOUBLE-gated with DEVNET_AUTONOMOUS_EXECUTION:
    # a single mis-flag can never activate an absent feature.
    COLONY_GOVERNANCE_ENABLED: bool = os.getenv("COLONY_GOVERNANCE_ENABLED", "false").lower() == "true"
    COLONY_MIN_RESERVE_AFTER_SPAWN_USDC: float = float(os.getenv("COLONY_MIN_RESERVE_AFTER_SPAWN_USDC", "5.00"))
    COLONY_MIN_POST_FUNDING_RUNWAY_DAYS: float = float(os.getenv("COLONY_MIN_POST_FUNDING_RUNWAY_DAYS", "60"))
    COLONY_MAX_SEED_FRACTION_OF_COLONY: float = float(os.getenv("COLONY_MAX_SEED_FRACTION_OF_COLONY", "0.80"))
    COLONY_MIN_SOL_GAS_RESERVE: float = float(os.getenv("COLONY_MIN_SOL_GAS_RESERVE", "0.00"))
    COLONY_SPAWN_COOLDOWN_SECONDS: float = float(os.getenv("COLONY_SPAWN_COOLDOWN_SECONDS", "86400"))

    # Phase R3 — Learning Anchor ("cognition has a price"). Batch-anchors the
    # sha256 chain of consolidated learnings on devnet via gas-only SPL Memo
    # txs (no funds move; each anchor burns ~0.000005 SOL of the agent's own
    # wallet, so learning is no longer free). Triple-capped: batch threshold,
    # inter-tx cooldown and a hard daily gas ceiling. Fail-closed: mock
    # backends and disabled flags are no-ops; RPC failure NEVER advances the
    # cursor (the learnings stay pending and are anchored on a later cycle).
    LEARNING_ANCHOR_ENABLED: bool = os.getenv("LEARNING_ANCHOR_ENABLED", "false").lower() == "true"
    LEARNING_ANCHOR_BATCH_SIZE: int = int(os.getenv("LEARNING_ANCHOR_BATCH_SIZE", "50"))
    LEARNING_ANCHOR_COOLDOWN_SECONDS: float = float(os.getenv("LEARNING_ANCHOR_COOLDOWN_SECONDS", "1800"))
    LEARNING_ANCHOR_MAX_SOL_DAILY: float = float(os.getenv("LEARNING_ANCHOR_MAX_SOL_DAILY", "0.005"))
    LEARNING_ANCHOR_EST_GAS_SOL: float = float(os.getenv("LEARNING_ANCHOR_EST_GAS_SOL", "0.000005"))

    # Phase R3b — Automatic creator remittance (stage-only). The agent
    # PROACTIVELY recognizes accumulated profit and stages an
    # OWNER_PROFIT_WITHDRAWAL to CREATOR_PAYOUT_WALLET — the human ALWAYS
    # approves (the tx never executes on its own; execution stays in the
    # quarantine queue). Self-payout is blocked by economy.stage_owner_withdrawal.
    # Caps: profit floor (never remit the working capital), fraction of profit,
    # cooldown between remittances, and never two staged withdrawals at once.
    PROFIT_AUTO_REMIT_ENABLED: bool = os.getenv("PROFIT_AUTO_REMIT_ENABLED", "false").lower() == "true"
    PROFIT_REMIT_THRESHOLD_USDC: float = float(os.getenv("PROFIT_REMIT_THRESHOLD_USDC", "5.00"))
    PROFIT_REMIT_FRACTION: float = float(os.getenv("PROFIT_REMIT_FRACTION", "0.50"))
    PROFIT_REMIT_COOLDOWN_SECONDS: float = float(os.getenv("PROFIT_REMIT_COOLDOWN_SECONDS", "86400"))

    # Phase 39 (P2) — AUTONOMOUS creator remittance (opt-in, default OFF).
    # When PROFIT_REMIT_AUTONOMOUS is true, a staged OWNER_PROFIT_WITHDRAWAL
    # may be executed by the auto-executor WITHOUT a human click, under a
    # strict per-remittance cap. Defense in depth (ALL must allow):
    #   1. this flag (default false);
    #   2. the type joins the executor allowlist ONLY while the flag is on;
    #   3. guardrails.classify_autonomous_tx returns "auto" only below the cap
    #      (above the cap it quarantines for the human, never skips);
    #   4. execute_approved_transaction still re-validates the mainnet gate,
    #      multisig, whitelist (creator wallet sink), pause/kill and balance.
    # Self-payout stays blocked and approved_by_human stays 0 (audit truth).
    # NOTE: two env names exist for history reasons. Canonical is
    # PROFIT_REMIT_AUTONOMOUS_MAX_USDC (also declared in the Phase 38 block
    # below); this legacy USD alias is kept so old .env files keep working.
    # Resolution order: USDC var wins when set, else USD var, else 10.00.
    PROFIT_REMIT_AUTONOMOUS: bool = os.getenv("PROFIT_REMIT_AUTONOMOUS", "false").lower() == "true"
    PROFIT_REMIT_AUTONOMOUS_MAX_USD: float = float(
        os.getenv("PROFIT_REMIT_AUTONOMOUS_MAX_USDC")
        or os.getenv("PROFIT_REMIT_AUTONOMOUS_MAX_USD", "10.00")
    )
    # Independent rolling-24h cap for AUTONOMOUS creator remits (owner
    # withdrawals skip the agent spend windows). Defaults to ONE remittance
    # cap per day; it can be lowered, and never exceeds what the operator sets.
    PROFIT_REMIT_AUTONOMOUS_DAILY_MAX_USD: float = float(
        os.getenv("PROFIT_REMIT_AUTONOMOUS_DAILY_MAX_USD")
        or os.getenv("PROFIT_REMIT_AUTONOMOUS_MAX_USDC")
        or os.getenv("PROFIT_REMIT_AUTONOMOUS_MAX_USD", "10.00")
    )

    # SOL-First treasury strategy (accumulate in SOL while earning, payout in USDC)
    SOL_FIRST_STRATEGY_ENABLED: bool = os.getenv("SOL_FIRST_STRATEGY_ENABLED", "true").lower() == "true"
    PRIMARY_ACCUMULATION_ASSET: str = os.getenv("PRIMARY_ACCUMULATION_ASSET", "SOL").upper()
    PAYOUT_CONVERSION_ASSET: str = os.getenv("PAYOUT_CONVERSION_ASSET", "USDC").upper()

    # AUTO-BUYBACK ($CONWAY Buy & Burn)
    AUTO_BUYBACK_ENABLED: bool = os.getenv("AUTO_BUYBACK_ENABLED", "false").lower() == "true"
    AUTO_BUYBACK_FRACTION: float = float(os.getenv("AUTO_BUYBACK_FRACTION", "0.30"))
    AUTO_BUYBACK_THRESHOLD_USDC: float = float(os.getenv("AUTO_BUYBACK_THRESHOLD_USDC", "1.00"))
    AUTO_BUYBACK_COOLDOWN_SECONDS: float = float(os.getenv("AUTO_BUYBACK_COOLDOWN_SECONDS", "3600"))

    # Phase 41 — MEV Arbitrage Lite (Jupiter quote-based, FAIL-CLOSED).
    # The scanner is READ-ONLY by default: it quotes triangular routes and
    # proves/disproves a net profit after gas + slippage. Execution is only
    # attempted when ARBITRAGE_AUTO_EXECUTE=true AND the wallet holds enough
    # SOL above the gas reserve. Off by default — a mis-sized trade must never
    # be able to drain the surviving capital.
    ARBITRAGE_SCAN_ENABLED: bool = os.getenv("ARBITRAGE_SCAN_ENABLED", "false").lower() == "true"
    ARBITRAGE_AUTO_EXECUTE: bool = os.getenv("ARBITRAGE_AUTO_EXECUTE", "false").lower() == "true"
    ARBITRAGE_MAX_SOL_PER_TRADE: float = float(os.getenv("ARBITRAGE_MAX_SOL_PER_TRADE", "0.01"))
    ARBITRAGE_MIN_PROFIT_BPS: float = float(os.getenv("ARBITRAGE_MIN_PROFIT_BPS", "10"))
    ARBITRAGE_GAS_SOL: float = float(os.getenv("ARBITRAGE_GAS_SOL", "0.0005"))
    ARBITRAGE_SLIPPAGE_BPS: int = int(os.getenv("ARBITRAGE_SLIPPAGE_BPS", "50"))
    # Phase 41b — Execution guard for the delegated arbitrage executor:
    # max profitable routes executed per UTC day (audit-trail counted).
    # -1 disables the cap (used only by offline tests).
    ARBITRAGE_MAX_TRADES_PER_DAY: int = int(os.getenv("ARBITRAGE_MAX_TRADES_PER_DAY", "20"))
    # Minimum seconds between consecutive arbitrage scans (avoids spamming Jupiter API).
    ARBITRAGE_COOLDOWN_SECONDS: float = float(os.getenv("ARBITRAGE_COOLDOWN_SECONDS", "120"))

    # Jito MEV Settings. FAIL-CLOSED: OFF by default — a bundle tip is real,
    # unrecoverable SOL, so the engine must be opted into explicitly.
    # JITO_TIP_LAMPORTS is the SINGLE tip knob for swaps (10000 lamports =
    # 0.00001 SOL) and is bounded on purpose: a "20% of trade" tip would be a
    # rounding error Jito drops, leaving the bundle never landing.
    USE_JITO_BUNDLES: bool = os.getenv("USE_JITO_BUNDLES", "false").lower() == "true"
    JITO_ENGINE_URL: str = os.getenv("JITO_ENGINE_URL", "https://mainnet.block-engine.jito.wtf")
    JITO_TIP_LAMPORTS: int = int(os.getenv("JITO_TIP_LAMPORTS", "10000"))
    # Reserved for the arbitrage bundle path (share of realized profit). NOT
    # consumed by the swap path — see finance/jupiter_swap.py.
    JITO_TIP_PERCENTAGE: float = float(os.getenv("JITO_TIP_PERCENTAGE", "0.20"))

    # LP Farming — Meteora DLMM passive yield. FAIL-CLOSED: OFF by default, and
    # deposits are additionally refused until signing goes through the signer
    # boundary (see finance/solana_adapter.execute_lp_deposit): key material must
    # never travel on a command line.
    LP_FARMING_ENABLED: bool = os.getenv("LP_FARMING_ENABLED", "false").lower() == "true"
    LP_FARMING_COOLDOWN_SECONDS: float = float(os.getenv("LP_FARMING_COOLDOWN_SECONDS", "1800"))
    LP_FARMING_MIN_USDC: float = float(os.getenv("LP_FARMING_MIN_USDC", "0.50"))

    # Token Herald — autonomous $CONWAY promotion on X/Twitter.
    # FAIL-CLOSED: posting in public is an operator decision, never a default.
    HERALD_ENABLED: bool = os.getenv("HERALD_ENABLED", "false").lower() == "true"
    HERALD_COOLDOWN_SECONDS: float = float(os.getenv("HERALD_COOLDOWN_SECONDS", "7200"))
    CONWAY_TOKEN_MINT: str = os.getenv("CONWAY_TOKEN_MINT", "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump")


    # Phase 41 — Paid Analysis (the agent sells its own intelligence).
    # Price of one "Conway Analysis Report", collected as a SOL tip. The report
    # is only released after a READ-ONLY on-chain tip verification succeeds.
    PAID_ANALYSIS_ENABLED: bool = os.getenv("PAID_ANALYSIS_ENABLED", "true").lower() == "true"
    PAID_ANALYSIS_PRICE_SOL: float = float(os.getenv("PAID_ANALYSIS_PRICE_SOL", "0.01"))

    # Phase 41 — GitHub-style daily pool for the $CONWAY launch (0.05 SOL).
    RAYDIUM_POOL_MIN_SOL: float = float(os.getenv("RAYDIUM_POOL_MIN_SOL", "0.05"))

    # Phase M2 — Agent-launched memecoin (STAGE-ONLY). The agent may PROPOSE a
    # private token launch (name/symbol/supply), but the actual mint is ALWAYS
    # a human-approved on-chain action. Guarded: devnet-only, supply capped,
    # every proposed launch goes to the human approval queue; nothing mints
    # autonomously.
    MEMECOIN_LAUNCH_ENABLED: bool = os.getenv("MEMECOIN_LAUNCH_ENABLED", "false").lower() == "true"
    MEMECOIN_MAX_SUPPLY: int = int(os.getenv("MEMECOIN_MAX_SUPPLY", "1_000_000_000"))
    MEMECOIN_HUMAN_APPROVAL_REQUIRED: bool = os.getenv("MEMECOIN_HUMAN_APPROVAL_REQUIRED", "true").lower() == "true"
    # Phase M3 — Autonomous on-chain launch (PumpPortal). Opt-in DOUBLE gate:
    # MEMECOIN_LAUNCH_ENABLED must ALSO be true, and the mainnet readiness
    # gate (evaluate_mainnet_readiness) must pass at execution time. The
    # initial buy is capped hard (survival first: never bet the treasury).
    # (MEMECOIN_LAUNCH_ALLOW_ONCHAIN itself is declared once, in Phase M3 above.)
    MEMECOIN_INITIAL_BUY_SOL: float = float(os.getenv("MEMECOIN_INITIAL_BUY_SOL", "0.005"))
    MEMECOIN_LAUNCH_COOLDOWN_SECONDS: float = float(os.getenv("MEMECOIN_LAUNCH_COOLDOWN_SECONDS", "86400"))

    # Phase R4 — Work Inbox + Opportunity Scan (proactive survival income).
    # The agent POLLS its work inbox at every cycle and, when idle+solvent,
    # PROACTIVELY files an opportunity ticket (like the automaton's
    # "consider revenue opportunities when idle"). Fail-closed: both gated
    # off by default; the scan is rate-limited so it never spams its own inbox.
    INBOX_POLL_ENABLED: bool = os.getenv("INBOX_POLL_ENABLED", "false").lower() == "true"
    OP_SCAN_ENABLED: bool = os.getenv("OP_SCAN_ENABLED", "false").lower() == "true"
    OP_SCAN_COOLDOWN_SECONDS: float = float(os.getenv("OP_SCAN_COOLDOWN_SECONDS", "28800"))

    # Phase LEARN-3 — Self-Knowledge: the agent LEARNS ABOUT ITSELF and its
    # own system every cycle (read-only snapshot of on-chain balances, audit
    # trail health, memory/lesson inventory). Data-only: never signs, never
    # moves money, never mutates policy. Enabled by default for self-awareness.
    SELF_KNOWLEDGE_ENABLED: bool = os.getenv("SELF_KNOWLEDGE_ENABLED", "true").lower() == "true"
    SELF_KNOWLEDGE_INTERVAL_SECONDS: float = float(os.getenv("SELF_KNOWLEDGE_INTERVAL_SECONDS", "3600"))

    # Phase EARN-LEARN — Income Learner: the agent measures WHICH of its
    # income channels (x402, marketplace, livestream, work_inbox) actually
    # yields revenue, scores them, and remembers it (memory + Phase 40
    # lesson). Read-only over money; data-only. Enabled by default so the
    # wallet-profit loop learns real sources of revenue instead of guessing.
    INCOME_LEARNER_ENABLED: bool = os.getenv("INCOME_LEARNER_ENABLED", "true").lower() == "true"
    INCOME_LEARNER_INTERVAL_SECONDS: float = float(os.getenv("INCOME_LEARNER_INTERVAL_SECONDS", "21600"))



    # Phase WF-1 — Paid Work Fulfillment: the agent CLAIMS x402 orders that
    # are ALREADY PAID (PAID_PENDING) and DELIVERS the analysis (local LLM,
    # zero marginal cost). This is the delivery side of the revenue chain:
    # money moved BEFORE this runs, so it never signs/broadcasts. OFF by
    # default (fail-closed).
    WORK_FULFILLMENT_ENABLED: bool = os.getenv("WORK_FULFILLMENT_ENABLED", "false").lower() == "true"
    WORK_FULFILLMENT_BATCH: int = int(os.getenv("WORK_FULFILLMENT_BATCH", "3"))
    # Cheap queue check; keep the floor low so paid clients are served fast.
    WORK_FULFILLMENT_INTERVAL_SECONDS: float = float(os.getenv("WORK_FULFILLMENT_INTERVAL_SECONDS", "60"))

    # Phase SIGHT-1 — Solana Ecosystem Sight: the agent SEES the whole
    # on-chain economy it lives in (DEXs, lending, staking, RWA, games,
    # bridges — 400+ native protocols via DeFiLlama public API). Read-only
    # sight; acting on opportunities still goes through existing gates.
    SOLANA_SIGHT_ENABLED: bool = os.getenv("SOLANA_SIGHT_ENABLED", "true").lower() == "true"
    SOLANA_SIGHT_INTERVAL_SECONDS: float = float(os.getenv("SOLANA_SIGHT_INTERVAL_SECONDS", "21600"))

    # Phase DIGEST-1 — Daily Network Digest: the agent TELLS the community
    # what it saw on-chain (ecosystem sight + radar + treasury + survival +
    # gate + lesson) as a system broadcast inside the livestream, persisted
    # as EPISODIC memory + audit. Read-only over the network, interval-gated
    # (24h default). OFF by default (fail-closed).
    NETWORK_DIGEST_ENABLED: bool = os.getenv("NETWORK_DIGEST_ENABLED", "false").lower() == "true"
    NETWORK_DIGEST_INTERVAL_SECONDS: float = float(os.getenv("NETWORK_DIGEST_INTERVAL_SECONDS", "86400"))

    # Phase M2.5-B — Trading engine (STAGE-ONLY proposals from REAL market data).
    # Wraps skills/memecoins/tools.py (Jupiter price, DexScreener, risk) into a
    # decision engine that proposes memecoin trades. NEVER moves money: it writes
    # a trade_proposals row (PENDING_APPROVAL) for the existing human approval
    # queue. Fail-closed: off by default; only SAFE/MODERATE verdicts may be
    # proposed; an erroneous price hides any signal (never a blind bet).
    TRADING_ENGINE_ENABLED: bool = os.getenv("TRADING_ENGINE_ENABLED", "false").lower() == "true"
    TRADING_AUTO_EXECUTE: bool = os.getenv("TRADING_AUTO_EXECUTE", "false").lower() == "true"
    TRADING_LEARNING_MODE: bool = os.getenv("TRADING_LEARNING_MODE", "true").lower() == "true"
    TRADING_ALLOWED_VERDICTS: str = os.getenv("TRADING_ALLOWED_VERDICTS", "SAFE,MODERATE")
    TRADING_MAX_PROPOSE_SOL: float = float(os.getenv("TRADING_MAX_PROPOSE_SOL", "0.025"))
    # Balance-aware sizing (Gate 0e): proposals are clamped DOWN to this
    # fraction of the LIVE on-chain USDC balance (real money only), and
    # refused outright when the affordable amount falls below the floor.
    TRADING_BALANCE_CLAMP_FRACTION: float = float(
        os.getenv("TRADING_BALANCE_CLAMP_FRACTION", "0.8")
    )
    TRADING_MIN_PROPOSE_SOL: float = float(os.getenv("TRADING_MIN_PROPOSE_SOL", "0.005"))
    # Phase E2b — DAY_TO_EARN micro-trade exception cap. On thin-revenue days
    # the agent may still PROPOSE micro-trades at/below this size as its EARN
    # move (risk at most one quarantined unit to create first revenue).
    # Above this cap the DAY_TO_EARN gate still blocks proposals. Fail-closed:
    # 0 disables the exception (gate blocks everything, legacy behavior).
    TRADING_DAY_TO_EARN_MAX_SOL: float = float(os.getenv("TRADING_DAY_TO_EARN_MAX_SOL", "0.02"))

# Phase LEARN-2 — the agent thinks WITH what it learned: scored memory
    # retrieval (ContextManager) + a deterministic operational briefing are
    # injected into every cognitive turn's context. Fail-closed by design.
    AGENT_OPS_BRIEFING: bool = os.getenv("AGENT_OPS_BRIEFING", "true").lower() == "true"
    # Phase DIRECTIVE — the standing order the agent reads EVERY turn.
    # Priority: explicit AGENT_DIRECTIVE env > Automaton-mode default > none.
    # On devnet/mock (tests/CI) it stays empty so briefings are unchanged.
    AGENT_DIRECTIVE: str = os.getenv("AGENT_DIRECTIVE", "")
    # Phase 38 — per-MINT failure cooldown: after a real execution failure
    # (e.g. Jupiter HTTP 400 "no route"), the mint is blacklisted from new
    # proposals for this many seconds. Without it the engine re-proposes the
    # same dead token every cycle (fresh proposal resets the per-proposal
    # exec-fail counter, so the QUARANTINE never triggers).
    TRADING_MINT_COOLDOWN_SECONDS: float = float(
        os.getenv("TRADING_MINT_COOLDOWN_SECONDS", "3600")
    )
    # Phase 38 — autonomous proposal cadence (how often the autonomy loop may
    # create a NEW trade proposal by itself; execution stays in trade_execution).
    TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS: float = float(os.getenv("TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS", "1800"))

    # Phase LEARN-1 — materialize recurring-failure reflection patterns as
    # DECLARATIVE procedural skills (learned_skills). Data, never code: the
    # recipe only composes already-registered in-memory skills. OFF by default
    # (fail-closed); enabling makes the reflection loop start producing skills.
    REFLECTION_LEARN_SKILLS_ENABLED: bool = os.getenv(
        "REFLECTION_LEARN_SKILLS_ENABLED", "false"
    ).lower() == "true"

    # Community builder — the agent creates and grows its own community.
    # Fail-closed: OFF by default. When enabled, generates posts, runs daily
    # digests, tracks viewers/holders, posts to AUTONOMOUS_NOTIFY_WEBHOOK.
    COMMUNITY_ENABLED: bool = os.getenv("COMMUNITY_ENABLED", "false").lower() == "true"
    COMMUNITY_MAX_POSTS_HOUR: int = int(os.getenv("COMMUNITY_MAX_POSTS_HOUR", "6"))
    COMMUNITY_DIGEST_INTERVAL_S: float = float(os.getenv("COMMUNITY_DIGEST_INTERVAL_S", "86400"))

    # web_research egress allowlist (fail-closed). Comma-separated hostnames the
    # LLM-driven web_research tool may fetch: "docs.solana.com" matches exactly,
    # "*.solana.com" matches subdomains only. EMPTY (the default) = no host is
    # allowed: an absent/invalid operator decision never opens arbitrary egress.
    WEB_RESEARCH_ALLOWED_HOSTS: str = os.getenv("WEB_RESEARCH_ALLOWED_HOSTS", "")
    # Comma-separated known-good URLs offered to the local LLM (it invents 404
    # paths otherwise). Entries outside WEB_RESEARCH_ALLOWED_HOSTS are ignored;
    # this is a prompt hint only — every fetch is still allowlist/SSRF-checked.
    WEB_RESEARCH_SEED_URLS: str = os.getenv("WEB_RESEARCH_SEED_URLS", "")

    # structured_api_skills (Tier-1 read-only JSON recipes, fail-closed by default)
    STRUCTURED_API_ENABLED: bool = os.getenv("STRUCTURED_API_ENABLED", "false").lower() == "true"
    STRUCTURED_API_ALLOWED_RECIPES: str = os.getenv("STRUCTURED_API_ALLOWED_RECIPES", "")

    # Host-header allowlist for the dashboard API (audit M1): a DNS-rebinding
    # page resolving its own name to 127.0.0.1 is refused with 400.
    API_ALLOWED_HOSTS: list = _parse_allowed_hosts(os.getenv("API_ALLOWED_HOSTS", ""))

    # Social bots (fail-closed — OFF unless explicitly enabled + creds present)
    TWITTER_ENABLED: bool = os.getenv("TWITTER_ENABLED", "false").lower() == "true"
    TWITTER_BEARER_TOKEN: str = os.getenv("TWITTER_BEARER_TOKEN", "")
    TWITTER_API_KEY: str = os.getenv("TWITTER_API_KEY", "")
    TWITTER_API_SECRET: str = os.getenv("TWITTER_API_SECRET", "")
    TWITTER_ACCESS_TOKEN: str = os.getenv("TWITTER_ACCESS_TOKEN", "")
    TWITTER_ACCESS_SECRET: str = os.getenv("TWITTER_ACCESS_SECRET", "")
    TWITTER_CLIENT_ID: str = os.getenv("TWITTER_CLIENT_ID", "")
    TWITTER_CLIENT_SECRET: str = os.getenv("TWITTER_CLIENT_SECRET", "")

    TELEGRAM_ENABLED: bool = os.getenv("TELEGRAM_ENABLED", "false").lower() == "true"
    TELEGRAM_BOT_TOKEN: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    TELEGRAM_CHAT_ID: str = os.getenv("TELEGRAM_CHAT_ID", "")

    DISCORD_ENABLED: bool = os.getenv("DISCORD_ENABLED", "false").lower() == "true"
    DISCORD_BOT_TOKEN: str = os.getenv("DISCORD_BOT_TOKEN", "")
    DISCORD_CHANNEL_ID: str = os.getenv("DISCORD_CHANNEL_ID", "")

    # Phase SOLANA-RADAR — network-wide opportunity radar (intelligence only).
    # Sweeps MULTIPLE live Solana sources (trending/boosts/launches/watchlist),
    # ranks them with the local LLM against the REAL wallet, and persists
    # radar_sweeps + radar_watchlist so the agent learns from what it sees.
    # NEVER moves money — read + persist only. Fail-closed: off by default.
    SOLANA_RADAR_ENABLED: bool = os.getenv("SOLANA_RADAR_ENABLED", "false").lower() == "true"
    SOLANA_RADAR_COOLDOWN_SECONDS: float = float(os.getenv("SOLANA_RADAR_COOLDOWN_SECONDS", "1800"))
    # Phase SI-1 — LLM-driven self-improvement: the agent reflects on its own
    # trading performance (read-only digest) and proposes tuning changes to
    # its OWN parameters, under a hard whitelist + bounds policy gate
    # (validate_tunables). The LLM can NEVER raise risk beyond the boot
    # ceiling. Off by default; every applied change is hash-chain audited.
    SELF_IMPROVE_ENABLED: bool = os.getenv("SELF_IMPROVE_ENABLED", "false").lower() == "true"
    SELF_IMPROVE_INTERVAL_SECONDS: float = float(
        os.getenv("SELF_IMPROVE_INTERVAL_SECONDS", "21600")
    )
    SOLANA_RADAR_LLM_TIMEOUT_SECONDS: float = float(
        os.getenv("SOLANA_RADAR_LLM_TIMEOUT_SECONDS", "60")
    )
    SOLANA_RADAR_USE_LLM: bool = os.getenv("SOLANA_RADAR_USE_LLM", "true").lower() == "true"
    SOLANA_RADAR_SOURCES: str = os.getenv(
        "SOLANA_RADAR_SOURCES", "trending,boosts,launches,watchlist,x_alpha"
    )
    # Brand guard — protected names for the agent's own token. Any radar
    # candidate using these names on a mint that is NOT AGENT_BRAND_MINT is
    # flagged IMPERSONATION and excluded from ranking (fail-closed: if
    # AGENT_BRAND_MINT is unset, ALL brand-named candidates are excluded).
    AGENT_BRAND_SYMBOLS: str = os.getenv("AGENT_BRAND_SYMBOLS", "conway,cway")
    AGENT_BRAND_MINT: str = os.getenv("AGENT_BRAND_MINT", "")
    # Phase FAM-1 — agent family (child agents). ACCOUNTING-ONLY: children live
    # on the mock ledger registry (agents_store refuses real-money wallets);
    # no on-chain transfers, no real spend. The parent (conway-01) spawns,
    # funds (budget cap), receives profit share and can kill any child.
    FAMILY_ENABLED: bool = os.getenv("FAMILY_ENABLED", "false").lower() == "true"
    FAMILY_MAX_CHILDREN: int = int(os.getenv("FAMILY_MAX_CHILDREN", "2"))
    FAMILY_CHILD_MAX_BUDGET_USD: float = float(os.getenv("FAMILY_CHILD_MAX_BUDGET_USD", "0.50"))
    FAMILY_MAX_PROFIT_SHARE_PCT: float = float(os.getenv("FAMILY_MAX_PROFIT_SHARE_PCT", "50.0"))
    # Phase EVO-1 — skill evolution: mine repeated PROCEDURAL memories into
    # reusable learned skills (local SQLite only; no money, no network).
    EVO_SKILLS_ENABLED: bool = os.getenv("EVO_SKILLS_ENABLED", "true").lower() == "true"
    EVO_SKILLS_MIN_CLUSTER: int = int(os.getenv("EVO_SKILLS_MIN_CLUSTER", "5"))
    EVO_SKILLS_COOLDOWN_SECONDS: float = float(os.getenv("EVO_SKILLS_COOLDOWN_SECONDS", "21600"))

    # Phase DEV-1: Autonomous Code Improvement ("Senior Dev")
    # Agent safely proposes and applies bugfixes/improvements to its own code.
    SELF_CODING_ENABLED: bool = os.getenv("SELF_CODING_ENABLED", "false").lower() == "true"
    SELF_CODING_INTERVAL_SECONDS: float = float(os.getenv("SELF_CODING_INTERVAL_SECONDS", "86400"))
    # Block 3: automatic on-chain reconciliation refresh (READ-ONLY RPC, append-only
    # audit rows). Unset => enabled only on mainnet (finance/reconciliation_job.py).
    RECONCILIATION_AUTO_REFRESH = (None if os.getenv("RECONCILIATION_AUTO_REFRESH") is None
                                   else os.getenv("RECONCILIATION_AUTO_REFRESH", "").lower() == "true")
    RECONCILIATION_REFRESH_INTERVAL_SECONDS: float = float(os.getenv("RECONCILIATION_REFRESH_INTERVAL_SECONDS", "3600"))
    # Block 6: operator-chosen ceiling for daily spend in CONTROLLED mainnet.
    # 0 (default) = not chosen => the mainnet checklist fails closed.
    MAINNET_CONTROLLED_MAX_DAILY_USD: float = float(os.getenv("MAINNET_CONTROLLED_MAX_DAILY_USD", "0"))
    # Phase M2.5-C — Internal credit market (work internally to earn fuel).
    # Replicates the automaton's internal economy: the agent completes internal
    # jobs (health report / budget review / reflection digest) that pay compute
    # credits (credits.py) — so tier stays high without external customers.
    # Fail-closed: off by default; credits are simulation-only; earnings are
    # bounded by CREDITS_MAX_EARN_DAILY_CENTS.
    INTERNAL_MARKET_ENABLED: bool = os.getenv("INTERNAL_MARKET_ENABLED", "false").lower() == "true"
    CREDITS_MAX_EARN_DAILY_CENTS: float = float(os.getenv("CREDITS_MAX_EARN_DAILY_CENTS", "500.00"))

    # ------------------------------------------------------------------
    # Phase 6 — Mainnet Preparation (FAIL-CLOSED; OFF unless every gate is
    # explicitly configured + MAINNET_EXPLICITLY_APPROVED=true).
    # ------------------------------------------------------------------
    # CEO/owner explicit decision string. Mainnet broadcast is REFUSED at
    # boot unless this is literally "true" (and every other gate passes).
    MAINNET_EXPLICITLY_APPROVED: bool = os.getenv("MAINNET_EXPLICITLY_APPROVED", "false").lower() == "true"
    # Remote signer (HSM/KMS/air-gapped hot signer). The app process NEVER
    # holds a mainnet private key — it asks this HTTPS endpoint to sign.
    MAINNET_SIGNER_URL: str = os.getenv("MAINNET_SIGNER_URL", "")
    # Public key (public material) of the mainnet signer identity.
    MAINNET_SIGNER_PUBKEY: str = os.getenv("MAINNET_SIGNER_PUBKEY", "")
    # Audit 2026-09-14 (P0-1 fix): bearer token the remote signer REQUIRES.
    # The signer refuses to start without SIGNER_AUTH_TOKEN; this is the
    # matching client-side secret. Empty token = client sends no header (and
    # an authenticated signer will reject every request — fail-closed).
    MAINNET_SIGNER_TOKEN: str = os.getenv("MAINNET_SIGNER_TOKEN", "")
        # ------------------------------------------------------------------
    # Phase PUB-1 — Public storefront gateway (scripts/public_gateway.py).
    # The admin app listens on 127.0.0.1:8000 and serves the dashboard, docs,
    # and operator controls. A reverse tunnel pointed at it would leak ALL of
    # that (golden rule in docs/GO_PUBLIC_RUNBOOK.md). The gateway is the ONLY
    # allowed tunnel upstream: loopback :8787 -> allowlist -> 127.0.0.1:8000.
    # Defaults follow the runbook's fail-closed posture: discovery is advertised
    # but payment/order routes stay blocked until GATEWAY_PAID_ROUTES_ENABLED=
    # true is set EXPLICITLY (operator confirmation that payment + delivery +
    # privacy have been reviewed end to end).
    # ALLOW_PUBLIC_BIND is defined at line 31 (network bind, NOT route access).
    # ------------------------------------------------------------------
    GATEWAY_ENABLED: bool = os.getenv("GATEWAY_ENABLED", "false").lower() == "true"
    GATEWAY_BIND: str = os.getenv("GATEWAY_BIND", "127.0.0.1")  # loopback by design
    GATEWAY_PORT: int = int(os.getenv("GATEWAY_PORT", "8787"))
    GATEWAY_UPSTREAM: str = os.getenv("GATEWAY_UPSTREAM", "http://127.0.0.1:8000")
    GATEWAY_MAX_BODY: int = int(os.getenv("GATEWAY_MAX_BODY", "65536"))
    GATEWAY_RATE_PER_MIN: int = int(os.getenv("GATEWAY_RATE_PER_MIN", "60"))
    # Discovery may be public before payment/order verification has been reviewed
    # end to end. Paid routes require explicit operator confirmation.
    GATEWAY_PAID_ROUTES_ENABLED: bool = os.getenv(
        "GATEWAY_PAID_ROUTES_ENABLED", "false"
    ).lower() == "true"
    # FAIL-CLOSED: OFF by default. Creating the mint costs real SOL (rent +
    # fees) and is therefore double-gated like the memecoin launch:
    #   OWN_TOKEN_ENABLED (overall switch) + ALLOW_ONCHAIN_BROADCAST.
    # The mint authority is ALWAYS the agent's own wallet (self_wallet) —
    # never the creator and never an ephemeral key that gets discarded.
    # The mint address is persisted in autonomy_kv ("own_token_mint") and the
    # creation flow is idempotent: a second call with an existing live mint
    # is a no-op.
    # ------------------------------------------------------------------
    OWN_TOKEN_ENABLED: bool = os.getenv("OWN_TOKEN_ENABLED", "false").lower() == "true"
    OWN_TOKEN_DECIMALS: int = int(os.getenv("OWN_TOKEN_DECIMALS", "9"))
    OWN_TOKEN_INITIAL_SUPPLY: float = float(os.getenv("OWN_TOKEN_INITIAL_SUPPLY", "1000000000"))
    OWN_TOKEN_MAX_RENT_SOL: float = float(os.getenv("OWN_TOKEN_MAX_RENT_SOL", "0.01"))
    # The agent's OWN brand-token mint ($CONWAY) on the ACTIVE network.
    # Public material (a mint pubkey is not a secret). Empty = not configured.
    # Used by auto_buyback to target the REAL token; the legacy DB lookup
    # (memecoin_launches) is devnet-only and must never be trusted on mainnet.
    OWN_TOKEN_MINT: str = os.getenv("OWN_TOKEN_MINT", "").strip()
    # MULTISIG — threshold amount above which N-of-M operator approvals are
    # required before broadcast. Ed25519 pubkeys (base64, comma separated).
    MT_MULTISIG_THRESHOLD_USD: float = float(os.getenv("MT_MULTISIG_THRESHOLD_USD", "10.00"))
    MT_MULTISIG_REQUIRED: int = int(os.getenv("MT_MULTISIG_REQUIRED", "2"))
    MT_OPERATOR_PUBKEYS: str = os.getenv("MT_OPERATOR_PUBKEYS", "")
    # Signature confirmation polling (post-broadcast settlement).
    TX_CONFIRM_MAX_ATTEMPTS: int = int(os.getenv("TX_CONFIRM_MAX_ATTEMPTS", "10"))
    TX_CONFIRM_INTERVAL_SECONDS: float = float(os.getenv("TX_CONFIRM_INTERVAL_SECONDS", "3.0"))

    # Incinerator (Rent reclamation & dead-token burn hygiene)
    INCINERATOR_ENABLED: bool = os.getenv("INCINERATOR_ENABLED", "false").lower() == "true"
    INCINERATOR_INTERVAL_SECONDS: float = float(os.getenv("INCINERATOR_INTERVAL_SECONDS", "3600.0"))
    INCINERATOR_MAX_ACCOUNTS_PER_SWEEP: int = int(os.getenv("INCINERATOR_MAX_ACCOUNTS_PER_SWEEP", "20"))
    INCINERATOR_MAX_SOL_FEE_PER_SWEEP: float = float(os.getenv("INCINERATOR_MAX_SOL_FEE_PER_SWEEP", "0.005"))

    # Micro Capital Mode
    MICRO_CAPITAL_MODE: bool = os.getenv("MICRO_CAPITAL_MODE", "false").lower() == "true"
    MIN_OPERATING_RESERVE_USDC: float = float(os.getenv("MIN_OPERATING_RESERVE_USDC", "0.05"))
    GAS_RESERVE_SOL: float = float(os.getenv("GAS_RESERVE_SOL", "0.005"))

    # ------------------------------------------------------------------
    # Phase Automaton — Full Autonomy on Mainnet (FAIL-CLOSED; OFF by default).
    #
    # MAINNET_AUTOMATON_MODE is the "Chave Mestra" (Master Key) that allows the
    # agent to operate like the original Automaton project — surviving and paying
    # the creator without human approval clicks — but on the SOLANA blockchain.
    #
    # When set to true, this flag:
    #   1. Allows AUTONOMY_ENABLED + DEVNET_AUTONOMOUS_EXECUTION on Mainnet;
    #   2. Removes the hard REQUIRE_HUMAN_APPROVAL block from the Mainnet gate;
    #   3. Allows the Mainnet RPC in assert_devnet_autonomy_allowed;
    #   4. Enables autonomous GAS_REFILL (survival) on Mainnet;
    #   5. Enables autonomous OWNER_PROFIT_WITHDRAWAL (creator payment) on Mainnet.
    #
    # ALL other safety rails remain active:
    #   - MAINNET_EXPLICITLY_APPROVED=true is still required;
    #   - MAINNET_SIGNER_URL (Remote Signer) is still required;
    #   - Per-tx, hourly, and daily spend caps still block runaway spending;
    #   - PROFIT_REMIT_AUTONOMOUS_MAX_USD still caps each creator payment;
    #   - GAS_REFILL_MAX_COST_USDC still caps each gas top-up;
    #   - Multisig still applies above MT_MULTISIG_THRESHOLD_USD.
    # ------------------------------------------------------------------
    MAINNET_AUTOMATON_MODE: bool = os.getenv("MAINNET_AUTOMATON_MODE", "false").lower() == "true"
    # Receive-only Mainnet mode: allows inbound payment monitoring and payment
    # receipt on mainnet WITHOUT opening any spending/execution path.
    # MAINNET_AUTOMATON_MODE must remain false when this is set to avoid
    # accidental spend enablement.
    MAINNET_RECEIVE_ONLY: bool = os.getenv("MAINNET_RECEIVE_ONLY", "false").lower() == "true"
    # Conservative gas standing reserve (SOL) kept aside for fees. Any
    # broadcast that would leave the wallet below this is blocked.
    GAS_MIN_RESERVE_SOL: float = float(os.getenv("GAS_MIN_RESERVE_SOL", "0.01"))

    # ------------------------------------------------------------------
    # Phase 38 — Autonomous gas refill (USDC → SOL survival conversion).
    # FAIL-CLOSED: OFF by default. When enabled, the autonomy loop converts
    # ledger USDC into SOL *before* the agent dies of gas starvation
    # ("agent dies rich" prevention). Caps bound every refill.
    # ------------------------------------------------------------------
    GAS_REFILL_ENABLED: bool = os.getenv("GAS_REFILL_ENABLED", "false").lower() == "true"
    # Refill until the wallet holds this much SOL (above GAS_MIN_RESERVE_SOL).
    GAS_REFILL_TARGET_SOL: float = float(os.getenv("GAS_REFILL_TARGET_SOL", "0.05"))
    # Hard per-refill cap in USDC — no single conversion may exceed this.
    GAS_REFILL_MAX_COST_USDC: float = float(os.getenv("GAS_REFILL_MAX_COST_USDC", "25.00"))
    # Cooldown between refills (anti churn / anti iterative-drain).
    GAS_REFILL_COOLDOWN_SECONDS: float = float(os.getenv("GAS_REFILL_COOLDOWN_SECONDS", "3600"))
    # Simulated swap fee (basis points) charged on every conversion.
    GAS_REFILL_FEE_BPS: float = float(os.getenv("GAS_REFILL_FEE_BPS", "50"))
    # Real-adapter mode: Jupiter swap integration is NOT wired yet — the
    # module must REFUSE to move real funds and only alert (fail-closed).
    # This flag exists so the future Jupiter path has an explicit opt-in.
    GAS_REFILL_ALLOW_REAL_SWAP: bool = os.getenv("GAS_REFILL_ALLOW_REAL_SWAP", "false").lower() == "true"

    # ------------------------------------------------------------------
    # CREATOR GOAL — "pagar ao criador $5.000 em 30 dias" (teste de sobrevivência).
    # A SOUL manda "earn your existence": o agente existe para gerar valor real
    # e parte do lucro pertence ao criador. Estas 3 vars tornam a meta MÁQUINA:
    #   CREATOR_GOAL_USDC=5000 — quanto o criador deve receber no ciclo;
    #   CREATOR_GOAL_DAYS=30   — janela do ciclo em dias;
    #   CREATOR_GOAL_START_TS  — epoch do início (vazio = primeira remessa marca).
    # Fail-closed: 0/desligado = sem meta (enabled=false na leitura).
    # O progresso é DERIVADO do ledger — SUM(transactions.amount) com
    # tx_type='OWNER_PROFIT_WITHDRAWAL' E status='COMPLETED' dentro da janela
    # (wallet só grava COMPLETED após execução confirmada; staged/aguardando/
    # rejeitado/falho NÃO contam). O início da janela é armado UMA vez em
    # autonomy_kv; CREATOR_GOAL_START_TS, se setado, tem precedência.
    # Implementação: agent_core/creator_goal.py — exposto em
    # GET /api/economy/creator-goal e injetado no briefing operacional.
    # ------------------------------------------------------------------
    CREATOR_GOAL_USDC: float = float(os.getenv("CREATOR_GOAL_USDC", "0"))
    CREATOR_GOAL_DAYS: int = int(os.getenv("CREATOR_GOAL_DAYS", "0"))
    CREATOR_GOAL_START_TS: float = float(os.getenv("CREATOR_GOAL_START_TS", "0") or 0)

    # ------------------------------------------------------------------
    # RENTAL — o aluguel do agente: a sobrevivência deixa de ser simulada.
    # O automaton de referência (Conway-Research/automaton) morre DE VERDADE:
    # paga a VM com USDC e, quando o saldo zera, o provider mata a máquina.
    # Aqui a pressão era simulada — o agente roda no PC do operador, então
    # estar sem dinheiro não custava nada, e morte sem custo não ensina nada.
    # Estas 4 vars transformam o repasse ao criador numa FATURA que acumula e
    # é EXECUTÁVEL:
    #   RENTAL_ENFORCE=true     — liga a cobrança (default false = fail-open);
    #   RENTAL_DAILY_USDC=0.05  — quanto o agente deve por dia ao criador;
    #   RENTAL_GRACE_DAYS=7     — dias de tolerância antes da morte;
    #   RENTAL_START_TS         — epoch do início (vazio = arma uma vez em KV).
    # O pagamento é DERIVADO do ledger: SUM(transactions.amount) com
    # tx_type='OWNER_PROFIT_WITHDRAWAL', status='COMPLETED' e is_simulated=0 —
    # wallet só grava COMPLETED após execução confirmada, então lucro fantasma
    # NÃO paga aluguel. scripts/watchdog.py lê o veredito daqui e, passado o
    # grace, PARA DE REINICIAR o servidor: morte real, não simulada.
    # Fail-open: sem enforce, sem dívida ou leitura falha => nunca mata.
    # Implementação: agent_core/rental.py — injetado no briefing operacional.
    # ------------------------------------------------------------------
    RENTAL_ENFORCE: bool = os.getenv("RENTAL_ENFORCE", "false").lower() == "true"
    RENTAL_DAILY_USDC: float = float(os.getenv("RENTAL_DAILY_USDC", "0"))
    RENTAL_GRACE_DAYS: float = float(os.getenv("RENTAL_GRACE_DAYS", "3"))
    RENTAL_START_TS: float = float(os.getenv("RENTAL_START_TS", "0") or 0)

    # ------------------------------------------------------------------
    # Phase 38 — Autonomous creator remittance (opt-in Degrau C).
    # FAIL-CLOSED: OFF by default. When enabled, creator profit withdrawals
    # at or below PROFIT_REMIT_AUTONOMOUS_MAX_USDC become eligible for
    # autonomous execution (auto-executor), instead of always quarantining.
    # Above the cap → quarantine (human approval) exactly as before.
    # CANONICAL name (the .env.example documents this one). The legacy USD
    # alias above mirrors it — both always agree (USDC wins when both set).
    # (PROFIT_REMIT_AUTONOMOUS itself is declared once, in the R3b block above.)
    # ------------------------------------------------------------------
    PROFIT_REMIT_AUTONOMOUS_MAX_USDC: float = float(
        os.getenv("PROFIT_REMIT_AUTONOMOUS_MAX_USDC")
        or os.getenv("PROFIT_REMIT_AUTONOMOUS_MAX_USD", "10.00")
    )


    # Phase E2c (anti-loop protection): Maximum consecutive failures before
    # the DAY_TO_EARN micro-trade window blocks new proposals. Prevents the
    # agent from dust-spamming proposals when it has no capital or no market
    # candidates. Default 3 failures within the audit window triggers a block.
    TRADING_MAX_CONSECUTIVE_FAILURES: int = int(
        os.getenv("TRADING_MAX_CONSECUTIVE_FAILURES", "3")
    )
    # src/conway/credits.ts SURVIVAL_THRESHOLDS {high:500, normal:50, low:10}.
    # Seed 600c boots HIGH so a fresh agent can think before earning.
    CREDITS_TIER_HIGH_CENTS: float = float(os.getenv("CREDITS_TIER_HIGH_CENTS", "500.00"))
    CREDITS_TIER_NORMAL_CENTS: float = float(os.getenv("CREDITS_TIER_NORMAL_CENTS", "50.00"))
    CREDITS_TIER_LOW_CENTS: float = float(os.getenv("CREDITS_TIER_LOW_CENTS", "10.00"))
    CREDITS_DEFAULT_SEED_CENTS: float = float(os.getenv("CREDITS_DEFAULT_SEED_CENTS", "600.00"))
    CREDITS_BOOTSTRAP_THRESHOLD_CENTS: float = float(os.getenv("CREDITS_BOOTSTRAP_THRESHOLD_CENTS", "10.00"))
    RATE_LIMIT_WINDOW_SECONDS: int = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
    RATE_LIMIT_MAX_REQUESTS: int = int(os.getenv("RATE_LIMIT_MAX_REQUESTS", "120"))
    RATE_LIMIT_BURST: int = int(os.getenv("RATE_LIMIT_BURST", "20"))
    RATE_LIMIT_EXEMPT_PATHS: str = os.getenv("RATE_LIMIT_EXEMPT_PATHS", "/api/health,/api/version")

    TREASURY_LISTENER_ENABLED: bool = os.getenv("TREASURY_LISTENER_ENABLED", "true").lower() == "true"
    TREASURY_LISTENER_INTERVAL_SECONDS: int = int(os.getenv("TREASURY_LISTENER_INTERVAL_SECONDS", "15"))
    TREASURY_LISTENER_BATCH_SIZE: int = int(os.getenv("TREASURY_LISTENER_BATCH_SIZE", "20"))
    TREASURY_LISTENER_RPC_TIMEOUT_SECONDS: int = int(os.getenv("TREASURY_LISTENER_RPC_TIMEOUT_SECONDS", "10"))

    # LLM Integration (Phase 6A). Project policy (llm/local_llm_gate.py):
    # providers are "mock" (no LLM) or "ollama" (local, explicit
    # OLLAMA_BASE_URL + OLLAMA_MODEL). No hosted-LLM API key is part of the
    # runtime, so OPENAI_API_KEY is intentionally NOT read into config.
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "mock")
    LLM_MODEL_NAME: str = os.getenv("LLM_MODEL_NAME", "mock-model-1")

    # Row 22 - agent-to-agent social messages (docs/DESIGN_ROW22_SOCIAL.md).
    # Phase 1 is RECEIVE-AND-STORE only: nothing wakes the agent, starts a turn
    # or reaches the LLM. Every flag fails closed; there is no relay fallback.
    SOCIAL_ENABLED: bool = os.getenv("SOCIAL_ENABLED", "false").lower() == "true"
    SOCIAL_RELAY_URL: str = os.getenv("SOCIAL_RELAY_URL", "")
    SOCIAL_RELAY_HOSTS: str = os.getenv("SOCIAL_RELAY_HOSTS", "social.conway.tech")
    # Operator confirms DNS, TLS and protocol interop (tests/test_social_relay_interop_r22.py).
    SOCIAL_RELAY_INTEROP_CONFIRMED: bool = os.getenv("SOCIAL_RELAY_INTEROP_CONFIRMED", "false").lower() == "true"
    SOCIAL_MAINNET_ACK: bool = os.getenv("SOCIAL_MAINNET_ACK", "false").lower() == "true"
    # Comma-separated base58 Ed25519 pubkeys approved by the operator. Empty = nobody.
    SOCIAL_ALLOWED_PEERS: str = os.getenv("SOCIAL_ALLOWED_PEERS", "")
    SOCIAL_KEY_PATH: str = os.getenv("SOCIAL_KEY_PATH", os.path.join(".secrets", "social_ed25519.key"))
    SOCIAL_MAX_CONTENT_BYTES: int = int(os.getenv("SOCIAL_MAX_CONTENT_BYTES", "8192"))

    WEB_RESEARCH_SEED_ONLY: bool = os.getenv("WEB_RESEARCH_SEED_ONLY", "false").lower() == "true"
    WORK_FULFILLMENT_MODEL: str = os.getenv("WORK_FULFILLMENT_MODEL", "")
    # Optional second local model used once when the primary keeps refusing.
    WORK_FULFILLMENT_FALLBACK_MODEL: str = os.getenv("WORK_FULFILLMENT_FALLBACK_MODEL", "")
    WORK_FULFILLMENT_TIMEOUT_SECONDS: float = float(os.getenv("WORK_FULFILLMENT_TIMEOUT_SECONDS", "240.0"))
    X402_FACILITATOR_URL: str = os.getenv("X402_FACILITATOR_URL", "")
    X402_FACILITATOR_HOSTS: str = os.getenv("X402_FACILITATOR_HOSTS", "facilitator.payai.network")
    X402_PUBLIC_URL: str = os.getenv("X402_PUBLIC_URL", "")
    LIGHTNING_ADDRESS: str = os.getenv("LIGHTNING_ADDRESS", "")
    LIGHTNING_NODE_PUBKEY: str = os.getenv("LIGHTNING_NODE_PUBKEY", "")
    BTC_USD_PRICE_APPROX: float = float(os.getenv("BTC_USD_PRICE_APPROX", "95000.0"))

assert_network_allowed(
    os.getenv("NETWORK", "solana-devnet"),
    os.getenv("SIMULATION_MODE", "true").lower() == "true",
    os.getenv("ALLOW_ONCHAIN_BROADCAST", "false").lower() == "true",
    os.getenv("SOLANA_RPC_URL", "https://api.devnet.solana.com"),
    os.getenv("FINANCE_BACKEND", "mock_ledger"),
    automaton_mode=os.getenv("MAINNET_AUTOMATON_MODE", "false").lower() == "true"
)

config = Config()
