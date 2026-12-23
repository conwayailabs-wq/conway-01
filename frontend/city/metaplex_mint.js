/**
 * frontend/city/metaplex_mint.js
 * Zero-custody browser-side Metaplex Core (mpl-core) Soulbound & Collection minter.
 *
 * Produces byte-for-byte Borsh instruction data matching `@metaplex-foundation/mpl-core`
 * (`CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d`), including on-chain Soulbound
 * enforcement via `PermanentFreezeDelegate(frozen=true, authority=None)` and
 * Collection creation via `CreateCollectionV1`. Signing and gas (~0.003 SOL) are
 * delegated exclusively to the user's Phantom / Solflare / Backpack wallet.
 */

export const MPL_CORE_PROGRAM_ID = "CoREENxT6tW1HoK8ypY1SxRMZTcVPm7R94rH4PZNhX7d";
export const SYSTEM_PROGRAM_ID = "11111111111111111111111111111111";
export const SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
export const CONWAY_CREATOR_AUTHORITY = "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE";
export const PUBLIC_METAPLEX_BASE = "https://conwayagent.net";

export const OFFICIAL_CONWAY_COLLECTIONS = Object.freeze({
  passports: "BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a",
  cards: "2sSnyuyPQ62WEaNJZYKbfqtnwta9XMn51r3fJsmPGnfG",
  plots: "BKg7EP1pd1TADX1mty4RVEafDxYX4UzziR16zHFymMYZ",
  rwa: "4KtkKs7yeZPVn6ntjXHeoCxrGWWdR3mVrdMYCJ55jo85",
  badges: "BVAnZCpfHiceTyr8SccUPTLiM8Pu2DrcM3QNvQwfEML4",
  startups: "8GnTks8yaxgU5PBgMRNSYS5H4y8tZ1ZpLH2ZL1q2s7bD",
});

function _u32LeBytes(n) {
  const buf = new Uint8Array(4);
  const view = new DataView(buf.buffer);
  view.setUint32(0, n >>> 0, true);
  return buf;
}

/**
 * Encode `CreateV1InstructionData` matching `@metaplex-foundation/mpl-core`
 * `getCreateV1InstructionDataSerializer()`.
 *
 * When `soulbound === true` (default for Sovereign Machine Passports), encodes:
 *   plugins: Some([
 *     { plugin: PermanentFreezeDelegate({ frozen: true }), authority: Some(None) }
 *   ])
 * making the asset permanently non-transferable on-chain.
 */
export function encodeMplCoreCreateV1Data({ name, uri, soulbound = true }) {
  const cleanName = String(name || "").trim();
  const cleanUri = String(uri || "").trim();
  if (!cleanName || !cleanUri) {
    throw new Error("Metaplex Core CreateV1 requires non-empty name and uri.");
  }

  const encoder = new TextEncoder();
  const nameBytes = encoder.encode(cleanName);
  const uriBytes = encoder.encode(cleanUri);

  // Base: discriminator(1) + dataState(1) + name(4+len) + uri(4+len) + Some(1) + vec_len(4)
  // Soulbound adds 1 PluginAuthorityPair:
  //   plugin_enum_idx=5 (PermanentFreezeDelegate, 1B) + frozen=1 (1B)
  //   + authority Option::Some (1B) + BasePluginAuthority::None (1B) = 4B
  const pluginPayloadLen = soulbound ? 4 : 0;
  const totalLen = 1 + 1 + 4 + nameBytes.length + 4 + uriBytes.length + 1 + 4 + pluginPayloadLen;
  const out = new Uint8Array(totalLen);
  let offset = 0;

  out[offset++] = 0; // discriminator: CreateV1
  out[offset++] = 0; // dataState: DataState.AccountState

  out.set(_u32LeBytes(nameBytes.length), offset);
  offset += 4;
  out.set(nameBytes, offset);
  offset += nameBytes.length;

  out.set(_u32LeBytes(uriBytes.length), offset);
  offset += 4;
  out.set(uriBytes, offset);
  offset += uriBytes.length;

  out[offset++] = 1; // plugins: Option::Some
  if (soulbound) {
    out.set(_u32LeBytes(1), offset);
    offset += 4;
    out[offset++] = 5; // Plugin::PermanentFreezeDelegate
    out[offset++] = 1; // frozen = true
    out[offset++] = 1; // authority: Option::Some
    out[offset++] = 0; // BasePluginAuthority::None (immutable Soulbound)
  } else {
    out.set(_u32LeBytes(0), offset);
  }

  return out;
}

/**
 * Encode `CreateCollectionV1InstructionData` matching `@metaplex-foundation/mpl-core`
 * `getCreateCollectionV1InstructionDataSerializer()` (`plugins = None`).
 */
