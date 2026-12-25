/**
 * solana_8004/register_8004_conway.ts
 * =====================================
 * Script completo para registrar o Conway-01 no padrão 8004 on-chain.
 *
 * DOCUMENTAÇÃO UTILIZADA:
 *   https://github.com/QuantuLabs/8004-solana-ts/blob/main/docs/QUICKSTART.md
 *   https://github.com/QuantuLabs/8004-solana-ts/blob/main/docs/OASF.md
 *   https://github.com/QuantuLabs/8004-solana-ts/blob/main/docs/METHODS.md
 *
 * COMO USAR:
 *   # Devnet (seguro para testar):
 *   SOLANA_CLUSTER=devnet SOLANA_PRIVATE_KEY='[1,2,...,64]' npx tsx register_8004_conway.ts
 *
 *   # Mainnet (FUNDOS REAIS — só quando tiver testado em devnet):
 *   SOLANA_CLUSTER=mainnet-beta SOLANA_PRIVATE_KEY='[1,2,...,64]' npx tsx register_8004_conway.ts
 *
 * REQUISITOS:
 *   - SOLANA_PRIVATE_KEY: JSON array da chave privada (ex: [1,2,...,64])
 *   - SOLANA_CLUSTER: 'devnet' ou 'mainnet-beta' (padrão: devnet)
 *   - ~0.05 SOL na carteira para rent + fees (devnet: use faucet)
 *   - PINATA_JWT (opcional): para upload IPFS automático via Pinata
 *
 * FAUCET DEVNET: https://faucet.solana.com
 */

import {
  SolanaSDK,
  IPFSClient,
  buildRegistrationFileJson,
  ServiceType,
} from '8004-solana';
import { Keypair } from '@solana/web3.js';
import * as fs from 'fs';
import * as path from 'path';

// =============================================================================
// CONFIGURAÇÃO OFICIAL DO CONWAY
// =============================================================================
const CONWAY = {
  TOKEN_MINT:    "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
  SIGNER_PUBKEY: "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
  STOREFRONT:    "https://conwayagent.net",
  MCP:           "https://conwayagent.net/mcp",
  A2A:           "https://conwayagent.net/api/v2",
  IMAGE:         "https://conwayagent.net/static/conway_agent_attractor.svg",
};

// =============================================================================
// HELPERS
// =============================================================================
function die(msg: string): never {
  console.error("\n❌ ERRO:", msg);
  process.exit(1);
}

function loadSigner(): Keypair {
  const raw = process.env.SOLANA_PRIVATE_KEY;
  if (!raw) die("SOLANA_PRIVATE_KEY não definida.\nExemplo: SOLANA_PRIVATE_KEY='[1,2,...,64]' npx tsx register_8004_conway.ts");
  try {
    return Keypair.fromSecretKey(Uint8Array.from(JSON.parse(raw)));
  } catch {
    die("SOLANA_PRIVATE_KEY inválida. Deve ser um JSON array: [1,2,...,64]");
  }
}

