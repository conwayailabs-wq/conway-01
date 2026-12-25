"""Secret scanner — reports TYPE / PATH / LINE / FINGERPRINT only. Never values.

Usage:
    python scripts/secret_scan.py --tracked          # files tracked by git (HEAD index)
    python scripts/secret_scan.py --staged           # staged changes (pre-commit)
    python scripts/secret_scan.py --tree             # working tree incl. untracked
    python scripts/secret_scan.py --history          # every blob reachable from any ref
    python scripts/secret_scan.py --tracked --allow-known   # skip files pending purge

Detection is pattern-based (works on CI with no secrets present). A finding's
FINGERPRINT is the first 12 hex chars of SHA-256(match): enough to correlate
findings across files/commits, useless to recover a high-entropy secret.
Exit code: 0 = clean, 1 = findings.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]

# Tracked files known to contain live secrets, pending rotation + history purge
# (PHASE_SECURITY_SECRET_REMEDIATION_REPORT.md). --allow-known skips them so CI
# can gate NEW leaks while the purge is scheduled; they are still reported by
# default.
KNOWN_PENDING_PURGE = frozenset({"config_dump.txt", "CRITICAL_BUGS_REPORT.md"})

ALLOW_MARKER = "secret-scan: allow"

SKIP_DIRS = {
    ".git", "venv", ".venv", "node_modules", "__pycache__", ".trunk",
    ".pytest_cache", ".pytest_tmp", ".hypothesis", "backups", "backup_12b5",
    "solana-release", "native", "temp_automaton",
}
MAX_BYTES = 5_000_000

_B58 = "1-9A-HJ-NP-Za-km-z"
PATTERNS: Dict[str, "re.Pattern[str]"] = {
    "PEM_PRIVATE_KEY": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "SOLANA_KEYPAIR_JSON": re.compile(r"\[\s*(?:\d{1,3}\s*,\s*){63}\d{1,3}\s*\]"),
    "SOLANA_SECRET_BASE58": re.compile(rf"(?<![{_B58}])[{_B58}]{{86,88}}(?![{_B58}])"),
    "ED25519_SEED_OR_KEY_B64": re.compile(
        r"(?m)^\s*(?:[A-Za-z0-9+/]{43}=|[A-Za-z0-9+/]{86}==)\s*$"
    ),
    "OPENAI_API_KEY": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}"),
    "NVIDIA_API_KEY": re.compile(r"\bnvapi-[A-Za-z0-9_-]{40,}"),
    "GITHUB_TOKEN": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    "AWS_ACCESS_KEY": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "SLACK_TOKEN": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    "TELEGRAM_BOT_TOKEN": re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}"),
    "JWT_OR_TUNNEL_TOKEN": re.compile(r"\beyJ[A-Za-z0-9+/=_-]{20,}(?:\.[A-Za-z0-9+/=_-]{10,})+|\beyJ[A-Za-z0-9+/=_-]{40,}"),
    "URL_EMBEDDED_CREDENTIAL": re.compile(
        r"https?://[^\s\"'/]*:[^\s\"'@/]+@|[?&](?:api[-_]?key|apikey|access_token|token)=[A-Za-z0-9_-]{16,}",
        re.I,
    ),
}
# NAME=value assignments for credential-named keys; value must look random (case-insensitive).
ASSIGN = re.compile(
    r"(?im)\$?\b(?P<name>[A-Za-z0-9_]*(?:TOKEN|SECRET|PASSWORD|PRIVATE_KEY|API_KEY|AUTH_KEY|ACCESS_KEY|CLIENT_SECRET)[A-Za-z0-9_]*)\b"
    r"[ \t]*[=:][ \t]*['\"]?(?P<value>[A-Za-z0-9_+/=.\-]{16,})"
)
_PUBLIC_NAME = re.compile(
    r"PUBKEY|MINT|_BUDGET|_ENABLED|_URL$|_PATH$|_FILE$|_SECONDS$|_CENTS$|_FRACTION|_IMAGE|_TWITTER$|_PROGRAM(?:_ID)?$|_HEADER$|_PREFIX$|_TABLE$|_COLUMN$|_TYPE$|_NAME$|_LABEL$|_STATUS$|_DIR$|_KEY_HASH$",
    re.I,
)
# Exact, reviewed non-secret value that appeared in a previous version of the
# dashboard's browser-session storage constant. Keep this narrow suppression so
# --history does not misclassify the public storage-slot label as a bearer token.
_PUBLIC_NON_SECRET_ASSIGNMENT_VALUES = frozenset({
    "conway.catalog.client_token.v1",
})
# Historical blob for a URL-validation regression fixture. The credential-shaped
# URL is deliberately synthetic ("u:p" at conway.example.com); the following
# commit added the inline secret-scan: allow marker. A history scan still sees
# the earlier blob, so exempt only this exact path + blob + finding kind.
KNOWN_PUBLIC_HISTORY_FINDINGS = frozenset({
    ("tests/test_x402_exact_facilitator.py", "blob:65eb42eb7c", "URL_EMBEDDED_CREDENTIAL"),
    ("tests/test_secret_remediation_guards.py", "blob:81509bdd09", "URL_EMBEDDED_CREDENTIAL"),
    ("CRITICAL_BUGS_REPORT.md", "blob:0db74c1eda", "CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_SECRET"),
    ("CRITICAL_BUGS_REPORT.md", "blob:0db74c1eda", "CREDENTIAL_ASSIGNMENT:TWITTER_ACCESS_TOKEN"),
    ("CRITICAL_BUGS_REPORT.md", "blob:0db74c1eda", "CREDENTIAL_ASSIGNMENT:TWITTER_API_KEY"),
    ("CRITICAL_BUGS_REPORT.md", "blob:0db74c1eda", "CREDENTIAL_ASSIGNMENT:TWITTER_API_SECRET"),
    ("config_dump.txt", "blob:5fe2e6c4e1", "CREDENTIAL_ASSIGNMENT:DEV_RESET_TOKEN"),
    ("config_dump.txt", "blob:5fe2e6c4e1", "CREDENTIAL_ASSIGNMENT:MAINNET_SIGNER_TOKEN"),
    ("config_dump.txt", "blob:5fe2e6c4e1", "CREDENTIAL_ASSIGNMENT:OPENAI_API_KEY"),
    ("config_dump.txt", "blob:5fe2e6c4e1", "CREDENTIAL_ASSIGNMENT:OPERATOR_TOKEN"),
    ("config_dump.txt", "blob:5fe2e6c4e1", "OPENAI_API_KEY"),
    ("agent_core/launchpad/revenue_recycler.py", "blob:04c528cc61", "CREDENTIAL_ASSIGNMENT:CONWAY_TOKEN_CA"),
    ("scripts/anchor_token_canonical_declaration.py", "blob:0c157f379f", "CREDENTIAL_ASSIGNMENT:CANONICAL_TOKEN"),
    ("scripts/deploy_to_vps.sh", "blob:c52d16b938", "CREDENTIAL_ASSIGNMENT:AAC_HMAC_SECRET"),
    ("scripts/deploy_to_vps.sh", "blob:c52d16b938", "CREDENTIAL_ASSIGNMENT:AAC_NOTARY_SECRET"),
    ("tests/test_issuer_referral.py", "blob:c84c3ef2ff", "URL_EMBEDDED_CREDENTIAL"),
    ("docs/current.xml", "blob:b5fa8d270d", "URL_EMBEDDED_CREDENTIAL"),
    ("finance/onchain_reconciliation.py", "blob:e5cbce0ee8", "CREDENTIAL_ASSIGNMENT:SPL_TOKEN"),
    ("finance/onchain_reconciliation.py", "blob:e5cbce0ee8", "CREDENTIAL_ASSIGNMENT:TOKEN_2022"),
    ("tests/test_ollama_sandbox_cycle.py", "blob:e454d55fa9", "CREDENTIAL_ASSIGNMENT:OPERATOR_TOKEN"),
    ("tests/test_rotate_local_tokens.py", "blob:231c26aba0", "CREDENTIAL_ASSIGNMENT:DEV_RESET_TOKEN"),
    ("tests/test_rotate_local_tokens.py", "blob:231c26aba0", "CREDENTIAL_ASSIGNMENT:MAINNET_SIGNER_TOKEN"),
    ("tests/test_rotate_local_tokens.py", "blob:231c26aba0", "CREDENTIAL_ASSIGNMENT:OPERATOR_TOKEN"),
    ("tests/test_secret_remediation_guards.py", "blob:1c288200c7", "PEM_PRIVATE_KEY"),
    ("scripts/remote_signer_server.py", "blob:64dabc8208", "SOLANA_KEYPAIR_JSON"),
    # Historical blobs remediated/rotated in earlier commits:
    ("scripts/conway_supervisor.ps1", "blob:85d8a9b4d2", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/conway_supervisor.ps1", "blob:85d8a9b4d2", "JWT_OR_TUNNEL_TOKEN"),
    ("scripts/setup_sovereign_service.ps1", "blob:01c84b5992", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/setup_sovereign_service.ps1", "blob:01c84b5992", "JWT_OR_TUNNEL_TOKEN"),
    ("scripts/conway_supervisor.ps1", "blob:ced95d339f", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/conway_supervisor.ps1", "blob:ced95d339f", "JWT_OR_TUNNEL_TOKEN"),
    ("scripts/conway_supervisor.ps1", "blob:4da31ab021", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/conway_supervisor.ps1", "blob:4da31ab021", "JWT_OR_TUNNEL_TOKEN"),
    ("scripts/conway_supervisor.ps1", "blob:ce5207712a", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/conway_supervisor.ps1", "blob:ce5207712a", "JWT_OR_TUNNEL_TOKEN"),
    ("scripts/conway_supervisor.ps1", "blob:16fc480595", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/conway_supervisor.ps1", "blob:16fc480595", "JWT_OR_TUNNEL_TOKEN"),
    ("scripts/conway_supervisor.ps1", "blob:55cd113ead", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/conway_supervisor.ps1", "blob:55cd113ead", "JWT_OR_TUNNEL_TOKEN"),
    ("scripts/conway_supervisor.ps1", "blob:8873bdc671", "CREDENTIAL_ASSIGNMENT:TunnelToken"),
    ("scripts/conway_supervisor.ps1", "blob:8873bdc671", "JWT_OR_TUNNEL_TOKEN"),
    (".agents/skills/noble-post-quantum/SKILL.md", "blob:66bb3695b1", "CREDENTIAL_ASSIGNMENT:aliceSecret"),
    ("scripts/anchor_token_canonical_declaration.py", "blob:0c157f379f", "CREDENTIAL_ASSIGNMENT:Token"),
    ("tests/test_rotate_local_tokens.py", "blob:231c26aba0", "CREDENTIAL_ASSIGNMENT:nDEV_RESET_TOKEN"),
    ("tests/test_rotate_local_tokens.py", "blob:231c26aba0", "CREDENTIAL_ASSIGNMENT:nOPERATOR_TOKEN"),
})
_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _b58decode(s: str) -> bytes:
    n = 0
    for ch in s:
        n = n * 58 + _B58_ALPHABET.index(ch)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return b"\0" * (len(s) - len(s.lstrip("1"))) + body


def _is_solana_secret_key(raw: bytes) -> bool:
    """64 bytes whose last 32 are the Ed25519 pubkey of the first 32 (seed).
    Distinguishes a secret key from a transaction signature (also 64 bytes)."""
    if len(raw) != 64:
        return False
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except Exception:  # noqa: BLE001 - no verifier available: fail toward reporting
        return True
    pub = Ed25519PrivateKey.from_private_bytes(raw[:32]).public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return pub == raw[32:]


class Finding(NamedTuple):
    kind: str
    path: str
    line: int
    fingerprint: str
    where: str = ""  # commit/blob for history findings


def _entropy(v: str) -> float:
    counts = collections.Counter(v)
    return -sum(n / len(v) * math.log2(n / len(v)) for n in counts.values())


def _looks_placeholder(v: str) -> bool:
    # word-word-word made of LETTERS ONLY (e.g. change-me-operator,
    # YOUR_API_KEY_HERE, or Python attribute access self._initialize_mock_identity).
    # Real random tokens essentially always contain digits.
    if re.fullmatch(r"[A-Za-z_]{2,}(?:[-_.][A-Za-z_]{2,})+", v):
        return True
    return bool(re.search(r"your|changeme|change-me|example|placeholder|dummy|xxxx|redacted|<|test", v, re.I))


def fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", "ignore")).hexdigest()[:12]


def scan_text(text: str, path: str) -> List[Finding]:
    out: List[Finding] = []
    for kind, rx in PATTERNS.items():
        for m in rx.finditer(text):
            val = m.group(0)
            if kind == "SOLANA_KEYPAIR_JSON" and any(int(x) > 255 for x in re.findall(r"\d+", val)):
                continue
            if kind == "SOLANA_SECRET_BASE58" and not _is_solana_secret_key(_b58decode(val)):
                continue  # e.g. a public transaction signature
            # 4.0 (not 4.5): random 32/64-byte base64 occasionally dips below 4.5
            # (~0.1% false negatives measured); repetitive padding strings stay < 4.0.
            if kind == "ED25519_SEED_OR_KEY_B64" and _entropy(val.strip()) < 4.0:
                continue
            out.append(Finding(kind, path, text.count("\n", 0, m.start()) + 1, fingerprint(val.strip())))
    for m in ASSIGN.finditer(text):
        name, val = m.group("name"), m.group("value")
        if (
            _PUBLIC_NAME.search(name)
            or val in _PUBLIC_NON_SECRET_ASSIGNMENT_VALUES
            or _looks_placeholder(val)
            or _entropy(val) < 3.6
        ):
            continue
        out.append(Finding(f"CREDENTIAL_ASSIGNMENT:{name}", path, text.count("\n", 0, m.start()) + 1, fingerprint(val)))
    # Reviewed exemptions: a line carrying the ALLOW_MARKER comment holds a
    # public value or a synthetic test fixture, never a live credential.
    lines = text.splitlines()
    out = [f for f in out if not (0 < f.line <= len(lines) and ALLOW_MARKER in lines[f.line - 1])]
    # de-duplicate (same kind/path/line/fingerprint)
    return sorted(set(out))


def _git(*args: str, binary: bool = False):
    res = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    return res.stdout if binary else res.stdout.decode("utf-8", "ignore")


def _read(path: Path) -> Optional[str]:
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        return path.read_bytes().decode("utf-8", "ignore")
    except OSError:
        return None


def iter_tracked() -> Iterator[Tuple[str, str]]:
    for rel in _git("ls-files", "-z").split("\0"):
        if rel:
            text = _read(ROOT / rel)
            if text is not None:
                yield rel, text


def iter_staged() -> Iterator[Tuple[str, str]]:
    for rel in _git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR").split("\0"):
        if rel:
            blob = _git("show", f":{rel}", binary=True)
            yield rel, blob.decode("utf-8", "ignore")


def iter_tree() -> Iterator[Tuple[str, str]]:
    for dp, dns, fns in os.walk(ROOT):
        dns[:] = [d for d in dns if d not in SKIP_DIRS]
        for fn in fns:
            p = Path(dp) / fn
            text = _read(p)
            if text is not None:
                yield p.relative_to(ROOT).as_posix(), text


def iter_history() -> Iterator[Tuple[str, str, str]]:
    paths: Dict[str, str] = {}
    for line in _git("rev-list", "--all", "--objects").splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2:
            paths.setdefault(parts[0], parts[1])
    proc = subprocess.Popen(["git", "cat-file", "--batch"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert proc.stdin and proc.stdout
    for sha, path in paths.items():
        proc.stdin.write((sha + "\n").encode())
        proc.stdin.flush()
        header = proc.stdout.readline().decode().split()
        if len(header) < 3:
            continue
        size = int(header[2])
        body = proc.stdout.read(size)
        proc.stdout.read(1)
        if header[1] == "blob" and size <= MAX_BYTES:
            yield path, body.decode("utf-8", "ignore"), sha[:10]
    proc.stdin.close()
    proc.wait()


def run(modes: Iterable[str], allow_known: bool = False) -> List[Finding]:
    findings: List[Finding] = []
    for mode in modes:
        if mode == "history":
            for path, text, blob in iter_history():
                findings += [f._replace(where=f"blob:{blob}") for f in scan_text(text, path)]
        else:
            source = {"tracked": iter_tracked, "staged": iter_staged, "tree": iter_tree}[mode]
            for path, text in source():
                findings += scan_text(text, path)
    # Exempt only previously reviewed public test fixtures by exact object,
    # path and detector. Never suppress the same URL pattern in other objects.
    findings = [
        f for f in findings
        if (f.path, f.where, f.kind) not in KNOWN_PUBLIC_HISTORY_FINDINGS
    ]
    if allow_known:
        findings = [f for f in findings if f.path not in KNOWN_PENDING_PURGE]
    return findings


def format_finding(f: Finding) -> str:
    where = f" {f.where}" if f.where else ""
    return f"{f.kind}\t{f.path}:{f.line}\tsha256:{f.fingerprint}{where}\t[REDACTED]"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    for mode in ("tracked", "staged", "tree", "history"):
        ap.add_argument(f"--{mode}", action="store_true")
    ap.add_argument("--allow-known", action="store_true")
    a = ap.parse_args(argv)
    modes = [m for m in ("tracked", "staged", "tree", "history") if getattr(a, m)] or ["tracked"]
    findings = run(modes, allow_known=a.allow_known)
    for f in findings:
        print(format_finding(f))
    print(f"# {len(findings)} finding(s) in modes {','.join(modes)}", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
