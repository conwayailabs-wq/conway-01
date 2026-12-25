# CEO Decision — Go / No-Go

Date: 14 Sep 2026  
Session: `0.13.0-multi-agent-mock`  
Current network: `mock-devnet-sim` (Default)

## Decision

**NO-GO for UNSUPERVISED Mainnet.**  
**GO for Supervised Mainnet Operations (Remote Signer & Multisig Required).**  
**GO for local mock + Devnet prep.**

## Explicitly Forbidden Paths

1. Turning on Mainnet Automaton without strict Human Approval loops for memecoin launches.
2. Operating on Mainnet without the `data/` directory properly persisting state across reboots.

## Current Architecture Pivot

The agent *was* allowed into Mainnet, but an incident where database amnesia led to repeated token launches triggered a rollback of default flags.
Mainnet is only authorized if:
- `data/` is strictly persisted.
- Sentinels (`.memecoin_launched_onchain`) are active.
- Human supervision is explicitly enabled in `.env`.
