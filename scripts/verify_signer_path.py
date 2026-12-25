"""scripts/verify_signer_path.py
=============================
End-to-end verification of the Remote Signer path (zero broadcast, zero spend).

Checks:
  [1/4] RemoteSignerClient construction (SSRF/HTTPS guards + CONWAY-PQ-RPC-V1 bundle/pin)
  [2/4] Live authenticated RPC roundtrip via signer.health() -> expects gate=OPEN
  [3/4] Unsigned test tx + SignOperation construction and local missing-metadata fail-closed guard
  [4/4] Live signer policy/multisig boundary check (unapproved tx -> HTTP 403 fail-closed)

NOTHING IS BROADCAST, no funds move, and unapproved policy checks fail before replay reservation.
Exit codes: 0 = signer channel & fail-closed guards verified; 1 = gate closed or check failed.
"""
from __future__ import annotations

import os
import sys
import uuid

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


def main() -> int:
    print("=" * 70)
    print("VERIFICACAO END-TO-END DO CAMINHO DE ASSINATURA (zero broadcast)")
    print("=" * 70)

    try:
        from config import config
        from security.remote_signer import (
            RemoteSignerClient,
            RemoteSignerError,
            SignOperation,
            intent_digest_for,
            message_fingerprint,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] import: {exc}")
        return 1

    pubkey = (config.MAINNET_SIGNER_PUBKEY or "").strip()
    if not pubkey:
        print("[FAIL] MAINNET_SIGNER_PUBKEY vazio — o agente nao sabe qual e sua wallet.")
        return 1
    print(f"  signer url    : {config.MAINNET_SIGNER_URL}")
    print(f"  signer pubkey : {pubkey}")

    print("\n[1/4] construindo RemoteSignerClient (HTTPS/SSRF + PQ transport)...")
    try:
        signer = RemoteSignerClient()
    except RemoteSignerError as exc:
        print(f"[FAIL] cliente recusou a configuracao: {exc}")
        return 1
    pq_fp = (signer.pq_bundle or {}).get("fingerprint_sha3_256", "")
    print(
        f"  OK — pubkey={signer.get_public_key()[:12]}... "
        f"pq_required={signer.pq_required} pq_fp={pq_fp[:16] + '...' if pq_fp else 'none'}"
    )

    print("\n[2/4] consultando health() autenticado no signer...")
    try:
        hc = signer.health()
    except RemoteSignerError as exc:
        print(f"[FAIL] health() falhou: {exc}")
        return 1
    gate = str(hc.get("gate") or "")
    reasons = hc.get("reasons") or []
    print(f"  OK — gate={gate} network={hc.get('network')} signing_enabled={hc.get('signing_enabled')} reasons={reasons}")
    if gate != "OPEN":
        print(f"[FAIL] gate de assinatura nao esta OPEN: {gate} ({reasons})")
        return 1

    print("\n[3/4] montando tx unsigned (0 lamports) e validando SignOperation fail-closed...")
    try:
        from solders.hash import Hash
        from solders.message import Message
        from solders.pubkey import Pubkey
        from solders.system_program import TransferParams, transfer
        from solders.transaction import Transaction

        payer = Pubkey.from_string(pubkey)
        ix = transfer(TransferParams(from_pubkey=payer, to_pubkey=payer, lamports=0))
        msg = Message.new_with_blockhash([ix], payer, Hash.default())
        unsigned = Transaction.new_unsigned(msg)
        unsigned_bytes = bytes(unsigned)
        op_id = f"verify-path-{uuid.uuid4().hex[:12]}"
        op = SignOperation.from_transaction(
            unsigned_bytes,
            operation_id=op_id,
            operation_type="transfer",
            network=str(hc.get("network") or config.NETWORK or "solana-mainnet"),
            approvals=(),
        )
        fp = message_fingerprint(unsigned_bytes)
        digest = intent_digest_for(unsigned_bytes, op_id, "transfer", op.network)
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] erro ao montar transacao/SignOperation de teste: {exc}")
        return 1

    try:
        signer.sign_transaction(unsigned_bytes)
    except RemoteSignerError:
        pass
    else:
        print("[FAIL] sign_transaction() sem SignOperation nao falhou fechado!")
        return 1
    print(f"  OK — {len(unsigned_bytes)} bytes, fp={fp[:16]}..., intent={digest[:16]}..., guard sem metadata=FAIL-CLOSED")

    print("\n[4/4] verificando barreira live de politica/multisig (tx sem aprovacoes -> HTTP 403)...")
    try:
        signer.sign_transaction(unsigned_bytes, operation=op)
    except RemoteSignerError as exc:
        msg_err = str(exc)
        if "403" in msg_err or "policy denied" in msg_err.lower():
            print(f"  OK — barreira ativa recusou operacao nao aprovada: {msg_err}")
        else:
            print(f"[FAIL] erro inesperado ao testar barreira de politica: {msg_err}")
            return 1
    else:
        print("[FAIL] signer assinou operacao sem aprovacoes multisig (violacao critica)!")
        return 1

    print("\n" + "=" * 70)
    print("PASS — canal PQ/auth do signer OPEN e barreiras fail-closed ativas.")
    print("(Nenhuma transacao assinada ou enviada. Nada foi gasto.)")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
