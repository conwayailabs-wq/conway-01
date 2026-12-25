"""Rotate LOCAL auth tokens in .secrets/.env without ever displaying a value.

Usage (plain terminal, NOT inside an AI-assistant session that has read .secrets/.env):
    venv\\Scripts\\python.exe scripts\\rotate_local_tokens.py OPERATOR_TOKEN DEV_RESET_TOKEN
    venv\\Scripts\\python.exe scripts\\rotate_local_tokens.py --signer        # MAINNET_SIGNER_TOKEN + signer_auth_token file

Behaviour:
  * values come from secrets.token_urlsafe(48), generated in memory only;
  * only the named KEY= lines are replaced; every other byte of the file is kept
    (line endings preserved, no BOM added);
  * SHA-256 of the replaced (old) values is appended to .secrets/old_credential_hashes.json,
    SHA-256 of the new values is written to .secrets/current_credential_hashes.json;
  * a new value is never equal to any recorded old hash nor to another rotated key;
  * output is status only (key names, NEW/OLD, MATCH) — never a value or a hash.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".secrets" / ".env"
OLDREG = ROOT / ".secrets" / "old_credential_hashes.json"
NEWREG = ROOT / ".secrets" / "current_credential_hashes.json"
SIGNER_FILE = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets") / "signer_auth_token"
ALLOWED = {"OPERATOR_TOKEN", "DEV_RESET_TOKEN", "MAINNET_SIGNER_TOKEN"}


def _h(v: str) -> str:
    return hashlib.sha256(v.encode("utf-8")).hexdigest()


def _load(path: Path, default: dict) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("keys", nargs="*", help="keys to rotate (OPERATOR_TOKEN, DEV_RESET_TOKEN)")
    ap.add_argument("--signer", action="store_true", help="rotate MAINNET_SIGNER_TOKEN + signer_auth_token file together")
    a = ap.parse_args(argv)
    keys = set(a.keys) | ({"MAINNET_SIGNER_TOKEN"} if a.signer else set())
    if not keys or not keys <= ALLOWED:
        print(f"usage: choose from {sorted(ALLOWED)} (or --signer)")
        return 2

    raw = ENV.read_bytes()
    nl = "\r\n" if b"\r\n" in raw else "\n"
    lines = raw.decode("utf-8").split(nl)

    old = _load(OLDREG, {"hashes": {}})
    oldset = {h for hs in old["hashes"].values() for h in hs}
    new_vals, used = {}, set()
    for k in sorted(keys):
        while True:
            v = secrets.token_urlsafe(48)
            if _h(v) not in oldset and v not in used:
                break
        new_vals[k] = v
        used.add(v)

    hits = {k: 0 for k in keys}
    for i, line in enumerate(lines):
        for k in keys:
            m = re.match(rf"^(\s*{k}\s*=\s*)(.*)$", line)
            if m:
                prev = m.group(2).strip().strip("'\"")
                if prev:
                    old["hashes"].setdefault(k, [])
                    if _h(prev) not in old["hashes"][k]:
                        old["hashes"][k].append(_h(prev))
                lines[i] = m.group(1) + new_vals[k]
                hits[k] += 1
                break
    if any(n != 1 for n in hits.values()):
        print("ABORT: each key must appear exactly once in .secrets/.env (nothing written)")
        return 1

    if "MAINNET_SIGNER_TOKEN" in keys:
        if SIGNER_FILE.exists():
            prev = SIGNER_FILE.read_text(encoding="utf-8").strip()
            if prev and _h(prev) not in old["hashes"].setdefault("MAINNET_SIGNER_TOKEN", []):
                old["hashes"]["MAINNET_SIGNER_TOKEN"].append(_h(prev))
        SIGNER_FILE.write_bytes(new_vals["MAINNET_SIGNER_TOKEN"].encode("utf-8"))

    old["_updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    OLDREG.write_text(json.dumps(old, indent=1), encoding="utf-8")
    ENV.write_bytes(nl.join(lines).encode("utf-8"))
    cur = _load(NEWREG, {"hashes": {}})
    cur["hashes"].update({k: _h(v) for k, v in new_vals.items()})
    cur["_updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    NEWREG.write_text(json.dumps(cur, indent=1), encoding="utf-8")
    del new_vals, used

    # verification — status only
    env_now = {}
    for line in ENV.read_bytes().decode("utf-8").split(nl):
        m = re.match(r"^\s*([A-Z0-9_]+)\s*=\s*(.*)$", line)
        if m:
            env_now[m.group(1)] = m.group(2).strip().strip("'\"")
    oldset = {h for hs in old["hashes"].values() for h in hs}
    for k in sorted(keys):
        v = env_now.get(k, "")
        print(f"{k}: {'NEW' if v and _h(v) not in oldset and _h(v) == cur['hashes'][k] else 'CHECK_FAILED'}")
    if "MAINNET_SIGNER_TOKEN" in keys:
        same = _h(SIGNER_FILE.read_text(encoding='utf-8').strip()) == _h(env_now.get("MAINNET_SIGNER_TOKEN", ""))
        print(f"signer_auth_token file == MAINNET_SIGNER_TOKEN: {'MATCH' if same else 'MISMATCH'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
