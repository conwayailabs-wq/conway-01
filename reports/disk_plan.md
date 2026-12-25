# Disk Space Plan — J4

Generated: 2026-11-29

> [!IMPORTANT]
> Disk is **critically low**: ~4.7% free (≈22.4 GB of 475.78 GB usable). Immediate
> action is recommended to free at least 10–20 GB before the next deploy.

## Directory Sizes (from J1 status run, 2026-11-29)

| Path (from project root) | Size | Safe to delete? | Action / Notes |
|--------------------------|------|----------------|----------------|
| `data/` | 5.3 GB | **NO** | Live DB + Monero wallet files. Never touch. |
| `data/conway_agent.db` | 216 MB | NO | Live production database. |
| `data/jarvis_hud_profile/` | ~188 MB | **MAYBE** | Jarvis Chrome profile cache. Safe if Jarvis unused. |
| `data/jarvis_hud_profile/component_crx_cache/` | ~188 MB | **YES** (if Jarvis unused) | Chrome extension CRX cache — can regenerate. |
| `backups/` | 1.6 GB | **PARTIAL** | See rows below. |
| `backups/local_snapshots/` | 293 MB | **YES (keep latest 3)** | Old DB snapshots — run `rotate_logs.ps1` to trim. |
| `backups/vps_pulls/` | 230 MB | **REVIEW** | VPS DB pulls — confirm current VPS state before deleting. |
| `venv/` | 364 MB | **NO** | Active virtualenv required for server. |
| `ts_executor/` | 236 MB | **REVIEW** | TypeScript executor — confirm if used in production. |
| `solana_8004/` | 62 MB | **REVIEW** | EIP-8004 metadata — small, low risk to keep. |
| `logs/` | ~50 MB | **PARTIAL** | Keep recent server/supervisor/watchdog logs; archive rest. |
| `C:\Users\` (system-wide) | 224 GB | — | Mostly Monero blockchain (~150 GB in Monero data dir). |
| `C:\Program Files\` | 21.6 GB | — | System programs. |
| `C:\Program Files (x86)\` | 18.9 GB | — | System programs. |

## Top 8 Largest Directories on C:\ (from J1 status run)

| Rank | Path | Size |
|------|------|------|
| 1 | `C:\Users\` | 224 GB |
| 2 | `C:\Program Files\` | 21.6 GB |
| 3 | `C:\Program Files (x86)\` | 18.9 GB |
| 4 | `C:\Python314\` | 0.49 GB |
| 5–8 | (System dirs) | < 0.5 GB each |

> [!NOTE]
> The Monero blockchain data inside `C:\Users\` dominates. It cannot be safely
> deleted — it is the backbone of the p2pool mining operation.

## Top 5 Largest Project Directories

| Rank | Path | Size |
|------|------|------|
| 1 | `data/` | 5,298 MB |
| 2 | `backups/` | 1,604 MB |
| 3 | `venv/` | 364 MB |
| 4 | `ts_executor/` | 236 MB |
| 5 | `solana_8004/` | 62 MB |

## Recommended Immediate Actions (OWNER)

1. **Delete Chrome CRX cache** (if Jarvis not in use):
   ```powershell
   # READ-ONLY CHECK FIRST:
   Get-ChildItem "data\jarvis_hud_profile\component_crx_cache" | Measure-Object -Property Length -Sum
   # Then delete:
   Remove-Item "data\jarvis_hud_profile\component_crx_cache" -Recurse -Force
   ```
   **Frees ≈ 188 MB**

2. **Trim old DB snapshots** (keep latest 3):
   ```powershell
   scripts\rotate_logs.ps1 -DryRun   # preview first
   scripts\rotate_logs.ps1            # then execute
   ```
   **Frees ≈ 150–200 MB**

3. **Review `ts_executor/`** — check `git log ts_executor/` to confirm last use.
   If unused for > 30 days, archive and delete. **Frees ≈ 236 MB**

4. **Review `backups/vps_pulls/`** — only delete after confirming the VPS has
   a fresh backup of its own data. **Frees ≈ 230 MB**

5. **Long term**: Monero prune mode (`--prune-blockchain`) can reduce blockchain
   storage from ~150 GB to ~40 GB. Requires monerod restart — OWNER decision.

> [!CAUTION]
> Never delete `data/conway_agent.db`, `.env`, `.secrets`, or `backups/` without
> first creating a manual backup and confirming the VPS is healthy.

