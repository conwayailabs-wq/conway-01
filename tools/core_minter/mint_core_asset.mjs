#!/usr/bin/env node
/**
 * Zero-custody dry-run Metaplex Core (`mpl-core`) instruction builder.
 *
 * Fetches and validates USDC-anchored Conway Metaplex Core metadata JSON
 * (`https://conwayagent.net/api/metaplex/...`) and outputs the exact
 * `@metaplex-foundation/mpl-core` `createV1` specification without signing
 * or broadcasting any mainnet transaction.
 */

import fs from "node:fs";
import process from "node:process";

export const SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
export const MPL_CORE_PROGRAM_ID = "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d";
const BASE58_PUBKEY_RE = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

function parseArgs(argv) {
  const args = { dryRun: true, uri: "", owner: "", collection: "", file: "" };
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token === "--uri" && argv[i + 1]) {
      args.uri = argv[++i].trim();
    } else if (token === "--owner" && argv[i + 1]) {
      args.owner = argv[++i].trim();
    } else if (token === "--collection" && argv[i + 1]) {
      args.collection = argv[++i].trim();
    } else if (token === "--file" && argv[i + 1]) {
      args.file = argv[++i].trim();
    } else if (token === "--dry-run") {
      args.dryRun = true;
    } else if (token === "--broadcast" || token === "--sign") {
      throw new Error("Refusing to sign or broadcast: this CLI operates strictly in zero-custody --dry-run mode.");
    }
  }
  return args;
}

export function validateCoreMetadata(meta) {
  if (!meta || typeof meta !== "object") {
    throw new Error("Invalid metadata JSON object.");
  }
  if (!meta.name || typeof meta.name !== "string") {
    throw new Error("Metadata missing valid 'name'.");
  }
  if (meta.settlement_currency !== "USDC") {
    throw new Error(`Invalid settlement_currency '${meta.settlement_currency}': expected 'USDC'.`);
  }
  if (meta.settlement_mint !== SOLANA_USDC_MINT) {
    throw new Error(`Invalid settlement_mint '${meta.settlement_mint}': expected '${SOLANA_USDC_MINT}'.`);
  }
  if (!Array.isArray(meta.metaplex_core_plugins) || meta.metaplex_core_plugins.length === 0) {
    throw new Error("Metadata missing non-empty 'metaplex_core_plugins'.");
  }
  return meta;
}

export function buildMplCoreCreateV1Spec({ uri, owner, collection, metadata }) {
  validateCoreMetadata(metadata);
  if (!BASE58_PUBKEY_RE.test(owner || "")) {
    throw new Error("Invalid --owner Solana public key.");
  }
  if (collection && !BASE58_PUBKEY_RE.test(collection)) {
    throw new Error("Invalid --collection Solana public key.");
  }
  return {
    mode: "DRY_RUN_ONLY",
    signed: false,
    broadcast: false,
    sdk: "@metaplex-foundation/mpl-core",
    instruction: "createV1",
    programId: MPL_CORE_PROGRAM_ID,
    params: {
      name: metadata.name,
      uri,
      owner,
      ...(collection ? { collection } : {}),
      plugins: metadata.metaplex_core_plugins,
    },
    settlement: {
      currency: metadata.settlement_currency,
      mint: metadata.settlement_mint,
    },
  };
}

async function loadMetadata({ uri, file }) {
  if (file) {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  }
  if (!uri || (!uri.startsWith("https://") && !uri.startsWith("http://127.0.0.1:"))) {
    throw new Error("Provide --uri https://conwayagent.net/api/metaplex/... or --file <path>.");
  }
  const res = await fetch(uri, { headers: { Accept: "application/json" } });
  if (!res.ok) {
    throw new Error(`Metadata fetch failed with HTTP ${res.status}`);
  }
  return res.json();
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (!args.owner || (!args.uri && !args.file)) {
    console.error("Usage: node mint_core_asset.mjs --uri <https://conwayagent.net/api/metaplex/...> --owner <solana_pubkey> [--collection <pubkey>] [--dry-run]");
    process.exitCode = 2;
    return;
  }
  const metadata = await loadMetadata(args);
  const spec = buildMplCoreCreateV1Spec({
    uri: args.uri || "file://local-preview",
    owner: args.owner,
    collection: args.collection,
    metadata,
  });
  console.log(JSON.stringify(spec, null, 2));
}

if (import.meta.url === `file://${process.argv[1]?.replace(/\\/g, "/")}` || process.argv[1]?.endsWith("mint_core_asset.mjs")) {
  main().catch((err) => {
    console.error(`ERROR: ${err.message}`);
    process.exitCode = 1;
  });
}

