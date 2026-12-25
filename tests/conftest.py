import os
import pathlib as _pathlib
from pathlib import Path
import tempfile
import pytest
from unittest.mock import patch
import sqlite3 as _sqlite3

os.environ["TEST_ENV"] = "true"
# Phase 2F-POST-AUDIT — SELF-CODING TEST ISOLATION. The live .secrets/.env
# once shipped SELF_CODING_ENABLED=true (an LLM rewriting mainnet trading code
# every 300s), and a pytest run inherited it: config.py's load_dotenv
# (override=False) lets .secrets/.env fill any key NOT already in os.environ.
# Pinning the key HERE — before ANY project import — guarantees config.py reads
# "false" no matter what .env / .secrets/.env / the shell say. This mutates only
# this pytest process's environment, never the user's. The per-test fixture
# _self_coding_guard (below) re-forces it so no later code can reactivate it.
os.environ["SELF_CODING_ENABLED"] = "false"
os.environ["SELF_CODING_INTERVAL_SECONDS"] = "86400"
os.environ["X402_FACILITATOR_URL"] = ""
os.environ["X402_PUBLIC_URL"] = ""
os.environ["LIGHTNING_ADDRESS"] = ""
os.environ["MAINNET_SIGNER_PQ_TRANSPORT_REQUIRED"] = "false"
os.environ["MAINNET_SIGNER_PQ_PUB_FILE"] = ""
os.environ["MAINNET_SIGNER_PQ_MLDSA65_PUBKEY"] = ""
os.environ["MAINNET_SIGNER_PQ_FINGERPRINT"] = ""

# ---------------------------------------------------------------------------
# J2(4) sqlite3 live-DB guard — intercept any test that opens data/conway_agent.db
# directly (should use CONWAY_DB_PATH env var instead).
# Violations are collected and reported as a warning (not a hard fail) so that
# pre-existing violations don't block the whole suite.
# ---------------------------------------------------------------------------
_REPO_ROOT_CF = _pathlib.Path(__file__).parent.parent.resolve()
_LIVE_DB_CANONICAL = (_REPO_ROOT_CF / "data" / "conway_agent.db").resolve()
_REAL_SQLITE_CONNECT = _sqlite3.connect
_J24_VIOLATIONS: list = []


def _guarded_sqlite_connect(database, *args, **kwargs):
    try:
        db_path = _pathlib.Path(str(database)).resolve()
        if db_path == _LIVE_DB_CANONICAL:
            caller = ""
            import traceback as _tb
            for frame in _tb.extract_stack()[:-1]:
                if "conftest" not in frame.filename and "sqlite3" not in frame.filename:
                    caller = f"{frame.filename}:{frame.lineno} in {frame.name}"
                    break
            _J24_VIOLATIONS.append(caller or str(database))
            # J2(4) HARD BLOCK: raise so that tests cannot accidentally open the
            # live production DB (data/conway_agent.db).  Tests must set
            # CONWAY_DB_PATH env var to a temp path.
            raise RuntimeError(
                f"Test attempted to open live production DB at {_LIVE_DB_CANONICAL}. "
                "Set CONWAY_DB_PATH to a temp path instead."
                + (f" Called from: {caller}" if caller else "")
            )
    except RuntimeError:
        raise
    except Exception:
        pass
    return _REAL_SQLITE_CONNECT(database, *args, **kwargs)


_sqlite3.connect = _guarded_sqlite_connect
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _isolate_env_vars(monkeypatch):
    """Ensure environment variables (especially NETWORK) and PQ pub bundle fallback don't leak between tests."""
    old_env = os.environ.copy()
    try:
        from security import remote_signer as _remote_signer

        monkeypatch.setattr(
            _remote_signer,
            "_default_agent_pq_pub_path",
            lambda: _pathlib.Path(tempfile.gettempdir()) / "nonexistent_test_signer_pq_pub.json",
        )
    except Exception:
        pass
    yield
    os.environ.clear()
    os.environ.update(old_env)

# Isolate pytest from the live dashboard database BEFORE any project imports.
_fd, _TEST_DB_PATH = tempfile.mkstemp(prefix="conway_agent_test_", suffix=".db")
os.close(_fd)
os.environ["CONWAY_DB_PATH"] = _TEST_DB_PATH
# Same for the throwaway self-wallet key: agent_core/self_wallet.py defaults to
# <repo>/.secrets/agent_wallet.key, so tests used to GENERATE a key file inside
# the repository's .secrets directory. Tests that need a specific path still
# override CONWAY_SELF_WALLET_KEY with monkeypatch.
os.environ["CONWAY_SELF_WALLET_KEY"] = os.path.join(
    tempfile.mkdtemp(prefix="conway_self_wallet_"), "agent_wallet.key")
