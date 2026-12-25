import { Connection, PublicKey } from "@solana/web3.js";
import BN from "bn.js";

const RAYDIUM_CPMM_MAINNET_PROGRAM = "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C";
const RAYDIUM_CPMM_DEVNET_PROGRAM = "DRaycpLY18LhpbydsBWbVJtxpNv9oXPgjRSfpF2bWpYb";
const MAX_SLIPPAGE_BPS = 50; // 0.50% strict cap per solana_defi/raydium_clmm_cpmm.md

function expectedProgramForCluster(cluster: string): string {
    const norm = (cluster || "").trim().toLowerCase();
    if (norm === "mainnet" || norm === "mainnet-beta") {
        return RAYDIUM_CPMM_MAINNET_PROGRAM;
    }
    if (norm === "devnet") {
        return RAYDIUM_CPMM_DEVNET_PROGRAM;
    }
    throw new Error(`Unsupported cluster '${cluster}' for Raydium CPMM`);
}

async function main() {
    const args = process.argv.slice(2);
    if (args.length < 4) {
        console.error(
            "Usage: ts-node build_cpmm_tx.ts <poolAddress> <amountAAtomic> <amountBAtomic> <ownerPubkey> [slippageBps] [cluster] [programId]"
        );
        process.exit(1);
    }

    let poolAddress: PublicKey;
    let ownerPubkey: PublicKey;
    let amountA: InstanceType<typeof BN>;
    let amountB: InstanceType<typeof BN>;
    try {
        poolAddress = new PublicKey(args[0]);
        amountA = new BN(args[1]);
        amountB = new BN(args[2]);
        ownerPubkey = new PublicKey(args[3]);
    } catch (e: any) {
        console.error("CPMM Error: invalid public key or atomic amount:", e?.message || String(e));
        process.exit(1);
    }

    if (amountA.lten(0) || amountB.lten(0)) {
        console.error("CPMM Error: token amounts must be greater than zero");
        process.exit(1);
    }

    const slippageBps = args[4] !== undefined ? Number(args[4]) : MAX_SLIPPAGE_BPS;
    if (!Number.isInteger(slippageBps) || slippageBps <= 0 || slippageBps > MAX_SLIPPAGE_BPS) {
        console.error(`CPMM Error: slippageBps must be an integer in 1..${MAX_SLIPPAGE_BPS} (got ${args[4]})`);
        process.exit(1);
    }

    const cluster = (args[5] || "devnet").trim().toLowerCase();
    let expectedProgram: string;
    try {
        expectedProgram = expectedProgramForCluster(cluster);
    } catch (e: any) {
        console.error("CPMM Error:", e?.message || String(e));
        process.exit(1);
    }

    const programId = (args[6] || expectedProgram).trim();
    if (programId !== expectedProgram) {
        console.error(
            `CPMM Error: untrusted programId '${programId}' for cluster '${cluster}'; expected '${expectedProgram}'`
        );
        process.exit(1);
    }

    const defaultRpc =
        cluster === "devnet" ? "https://api.devnet.solana.com" : "https://api.mainnet-beta.solana.com";
    const rpcUrl = process.env.SOLANA_RPC_URL || defaultRpc;
    const connection = new Connection(rpcUrl, "confirmed");

    let raydiumSdk: any;
    try {
        // Dynamic require keeps CLI validation and TypeScript compilation independent
        // of whether @raydium-io/raydium-sdk-v2 is installed in the environment.
        // eslint-disable-next-line @typescript-eslint/no-var-requires
        raydiumSdk = require("@raydium-io/raydium-sdk-v2");
    } catch {
        console.error(
            "CPMM Error: @raydium-io/raydium-sdk-v2 is not installed in ts_executor; install it before building live CPMM transactions."
        );
        process.exit(78); // EX_CONFIG
    }

    try {
        const raydium = await raydiumSdk.Raydium.load({
            connection,
            owner: ownerPubkey,
            cluster: cluster === "devnet" ? "devnet" : "mainnet",
            disableLoadToken: true,
        });

        let poolInfo: any;
        try {
            poolInfo = await raydium.cpmm.getPoolInfoFromRpc(poolAddress.toBase58());
        } catch {
            // Single backoff retry for transient public RPC 429s
            await new Promise((r) => setTimeout(r, 1000));
            poolInfo = await raydium.cpmm.getPoolInfoFromRpc(poolAddress.toBase58());
        }
        const { transaction } = await raydium.cpmm.addLiquidity({
            poolInfo: poolInfo.poolInfo,
            poolKeys: poolInfo.poolKeys,
            inputAmount: amountA,
            slippage: new raydiumSdk.Percent(slippageBps, 10000),
            baseIn: true,
            txVersion: raydiumSdk.TxVersion.V0,
        });

        const txBytes = Buffer.from(transaction.serialize());
        console.log(JSON.stringify({
            status: "unsigned",
            cluster,
            program_id: programId,
            pool: poolAddress.toBase58(),
            slippage_bps: slippageBps,
            amount_a_atomic: amountA.toString(),
            amount_b_atomic: amountB.toString(),
            transaction_base64: txBytes.toString("base64"),
        }));
    } catch (e: any) {
        console.error("CPMM Error:", e?.message || String(e));
        process.exitCode = 1;
    }
}

main();
