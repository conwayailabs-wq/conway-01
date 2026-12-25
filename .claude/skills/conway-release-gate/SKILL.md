---
name: conway-release-gate
description: Use before ANY commit, push, PR, merge, tag, publication or "pronto/finalizado/concluído" claim in conway-agent (Conway Autonomous Agent), and whenever a change touches signing, approvals, spend limits, valuation, multisig, sandbox/DB isolation or Mainnet gating. Enforces authorization, clean-history, secret, evidence and financial-safety gates and ends with an explicit verdict; never declares success without real exit codes.
---

# Conway release gate

Project: conway-agent (gitlab.com/conway-core-group/conway-agent — Python/FastAPI, Solana, has handled REAL funds). This skill
overrides any generic workflow skill (e.g. finishing-a-development-branch,
verification-before-completion) wherever they disagree. Report to the user in
Portuguese, without secret values. Created 2026-10-12 at HEAD `bbc7336` of
`integration/stabilization`; re-check every command below against the current tree.

## A. Authorization

- Commit, push, PR, merge, tag or any publication requires the user's explicit
  authorization for THAT action in the CURRENT conversation. An approval given earlier,
  for another action or another branch, is not authorization.
- Never `git push --force` / `--force-with-lease`, never rewrite published history
  (rebase/filter-repo/amend of pushed commits), never delete remote branches.
- Read-only by default during the gate: no `git add/commit/push/pull/fetch/reset/
  checkout/merge/rebase/stash` unless the user asked for that exact step.
- To read the published state without `git fetch`, query the GitLab remote (read-only):
  `git ls-remote origin refs/heads/main`.

## B. Git identity and history

1. Report: absolute path (`pwd -W`), `git branch --show-current`, `git rev-parse HEAD`
   (full SHA), `git status --short` (count + list), `git remote -v` (may be empty —
   the local clones have no remote; say so), and the published base SHA from A.
2. Lineage: `git merge-base --is-ancestor <published-base> HEAD` (exit 0 = descends).
   List what would be published: `git log --oneline <published-base>..HEAD`, plus the
   uncommitted/untracked candidates. Audit ALL of those commits and files, not only the
   last commit.
3. Other refs that could leak old history: `git for-each-ref`, `git stash list`,
   `refs/original/*`, tags. Note branches that diverge from the one being published
   (e.g. `audit/security-2026-10-11` vs `integration/stabilization`); they must be
   reconciled by the user, not silently merged.
4. Sharing a root commit with an older checkout does NOT prove the history is clean or
   dirty; only the history scan in C does.
5. If it cannot be proven that nothing reachable from the branch to publish contains a
   previously exposed secret ⇒ verdict `DO_NOT_PUSH`.

## C. Secrets