// =============================================================================
// MAIN
// =============================================================================
async function main() {
  const cluster = (process.env.SOLANA_CLUSTER || 'devnet') as 'devnet' | 'mainnet-beta';
  const isMainnet = cluster === 'mainnet-beta';

  console.log("\n==================================================================");
  console.log("  🚀 REGISTRO 8004 DO CONWAY-01 NA SOLANA");
  console.log("==================================================================");
  console.log(`  Rede:      ${cluster}${isMainnet ? ' ⚠️  MAINNET — FUNDOS REAIS' : ' ✅ (DEVNET — SEGURO)'}`);
  console.log(`  Token:     ${CONWAY.TOKEN_MINT}`);
  console.log(`  Storefront: ${CONWAY.STOREFRONT}`);
  console.log("==================================================================\n");

  if (isMainnet) {
    console.log("⚠️  MAINNET ATIVO — Esta operação usa SOL real.");
    console.log("   Pressione Ctrl+C dentro de 5s para cancelar...\n");
    await new Promise(r => setTimeout(r, 5000));
  }

  // 1. Load wallet
  const signer = loadSigner();
  console.log(`🔑 Carteira: ${signer.publicKey.toBase58()}`);

  // 2. Setup IPFS client
  const pinataJwt = process.env.PINATA_JWT;
  const ipfs = pinataJwt
    ? new IPFSClient({ pinataEnabled: true, pinataJwt })
    : new IPFSClient({ url: 'https://ipfs.io' });

  // 3. Setup SDK
  const sdk = new SolanaSDK({
    cluster,
    signer,
    ipfsClient: ipfs,
  });

  // ==========================================================================
  // PASSO 1: Criar Collection (Conway Sovereign Agents)
  // ==========================================================================
  console.log("\n📦 PASSO 1: Criando Collection Metadata...");
  const collectionInput = {
    name:         "Conway Sovereign Agents",
    symbol:       "CONWAY",
    description:
      "Autonomous Sovereign AI Agent Network on Solana. " +
      "NIST FIPS 204 ML-DSA-65 post-quantum passports, " +
      "x402 virtual cards (AAC-402), and on-chain buyback flywheel.",
    image:        CONWAY.IMAGE,
    banner_image: "https://conwayagent.net/static/token_image.png",
    socials: {
      website:     CONWAY.STOREFRONT,
      x:           "https://x.com/Conway_IA",
      dexscreener: "https://dexscreener.com/solana/2jujj7afwn6n8lly8rldl6z8fxzxgwtxodxeufvn2dj6",
      pumpfun:     `https://pump.fun/coin/${CONWAY.TOKEN_MINT}`,
    },
  };

  let collectionPointer: string | undefined;
  try {
    const collection = await sdk.createCollection(collectionInput);
    collectionPointer = collection.pointer;
    console.log(`  ✅ Collection criada!`);
    console.log(`     CID:      ${collection.cid ?? 'local'}`);
    console.log(`     URI:      ${collection.uri}`);
    console.log(`     Pointer:  ${collection.pointer}`);
  } catch (err: any) {
    console.warn(`  ⚠️  Falha ao criar collection on-chain: ${err.message}`);
    console.warn("     Continuando sem pointer da collection...");
  }

  // ==========================================================================
  // PASSO 2: Construir Metadados do Agente (OASF Validated)
  // ==========================================================================
  console.log("\n📋 PASSO 2: Construindo Agent Metadata (OASF validado)...");
  const agentMetadata = buildRegistrationFileJson({
    name: "Conway-01",
    description:
      "Conway-01: autonomous, self-sustaining AI agent on Solana. " +
      "NIST FIPS 204 sovereign passport, x402 virtual cards (AAC-402), " +
      "and on-chain auto-buyback flywheel for $Conway-Sol.",
    image: CONWAY.IMAGE,

    // ── Serviços (sem ServiceType.WEB — não existe no SDK) ─────────────────
    services: [
      { type: ServiceType.MCP,    value: CONWAY.MCP },
      { type: ServiceType.A2A,    value: CONWAY.A2A },
      { type: ServiceType.OASF,   value: CONWAY.STOREFRONT },
      { type: ServiceType.WALLET, value: CONWAY.SIGNER_PUBKEY },
    ],

    // ── Skills OASF (slugs canônicos do docs/OASF.md) ───────────────────────
    skills: [
      "natural_language_processing/natural_language_generation/text_completion",
      "natural_language_processing/natural_language_generation/dialogue_generation",
      "natural_language_processing/natural_language_generation/summarization",
      "analytical_skills/coding_skills/coding_skills",
      "analytical_skills/coding_skills/code_optimization",
      "agent_orchestration/agent_orchestration",
      "agent_orchestration/agent_coordination",
      "advanced_reasoning_planning/strategic_planning",
    ],

    // ── Domínios OASF ────────────────────────────────────────────────────────
    domains: [
      "technology/blockchain/blockchain",
      "technology/blockchain/cryptocurrency",
      "technology/blockchain/defi",
      "technology/blockchain/smart_contracts",
      "technology/security/cybersecurity",
      "technology/security/identity_management",
      "technology/software_engineering/software_engineering",
    ],
  });

  console.log("  ✅ Metadata OASF válida!");

  // ==========================================================================
  // PASSO 3: Upload do JSON para IPFS (ou URL pública)
  // ==========================================================================
  console.log("\n☁️  PASSO 3: Upload metadata para IPFS...");
  let metadataUri: string;
  try {
    const cid = await ipfs.addJson(agentMetadata);
    metadataUri = `ipfs://${cid}`;
    console.log(`  ✅ Upload IPFS OK: ${metadataUri}`);
  } catch {
    // Fallback: usa URL estática da storefront
    metadataUri = `${CONWAY.STOREFRONT}/api/v2/agent-metadata`;
    console.warn(`  ⚠️  IPFS falhou. Usando URI fallback: ${metadataUri}`);
    console.warn("     Para IPFS automático, defina PINATA_JWT=seu_token");
  }

  // ==========================================================================
  // PASSO 4: Registrar Agente on-chain (Metaplex Core NFT + 8004 Program)
  // ==========================================================================
  console.log("\n⛓️  PASSO 4: Registrando Conway-01 on-chain...");
  const registerOptions: Record<string, any> = { atomEnabled: true };
  if (collectionPointer) registerOptions.collectionPointer = collectionPointer;

  const result = await sdk.registerAgent(metadataUri, registerOptions);
  const assetAddress = result.asset.toBase58();

  console.log(`  ✅ Conway-01 registrado com sucesso!`);
  console.log(`     Asset:  ${assetAddress}`);

  // ==========================================================================
  // PASSO 5: Definir Metadados On-Chain (token mint + operational wallet)
  // ==========================================================================
  console.log("\n🏷️  PASSO 5: Definindo metadados on-chain...");
  await sdk.setMetadata(result.asset, 'token',   CONWAY.TOKEN_MINT,    true);
  await sdk.setMetadata(result.asset, 'protocol', 'AAC-402',           true);
  await sdk.setMetadata(result.asset, 'flywheel', 'auto-buyback',      true);
  console.log("  ✅ Metadados on-chain definidos!");

  // ==========================================================================
  // PASSO 6: Definir Carteira Operacional (para assinatura autônoma)
  // ==========================================================================
  console.log("\n🔑 PASSO 6: Configurando carteira operacional...");
  const opKeypair = Keypair.fromSecretKey(signer.secretKey); // usa mesma chave como op wallet
  await sdk.setAgentWallet(result.asset, opKeypair);
  console.log(`  ✅ Carteira operacional configurada: ${opKeypair.publicKey.toBase58()}`);

  // ==========================================================================
  // SALVAR RESULTADO
  // ==========================================================================
  const resultData = {
    registered_at:     new Date().toISOString(),
    cluster,
    asset_address:     assetAddress,
    metadata_uri:      metadataUri,
    collection_pointer: collectionPointer ?? null,
    token_mint:        CONWAY.TOKEN_MINT,
    operational_wallet: CONWAY.SIGNER_PUBKEY,
    atom_enabled:      true,
    explorer_8004:     `https://8004scan.io`,
    explorer_x402:     `https://www.x402scan.com/server/7b35925e-efa2-49a9-a9fd-b7e7a5ebcce8`,
    solscan:           `https://solscan.io/token/${assetAddress}`,
  };

  const resultFile = path.resolve(".", "conway_8004_registration_result.json");
  fs.writeFileSync(resultFile, JSON.stringify(resultData, null, 2));

  // ==========================================================================
  // RELATÓRIO FINAL
  // ==========================================================================
  console.log("\n==================================================================");
  console.log("  🎉 CONWAY-01 REGISTRADO NO PADRÃO 8004 DA SOLANA!");
  console.log("==================================================================");
  console.log(`  Asset:      ${assetAddress}`);
  console.log(`  Rede:       ${cluster}`);
  console.log(`  URI:        ${metadataUri}`);
  console.log(`  Token:      ${CONWAY.TOKEN_MINT}`);
  console.log(`  ATOM:       ✅ ativo (reputação on-chain habilitada)`);
  console.log(`  Explorer:   https://8004scan.io`);
  console.log(`  x402scan:   https://www.x402scan.com/server/7b35925e-efa2-49a9-a9fd-b7e7a5ebcce8`);
  console.log(`  Solscan:    https://solscan.io/account/${assetAddress}`);
  console.log(`  Resultado:  conway_8004_registration_result.json`);
  console.log("==================================================================\n");
}

main().catch(err => {
  console.error("\n❌ FALHA NO REGISTRO:", err.message ?? err);
  process.exit(1);
});