os.environ["CONWAY_TEST_DB_SECRETS_DIR"] = tempfile.mkdtemp(prefix="conway_db_sec_")
os.environ["MAINNET_AUTOMATON_MODE"] = "false"
os.environ["MEMECOIN_LAUNCH_ENABLED"] = "false"
os.environ["OPERATOR_TOKEN"] = "test-operator-token"
# M1: TestClient sends Host "testserver"; production stays loopback-only.
os.environ["API_ALLOWED_HOSTS"] = "127.0.0.1,localhost,testserver"
os.environ["DEV_RESET_TOKEN"] = "test-reset-token"
os.environ["REQUIRE_OPERATOR_AUTH"] = "true"
# Hermetic gateway baseline: production may run on port 8788 for tunnel,
# but unit tests assert against the fail-closed port 8787 and disabled routes.
os.environ["GATEWAY_ENABLED"] = "false"
os.environ["GATEWAY_PAID_ROUTES_ENABLED"] = "false"
os.environ["GATEWAY_PORT"] = "8787"
# Hermetic human-approval baseline: the live .secrets/.env sets
# REQUIRE_HUMAN_APPROVAL=false + MAINNET_AUTOMATON_MODE=true for the real
# mainnet agent. Tests must NEVER inherit that: staging a transfer is expected
# to land in PENDING_APPROVAL and the human-approval guardrails must be the
# tested default. Pin it here (os.environ wins over load_dotenv override=False).
os.environ["REQUIRE_HUMAN_APPROVAL"] = "true"
# Same reasoning for the memecoin launch flow: tests must see the fail-closed
# human-approval default, not the live .secrets/.env override.
os.environ["MEMECOIN_HUMAN_APPROVAL_REQUIRED"] = "true"
# Hermetic multisig baseline: the live .secrets/.env registers real operator
# pubkeys (2-of-2, $10 threshold) for the production mainnet agent. If tests
# inherited that, plain ledger-arithmetic tests (e.g. phase19d USDC transfer)
# would hit a "Multisig not satisfied" PermissionError. Multisig-specific
# tests monkeypatch config.MT_* themselves, so an empty baseline is safe.
os.environ["MT_OPERATOR_PUBKEYS"] = ""
os.environ["ALLOW_ONCHAIN_BROADCAST"] = "false"
os.environ["SIMULATION_MODE"] = "false"