export function encodeMplCoreCreateCollectionV1Data({ name, uri }) {
  const cleanName = String(name || "").trim();
  const cleanUri = String(uri || "").trim();
  if (!cleanName || !cleanUri) {
    throw new Error("Metaplex Core CreateCollectionV1 requires non-empty name and uri.");
  }

  const encoder = new TextEncoder();
  const nameBytes = encoder.encode(cleanName);
  const uriBytes = encoder.encode(cleanUri);

  // Layout: discriminator=1 (1B) + name(4+len) + uri(4+len) + plugins Option::None (1B)
  const totalLen = 1 + 4 + nameBytes.length + 4 + uriBytes.length + 1;
  const out = new Uint8Array(totalLen);
  let offset = 0;

  out[offset++] = 1; // discriminator: CreateCollectionV1

  out.set(_u32LeBytes(nameBytes.length), offset);
  offset += 4;
  out.set(nameBytes, offset);
  offset += nameBytes.length;

  out.set(_u32LeBytes(uriBytes.length), offset);
  offset += 4;
  out.set(uriBytes, offset);
  offset += uriBytes.length;

  out[offset++] = 0; // plugins: Option::None

  return out;
}

/**
 * Build a `@solana/web3.js` TransactionInstruction for `mpl-core` `createV1`.
 */
export function buildMplCoreCreateV1Instruction({
  assetPubkey,
  payerPubkey,
  ownerPubkey,
  collectionPubkey = null,
  authorityPubkey = null,
  updateAuthorityPubkey = null,
  name,
  uri,
  soulbound = true,
  web3,
}) {
  if (!web3 || !web3.PublicKey || !web3.TransactionInstruction) {
    throw new Error("Solana Web3.js library not loaded.");
  }
  const programId = new web3.PublicKey(MPL_CORE_PROGRAM_ID);
  const systemProgramId = new web3.PublicKey(SYSTEM_PROGRAM_ID);
  const data = encodeMplCoreCreateV1Data({ name, uri, soulbound });

  const keys = [
    { pubkey: assetPubkey, isSigner: true, isWritable: true },
    {
      pubkey: collectionPubkey || programId,
      isSigner: false,
      isWritable: Boolean(collectionPubkey),
    },
    {
      pubkey: authorityPubkey || programId,
      isSigner: Boolean(authorityPubkey),
      isWritable: false,
    },
    { pubkey: payerPubkey, isSigner: true, isWritable: true },
    { pubkey: ownerPubkey || payerPubkey, isSigner: false, isWritable: false },
    {
      pubkey: updateAuthorityPubkey || programId,
      isSigner: false,
      isWritable: false,
    },
    { pubkey: systemProgramId, isSigner: false, isWritable: false },
    { pubkey: programId, isSigner: false, isWritable: false }, // logWrapper
  ];

  return new web3.TransactionInstruction({
    programId,
    keys,
    data,
  });
}

/**
 * Build a `@solana/web3.js` TransactionInstruction for `mpl-core` `createCollectionV1`.
 */
export function buildMplCoreCreateCollectionV1Instruction({
  collectionPubkey,
  payerPubkey,
  updateAuthorityPubkey = null,
  name,
  uri,
  web3,
}) {
  if (!web3 || !web3.PublicKey || !web3.TransactionInstruction) {
    throw new Error("Solana Web3.js library not loaded.");
  }
  const programId = new web3.PublicKey(MPL_CORE_PROGRAM_ID);
  const systemProgramId = new web3.PublicKey(SYSTEM_PROGRAM_ID);
  const data = encodeMplCoreCreateCollectionV1Data({ name, uri });

  const keys = [
    { pubkey: collectionPubkey, isSigner: true, isWritable: true },
    {
      pubkey: updateAuthorityPubkey || programId,
      isSigner: false,
      isWritable: false,
    },
    { pubkey: payerPubkey, isSigner: true, isWritable: true },
    { pubkey: systemProgramId, isSigner: false, isWritable: false },
  ];

  return new web3.TransactionInstruction({
    programId,
    keys,
    data,
  });
}

function _getSolanaProvider() {
  if (typeof window === "undefined") return null;
  if (window.phantom && window.phantom.solana && window.phantom.solana.isPhantom) return window.phantom.solana;
  if (window.solana && window.solana.isPhantom) return window.solana;
  if (window.solflare && window.solflare.isSolflare) return window.solflare;
  if (window.backpack && window.backpack.isBackpack) return window.backpack;
  if (window.solana) return window.solana;
  return null;
}

