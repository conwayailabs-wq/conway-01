"""Operator CLI for the signer CONTROL PLANE (policy file + replay DB + key ACL).

Run by the OPERATOR (elevated shell / the conway-signer account), never by the
agent. Prints metadata only: no key, token or policy secret is ever read or
shown (the auth token is checked for PRESENCE only). Never signs, never
broadcasts, never talks to the network.

  gate          --policy P --replay-db D [--key K]   why signing is (not) possible
  init-replay-db --replay-db D                       create the replay DB (schema v2)
  recovery      --replay-db D                        list UNKNOWN_RECOVERY operations
  resolve       --replay-db D --fingerprint F --state {BROADCAST,EXPIRED,REJECTED} --note TEXT
                                                     close ONE UNKNOWN_RECOVERY after checking the chain
  policy-sha256 --policy P                           value for SIGNER_POLICY_SHA256
  init-pq-transport --identity-out F --pub-out P     generate hybrid X25519+ML-KEM-768+ML-DSA-65 transport keys
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from security import pq_transport as pq  # noqa: E402
from security import signer_policy as pol  # noqa: E402


def _default_key() -> str:
    explicit = (os.getenv("SIGNER_KEY_FILE") or "").strip().strip("'\"")
    return explicit or str(Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets") / "signer.key")


def _auth_present() -> str:
    """'present' / '' — existence only, the value is never read."""
    if (os.getenv("SIGNER_AUTH_TOKEN") or os.getenv("MAINNET_SIGNER_TOKEN") or "").strip():
        return "present"
    token_file = Path(os.getenv("CONWAY_SECRETS_DIR") or r"C:\conway-secrets") / "signer_auth_token"
    try:
        return "present" if token_file.is_file() and token_file.stat().st_size > 0 else ""
    except OSError:
        return ""


def cmd_gate(a) -> int:
    cfg = None
    try:
        cfg = pol.load_policy_config(a.policy, os.getenv("SIGNER_POLICY_SHA256"))
    except pol.PolicyUnavailable as exc:
        print(f"policy: UNAVAILABLE ({exc})")
    store = None
    try:
        store = pol.SQLiteReplayStore(a.replay_db)
    except (pol.PolicyUnavailable, pol.ReplayStoreUnavailable) as exc:
        print(f"replay db: UNAVAILABLE ({exc})")
    acl_ok, acl_reasons = pol.key_acl_status(a.key or _default_key())
    for r in acl_reasons:
        print(f"key acl: {r}")
    reasons = pol.signing_gate(_auth_present(), cfg, store, acl_ok)
    print("SIGNING GATE:", "OPEN" if not reasons else "CLOSED")
    for r in reasons:
        print(f"  - {r}")
    return 0 if not reasons else 2


def cmd_init(a) -> int:
    pol.SQLiteReplayStore(a.replay_db)
    print("replay db ready (schema v2)")
    return 0


def cmd_recovery(a) -> int:
    rows = pol.SQLiteReplayStore(a.replay_db).recovery_pending()
    for r in rows:
        print(f"{r['fingerprint']}  operation_id={r['operation_id']}")
    print(f"{len(rows)} operation(s) in UNKNOWN_RECOVERY")
    return 0


def cmd_resolve(a) -> int:
    pol.SQLiteReplayStore(a.replay_db).resolve_unknown(a.fingerprint.lower(), a.state, a.note)
    print(f"{a.fingerprint} -> {a.state}")
    return 0


def cmd_sha(a) -> int:
    print(hashlib.sha256(Path(a.policy).read_bytes()).hexdigest())
    return 0


def cmd_init_pq_transport(a) -> int:
    identity = pq.generate_server_transport_identity(key_id=a.key_id, include_mldsa65=True)
    pub_bundle = pq.export_public_transport_bundle(identity)
    id_path = Path(a.identity_out).expanduser()
    pub_path = Path(a.pub_out).expanduser()
    id_path.parent.mkdir(parents=True, exist_ok=True)
    pub_path.parent.mkdir(parents=True, exist_ok=True)
    id_path.write_text(json.dumps(identity, indent=2) + "\n", encoding="utf-8")
    pub_path.write_text(json.dumps(pub_bundle, indent=2) + "\n", encoding="utf-8")
    print(f"pq transport identity written: {id_path}")
    print(f"pq transport public bundle written: {pub_path}")
    print(f"key_id={pub_bundle['key_id']} fingerprint_sha3_256={pub_bundle['fingerprint_sha3_256']}")
    if pub_bundle.get("mldsa65_pk_hex"):
        print(f"mldsa65_pk_sha3_256={hashlib.sha3_256(bytes.fromhex(pub_bundle['mldsa65_pk_hex'])).hexdigest()}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate")
    g.add_argument("--policy", required=True)
    g.add_argument("--replay-db", required=True)
    g.add_argument("--key")
    g.set_defaults(fn=cmd_gate)
    i = sub.add_parser("init-replay-db")
    i.add_argument("--replay-db", required=True)
    i.set_defaults(fn=cmd_init)
    r = sub.add_parser("recovery")
    r.add_argument("--replay-db", required=True)
    r.set_defaults(fn=cmd_recovery)
    s = sub.add_parser("resolve")
    s.add_argument("--replay-db", required=True)
    s.add_argument("--fingerprint", required=True)
    s.add_argument("--state", required=True, choices=["BROADCAST", "EXPIRED", "REJECTED"])
    s.add_argument("--note", required=True)
    s.set_defaults(fn=cmd_resolve)
    h = sub.add_parser("policy-sha256")
    h.add_argument("--policy", required=True)
    h.set_defaults(fn=cmd_sha)
    pqt = sub.add_parser("init-pq-transport")
    pqt.add_argument("--identity-out", required=True)
    pqt.add_argument("--pub-out", required=True)
    pqt.add_argument("--key-id", default="sigpq1")
    pqt.set_defaults(fn=cmd_init_pq_transport)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
