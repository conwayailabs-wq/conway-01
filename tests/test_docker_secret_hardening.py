"""Phase DOCKER-HARDENING — static proofs that no secret can enter a Docker image.

Static only: nothing here builds, starts or talks to Docker.

The previous check (test_phase5_hardening::test_dockerignore_blocks_secrets)
only looked for substrings such as ".env" in .dockerignore. That passed while
.secrets/.env, .secrets/agent_wallet.key and keypair JSONs were all inside the
build context, because Docker's "*" never crosses "/" (root-only patterns).
These tests instead EVALUATE .dockerignore with Docker/BuildKit semantics.
"""

import os
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCKERIGNORE = ROOT / ".dockerignore"
DOCKERFILE = ROOT / "Dockerfile"
COMPOSE = ROOT / "docker-compose.yml"


# ── .dockerignore evaluator (moby/patternmatcher semantics) ────────────────


def _compile(pattern: str) -> "re.Pattern[str]":
    rx, i = "^", 0
    while i < len(pattern):
        c = pattern[i]
        if c == "*":
            if pattern[i : i + 2] == "**":
                i += 2
                if pattern[i : i + 1] == "/":
                    i += 1
                    rx += "(.*/)?"
                else:
                    rx += ".*"
                continue
            rx += "[^/]*"
        elif c == "?":
            rx += "[^/]"
        elif c == "[":
            j = pattern.find("]", i)
            if j == -1:
                rx += re.escape(c)
            else:
                rx += pattern[i : j + 1]
                i = j
        else:
            rx += re.escape(c)
        i += 1
    return re.compile(rx + "$")


def _load_patterns():
    pats = []
    for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        neg = s.startswith("!")
        if neg:
            s = s[1:].strip()
        s = os.path.normpath(s).replace("\\", "/").lstrip("/")
        if s != ".":
            pats.append((neg, _compile(s)))
    return pats


def _excluded(rel: str, pats) -> bool:
    """Last matching pattern wins; a pattern also matches any parent dir."""
    parts = rel.split("/")
    parents = ["/".join(parts[: k + 1]) for k in range(len(parts))]
    result = False
    for neg, rx in pats:
        if any(rx.match(p) for p in parents):
            result = not neg
    return result


def _context_files(pats):
    prune = not any(neg for neg, _ in pats)
    for dp, dns, fns in os.walk(ROOT):
        rel_dir = os.path.relpath(dp, ROOT).replace("\\", "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        if prune:
            dns[:] = [
                d for d in dns if not _excluded(f"{rel_dir}/{d}" if rel_dir else d, pats)
            ]
        for f in fns:
            rf = f"{rel_dir}/{f}" if rel_dir else f
            if not _excluded(rf, pats):
                yield rf


SECRET_PATHS = [
    ".secrets",
    ".secrets/.env",
    ".secrets/.env.bak",
    ".secrets/.env.bak_solprice",
    ".secrets/agent_wallet.key",
    ".secrets/sender_keypair.json",
    ".secrets/.devnet_keypair.json",
    ".secrets/.last_self_code",
    "nested/dir/.secrets/anything.txt",
    ".env",
    "sub/.env",
    "sub/prod.env",
    "sub/.env.local",
    "a/b/signer.key",
    "a/b/operator_1.key",
    "a/b/tls.pem",
    "a/b/cert.p12",
    "deep/x/devnet-keypair.json",
    "deep/x/mainnet_keypair.json",
    "deep/x/id.json",
    "deep/x/wallet_seed.txt",
    "deep/x/credentials.json",
    "deep/x/signer_auth_token",
    "deep/x/api.token",
    "config_dump.txt",
    "CRITICAL_BUGS_REPORT.md",
    "data/conway_agent.db",
    "economic_core/agent_economy.db",
    "x/conway_agent.db-wal",
    "server_out.log",
    "logs/server_err.log",
    "database.py.bak",
    "_audit_final.txt",
    "scratch/anything.py",
    ".tmp/pytest_bt/t0/agent_wallet.key",
    "venv/Lib/site-packages/x.py",
]

RUNTIME_PATHS = [
    "main.py",
    "config.py",
    "database.py",
    "wallet.py",
    "requirements.txt",
    "SOUL.md",
    "static/index.html",
    "skills/memecoins/skill.yaml",
    "agent_core/autonomy_loop.py",
    "economic_core/trading_engine.py",
    "finance/jupiter_swap.py",
    "security/network.py",
]


# ── 1. .dockerignore ────────────────────────────────────────────────────────


@pytest.mark.parametrize("rel", SECRET_PATHS)
def test_dockerignore_blocks_secrets(rel):
    assert _excluded(rel, _load_patterns()), f"{rel} would enter the build context"


def test_dockerignore_secret_rules_cannot_be_negated():
    """No '!' re-include may exist: last-match-wins would reopen a secret."""
    negations = [
        line.strip()
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("!")
    ]
    assert negations == []


@pytest.mark.parametrize("rel", RUNTIME_PATHS)
def test_dockerignore_keeps_runtime_files(rel):
    """Hardening must not change what the app needs at runtime."""
    assert not _excluded(rel, _load_patterns())


def test_real_build_context_contains_no_secret_files():
    """Walk THIS checkout exactly as a build would and prove no secret-bearing
    path is in the context (covers files that exist only on this machine)."""
    secret_rx = re.compile(
        r"(^|/)\.secrets(/|$)|\.key$|\.pem$|\.p12$|\.pfx$|keypair.*\.json$"
        r"|(^|/)\.env($|\.)|\.env$|signer_auth_token|(^|/)credentials"
        r"|\.last_self_code|(^|/)config_dump\.txt$|(^|/)CRITICAL_BUGS_REPORT\.md$"
        r"|\.db$|\.db-(wal|shm)$|\.sqlite3?$"
    )
    leaked = [f for f in _context_files(_load_patterns()) if secret_rx.search(f)]
    assert leaked == []


# ── 2. Dockerfile ───────────────────────────────────────────────────────────


def _dockerfile_instructions():
    text = DOCKERFILE.read_text(encoding="utf-8").replace("\\\n", " ")
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]