# Hermetic credits baseline: tests that assert on the HIGH/NORMAL/LOW tiers
# or seed values expect the baseline defaults (e.g. 500c for high tier).
# We must pin them here so load_dotenv does not pull operator overrides from .env.
os.environ["CREDITS_TIER_HIGH_CENTS"] = "500.00"
os.environ["CREDITS_TIER_NORMAL_CENTS"] = "50.00"
os.environ["CREDITS_TIER_LOW_CENTS"] = "10.00"
os.environ["CREDITS_DEFAULT_SEED_CENTS"] = "600.00"
os.environ["CREDITS_BOOTSTRAP_THRESHOLD_CENTS"] = "10.00"
os.environ["CREDITS_MAX_EARN_DAILY_CENTS"] = "500.00"
os.environ["NETWORK"] = "solana-devnet"
os.environ["SOLANA_RPC_URL"] = "https://api.devnet.solana.com"
# Hermetic SOL price baseline: the live .secrets/.env enables the live SOL/USD
# oracle (SOL_PRICE_LIVE_ENABLED=true) for the real mainnet agent. Tests must
# never resolve a price over the network — suites that assert on SOL arithmetic
# monkeypatch config.SOL_USD_PRICE and expect THAT exact value to be used.
# Pin it here (os.environ wins over load_dotenv override=False). The live-oracle
# behavior itself is covered by test_sol_price.py, which enables the flag via
# monkeypatch on the config object.
os.environ["SOL_PRICE_LIVE_ENABLED"] = "false"
# Hermetic baseline: finance backend is ALWAYS the mock ledger in tests.
# The live .env may select solana_adapter for real devnet reads; tests must
# never depend on network/key material or on .env leakage. Suites that need
# the real-money behavior override via monkeypatch on the factory singleton.
os.environ["FINANCE_BACKEND"] = "mock_ledger"
# Pin config.py's spend-limit defaults BEFORE imports: production's tighter
# caps in .secrets/.env must not change mock-ledger test scenarios.
# This affects pytest only; production configuration is left untouched.
os.environ["PER_TX_LIMIT_USD"] = "5.00"
os.environ["HOURLY_LIMIT_USD"] = "3.00"
os.environ["DAILY_LIMIT_USD"] = "10.00"
os.environ["MONTHLY_LIMIT_USD"] = "100.00"
# Hermetic spend caps: the live .env may lower the autonomous-executor batch
# or raise the quarantine threshold for real devnet operation (e.g. batch
# 0.05 / quarantine 0.10). Tests must see the config.py defaults so cap
# arithmetic (e.g. 3x0.10 vs batch cap) stays deterministic.
os.environ["AUTONOMOUS_EXECUTION_BATCH_USDC"] = "0.25"
os.environ["AUTONOMOUS_EXECUTION_BATCH_SOL"] = "0.002"
os.environ["AUTONOMOUS_QUARANTINE_USDC"] = "0.02"
# Hermetic REVENUE-CHAIN baseline: production enables the public storefront
# gateway, paid work fulfillment and opt-in arbitrage execution (operator
# decision in .secrets/.env). Tests must ALWAYS see the fail-closed CODE
# defaults; a suite that needs a flag ON turns it on itself via monkeypatch.
# Without this pin, enabling the operator's channel would flip test behavior
# from under the suite (e.g. the gateway fail-closed regression in
# test_proposal_policy_diagnostics.py asserts these are False).
os.environ["GATEWAY_ENABLED"] = "false"
os.environ["GATEWAY_PAID_ROUTES_ENABLED"] = "false"
os.environ["WORK_FULFILLMENT_ENABLED"] = "false"
# Paid-work model choice is an operator decision (llm.env); tests keep defaults.
os.environ["WORK_FULFILLMENT_MODEL"] = ""
os.environ["WORK_FULFILLMENT_FALLBACK_MODEL"] = ""
os.environ["ARBITRAGE_AUTO_EXECUTE"] = "false"
# Only the MEV notional cap is pinned (not the whole policy): the live .env
# lowers it to fit the surviving wallet, while tests keep the code default.
os.environ["ARBITRAGE_MAX_SOL_PER_TRADE"] = "0.01"
# Hermetic GAS RESERVE baseline: the live .env tightens this to 0.002 SOL (to
# fit the surviving wallet), while security tests assert the 0.01 SOL code
# default — e.g. test_arbitrage_executor::test_gas_reserve_refuses proves an
# executor with 0.011 SOL refuses a 0.005 SOL trade, which is only true at the
# 0.01 default. Left unpinned, the suite passed on CI (no .env) and failed on
# any machine with the operator's .env — a false "production failure" signal
# exactly where the fail-closed gas gate is verified.
os.environ["GAS_MIN_RESERVE_SOL"] = "0.01"
# Hermetic LLM credentials: the live .env may hold the operator's real
# NVIDIA/OpenAI key + base URL; tests must never depend on network calls or
# key material. Suites that need a key set it via monkeypatch explicitly.
os.environ["OPENAI_API_KEY"] = ""
os.environ["OPENAI_BASE_URL"] = ""
os.environ["NVIDIA_API_KEY"] = ""
os.environ["NVIDIA_BASE_URL"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_CHAT_ID"] = ""
os.environ["DISCORD_WEBHOOK_URL"] = ""
# Hermetic LOCAL-INFERENCE baseline: the live .secrets/.env points the LLM at a
# real loopback Ollama server (LLM_PROVIDER=ollama, OLLAMA_MODEL=llama3.2:3b,
# OLLAMA_BASE_URL=http://127.0.0.1:11434). agent_core.inference_router.
# InferenceRouter auto-wires an OllamaProviderAdapter from OLLAMA_MODEL alone
# (see InferenceRouter.__init__: `model = os.getenv("OLLAMA_MODEL", "").strip()`
# -> adapter only when truthy), so on any machine where Ollama happens to be
# running the router stopped returning the deterministic MockDecider and
# reported provider="ollama" — flipping test_phase25_cognition /
# test_phase33_inference_router (which assert the mock_fallback contract) to red
# and making local runs depend on live CPU/GPU inference. Pinning OLLAMA_MODEL to
# "" disables that. The key is kept PRESENT (empty) so config.py's
# load_dotenv(override=False) leaves it alone; suites that want local inference
# opt in via monkeypatch.setenv explicitly.
os.environ["OLLAMA_MODEL"] = ""
# OLLAMA_BASE_URL must stay a VALID loopback URL rather than "": fail-closed
# guards (e.g. economic_core/self_improve.ask_llm_for_tuning) return {} unless
# the endpoint starts with http://127.0.0.1 or http://localhost, and blanking it
# turned those tests into false failures. This is also exactly the value
# agent_core.llm_adapter / economic_core.solana_radar default to when the key is
# unset, so CI (no .secrets/.env) and local runs now agree byte-for-byte.
os.environ["OLLAMA_BASE_URL"] = "http://127.0.0.1:11434"  # kept as loopback for fail-closed guards
os.environ["OLLAMA_TIMEOUT_SEC"] = "0.5"  # fast fail: Ollama not running in tests → ConnectionRefused in <0.5s
os.environ["OLLAMA_MODEL"] = ""  # empty = no Ollama model in tests
# LLM_PROVIDER must never be "openai" in tests without a key: the .env sets it
# to openai for the live agent, but tests run with an empty key and must fall
# back to the Mock provider.
os.environ["LLM_PROVIDER"] = "mock"
os.environ["LLM_MODEL_NAME"] = "mock-model-1"
# Hermetic LLM timeouts: production .env raises these for NVIDIA cold start
# (~40s); tests keep the fast 10s defaults so suites stay quick.
os.environ["AGENT_STEP_TIMEOUT_SEC"] = "10"
os.environ["LLM_TIMEOUT_SEC"] = "10"
os.environ["LLM_REQUEST_TIMEOUT_SEC"] = "10"
# Hermetic baseline: the keyless devnet observer performs REAL JSON-RPC calls,
# so tests start with it disabled. Suites that exercise the observer override
# via monkeypatch on config (see test_phase35 / test_devnet_observer).
os.environ["DEVNET_OBSERVER_ENABLED"] = "false"
# Hermetic autonomy baseline: the default must be OFF so suites that assert
# config defaults are machine-independent (no .env leakage). Suites that
# exercise autonomy enable it via monkeypatch/patch.object explicitly.
os.environ["DEVNET_AUTONOMY_ENABLED"] = "false"
os.environ["DEVNET_AUTONOMOUS_EXECUTION"] = "false"
os.environ["AUTONOMY_ENABLED"] = "false"
# Hermetic .secrets/.env parity: config.py now loads the live repo's
# .secrets/.env (override=False), and that file sets these three knobs to
# NON-default values (TREASURY_LISTENER_ENABLED=false, SURVIVAL_USE_REAL_BALANCE
# =true, AUTONOMOUS_TURN_TRANSFER_LIMIT=2). Pin the defaults here so local runs
# stay deterministic and CI (which has no .secrets dir) matches exactly.
os.environ["TREASURY_LISTENER_ENABLED"] = "true"
os.environ["SURVIVAL_USE_REAL_BALANCE"] = "false"
os.environ["AUTONOMOUS_TURN_TRANSFER_LIMIT"] = "3"
os.environ["MAINNET_AUTOMATON_MODE"] = "false"
os.environ["MAINNET_EXPLICITLY_APPROVED"] = "false"
os.environ["TRADING_ENGINE_ENABLED"] = "false"
os.environ["TRADING_AUTO_EXECUTE"] = "false"
os.environ["TREASURY_OWNER_WALLET"] = "34PqMpSfpFAaKYtZgAxTtpC3SdWKzoXUiGoH5wHqisyp"
os.environ["GAS_REFILL_ENABLED"] = "false"
os.environ["PROFIT_REMIT_AUTONOMOUS"] = "false"
os.environ["PROFIT_AUTO_REMIT_ENABLED"] = "false"
os.environ["TRADING_AUTO_PROPOSE_COOLDOWN_SECONDS"] = "0"
# ── Default-TRUE flags that make real network calls ──────────────────────────
# config.py defaults these to "true" but tests must NEVER make external calls.
# Each one that reaches _after_cycle would block on a socket (DefiLlama,
# Ollama, DexScreener, etc.) causing the entire pytest suite to hang.
os.environ["SOLANA_SIGHT_ENABLED"] = "false"   # DefiLlama HTTPS → blocks
os.environ["NETWORK_DIGEST_ENABLED"] = "false"  # DexScreener + LLM → blocks
os.environ["SELF_KNOWLEDGE_ENABLED"] = "false"  # LLM inference → slow
os.environ["INCOME_LEARNER_ENABLED"] = "false"  # LLM inference → slow
os.environ["EVO_SKILLS_ENABLED"] = "false"       # LLM inference
os.environ["SOLANA_RADAR_USE_LLM"] = "false"     # Ollama → blocks
os.environ["RECONCILIATION_AUTO_REFRESH"] = "false"  # public mainnet RPC → never from tests

# CI parity: profit-remit STAGING (economy.stage_owner_withdrawal) validates a
# base58 address before parking the withdrawal and fails closed without one.
# CI has no .secrets/.env to supply it, so pin a well-known VALID base58
# address here. Nothing is ever broadcast (ALLOW_ONCHAIN_BROADCAST=false).
os.environ["CREATOR_PAYOUT_WALLET"] = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
# Set high rate limit in tests so 429 Never fires from test client traffic
os.environ["RATE_LIMIT_MAX_REQUESTS"] = "100000"
os.environ["RATE_LIMIT_BURST"] = "100000"
# Allow HTTP for remote signer in test env (real guard bypassed)
os.environ["MAINNET_SIGNER_ALLOW_HTTP"] = "true"
# Hermetic SSRF baseline for the remote signer: .secrets/.env sets
# MAINNET_SIGNER_EXPLICIT_LOOPBACK=true (the production agent intentionally runs
# a loopback hot-signer at http://127.0.0.1:8443). That value leaked into
# os.environ, so security.remote_signer's SSRF guard was silently disabled and
# test_phase6_mainnet_prep::TestRemoteSigner::test_ssrf_guard_blocks_private_targets
# (which only clears ALLOW_HTTP, not this new independent flag) failed with
# "DID NOT RAISE RemoteSignerError". Pin the unsafe default here — mirroring
# MAINNET_SIGNER_ALLOW_HTTP above — so the guard is exercised by default. The
# one suite that deliberately talks to a loopback signer
# (test_self_wallet_and_token::test_remote_signer_client_sends_bearer_token)
# opts in explicitly via monkeypatch.setenv; leaving it to .env made that test
# pass locally but fail on CI, where .secrets/ does not exist.
os.environ["MAINNET_SIGNER_EXPLICIT_LOOPBACK"] = "false"

# Initialize the full schema on the isolated DB (mirrors main.py startup).
# Without this, suites that do not import `main` hit "no such table:
# agent_state" when any code path touches agents_store seeding.
from database import init_db  # noqa: E402  (must run after env vars above)

init_db()

# ── Phase 2F-POST-AUDIT — self-coding real-repository write guard ────────────
# agent_core/self_coding.py resolves every path (target files, .tmp.py staging,
# .secrets/.last_self_code) from its module constant ROOT. During pytest ROOT is
# redirected to a throwaway sandbox, so even a test that turns the flag ON can
# only ever read/write inside the sandbox. As defense in depth, the module's
# shutil is replaced by a proxy whose copy2 refuses any destination inside the
# real repository.
import pathlib as _pathlib  # noqa: E402
import shutil as _real_shutil  # noqa: E402
import types as _types  # noqa: E402

REPO_ROOT = _pathlib.Path(__file__).resolve().parents[1]
SELF_CODING_SANDBOX = _pathlib.Path(
    tempfile.mkdtemp(prefix="conway_self_coding_sandbox_")
).resolve()


class SelfCodingRepoWriteBlocked(RuntimeError):
    """Raised when self-coding tries to write inside the real repository."""


def _is_inside_real_repo(path) -> bool:
    try:
        resolved = _pathlib.Path(path).resolve()
    except (OSError, ValueError):
        return True  # unresolvable → fail closed
    if resolved == SELF_CODING_SANDBOX or SELF_CODING_SANDBOX in resolved.parents:
        return False
    return resolved == REPO_ROOT or REPO_ROOT in resolved.parents


def _guarded_copy2(src, dst, *args, **kwargs):
    if _is_inside_real_repo(dst):
        raise SelfCodingRepoWriteBlocked(
            f"self-coding write into the real repository blocked during pytest: {dst}"
        )
    return _real_shutil.copy2(src, dst, *args, **kwargs)


_GUARDED_SHUTIL = _types.SimpleNamespace(copy2=_guarded_copy2)


@pytest.fixture(autouse=True)
def _self_coding_guard(monkeypatch):
    """Force self-coding OFF and sandboxed for EVERY test.

    Re-applied per test so neither an env var set by an earlier test nor a
    monkeypatch that leaked can silently reactivate it. A test that needs the
    flag ON must opt in explicitly *inside* the test (it still runs sandboxed).
    """
    from config import config as _cfg
    import agent_core.self_coding as _sc

    monkeypatch.setenv("SELF_CODING_ENABLED", "false")
    monkeypatch.setattr(_cfg, "SELF_CODING_ENABLED", False, raising=False)
    monkeypatch.setattr(_sc, "ROOT", SELF_CODING_SANDBOX)
    monkeypatch.setattr(_sc, "shutil", _GUARDED_SHUTIL)
    yield


@pytest.fixture
def tmp_path():
    """Provide a per-test temp directory outside REPO_ROOT via tempfile.mkdtemp.

    pytest.ini sets --basetemp=.pytest_tmp to avoid Windows DACL issues on
    %TEMP%/pytest-of-<user>, which places pytest's default tmp_path inside
    REPO_ROOT and trips signer_policy._assert_control_plane_path. Using
    tempfile.mkdtemp places tmp_path outside REPO_ROOT and avoids collisions.
    """
    d = _pathlib.Path(tempfile.mkdtemp(prefix="conway_tmp_")).resolve()
    try:
        yield d
    finally:
        _real_shutil.rmtree(d, ignore_errors=True)


@pytest.fixture(autouse=True)
def _isolate_soul(monkeypatch, request):
    """Point every SOUL.md user at a per-test temp file, never the repo's SOUL.md.

    SoulIdentity's default arg and ProductionConfig.soul_path ("SOUL.md",
    CWD-relative) both resolve to <repo>/SOUL.md, so __init__ is wrapped too.
    """
    import agent_core.soul as _soul
    import agent_core.self_reflection as _sr

    soul_dir = _pathlib.Path(tempfile.mkdtemp(prefix="conway_soul_")).resolve()
    soul = str(soul_dir / "SOUL.md")
    real = os.path.realpath(REPO_ROOT / "SOUL.md")
    orig_init = _soul.SoulIdentity.__init__

    def _init(self, filepath=soul):
        orig_init(self, soul if os.path.realpath(filepath) == real else filepath)

    monkeypatch.setattr(_soul.SoulIdentity, "__init__", _init)
    for mod in (_soul, _sr, request.module):
        if hasattr(mod, "SOUL_FILE_PATH"):
            monkeypatch.setattr(mod, "SOUL_FILE_PATH", soul)
    _soul.SoulIdentity()  # seed the default SOUL (reflection checks it exists)
    import sys
    if "scripts.watchdog" in sys.modules:  # its LOG_FILE is <repo>/logs/watchdog.log
        monkeypatch.setattr(sys.modules["scripts.watchdog"], "LOG_FILE",
                            soul_dir / "watchdog.log")
    try:
        yield
    finally:
        _real_shutil.rmtree(soul_dir, ignore_errors=True)


def _safe_file_hash(path: Path) -> str:
    import hashlib
    try:
        with open(path, "rb", buffering=65536) as f:
            h = hashlib.sha256()
            while chunk := f.read(65536):
                h.update(chunk)
            return h.hexdigest()
    except OSError:
        try:
            import shutil, tempfile
            with tempfile.NamedTemporaryFile(delete=False) as tmp:
                tmp_path = Path(tmp.name)
            shutil.copy2(path, tmp_path)
            data = tmp_path.read_bytes()
            tmp_path.unlink(missing_ok=True)
            return hashlib.sha256(data).hexdigest()
        except Exception:
            st = path.stat()
            return hashlib.sha256(f"{st.st_size}-{st.st_mtime_ns}".encode("utf-8")).hexdigest()


def _live_server_running() -> bool:
    # When the production gateway is up it legitimately writes the live DB
    # during a long test run; tests themselves use the temp CONWAY_DB_PATH.
    import socket
    for port in (8000, 8787, 8788):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            continue
    return False


_GUARD_LIVE_DB = not _live_server_running()


def _work_tree_fingerprint():
    # hash + mtime of the runtime files a test run must never touch.
    # NOTE: data/conway_agent.db is excluded — the live server legitimately
    # writes it during a test run. The J2(4) sqlite3 guard (below) intercepts
    # any test code that tries to open it directly.
    out = {}
    for rel in ("SOUL.md",):
        p = REPO_ROOT / rel
        out[rel] = (_safe_file_hash(p), p.stat().st_mtime_ns) if p.exists() else None
    return out


@pytest.fixture(autouse=True, scope="session")
def _work_tree_untouched():
    before = _work_tree_fingerprint()
    yield
    changed = [k for k, v in _work_tree_fingerprint().items() if v != before[k]]
    assert not changed, f"test run modified work-tree files: {changed}"


def pytest_sessionfinish(session, exitstatus):
    _real_shutil.rmtree(SELF_CODING_SANDBOX, ignore_errors=True)
    for path in (_TEST_DB_PATH, _TEST_DB_PATH + "-wal", _TEST_DB_PATH + "-shm"):
        try:
            os.remove(path)
        except OSError:
            pass
    # J2(4): Report any tests that opened data/conway_agent.db directly.
    if _J24_VIOLATIONS:
        import sys
        print(
            f"\n[J2-4 GUARD] {len(_J24_VIOLATIONS)} violation(s) — tests opened live DB directly:\n"
            + "\n".join(f"  - {v}" for v in _J24_VIOLATIONS),
            file=sys.stderr,
        )

import pytest
from unittest.mock import patch

# Tables known to exist in the test DB schema. The Sprint A additions
# (work_orders, funding_requests, learned_skills) are created lazily by
# their respective modules on first use, so they may or may not be present
# at collection time. We truncate *all* of them between tests to prevent
# state leakage — a full isolation reset that guarantees no earlier test's
# data bleeds into later ones (this was the root cause of the 20-test
# regression cascade after merging Sprint A's billing tables).
_TEST_SCHEMA_TABLES = [
    "agent_state",
    "agent_memory_v3",
    "tasks",
    "task_steps",
    "transactions",
    "audit_logs",
    "autonomy_kv",
    "autonomy_wake_events",
    "whitelisted_addresses",
    # agents_store (separate table used by get_agent / _payment_address)
    "agents",
    "customers",
    "task_costs",
    "revenues",
    "expenses",
    "invoices",
    "invoices_items",
    "realized_revenues",
    "invoice_payments",
    # Sprint A — earnings, funding & self-learned skills (created lazily)
    "work_orders",
    "funding_requests",
    "learned_skills",
    # Client-acceptance / catalog flow (work_products + task authorizations).
    # test_client_acceptance stages work_products keyed by invoice; without
    # truncation a prior file's rows leak and the 404-vs-200 assertions flake
    # when the full suite runs in one process.
    "work_products",
    "task_authorizations",
    "task_resource_usage",
    "workflow_audit_log",
    "economic_policies",
    "listener_checkpoints",
    "treasury_allocations",
    # Extended schemas created lazily across phases (replication, autonomy,
    # forecasting, cognition, credits, multisig approvals, work inbox).
    "agent_tasks_v2",
    "agent_wallets",
    "approval_sigs",
    "autonomous_value_deliveries",
    "child_lifecycle_events",
    "cognitive_cost_ledger",
    "economy_ledger",
    "forecast_snapshots",
    "platform_treasury",
    "policy_decisions",
    "replication_children",
    "runway_snapshots",
    "spend_tracking",
    "work_inbox",
    # Phase R2C — compute credits (created lazily by credits.py)
    "credits_state",
    "credits_ledger",
    # Phase M2.5-B — memecoin trade proposals (created lazily)
    "trade_proposals",
    # Phase 38 — per-mint execution cooldown (created lazily by
    # economic_core/trading_engine.py). record_mint_failure() is asserted by
    # the cooldown suites, so the table must be reset between tests exactly
    # like trade_proposals above.
    "trade_mint_cooldowns",
    # Phase 2G — durable scheduler jobs
    "scheduled_jobs",
    # Phase 2G Step 6 — scheduling authority state machine
    "scheduling_authority",
]

@pytest.fixture(autouse=True)
def _mock_radar_in_tests(request):
    """Prevent economic_core.solana_radar.run_radar_safe from making real network
    calls (Ollama + external APIs) during unit/hermetic tests.

    Without this, any test that triggers the autonomy loop's _after_cycle() hangs
    for up to 60s waiting for a socket that will never connect (Ollama is not
    running in CI/test environments). The 60s default comes from OLLAMA_TIMEOUT_SEC
    in config — even with 0.5s override the _ollama_rank function still tries to
    connect because OLLAMA_MODEL fallback is 'gemma3:1b'.

    Tests that need real radar behavior must monkeypatch run_radar_safe themselves.
    The radar's own suite (test_solana_radar) is exempt: it tests this wrapper.
    """
    if request.module.__name__.endswith("test_solana_radar"):
        yield None
        return
    try:
        with patch("economic_core.solana_radar.run_radar_safe",
                   return_value={"swept": False, "reason": "mocked_in_tests"}) as _mock:
            yield _mock
    except ModuleNotFoundError:
        yield  # module not available — skip safely

@pytest.fixture(autouse=True)
def mock_broadcast():
    with patch("chain.broadcast.confirm_transfer", return_value="fake_sig") as mock:
        yield mock

@pytest.fixture(autouse=True)
def _isolate_test_db():
    """Reset every schema table to a clean slate before each test.

    This prevents state leakage between tests caused by Sprint A's billing
    tables (work_orders/funding_requests/learned_skills) being populated
    by earlier tests and persisting into later ones that expect an empty
    DB (e.g. test_phase9 / test_production_hardening / test_real_client_e2e).
    """
    from database import get_db_file
    conn = _sqlite3.connect(get_db_file())
    # Disable FK checks so we can truncate tables in any order without
    # tripping referential integrity (e.g. task_costs -> tasks).
    conn.execute("PRAGMA foreign_keys = OFF")
    for table in _TEST_SCHEMA_TABLES:
        try:
            conn.execute(f"DELETE FROM {table}")
        except _sqlite3.OperationalError:
            pass  # table not yet created (lazy schemas) — fine, skip it
    conn.commit()
    conn.execute("PRAGMA foreign_keys = ON")
    conn.close()
    # Re-seed the default agent + any lazily-created schemas so that tests
    # depending on the seed identity (e.g. the 402 payToAddress) always pass
    # regardless of execution order in the full suite.
    from database import init_db
    init_db()
    yield
    # teardown: also wipe Sprint A tables for belt-and-suspenders
    if not os.getenv("CONWAY_DB_PATH"):
        return  # a test popped it: get_db_file() would be the real data/conway_agent.db
    try:
        conn = _sqlite3.connect(get_db_file())
        conn.execute("PRAGMA foreign_keys = OFF")
        for table in ("work_orders", "funding_requests", "learned_skills"):
            try:
                conn.execute(f"DELETE FROM {table}")
            except _sqlite3.OperationalError:
                pass
        conn.commit()
        conn.close()
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


@pytest.fixture(autouse=True)
def _isolate_allowed_tools():
    """Global safety net: ensure ALLOWED_TOOLS in agent_core.tools is restored after every test."""
    original_tools = None
    try:
        import agent_core.tools
        original_tools = dict(agent_core.tools.ALLOWED_TOOLS)
    except (ImportError, AttributeError):
        pass

    yield

    if original_tools is not None:
        try:
            import agent_core.tools
            agent_core.tools.ALLOWED_TOOLS.clear()
            agent_core.tools.ALLOWED_TOOLS.update(original_tools)
        except (ImportError, AttributeError):
            pass


# ---------------------------------------------------------------------------
# Passport proof-of-possession (security/passport_auth.py, 2026-11-26)
# ---------------------------------------------------------------------------
# Real verification is ON by default in every test. Legacy city tests that exercise
# unrelated behavior (checkout math, catalogs, escrow flows) call the route functions
# directly without wallet-signed headers; they opt OUT explicitly with
#     pytestmark = pytest.mark.usefixtures("bypass_passport_auth")
# The proof itself is covered by tests/test_passport_auth.py (unit + endpoint level).
@pytest.fixture
def bypass_passport_auth(monkeypatch):
    import security.passport_auth as _pa

    monkeypatch.setattr(_pa, "_verify", lambda *a, **k: None)
    yield


@pytest.fixture(autouse=True)
def _reset_shared_rate_limiters_and_runner_cache():
    """Clear per-IP registration rate-limit buckets and ProductionRunner cache between tests."""
    yield
    try:
        import api.routes_catalog as _rcat
        _rcat._REG_IP_HISTORY.clear()
    except Exception:
        pass
    try:
        import agent_core.scheduler_handlers as _sh
        _sh._PRODUCTION_RUNNERS.clear()
    except Exception:
        pass
