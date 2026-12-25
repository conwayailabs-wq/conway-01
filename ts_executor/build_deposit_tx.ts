import { Connection, Keypair, PublicKey, Transaction } from "@solana/web3.js";
import DLMM, { StrategyType } from "@meteora-ag/dlmm";
import BN from "bn.js";

const KNOWN_USDC_MINTS = new Set<string>([
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", // Mainnet USDC
    "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", // Devnet USDC
]);

async function main() {
    const args = process.argv.slice(2);
    if (args.length < 3) {
        console.error("Usage: ts-node build_deposit_tx.ts <poolAddress> <usdcAmountAtomic> <ownerPubkey> [X|Y]");
        process.exit(1);
    }

    const poolAddress = new PublicKey(args[0]);
    const amountUSDC = new BN(args[1]);
    const ownerPubkey = new PublicKey(args[2]);
    const explicitSide = args[3]?.toUpperCase();

    if (amountUSDC.lten(0)) {
        console.error("DLMM Error: usdcAmountAtomic must be greater than zero");
        process.exit(1);
    }
    if (explicitSide && explicitSide !== "X" && explicitSide !== "Y") {
        console.error("DLMM Error: optional side argument must be 'X' or 'Y'");
        process.exit(1);
    }

    const rpcUrl = process.env.SOLANA_RPC_URL || "https://api.mainnet-beta.solana.com";
    const connection = new Connection(rpcUrl, "confirmed");

    try {
        // Initialize DLMM
        const dlmmPool = await DLMM.create(connection, poolAddress);
        const activeBin = await dlmmPool.getActiveBin();

        const tokenXMint = dlmmPool.tokenX.publicKey.toBase58();
        const tokenYMint = dlmmPool.tokenY.publicKey.toBase58();

        let depositSide: "X" | "Y";
        if (explicitSide === "X" || explicitSide === "Y") {
            depositSide = explicitSide;
        } else if (KNOWN_USDC_MINTS.has(tokenXMint) && !KNOWN_USDC_MINTS.has(tokenYMint)) {
            depositSide = "X";
        } else if (KNOWN_USDC_MINTS.has(tokenYMint) && !KNOWN_USDC_MINTS.has(tokenXMint)) {
            depositSide = "Y";
        } else {
            console.error(
                `DLMM Error: cannot unambiguously identify USDC side for pool tokens (${tokenXMint}, ${tokenYMint}); pass explicit X or Y`
            );
            process.exit(1);
        }

        const isUsdcX = depositSide === "X";
        const totalXAmount = isUsdcX ? amountUSDC : new BN(0);
        const totalYAmount = isUsdcX ? new BN(0) : amountUSDC;
        const minBinId = isUsdcX ? activeBin.binId : activeBin.binId - 10;
        const maxBinId = isUsdcX ? activeBin.binId + 10 : activeBin.binId;

        const positionKeypair = Keypair.generate();
        const tx: Transaction = await dlmmPool.initializePositionAndAddLiquidityByStrategy({
            positionPubKey: positionKeypair.publicKey,
            totalXAmount,
            totalYAmount,
            strategy: {
                minBinId,
                maxBinId,
                strategyType: StrategyType.Spot,
                singleSidedX: isUsdcX,
            },
            user: ownerPubkey,
            slippage: 1,
        });

        if (!tx.instructions || tx.instructions.length === 0) {
            console.error("DLMM Error: built transaction contains 0 instructions");
            process.exit(1);
        }

        if (!tx.recentBlockhash) {
            tx.recentBlockhash = (await connection.getLatestBlockhash()).blockhash;
        }
        if (!tx.feePayer) {
            tx.feePayer = ownerPubkey;
        }
        tx.partialSign(positionKeypair);

        const txBytes = tx.serialize({ requireAllSignatures: false, verifySignatures: false });
        const txBase64 = txBytes.toString("base64");

        console.log(JSON.stringify({
            status: "unsigned",
            pool: poolAddress.toString(),
            position_pubkey: positionKeypair.publicKey.toBase58(),
            deposit_side: depositSide,
            instruction_count: tx.instructions.length,
            transaction_base64: txBase64,
        }));

    } catch (e: any) {
        console.error("DLMM Error:", e?.message || String(e));
        process.exit(1);
    }
}

main();
