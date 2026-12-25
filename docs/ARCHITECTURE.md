# CONWAY Autonomous Agent — Modular Architecture

## Objective

Evolve the current MVP into a more organized codebase without altering validated behavior.

## Principle

First separate responsibilities. Then migrate code with tests passing at every step.

## Current Structure

```text
conway-autonomous-agent/
├── api/                  # FastAPI routes
├── agent_core/           # Autonomy loop, agent runtime, models
├── economic_core/        # Wallets, adapters, persistence
├── skills/               # Memecoin launch, external integration
├── security/             # Guardrails, transaction auditing
├── scripts/              # Standalone utility scripts
├── data/                 # SQLite databases (conway_agent.db)
├── logs/                 # Runtime logs (watchdog.log, server.log)
├── docs/                 # Project documentation and audit reports
├── tests/                # 128 Pytest suites
├── config.py             # Global configurations
├── database.py           # Database connection and DB initialization
└── main.py               # FastAPI entrypoint
```

## Migration Order

1. Extract `audit.py` and keep `main.py` calling the verification.
2. Separate status, tasks, transactions, and control routes.
3. Separate the agent runtime into smaller modules.
4. Separate wallet and financial services.
5. Refine dashboard and documentation.
6. Only then prepare the real Devnet layer.

## Security Rule During Migration

- do not change the behavior of already-validated endpoints;
- run tests after each extraction;
- keep mock/devnet-sim until a new approval;
- never expose private keys;
- keep human confirmation mandatory.

## Current State

- Functional MVP.
- Operational dashboard.
- Working audit hash-chain.
- Working secure demo.
- Tests passing.