- Never print key, token, password or credential values — not in output, logs,
  commit messages or reports. Do not open `.secrets/`, `*.env` files (except reading
  the scanner's own results) or dumps.
- Before using any scanner flag, run `python scripts/secret_scan.py --help` and use only
  the flags it prints. As of 2026-10-12: `--tracked --staged --tree --history
  --allow-known`; output is TYPE / PATH:LINE / sha256 fingerprint / `[REDACTED]`.
- Required coverage, each with its exit code recorded:
  - tracked files (current working-tree content): `--tracked`
  - staged changes, if anything is staged: `--staged`
  - full history of every ref: `--history`
  - new candidate files (`git ls-files -o --exclude-standard`): feed ONLY those paths to
    `secret_scan.scan_text` through a small script kept OUTSIDE the repo (scratchpad).
- Do NOT use `--tree`: its skip list (`SKIP_DIRS`) does not exclude `.secrets/` or env
  files, so it reads them. Do not use `--allow-known` to hide findings.
- Blind spot: files/blobs larger than `MAX_BYTES` (5 MB) are skipped silently. List them
  (`git rev-list --all --objects | git cat-file --batch-check` filtered by size) and
  treat any as unscanned.
- A finding is never dismissed because it "looks synthetic". To clear it, show evidence
  that it is a non-functional placeholder (the code context, that the host/value is a
  test fixture such as `evil.example`), document it, and prefer removing the trigger
  (build the string at runtime) over allowlisting. Known example: the userinfo URL in
  `tests/test_livestream_injection_i1.py` (audit worktree) flagged as
  `URL_EMBEDDED_CREDENTIAL`.
- Scanner crash, non-zero exit, skipped scope or unexplained finding ⇒ `DO_NOT_PUSH`.

## D. Tests and quality

- For every run record: exact command, `python --version`, pass/fail/skip counts and the
  REAL exit code. Interrupted, killed (e.g. low memory) or unverifiable runs are reported
  as NOT RUN — never as passing. Non-zero exit = not green.
- Do not disable plugins to get a green run (no `-p no:hypothesis`). `-p no:cacheprovider`
  is allowed (it only avoids writing `.pytest_cache`).
- Keep the `pytest.ini` marker filters (`addopts = -m "not net and not devnet"`); run
  `net`/`devnet` tests only with explicit authorization, in a separate environment.
- Isolation: `CONWAY_DB_PATH=<scratchpad>/<unique>.db` and
  `--basetemp=<scratchpad>/<unique>` (outside the repo; the default temp dir gives
  WinError 5 on this machine). Never let tests touch `data/conway_agent.db` or `SOUL.md`;
  record their sha256 before and after the suite.
- Invocation: `python -m pytest -q -p no:cacheprovider --basetemp=... tests/...`.
  `python -P -m pytest` (CI-like sys.path) works only where `pytest.ini` declares
  `pythonpath = .` — check first; on `integration/stabilization` @ bbc7336 it does not.
- Full suite: 4 sequential foreground chunks (`ls tests/test_*.py | split -n l/4`), one
  per command, with counts and exit code per chunk.
- Static checks, each with exit code and stated scope:
  - `python -m pylint --rcfile=.pylintrc --errors-only --ignore-paths=tests,scripts/archive <files>`
  - `python -m bandit -q -r . -x ./tests,./scripts/archive,./venv -ll` (report HIGH count;
    MEDIUM findings not individually reviewed stay listed as PENDING)
  - `python -m pip_audit -r requirements.txt` (scope: only that file, resolved for the
    local Python version/platform; network access to the PyPI advisory DB)
  Check availability first (`python -c "import bandit, pip_audit, prometheus_client"`);
  do not install anything during the gate without authorization.
- CI parity: only Python 3.14 exists locally. Do not claim 3.11/3.12 (the versions in
  `.github/workflows/`) as passing until a real GitHub Actions run (or an authorized
  equivalent environment) succeeded on the exact SHA. Do not start Docker Desktop or
  Ollama without authorization (memory pressure on this machine).

## E. Financial safety

- During development and audit keep OFF: remote signer, Mainnet
  (`MAINNET_AUTOMATON_MODE`), broadcast, automatic trading (`TRADING_AUTO_EXECUTE`),
  `DEVNET_AUTONOMOUS_EXECUTION`, self-coding, durable-scheduler money handlers. Never
  start them as part of a check. Changing `is_paused` on the production DB requires
  explicit authorization.
- The private key previously exposed in Git history is COMPROMISED; rewriting Git does
  not make it secret again. No release may assume that wallet is safe; fund movements
  on it stay blocked until the operator migrates to a new key.
- Multisig: minimum quorum of 2 approvals; operators unique after canonicalisation
  (exactly 32-byte Ed25519 keys; non-canonical or invalid entries invalidate the config);
  approvals bound to the exact transaction (amount, recipient, message/intent, op id,
  expiry) and single-use (no replay).
- Verify monetary units, spend limits and fail-closed behaviour:
  - units: lamports vs token base units vs USD micros never mixed; spends rounded up;
    unknown price or unknown on-chain balance ⇒ block;
  - spend limits: per-tx/hour/day windows count SUBMITTED/SENDING/UNKNOWN_RECOVERY by
    reservation time; an explicit 0 budget blocks;
  - signer policy: totals over the whole transaction including fees and rent; unknown
    programs, address lookup tables and authority changes denied;
  - fail-closed: an exception, missing config, empty allowlist or unknown state denies;
  - on any diff touching money paths, run the `dimensional-analysis` and
    `differential-review` skills on the full publish delta and record their results.
- Distinguish local tests, sandbox, devnet and Mainnet operations, and say which one
  every piece of evidence comes from: local tests (mock ledger, isolated DB) ≠ sandbox
  (`sandbox.env` ⇒ isolated `CONWAY_DB_PATH`, simulated balances) ≠ devnet (real RPC,
  test funds, only with authorization) ≠ Mainnet (real funds, blocked). The production
  DB must stay `is_paused=1`.
- No green test run authorizes funding a wallet or signing real transactions.

## F. Verdict

Use only these four verdicts:
- `REVIEW_REQUIRED`
- `READY_FOR_LOCAL_COMMIT`
- `READY_FOR_PUBLICATION_REVIEW`
- `DO_NOT_PUSH`

Explain which checks were confirmed (with evidence: command + exit code / output),
which failed and which remain pending. Never turn an omitted or incomplete check into
PASS; interrupted or not-run checks are PENDING.

- `READY_FOR_LOCAL_COMMIT` only when the controls required for the commit have
  verifiable evidence. The commit itself still needs explicit authorization (A).
- `READY_FOR_PUBLICATION_REVIEW` only when the content AND the history proposed for
  publication have been audited (B and C over the full publish delta).
- `DO_NOT_PUSH` whenever there is an unresolved secret suspicion, unsafe or unproven
  history, a failed/incomplete scanner run, or incomplete critical checks.
- Otherwise `REVIEW_REQUIRED`.

There is no "ready to push" verdict: publishing requires a separate, explicit human
authorization in the current conversation.
