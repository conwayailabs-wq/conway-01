# Contributing to Conway Autonomous Agent

Thank you for your interest in contributing to **Conway-01**, an autonomous economic agent natively operating on the Solana blockchain.

Because this project interacts directly with real on-chain assets (SOL, USDC, SPL tokens), all contributions must adhere to strict financial safety standards, hermetic test isolation, and zero-trust boundary invariants.

---

## 1. Core Principles

1. **Safety First (Fail-Closed)**: Any error, timeout, or ambiguity in financial, signing, or network modules must fail closed. Never bypass safety gates.
2. **Zero Secrets in Repository**: Never commit private keys, base58 keypairs, operator tokens, or internal API credentials. Use `.secrets/` or environment variables.
3. **Hermetic Test Suite**: New features must include automated tests in `tests/`. All tests must pass locally without external network dependencies.
4. **Deterministic Behavior**: Financial operations, spend ledgers, and transaction proposals must be cryptographically auditable.

---

## 2. Development Setup

### Prerequisites

* Python 3.10+ (Python 3.12+ recommended)
* [Ollama](https://ollama.ai) (for local free LLM cognitive inference)
* Git

### Installation

```bash
# Clone the repository
git clone https://gitlab.com/conway-core-group/conway-agent.git
cd conway-agent

# Create and activate virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: .\venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt
```

---

## 3. Running the Test Suite

Before submitting any Pull Request, ensure the entire test suite passes:

```bash
# Run all unit and integration tests
pytest

# Run fast hermetic suite
pytest tests/test_hermetic_unit.py -v
```

---

## 4. Git Commit Guidelines

We enforce **Conventional Commits** for clean and automated release management:

* `feat(scope)`: A new feature or capability (e.g., `feat(x402): add exact facilitator support`).
* `fix(scope)`: A bug fix (e.g., `fix(wallet): prevent duplicate ATA derivation`).
* `security(scope)`: Security enhancement or boundary lock.
* `docs(scope)`: Documentation only changes.
* `test(scope)`: Adding or modifying test suites.
* `refactor(scope)`: Code changes that neither fix bugs nor add features.

---

## 5. Security Invariants

If you are modifying anything in:
* `security/` (Mainnet gate, network policy, spend caps, KMS)
* `agent_core/` (Autonomy loop, survival tier, execution boundary)
* `finance/` or `economic_core/` (Reconciliation, gas refill, treasury)

You **must** verify that all safety gates remain intact:
* Never remove `assert_mainnet_ready()` from broadcast code paths.
* Never disable spend caps (`budget_per_tx_usd`, `budget_hourly_usd`, `budget_daily_usd`).
* Respect `MAINNET_RECEIVE_ONLY` and `MAINNET_AUTOMATON_MODE` protections.

---

## 6. Submitting a Pull Request

1. Fork the repo and create your branch from `main`: `git checkout -b feat/your-feature-name`.
2. Make your edits and write comprehensive tests.
3. Verify `git status` has no extraneous files or logs.
4. Commit your changes following conventional commits.
5. Push to your fork and submit a Pull Request targeting `main`.

Thank you for helping build the sovereign agent economy on Solana! 🚀
