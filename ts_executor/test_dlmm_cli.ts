import assert from "assert";
import { spawnSync } from "child_process";
import path from "path";

const tsNodeBin = path.resolve(__dirname, "node_modules", ".bin", process.platform === "win32" ? "ts-node.cmd" : "ts-node");

function runScript(scriptName: string, args: string[]) {
    const scriptPath = path.resolve(__dirname, scriptName);
    return spawnSync(tsNodeBin, ["--files", scriptPath, ...args], {
        encoding: "utf-8",
        shell: process.platform === "win32",
        timeout: 15000,
    });
}

// 1. build_deposit_tx.ts rejects missing args (no RPC call)
{
    const res = runScript("build_deposit_tx.ts", []);
    assert.strictEqual(res.status, 1, "Expected exit code 1 when args are missing");
    assert.ok(res.stderr.includes("Usage:"), `Unexpected stderr: ${res.stderr}`);
}

// 2. build_deposit_tx.ts rejects zero amount (no RPC call)
{
    const res = runScript("build_deposit_tx.ts", [
        "11111111111111111111111111111111",
        "0",
        "11111111111111111111111111111111",
    ]);
    assert.strictEqual(res.status, 1, "Expected exit code 1 for zero amount");
    assert.ok(res.stderr.includes("greater than zero"), `Unexpected stderr: ${res.stderr}`);
}

// 3. build_deposit_tx.ts rejects invalid side argument (no RPC call)
{
    const res = runScript("build_deposit_tx.ts", [
        "11111111111111111111111111111111",
        "1000000",
        "11111111111111111111111111111111",
        "Z",
    ]);
    assert.strictEqual(res.status, 1, "Expected exit code 1 for invalid side");
    assert.ok(res.stderr.includes("must be 'X' or 'Y'"), `Unexpected stderr: ${res.stderr}`);
}

// 4. build_cpmm_tx.ts rejects missing args (no RPC call)
{
    const res = runScript("build_cpmm_tx.ts", []);
    assert.strictEqual(res.status, 1, "Expected exit code 1 when CPMM args are missing");
    assert.ok(res.stderr.includes("Usage:"), `Unexpected stderr: ${res.stderr}`);
}

// 5. build_cpmm_tx.ts rejects slippage > 50 bps (no RPC call)
{
    const res = runScript("build_cpmm_tx.ts", [
        "11111111111111111111111111111111",
        "1000000",
        "1000000",
        "11111111111111111111111111111111",
        "51",
        "devnet",
    ]);
    assert.strictEqual(res.status, 1, "Expected exit code 1 for slippage > 50 bps");
    assert.ok(res.stderr.includes("1..50"), `Unexpected stderr: ${res.stderr}`);
}

// 6. build_cpmm_tx.ts rejects untrusted programId (no RPC call)
{
    const res = runScript("build_cpmm_tx.ts", [
        "11111111111111111111111111111111",
        "1000000",
        "1000000",
        "11111111111111111111111111111111",
        "50",
        "mainnet-beta",
        "11111111111111111111111111111111",
    ]);
    assert.strictEqual(res.status, 1, "Expected exit code 1 for untrusted programId");
    assert.ok(res.stderr.includes("untrusted programId"), `Unexpected stderr: ${res.stderr}`);
}

console.log("ALL TS_EXECUTOR CLI GUARD TESTS PASSED (6/6)");
