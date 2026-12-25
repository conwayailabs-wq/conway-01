/**
 * solana_8004/generate_metadata.ts
 * ================================
 * Gera os arquivos de metadados 8004 oficiais para o Conway-01.
 * Compatível com o padrão OASF, Metaplex Core e ATOM Reputation Engine.
 * 
 * Baseado em: https://github.com/QuantuLabs/8004-solana-ts/blob/main/docs/QUICKSTART.md
 * 
 * Para rodar: npx tsx generate_metadata.ts
 */
import * as fs from 'fs';
import * as path from 'path';
import { buildRegistrationFileJson, ServiceType } from '8004-solana';

// =============================================================================
// CONFIGURAÇÃO OFICIAL DO CONWAY
// =============================================================================
const CONWAY = {
  TOKEN_MINT:        "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
  SIGNER_PUBKEY:     "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
  STOREFRONT:        "https://conwayagent.net",
  MCP_ENDPOINT:      "https://conwayagent.net/mcp",
  A2A_ENDPOINT:      "https://conwayagent.net/api/v2",
  TWITTER:           "https://x.com/Conway_IA",
  DEXSCREENER:       "https://dexscreener.com/solana/2jujj7afwn6n8lly8rldl6z8fxzxgwtxodxeufvn2dj6",
  PUMPFUN:           "https://pump.fun/coin/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
  SOLSCAN:           "https://solscan.io/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
};

// =============================================================================
// 1. COLLECTION METADATA (Metaplex Core Collection — Conway Sovereign Agents)
// =============================================================================
const collectionMetadata = {
  name: "Conway Sovereign Agents",
  symbol: "CONWAY",
  description:
    "Autonomous Sovereign AI Agent Network on Solana. " +
    "Powered by NIST FIPS 204 ML-DSA-65 post-quantum passports, " +
    "x402 virtual cards (AAC-402 protocol), and autonomous " +
    "on-chain liquidity buyback flywheel.",
  image: "https://conwayagent.net/static/token_image.png",
  banner_image: "https://conwayagent.net/static/token_image.png",
  socials: {
    website:     CONWAY.STOREFRONT,
    x:           CONWAY.TWITTER,
    dexscreener: CONWAY.DEXSCREENER,
    pumpfun:     CONWAY.PUMPFUN,
    solscan:     CONWAY.SOLSCAN,
  },
  properties: {
    category:          "ai_agent_network",
    standard:          "8004-solana",
    token_mint:        CONWAY.TOKEN_MINT,
    passport_standard: "NIST-FIPS-204-ML-DSA-65",
    card_protocol:     "AAC-402",
  },
};

// =============================================================================
// 2. AGENT REGISTRATION FILE (OASF Taxonomy — exact canonical slugs required)
// Docs: https://github.com/QuantuLabs/8004-solana-ts/blob/main/docs/OASF.md
// Valid ServiceType values: MCP | A2A | ENS | SNS | DID | WALLET | OASF
// =============================================================================
const agentRegistrationMetadata = buildRegistrationFileJson({
  name: "Conway-01",
  description:
    "Conway-01 is an autonomous, self-sustaining AI agent on Solana " +
    "with NIST FIPS 204 sovereign passport, x402 virtual card payments (AAC-402), " +
    "and an on-chain auto-buyback flywheel for $Conway-Sol token.",
  image: "https://conwayagent.net/static/token_image.png",

  // ── x402 Native Payment Support ──────────────────────────────────────────
  x402Support: true,
  active: true,

  // ── Services ──────────────────────────────────────────────────────────────
  // Only valid: MCP, A2A, ENS, SNS, DID, WALLET, OASF (no WEB type)
  services: [
    { type: ServiceType.MCP,    value: CONWAY.MCP_ENDPOINT },
    { type: ServiceType.A2A,    value: CONWAY.A2A_ENDPOINT },
    { type: ServiceType.OASF,   value: CONWAY.STOREFRONT  },
    { type: ServiceType.WALLET, value: CONWAY.SIGNER_PUBKEY },
  ],

  // ── Skills (OASF canonical slugs from docs/OASF.md, 136 total) ───────────
  skills: [
    // NLP: text generation & dialogue
    "natural_language_processing/natural_language_generation/text_completion",
    "natural_language_processing/natural_language_generation/dialogue_generation",
    "natural_language_processing/natural_language_generation/summarization",
    // Analytical: coding & optimization
    "analytical_skills/coding_skills/coding_skills",
    "analytical_skills/coding_skills/code_optimization",
    // Agent orchestration
    "agent_orchestration/agent_orchestration",
    "agent_orchestration/agent_coordination",
    // Reasoning & planning
    "advanced_reasoning_planning/strategic_planning",
  ],

  // ── Domains (OASF canonical slugs) ──────────────────────────────────────
  domains: [
    "technology/blockchain/blockchain",
    "technology/blockchain/cryptocurrency",
    "technology/blockchain/defi",
    "technology/blockchain/smart_contracts",
    "technology/security/cybersecurity",
    "technology/security/identity_management",
    "technology/software_engineering/software_engineering",
  ],

  // ── Custom metadata (on-chain via setMetadata) ───────────────────────────
  metadata: {
    token_mint:       CONWAY.TOKEN_MINT,
    operational_wallet: CONWAY.SIGNER_PUBKEY,
    card_protocol:    "AAC-402",
    passport_engine:  "QuantumAgentPassportEngine-v1.0.0",
    flywheel:         "auto-buyback-enabled",
    atom_enabled:     "true",
    x402_support:     "true",
    x402_server_id:   "7b35925e-efa2-49a9-a9fd-b7e7a5ebcce8",
  },
});