function _resolveMetaplexUri(metadataUri) {
  const raw = String(metadataUri || "").trim();
  const isAllowedPath = (path) =>
    path.startsWith("/api/metaplex/") || path.startsWith("/api/pay-pass/");
  if (isAllowedPath(raw)) {
    return {
      fetchUrl: raw,
      canonicalUri: `${PUBLIC_METAPLEX_BASE}${raw}`,
    };
  }
  if (
    raw.startsWith(`${PUBLIC_METAPLEX_BASE}/api/metaplex/`) ||
    raw.startsWith(`${PUBLIC_METAPLEX_BASE}/api/pay-pass/`)
  ) {
    const u = new URL(raw);
    const sameOrigin = typeof window !== "undefined" && window.location?.origin;
    return {
      fetchUrl: sameOrigin ? `${window.location.origin}${u.pathname}` : raw,
      canonicalUri: `${PUBLIC_METAPLEX_BASE}${u.pathname}`,
    };
  }
  throw new Error(
    "Invalid metadata URI: expected /api/metaplex/... or /api/pay-pass/..."
  );
}

async function _fetchLatestBlockhash(connection) {
  if (typeof window !== "undefined") {
    try {
      const sameOriginUrl = `${window.location.origin}/api/rpc/blockhash`;
      const res = await fetch(sameOriginUrl, {
        headers: { Accept: "application/json" },
        cache: "no-store",
      });
      if (res.ok) {
        const data = await res.json();
        if (data && data.blockhash) {
          return {
            blockhash: data.blockhash,
            lastValidBlockHeight: data.lastValidBlockHeight || undefined,
          };
        }
      }
    } catch (_) {
      // Fallback to direct RPC connection below
    }
  }
  return connection.getLatestBlockhash("confirmed");
}

async function _signAndSendWithWallet({ provider, connection, tx, partialSigner }) {
  const { blockhash, lastValidBlockHeight } = await _fetchLatestBlockhash(connection);
  tx.recentBlockhash = blockhash;
  if (lastValidBlockHeight !== undefined) {
    tx.lastValidBlockHeight = lastValidBlockHeight;
  }
  // Phantom: with extra signers, the wallet must sign first.
  if (partialSigner && typeof provider.signTransaction === "function") {
    const signedTx = await provider.signTransaction(tx);
    signedTx.partialSign(partialSigner);
    return connection.sendRawTransaction(signedTx.serialize());
  }
  if (partialSigner) {
    tx.partialSign(partialSigner);
  }

  if (typeof provider.signAndSendTransaction === "function") {
    const sent = await provider.signAndSendTransaction(tx);
    return typeof sent === "string" ? sent : sent?.signature || "";
  }
  if (typeof provider.signTransaction === "function") {
    const signedTx = await provider.signTransaction(tx);
    return connection.sendRawTransaction(signedTx.serialize());
  }
  throw new Error("Your wallet does not support signing Solana transactions.");
}

/**
 * Connect user's Phantom/Solflare/Backpack wallet, fetch & validate USDC-anchored
 * Conway metadata, build `createV1` (Soulbound by default), and send on Solana Mainnet.
 */