def test_dockerfile_does_not_copy_secrets():
    secret_src = re.compile(r"\.secrets|\.env\b|\.key\b|\.pem\b|keypair|conway-secrets|signer_auth_token", re.I)
    for ins in _dockerfile_instructions():
        op = ins.split()[0].upper()
        if op in {"COPY", "ADD"}:
            srcs = [a for a in ins.split()[1:-1] if not a.startswith("--")]
            for s in srcs:
                assert not secret_src.search(s), f"Dockerfile copies secret source: {ins}"
        if op in {"ENV", "ARG"}:
            assert not re.search(
                r"(TOKEN|SECRET|PRIVATE|PASSWORD|MNEMONIC|_KEY)\s*=\s*\S+", ins, re.I
            ), f"Dockerfile bakes a credential: {ins}"
    # "COPY . ." is only safe with the build-time guard that refuses secrets.
    joined = "\n".join(_dockerfile_instructions())
    assert "COPY . ." in joined
    assert "SECURITY: secret-bearing files in build context" in joined
    for needle in ("/app/.secrets", "'*.key'", "'.env'", "'*keypair*.json'"):
        assert needle in joined


def test_dockerfile_runtime_unchanged():
    joined = "\n".join(_dockerfile_instructions())
    assert 'CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]' in joined
    assert "USER conway" in joined


# ── 3. docker-compose ───────────────────────────────────────────────────────


def _compose_service_env():
    """Minimal parse of services.conway-agent.environment (flat YAML map)."""
    env, in_env = {}, False
    for line in COMPOSE.read_text(encoding="utf-8").splitlines():
        if re.match(r"^\s{4}environment:\s*$", line):
            in_env = True
            continue
        if in_env:
            m = re.match(r'^\s{6}([A-Z0-9_]+):\s*"?([^"#]*)"?', line)
            if m:
                env[m.group(1)] = m.group(2).strip()
            elif line.strip() and not line.strip().startswith("#"):
                in_env = False
    return env


def _dotenv(path: Path):
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.*)$", line)
            if m:
                out[m.group(1)] = m.group(2).strip().strip("'\"")
    return out


# Every flag that could route this service to mainnet or real execution, with
# the ONLY value the compose file may pin it to.
COMPOSE_SAFE = {
    "NETWORK": "solana-devnet",
    "SOLANA_RPC_URL": "https://api.devnet.solana.com",
    "FINANCE_BACKEND": "mock_ledger",
    "SIMULATION_MODE": "true",
    "ALLOW_ONCHAIN_BROADCAST": "false",
    "MAINNET_AUTOMATON_MODE": "false",
    "MAINNET_EXPLICITLY_APPROVED": "false",
    "MAINNET_SIGNER_URL": "",
    "REQUIRE_OPERATOR_AUTH": "true",
    "REQUIRE_HUMAN_APPROVAL": "true",
    "SURVIVAL_USE_REAL_BALANCE": "false",
    "AUTONOMY_ENABLED": "false",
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
    "LLM_PROVIDER": "mock",
}