// =============================================================================
// 3. REGISTRATION SCRIPT — next step (requires a Solana private key)
// =============================================================================
const registrationGuide = {
  _guide: "COMO REGISTRAR O CONWAY-01 ON-CHAIN (devnet → mainnet)",
  steps: {
    "1_devnet_setup": {
      description: "Configure a carteira em devnet para testar antes do mainnet",
      env: {
        SOLANA_CLUSTER: "devnet",
        SOLANA_RPC_URL: "https://api.devnet.solana.com",
        SOLANA_PRIVATE_KEY: "[SUBSTITUA_PELA_CHAVE_PRIVADA_ARRAY_JSON]",
        PINATA_JWT: "[OPCIONAL_PARA_UPLOAD_IPFS_AUTOMATICO]",
      },
      command: "npx tsx register_8004_conway.ts",
    },
    "2_mainnet_checklist": {
      description: "Antes do mainnet, verifique:",
      checks: [
        "✅ Carteira tem SOL suficiente (~0.01-0.05 SOL para rent + fees)",
        "✅ Imagem e metadados publicados no IPFS ou URL pública",
        "✅ Testes em devnet passaram",
        "✅ SOLANA_PRIVATE_KEY definida como variável de ambiente (nunca em código)",
      ],
    },
    "3_registration_command": {
      collection: "npx tsx register_8004_conway.ts --step collection",
      agent: "npx tsx register_8004_conway.ts --step agent",
      full: "npx tsx register_8004_conway.ts --step all",
    },
    "4_verify": {
      explorer_8004: "https://8004scan.io",
      explorer_x402: "https://www.x402scan.com/server/7b35925e-efa2-49a9-a9fd-b7e7a5ebcce8",
      explorer_solana: "https://solscan.io/token/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump",
      description: "Aguarde ~2 minutos após o registro e busque pela pubkey ou nome 'Conway-01'",
    },
  },
};

// =============================================================================
// SALVAR ARQUIVOS
// =============================================================================
const outDir = path.resolve(".");
const collectionFile = path.join(outDir, "conway_collection_metadata.json");
const agentFile = path.join(outDir, "conway_agent_metadata.json");
const guideFile = path.join(outDir, "conway_registration_guide.json");

fs.writeFileSync(collectionFile, JSON.stringify(collectionMetadata, null, 2));
fs.writeFileSync(agentFile, JSON.stringify(agentRegistrationMetadata, null, 2));
fs.writeFileSync(guideFile, JSON.stringify(registrationGuide, null, 2));

console.log("");
console.log("==================================================================");
console.log("  ✅ METADATA 8004 GERADA COM SUCESSO PARA CONWAY-01");
console.log("==================================================================");
console.log("");
console.log("📁 Arquivos gerados:");
console.log("   Collection:  conway_collection_metadata.json");
console.log("   Agent:       conway_agent_metadata.json");
console.log("   Guia:        conway_registration_guide.json");
console.log("");
console.log("🔑 Dados de identidade:");
console.log("   Nome:       Conway-01");
console.log("   Token:      " + CONWAY.TOKEN_MINT);
console.log("   Carteira:   " + CONWAY.SIGNER_PUBKEY);
console.log("");
console.log("🌐 Serviços declarados:");
console.log("   MCP:     " + CONWAY.MCP_ENDPOINT);
console.log("   A2A:     " + CONWAY.A2A_ENDPOINT);
console.log("   OASF:    " + CONWAY.STOREFRONT);
console.log("   WALLET:  " + CONWAY.SIGNER_PUBKEY);
console.log("");
console.log("🎓 Skills OASF (8 declaradas):");
console.log("   - NLP: text_completion, dialogue_generation, summarization");
console.log("   - Code: coding_skills, code_optimization");
console.log("   - Agent: agent_orchestration, agent_coordination");
console.log("   - Reasoning: strategic_planning");
console.log("");
console.log("🌍 Domínios (7 declarados):");
console.log("   - Blockchain, DeFi, Smart Contracts");
console.log("   - Cybersecurity, Identity Management");
console.log("   - Software Engineering");
console.log("");
console.log("⚡ PRÓXIMO PASSO: Registrar on-chain");
console.log("   Para devnet:  npx tsx register_8004_conway.ts");
console.log("   Explorer 8004: https://8004scan.io");
console.log("   Explorer x402: https://www.x402scan.com/server/7b35925e-efa2-49a9-a9fd-b7e7a5ebcce8");
console.log("==================================================================");