export async function mintConwayMetaplexCoreAsset({
  metadataUri,
  soulbound = true,
  collectionPubkey = null,
  ownerPubkey = null,
  rpcUrl = "https://solana-rpc.publicnode.com",
} = {}) {
  const { fetchUrl, canonicalUri } = _resolveMetaplexUri(metadataUri);

  const web3 = typeof window !== "undefined" ? window.solanaWeb3 : null;
  if (!web3 || !web3.Connection || !web3.Keypair || !web3.Transaction) {
    throw new Error("Solana Web3.js SDK is still loading. Try again in 2 seconds.");
  }

  const provider = _getSolanaProvider();
  if (!provider || typeof provider.connect !== "function") {
    throw new Error("No Solana wallet detected. Install or open Phantom / Solflare.");
  }

  const res = await fetch(fetchUrl, { headers: { Accept: "application/json" }, cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Metaplex metadata unavailable (HTTP ${res.status}). Check that the asset is ACTIVE.`);
  }
  const metadata = await res.json();
  if (metadata?.settlement_currency !== "USDC" || metadata?.settlement_mint !== SOLANA_USDC_MINT) {
    throw new Error("Metadata rejected: invalid USDC settlement anchor.");
  }

  const connResp = await provider.connect({ onlyIfTrusted: false });
  const payerStr = connResp?.publicKey?.toString?.() || provider.publicKey?.toString?.();
  if (!payerStr) {
    throw new Error("Solana wallet connection did not return a publicKey.");
  }

  const payerPubkey = new web3.PublicKey(payerStr);
  const assetKeypair = web3.Keypair.generate();
  const collectionPk = collectionPubkey ? new web3.PublicKey(collectionPubkey) : null;
  const ownerPk = ownerPubkey ? new web3.PublicKey(ownerPubkey) : payerPubkey;
  const authorityPk = collectionPk ? payerPubkey : null;
  const ix = buildMplCoreCreateV1Instruction({
    assetPubkey: assetKeypair.publicKey,
    payerPubkey,
    ownerPubkey: ownerPk,
    collectionPubkey: collectionPk,
    authorityPubkey: authorityPk,
    name: String(metadata.name).slice(0, 32),
    uri: canonicalUri,
    soulbound: Boolean(soulbound),
    web3,
  });

  const connection = new web3.Connection(rpcUrl, "confirmed");
  const tx = new web3.Transaction();
  tx.feePayer = payerPubkey;
  tx.add(ix);

  const signature = await _signAndSendWithWallet({
    provider,
    connection,
    tx,
    partialSigner: assetKeypair,
  });

  const assetAddress = assetKeypair.publicKey.toBase58();
  return {
    signature,
    assetAddress,
    uri: canonicalUri,
    soulbound: Boolean(soulbound),
    solscanUrl: `https://solscan.io/tx/${signature}`,
    metaplexExplorerUrl: `https://core.metaplex.com/explorer/${assetAddress}`,
  };
}

/**
 * Connect the Creator wallet (`7hZL5Beh...`), validate `/api/metaplex/collection.json`
 * (or `/api/metaplex/collections/{collectionKey}.json`), and create the official
 * Collection via `createCollectionV1`.
 */
export async function mintConwayMasterCollection({
  collectionKey = "",
  metadataPathOverride = "",
  updateAuthorityPubkey = null,
  rpcUrl = "https://solana-rpc.publicnode.com",
} = {}) {
  const cleanOverride = String(metadataPathOverride || "").trim();
  const cleanKey = String(collectionKey || "").trim().toLowerCase();
  const targetPath = cleanOverride
    ? cleanOverride
    : cleanKey
    ? `/api/metaplex/collections/${encodeURIComponent(cleanKey)}.json`
    : "/api/metaplex/collection.json";
  const { fetchUrl, canonicalUri } = _resolveMetaplexUri(targetPath);

  const web3 = typeof window !== "undefined" ? window.solanaWeb3 : null;
  if (!web3 || !web3.Connection || !web3.Keypair || !web3.Transaction) {
    throw new Error("Solana Web3.js SDK is still loading. Try again in 2 seconds.");
  }

  const provider = _getSolanaProvider();
  if (!provider || typeof provider.connect !== "function") {
    throw new Error("No Solana wallet detected. Install or open Phantom / Solflare.");
  }

  const res = await fetch(fetchUrl, { headers: { Accept: "application/json" }, cache: "no-store" });
  if (!res.ok) {
    throw new Error(`Collection metadata unavailable (HTTP ${res.status}).`);
  }
  const metadata = await res.json();
  if (metadata?.settlement_currency !== "USDC" || metadata?.settlement_mint !== SOLANA_USDC_MINT) {
    throw new Error("Collection metadata rejected: invalid USDC settlement anchor.");
  }

  const connResp = await provider.connect({ onlyIfTrusted: false });
  const payerStr = connResp?.publicKey?.toString?.() || provider.publicKey?.toString?.();
  if (!payerStr) {
    throw new Error("Solana wallet connection did not return a publicKey.");
  }

  const payerPubkey = new web3.PublicKey(payerStr);
  const collectionKeypair = web3.Keypair.generate();
  const updateAuthPk = updateAuthorityPubkey ? new web3.PublicKey(updateAuthorityPubkey) : null;
  const ix = buildMplCoreCreateCollectionV1Instruction({
    collectionPubkey: collectionKeypair.publicKey,
    payerPubkey,
    updateAuthorityPubkey: updateAuthPk,
    name: String(metadata.name).slice(0, 32),
    uri: canonicalUri,
    web3,
  });

  const connection = new web3.Connection(rpcUrl, "confirmed");
  const tx = new web3.Transaction();
  tx.feePayer = payerPubkey;
  tx.add(ix);

  const signature = await _signAndSendWithWallet({
    provider,
    connection,
    tx,
    partialSigner: collectionKeypair,
  });

  const collectionAddress = collectionKeypair.publicKey.toBase58();
  return {
    signature,
    collectionAddress,
    uri: canonicalUri,
    solscanUrl: `https://solscan.io/tx/${signature}`,
    metaplexExplorerUrl: `https://core.metaplex.com/explorer/collection/${collectionAddress}`,
  };
}