HOSTILE_ENV = {
    "NETWORK": "solana-mainnet", "SOLANA_RPC_URL": "https://api.mainnet-beta.solana.com",
    "FINANCE_BACKEND": "solana_adapter", "SIMULATION_MODE": "false", "ALLOW_ONCHAIN_BROADCAST": "true",
    "MAINNET_AUTOMATON_MODE": "true", "MAINNET_EXPLICITLY_APPROVED": "true",
    "MAINNET_SIGNER_URL": "http://127.0.0.1:8443", "REQUIRE_HUMAN_APPROVAL": "false",
    "TRADING_ENGINE_ENABLED": "true", "TRADING_AUTO_EXECUTE": "true", "ARBITRAGE_AUTO_EXECUTE": "true",
    "PROFIT_REMIT_AUTONOMOUS": "true", "MEMECOIN_LAUNCH_ENABLED": "true", "GAS_REFILL_ALLOW_REAL_SWAP": "true",
    "SELF_CODING_ENABLED": "true", "LLM_PROVIDER": "openai",
}


def test_compose_not_mainnet():
    env = _compose_service_env()
    assert env.get("NETWORK") == "solana-devnet"
    assert env.get("ALLOW_ONCHAIN_BROADCAST") == "false"
    assert not any("mainnet" in v.lower() for v in env.values())  # values, not key names


def test_compose_simulation_enabled():
    env = _compose_service_env()
    assert env.get("SIMULATION_MODE") == "true"
    assert env.get("FINANCE_BACKEND") == "mock_ledger"
    assert env.get("REQUIRE_OPERATOR_AUTH") == "true"


def test_compose_ports_loopback_only():
    assert re.search(r'"127\.0\.0\.1:8000:8000"', COMPOSE.read_text(encoding="utf-8"))


def test_compose_pins_every_dangerous_flag():
    env = _compose_service_env()
    wrong = {k: env.get(k) for k, v in COMPOSE_SAFE.items() if env.get(k) != v}
    assert wrong == {}


def test_compose_does_not_read_root_env_and_has_no_restart():
    text = COMPOSE.read_text(encoding="utf-8")
    env_files = re.findall(r"(?m)^\s*-\s*(?:path:\s*)?([^\s#]+\.env)\s*$", text)
    assert env_files and all(Path(f).name != ".env" for f in env_files), env_files
    assert re.search(r"(?m)^\s*required:\s*false\s*$", text)      # optional override file
    assert re.search(r'(?m)^\s*restart:\s*"no"\s*$', text)          # never comes back on its own


def test_root_env_cannot_turn_compose_into_mainnet():
    """Compose precedence: environment: > env_file:. Even a fully hostile env
    file (and the operator's real root .env, if present) cannot change a pinned key."""
    pinned = _compose_service_env()
    for hostile in (HOSTILE_ENV, _dotenv(ROOT / ".env")):
        effective = {**hostile, **pinned}
        assert {k: effective.get(k) for k in COMPOSE_SAFE} == COMPOSE_SAFE


@pytest.mark.skipif(shutil.which("docker") is None, reason="docker CLI not installed")
def test_docker_compose_config_resolves_safe_with_hostile_env_files(tmp_path):
    """Ask Docker Compose itself (offline `config`, no daemon, nothing started)
    to resolve the service next to a hostile compose.env AND a hostile .env."""
    import json
    import subprocess

    shutil.copy(COMPOSE, tmp_path / "docker-compose.yml")
    hostile = "".join(f"{k}={v}\n" for k, v in HOSTILE_ENV.items())
    (tmp_path / "compose.env").write_text(hostile, encoding="utf-8")
    (tmp_path / ".env").write_text(hostile, encoding="utf-8")
    try:
        out = subprocess.run(
            ["docker", "compose", "-f", str(tmp_path / "docker-compose.yml"), "config", "--format", "json"],
            capture_output=True, text=True, timeout=10, cwd=tmp_path,
        )
    except subprocess.TimeoutExpired:
        pytest.skip("docker compose CLI unresponsive on host (Docker Desktop/WSL stopped)")
    assert out.returncode == 0, out.stderr[-500:]
    env = json.loads(out.stdout)["services"]["conway-agent"]["environment"]
    assert {k: (env.get(k) or "") for k in COMPOSE_SAFE} == COMPOSE_SAFE
