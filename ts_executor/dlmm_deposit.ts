import { Connection, Keypair, PublicKey, sendAndConfirmTransaction } from "@solana/web3.js";
import DLMM from "@meteora-ag/dlmm";
import bs58 from "bs58";
import BN from "bn.js";

/**
 * DISABLED — FAIL-CLOSED (forensic 2026-09-19).
 *
 * This sidecar never built a transaction: it only logged "mock execution
 * successful" and printed a hardcoded `mock_signature_12345`. Its caller
 * (finance/solana_adapter.execute_lp_deposit) recorded that string as a real
 * deposit, so a fabricated success could reach the runway / survival math.
 *
 * It also took the wallet's RAW PRIVATE KEY as a command-line argument, which on
 * Windows is readable by any local process (tasklist / WMI).
 *
 * It now refuses to run. The safe path is: BUILD an unsigned transaction
 * (see build_deposit_tx.ts) and sign it through the signer boundary
 * (security/kms.py / remote signer) — the private key must never leave it.
 */
async function main() {
    const args = process.argv.slice(2);
    console.error(
        "dlmm_deposit.ts is DISABLED: it reported a mock signature (mock_signature_12345) " +
        "and required the private key on the command line. " +
        "Use an unsigned build + signer-based signing instead. Args received: " + args.length
    );
    process.exit(78); // EX_CONFIG — never let a mock look like a real deposit
}

main();
