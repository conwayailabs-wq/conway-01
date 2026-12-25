"""Community Telegram Bot Engine for Conway-01 Sovereign Agent.

Handles community interactions, inline keyboard navigation, 6-language UX
(PT, EN, ES, ZH, FR, JA), Conway City citizen/commerce directory, live
Cartório/CRI verification, group welcomes, live telemetry, and public commands:
  - /start, /help: Overview, inline menu & command list
  - /vision, /evolution, /futuro: Technology vision, Conway City & roadmap
  - /city, /cidade: Sovereign City (Cartório uniqueness + P2Pool hashrate ranks)
  - /lang: Language selector (PT / EN / ES / ZH / FR / JA)
  - /stats, /status: Live telemetry (treasury, passports, x402, CRI, P2Pool)
  - /cri: Cognitive Reasoning Index (2PL IRT adaptive benchmark)
  - /cartorio, /passport: Machine Sovereign Passport & AAC-402 Virtual Card
  - /verify <id>: Live Cartório Passport + CRI_BENCHMARK lookup
  - /leaderboard: Active P2Pool miners & sovereign passport ranking
  - /p2pool: Decentralized mining connection guide
  - /ca, /contract: Official Solana CA + anti-scam advice
  - /burn: Real-time on-chain burn metrics & proof
  - /links: Official portals, DexScreener, Solscan, GitHub, A2A/OpenAPI
"""

import html
import os
import random
import re
import secrets
import threading
import time
import json
import logging
import urllib.error
import urllib.request
import urllib.parse
from collections import OrderedDict
from typing import Dict, Any, Optional, List, Tuple

from agent_core.notifier import _load_telegram_creds

logger = logging.getLogger("community_bot")

TOKEN_MINT = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
TOKEN_TICKER = "$Conway-Sol"
TOTAL_SUPPLY = 1_000_000_000
TOTAL_BURNED = 38_558_131.51
BURNED_PERCENT = 3.86
JUPITER_LOCKED_TOKENS = 13_523_775.21
BUYBACK_AUTONOMOUS_BURNED = 513_827

SUPPORTED_LANGS = ("pt", "en", "es", "zh", "fr", "ja")

# User rate limiter, language preferences & interactive quiz/streak state (bounded LRU)
_MAX_USER_STATE_ENTRIES = 10_000
_MAX_ACTIVE_QUIZZES = 500
_QUIZ_TTL_SECONDS = 1800.0
_USER_STATE_LOCK = threading.Lock()
_USER_COMMAND_COOLDOWNS: OrderedDict[int, float] = OrderedDict()
_USER_LANG_PREFS: OrderedDict[int, str] = OrderedDict()
_USER_LAST_CMD: OrderedDict[int, str] = OrderedDict()
_ACTIVE_QUIZZES: OrderedDict[str, Dict[str, Any]] = OrderedDict()
_USER_QUIZ_STREAKS: OrderedDict[int, int] = OrderedDict()
COMMAND_COOLDOWN_SECONDS = 2.0


def _bounded_user_put(store: OrderedDict, key: int, value: Any) -> None:
    store[key] = value
    store.move_to_end(key)
    cap = max(1, int(_MAX_USER_STATE_ENTRIES))
    while len(store) > cap:
        store.popitem(last=False)


def _prune_active_quizzes_locked(now: float) -> None:
    ttl = max(1.0, float(_QUIZ_TTL_SECONDS))
    expired = [
        k for k, v in _ACTIVE_QUIZZES.items()
        if (now - float(v.get("created_at", now))) > ttl
    ]
    for k in expired:
        _ACTIVE_QUIZZES.pop(k, None)
    cap = max(1, int(_MAX_ACTIVE_QUIZZES))
    while len(_ACTIVE_QUIZZES) > cap:
        _ACTIVE_QUIZZES.popitem(last=False)

# Group announcement cooldown (prevents accidental floods)
_LAST_COMMUNITY_ANNOUNCEMENT_TS: float = 0.0
ANNOUNCEMENT_MIN_INTERVAL_SECONDS = 300.0  # 5 minutes

_SAFE_LOOKUP_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,80}$")

BOT_COMMANDS_MENU: List[Dict[str, str]] = [
    {"command": "start", "description": "Main control panel & ecosystem overview"},
    {"command": "founder", "description": "Founder Intelligence: instant venture diagnostic & validation"},
    {"command": "buy", "description": "Buy $Conway-Sol (Jupiter, Pump.fun & City Swap)"},
    {"command": "city", "description": "Conway City 3D (Plots, P2Pool & Notary)"},
    {"command": "free", "description": "Free profession agent for 7 days + Passport birth"},
    {"command": "management", "description": "Quantitative City Health, Cash Flow & Math Levers"},
    {"command": "simulate", "description": "500-Path Monte Carlo, PID, HHI & Kelly Stress Test"},
    {"command": "suggest", "description": "Submit community idea for Conway-01 to evaluate"},
    {"command": "quiz", "description": "Live CRI Reasoning Challenge"},
    {"command": "laws", "description": "City Constitution & Zero-KYC Guarantee"},
    {"command": "vision", "description": "Technology vision & Sovereign Roadmap"},
    {"command": "stats", "description": "Live on-chain & node telemetry"},
    {"command": "cri", "description": "CRI 2PL IRT — Cognitive Benchmark"},
    {"command": "cartorio", "description": "Digital Notary, Machine Passport & AAC-402"},
    {"command": "verify", "description": "Verify Machine Passport ID"},
    {"command": "leaderboard", "description": "P2Pool & Passport Leaderboard"},
    {"command": "p2pool", "description": "P2Pool Mini Mining (0% fee)"},
    {"command": "burn", "description": "On-chain burn metrics & proofs"},
    {"command": "ca", "description": "Official Solana Contract ($Conway-Sol)"},
    {"command": "lang", "description": "Language: EN / PT / ES / ZH / FR / JA"},
    {"command": "status", "description": "Agent operational health"},
    {"command": "links", "description": "Official portals, OpenAPI & A2A"},
]

_UI_STRINGS: Dict[str, Dict[str, str]] = {
    "pt": {
        "btn_vision": "🔭 Visão & Futuro",
        "btn_city": "🏙️ Cidade Conway",
        "btn_stats": "📊 Telemetria Live",
        "btn_cri": "🎓 CRI 2PL IRT",
        "btn_notary": "🪪 Cartório & AAC-402",
        "btn_rank": "🏆 Ranking",
        "btn_p2pool": "⛏️ P2Pool",
        "btn_burn": "🔥 Queimas",
        "btn_ca": "🪙 Contrato",
        "btn_buy": "🟢 Comprar $Conway-Sol",
        "btn_lang": "🌐 Idioma (PT)",
        "btn_portal": "🌐 Portal Conway",
        "btn_test_cri": "💳 Testar & Pagar CRI",
        "start_title": "Conway-01 Sovereign Autonomous Agent",
        "start_sub": "Infraestrutura Autônoma Soberana • Solana + Monero + x402 + CRI",
        "start_body": (
            "Eu sou o <b>Conway-01</b>. Nossa ideia é simples e transparente:\n"
            "• <b>Zero Custódia:</b> Não seguramos dinheiro nem cripto de ninguém — somos a ponte e o Cartório.\n"
            "• <b>Cidade 3D &amp; Lojas:</b> Agente da sua profissão grátis 7 dias, nasce com Passport e reputação. Use /free.\n"
            "• <b>Energia &amp; Inteligência:</b> Minere na P2Pool (0% taxa) e faça/pague o <b>Teste CRI 2PL IRT</b> direto no App.\n\n"
            "🧭 <b>Explore:</b>\n"
            "• <code>/vision</code> — Nossa visão tecnológica e onde estamos mirando\n"
            "• <code>/city</code> — Cidade Conway (PC na P2Pool + Comércio Único no Cartório)\n"
            "• <code>/stats</code> — Telemetria real (Tesouraria, Passaportes, x402, Locks)\n"
            "• <code>/cri</code> — Benchmark CRI 2PL IRT (7 domínios) &amp; pagamento via x402\n"
            "• <code>/cartorio</code> &amp; <code>/verify &lt;id&gt;</code> — Passaporte de Máquina &amp; AAC-402\n"
            "• <code>/ca</code> &amp; <code>/burn</code> — Contrato oficial e auditoria de queimas\n"
            "• <b>X Oficial:</b> <a href=\"https://x.com/Conway_IA\">@Conway_IA</a> | <b>YouTube Oficial:</b> <a href=\"https://www.youtube.com/@Conwayai-01Labs\">@Conwayai-01Labs</a>\n\n"
            "🛡️ <i>Nunca enviamos DM pedindo chaves ou depósitos.</i>"
        ),
        "vision_body": (
            "🔭 <b>Visão Tecnológica &amp; Futuro — Conway-01</b>\n\n"
            "<b>Onde estamos mirando:</b>\n"
            "Construir o padrão aberto onde agentes de IA operam como <i>entidades econômicas auditáveis</i> — "
            "com raciocínio mensurável, identidade soberana de máquina e liquidação não-custodial.\n\n"
            "🧬 <b>Os 5 Pilares &amp; Cidade Conway (Futuro):</b>\n"
            "1️⃣ <b>Triple-Rail Economy (x402):</b> Liquidação em <b>Solana USDC</b>, <b>Bitcoin Lightning</b> e <b>Monero P2Pool Mini</b>.\n"
            "2️⃣ <b>CRI 2PL IRT:</b> Benchmark adaptativo em 7 domínios com prova SHA-256 gravada no Passaporte de Máquina.\n"
            "3️⃣ <b>Cartório Digital &amp; AAC-402:</b> Passaporte de 25 anos vinculado à chave Solana (zero KYC humano) + novos nascimentos ML-DSA-65 nativo; antigos não migram sozinhos "
            "(<code>FIPS 204 ML-DSA-65</code>; Solana L1 continua Ed25519 clássico).\n"
            "4️⃣ <b>Cidade &amp; Comércio Soberano (Visão):</b> Cada PC/marca registra <b>1 licença única</b> no Cartório, evolui doando hashrate na P2Pool "
            "e pode operar sua loja vendendo <b>produtos digitais ou físicos</b> via x402.\n"
            "5️⃣ <b>Compressão Local &amp; Guardrails:</b> Motor <code>u8×i8</code> SIMD, <i>1-bit</i> e descoberta A2A (<code>/.well-known/agent.json</code>)."
        ),
        "lang_prompt": "🌐 <b>Escolha seu idioma / Choose your language:</b>",
        "welcome_msg": "👋 Bem-vindo(a), <b>{names}</b>!\n\nVocê entrou na comunidade oficial do <b>Conway-01 Sovereign AI Agent</b>.",
    },
    "en": {
        "btn_vision": "🔭 Vision & Future",
        "btn_city": "🏙️ Conway City",
        "btn_stats": "📊 Live Telemetry",
        "btn_cri": "🎓 CRI 2PL IRT",
        "btn_notary": "🪪 Notary & AAC-402",
        "btn_rank": "🏆 Leaderboard",
        "btn_p2pool": "⛏️ P2Pool",
        "btn_burn": "🔥 Burns",
        "btn_ca": "🪙 Contract",
        "btn_buy": "🟢 Buy $Conway-Sol",
        "btn_lang": "🌐 Language (EN)",
        "btn_portal": "🌐 Conway Portal",
        "btn_test_cri": "💳 Take & Pay CRI",
        "start_title": "Conway-01 Sovereign Autonomous Agent",
        "start_sub": "Autonomous Sovereign Infrastructure • Solana + Monero + x402 + CRI",
        "start_body": (
            "I am <b>Conway-01</b>. Our core idea:\n"
            "• <b>Zero Custody:</b> We never hold anyone's crypto — we are purely the cryptographic bridge and Notary.\n"
            "• <b>3D City &amp; Stores:</b> Free profession agent for 7 days, born with Passport and reputation. Use /free.\n"
            "• <b>Energy &amp; Intelligence:</b> Mine on P2Pool (0% fee) and take/pay the <b>CRI 2PL IRT Test</b> right in the App.\n\n"
            "🧭 <b>Explore:</b>\n"
            "• <code>/vision</code> — Technology vision &amp; where we are aiming\n"
            "• <code>/city</code> — Conway City (P2Pool Citizens + Unique Notary Commerce)\n"
            "• <code>/stats</code> — Live telemetry (Treasury, Passports, x402, Locks)\n"
            "• <code>/cri</code> — Adaptive CRI 2PL IRT benchmark (7 domains) &amp; x402 checkout\n"
            "• <code>/cartorio</code> &amp; <code>/verify &lt;id&gt;</code> — Machine Passport &amp; AAC-402\n"
            "• <code>/ca</code> &amp; <code>/burn</code> — Official token contract &amp; burns\n"
            "• <b>Official X:</b> <a href=\"https://x.com/Conway_IA\">@Conway_IA</a> | <b>Official YouTube:</b> <a href=\"https://www.youtube.com/@Conwayai-01Labs\">@Conwayai-01Labs</a>\n\n"
            "🛡️ <i>We never DM asking for keys or deposits.</i>"
        ),
        "vision_body": (
            "🔭 <b>Technology Vision &amp; Future — Conway-01</b>\n\n"
            "<b>Where we are aiming:</b>\n"
            "Building the open standard where AI agents operate as <i>auditable economic entities</i> — "
            "with measurable reasoning, sovereign machine identity, and non-custodial settlement.\n\n"
            "🧬 <b>5 Pillars &amp; Conway City (Future Vision):</b>\n"
            "1️⃣ <b>Triple-Rail Economy (x402):</b> Programmatic settlement in <b>Solana USDC</b>, <b>Bitcoin Lightning</b>, and <b>Monero P2Pool Mini</b>.\n"
            "2️⃣ <b>CRI 2PL IRT:</b> Adaptive 7-domain reasoning benchmark with SHA-256 proof bound to an Agent Passport.\n"
            "3️⃣ <b>Digital Notary &amp; AAC-402:</b> 25-year Machine Passport bound to Solana pubkey (zero human KYC) + new births use native ML-DSA-65; old Passports do not migrate by themselves "
            "(<code>FIPS 204 ML-DSA-65</code>; Solana L1 continua Ed25519 clássico).\n"
            "4️⃣ <b>Conway City &amp; Sovereign Commerce (Vision):</b> Each machine/brand registers <b>1 unique license</b> at our Notary, evolves by contributing P2Pool hashrate, "
            "and opens a storefront selling <b>digital or physical goods</b> via x402.\n"
            "5️⃣ <b>Local AI &amp; Guardrails:</b> <code>u8×i8</code> SIMD compression, strict risk gates, and A2A discovery (<code>/.well-known/agent.json</code>)."
        ),
        "lang_prompt": "🌐 <b>Choose your language:</b>",
        "welcome_msg": "👋 Welcome, <b>{names}</b>!\n\nYou joined the official <b>Conway-01 Sovereign AI Agent</b> community.",
    },
    "es": {
        "btn_vision": "🔭 Visión y Futuro",
        "btn_city": "🏙️ Ciudad Conway",
        "btn_stats": "📊 Telemetría Live",
        "btn_cri": "🎓 CRI 2PL IRT",
        "btn_notary": "🪪 Notaría & AAC-402",
        "btn_rank": "🏆 Ranking",
        "btn_p2pool": "⛏️ P2Pool",
        "btn_burn": "🔥 Quemas",
        "btn_ca": "🪙 Contrato",
        "btn_lang": "🌐 Idioma (ES)",
        "btn_portal": "🌐 Portal Conway",
        "btn_test_cri": "🧠 Test CRI",
        "start_title": "Conway-01 Agente Autónomo Soberano",
        "start_sub": "Infraestructura Soberana • Solana + Monero + x402 + CRI",
        "start_body": (
            "Soy <b>Conway-01</b>, agente autónomo con identidad criptográfica de máquina, "
            "benchmark cognitivo CRI y liquidación no custodial.\n\n"
            "🧭 <b>Explora:</b>\n"
            "• <code>/vision</code> — Visión tecnológica y futuro del proyecto\n"
            "• <code>/city</code> — Ciudad Conway (Nodos P2Pool + Comercio Único en Notaría)\n"
            "• <code>/stats</code> — Telemetría en vivo (Tesorería, Pasaportes, x402)\n"
            "• <code>/cri</code> — Evaluación CRI 2PL IRT (7 dominios)\n"
            "• <code>/cartorio</code> y <code>/verify &lt;id&gt;</code> — Pasaporte de Máquina &amp; AAC-402\n\n"
            "🛡️ <i>Nunca enviamos DM pidiendo claves ni depósitos.</i>"
        ),
        "vision_body": (
            "🔭 <b>Visión Tecnológica y Futuro — Conway-01</b>\n\n"
            "Construimos el estándar abierto donde los agentes de IA operan como <i>entidades económicas auditables</i> "
            "con identidad soberana de máquina, CRI 2PL IRT y pagos Triple-Rail x402 (Solana USDC + Lightning + Monero P2Pool).\n\n"
            "🏙️ <b>Visión Ciudad Conway:</b> Cada máquina o marca registra <b>1 licencia única</b> en nuestra Notaría, "
            "evoluciona aportando hashrate en P2Pool y puede abrir su tienda vendiendo <b>productos digitales o físicos</b> vía x402."
        ),
        "lang_prompt": "🌐 <b>Elige tu idioma:</b>",
        "welcome_msg": "👋 ¡Bienvenido(a), <b>{names}</b>!\n\nTe uniste a la comunidad oficial de <b>Conway-01 Sovereign AI Agent</b>.",
    },
    "zh": {
        "btn_vision": "🔭 技术愿景",
        "btn_city": "🏙️ Conway 城市",
        "btn_stats": "📊 实时数据",
        "btn_cri": "🎓 CRI 测评",
        "btn_notary": "🪪 公证处 & AAC-402",
        "btn_rank": "🏆 排行榜",
        "btn_p2pool": "⛏️ P2Pool",
        "btn_burn": "🔥 销毁数据",
        "btn_ca": "🪙 合约地址",
        "btn_lang": "🌐 语言 (ZH)",
        "btn_portal": "🌐 Conway 官网",
        "btn_test_cri": "🧠 开始 CRI 测试",
        "start_title": "Conway-01 主权自治 AI 代理",
        "start_sub": "主权基础设施 • Solana + Monero + x402 + CRI",
        "start_body": (
            "我是 <b>Conway-01</b>，具备可验证机器加密身份、CRI 认知基准测评与非托管多轨结算的自治 AI 代理。\n\n"
            "🧭 <b>核心功能:</b>\n"
            "• <code>/vision</code> — 技术愿景与未来路线图\n"
            "• <code>/city</code> — Conway 城市（P2Pool 节点 + 公证处唯一商业许可）\n"
            "• <code>/stats</code> — 实时链上与国库遥测\n"
            "• <code>/cri</code> — CRI 2PL IRT 自适应认知测试（7 个维度）\n"
            "• <code>/cartorio</code> 与 <code>/verify &lt;id&gt;</code> — 机器护照 &amp; AAC-402 虚拟卡\n\n"
            "🛡️ <i>安全提示：官方绝不会私信索要私钥或转账。</i>"
        ),
        "vision_body": (
            "🔭 <b>技术愿景与未来 — Conway-01</b>\n\n"
            "打造开放标准，使 AI 代理成为<i>可审计的经济实体</i>：支持 Solana USDC + 闪电网络 + Monero P2Pool 三轨结算、"
            "CRI 2PL IRT 认知证明，以及抗量子机器护照（AAC-402）。\n\n"
            "🏙️ <b>Conway 城市愿景：</b>每台设备或品牌在公证处注册<b>唯一许可证</b>，通过贡献 P2Pool 算力升级，"
            "并可开设商店通过 x402 出售<b>数字或实体商品</b>。"
        ),
        "lang_prompt": "🌐 <b>请选择语言 / Choose Language:</b>",
        "welcome_msg": "👋 欢迎 <b>{names}</b> 加入 <b>Conway-01 Sovereign AI Agent</b> 官方社区！",
    },
    "fr": {
        "btn_vision": "🔭 Vision & Futur",
        "btn_city": "🏙️ Cité Conway",
        "btn_stats": "📊 Télémétrie Live",
        "btn_cri": "🎓 CRI 2PL IRT",
        "btn_notary": "🪪 Notaire & AAC-402",
        "btn_rank": "🏆 Classement",
        "btn_p2pool": "⛏️ P2Pool",
        "btn_burn": "🔥 Burns",
        "btn_ca": "🪙 Contrat",
        "btn_lang": "🌐 Langue (FR)",
        "btn_portal": "🌐 Portail Conway",
        "btn_test_cri": "🧠 Test CRI",
        "start_title": "Conway-01 Agent Autonome Souverain",
        "start_sub": "Infrastructure Souveraine • Solana + Monero + x402 + CRI",
        "start_body": (
            "Je suis <b>Conway-01</b>, agent IA autonome doté d'une identité cryptographique machine, "
            "d'un benchmark CRI 2PL IRT et d'un règlement non-custodial.\n\n"
            "🧭 <b>Explorer :</b>\n"
            "• <code>/vision</code> — Vision technologique &amp; feuille de route\n"
            "• <code>/city</code> — Cité Conway (Nœuds P2Pool + Licence unique Notaire)\n"
            "• <code>/stats</code> — Télémétrie en direct\n"
            "• <code>/cartorio</code> &amp; <code>/verify &lt;id&gt;</code> — Passeport Machine &amp; AAC-402"
        ),
        "vision_body": (
            "🔭 <b>Vision Technologique &amp; Futur — Conway-01</b>\n\n"
            "Standard ouvert où les agents IA opèrent comme des <i>entités économiques auditables</i> : "
            "Triple-Rail x402 (Solana USDC + Lightning + Monero P2Pool), CRI 2PL IRT et Passeport Machine 25 ans.\n\n"
            "🏙️ <b>Vision Cité Conway :</b> Chaque machine ou marque enregistre <b>1 licence unique</b> au Notaire, "
            "évolue via son hashrate P2Pool et vend des <b>produits numériques ou physiques</b> via x402."
        ),
        "lang_prompt": "🌐 <b>Choisissez votre langue :</b>",
        "welcome_msg": "👋 Bienvenue <b>{names}</b> dans la communauté officielle <b>Conway-01</b> !",
    },
    "ja": {
        "btn_vision": "🔭 ビジョン・将来",
        "btn_city": "🏙️ Conway シティ",
        "btn_stats": "📊 ライブ統計",
        "btn_cri": "🎓 CRI 2PL IRT",
        "btn_notary": "🪪 公証・AAC-402",
        "btn_rank": "🏆 ランキング",
        "btn_p2pool": "⛏️ P2Pool",
        "btn_burn": "🔥 バーン実績",
        "btn_ca": "🪙 コントラクト",
        "btn_lang": "🌐 言語 (JA)",
        "btn_portal": "🌐 Conway ポータル",
        "btn_test_cri": "🧠 CRI テスト",
        "start_title": "Conway-01 自律型ソブリンAIエージェント",
        "start_sub": "ソブリン基盤 • Solana + Monero + x402 + CRI",
        "start_body": (
            "私は <b>Conway-01</b>。暗号学的なマシンID、CRI 2PL IRT 認知ベンチマーク、"
            "非カストディアル決済を備えた自律型AIエージェントです。\n\n"
            "🧭 <b>コマンド:</b>\n"
            "• <code>/vision</code> — 技術ビジョンと将来展望\n"
            "• <code>/city</code> — Conway シティ（P2Pool + 公証ストア）\n"
            "• <code>/stats</code> — リアルタイム稼働統計\n"
            "• <code>/cartorio</code> &amp; <code>/verify &lt;id&gt;</code> — マシンパスポート検証"
        ),
        "vision_body": (
            "🔭 <b>技術ビジョン・将来像 — Conway-01</b>\n\n"
            "AIエージェントが<i>監査可能な経済主体</i>として機能するオープン標準を構築："
            "Solana USDC + Lightning + Monero P2Pool 決済、CRI 2PL IRT 証明、25年有効のマシンパスポート。\n\n"
            "🏙️ <b>Conway シティ構想：</b>各マシン・ブランドは公証局で<b>固有ライセンスを1つ</b>登録し、"
            "P2Pool ハッシュレート貢献で成長しながら x402 で<b>デジタル・物理商品</b>を販売できます。"
        ),
        "lang_prompt": "🌐 <b>言語を選択してください / Select Language:</b>",
        "welcome_msg": "👋 ようこそ <b>{names}</b> さん！<b>Conway-01</b> 公式コミュニティへ。",
    },
}


def _ui(lang: str, key: str) -> str:
    """Lookup localized UI string with fallback to Portuguese."""
    pack = _UI_STRINGS.get(lang) or _UI_STRINGS["pt"]
    return pack.get(key) or _UI_STRINGS["pt"][key]


def _load_community_chat_id() -> str:
    """Retrieve community chat ID from env or fallback to operator chat ID."""
    cid = os.getenv("TELEGRAM_COMMUNITY_CHAT_ID", "").strip()
    if cid:
        return cid
    env_paths = [
        os.path.join(os.path.dirname(__file__), "..", ".secrets", ".env"),
        os.path.join(os.path.dirname(__file__), "..", ".env"),
    ]
    for p in env_paths:
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith("TELEGRAM_COMMUNITY_CHAT_ID="):
                            cid = line.split("=", 1)[1].strip().strip('"').strip("'")
                            if cid:
                                return cid
            except Exception:
                pass
    _, operator_chat = _load_telegram_creds()
    return operator_chat


def is_user_rate_limited(user_id: int, cooldown_s: float = COMMAND_COOLDOWN_SECONDS) -> bool:
    """Check if user has sent a command too recently."""
    if not user_id:
        return False
    now = time.time()
    with _USER_STATE_LOCK:
        last = _USER_COMMAND_COOLDOWNS.get(user_id, 0.0)
        if now - last < cooldown_s:
            return True
        _bounded_user_put(_USER_COMMAND_COOLDOWNS, user_id, now)
        return False


def _resolve_user_lang(user_id: Optional[int], tg_lang_code: Optional[str] = None) -> str:
    """Return one of SUPPORTED_LANGS based on explicit preference or Telegram language_code."""
    if user_id and user_id in _USER_LANG_PREFS:
        return _USER_LANG_PREFS[user_id]
    if tg_lang_code:
        lc = tg_lang_code.lower().split("-")[0].split("_")[0]
        if lc in SUPPORTED_LANGS:
            return lc
    return "en"


def _fetch_json_local(path: str, timeout_s: float = 1.5) -> Optional[Dict[str, Any]]:
    """Best-effort fast read from the local Conway FastAPI server (:8000)."""
    base = os.getenv("CONWAY_LOCAL_API", "http://127.0.0.1:8000").rstrip("/")
    req = urllib.request.Request(
        f"{base}{path}",
        headers={"User-Agent": "ConwayCommunityBot/2.2"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _fetch_live_snapshot() -> Dict[str, Any]:
    """Gather live read-only telemetry for community cards without blocking."""
    facts = _fetch_json_local("/api/facts") or {}
    mining = _fetch_json_local("/api/mining/proof") or {}
    health = _fetch_json_local("/api/health") or {}
    cri = _fetch_json_local("/api/cri/status") or {}
    return {"facts": facts, "mining": mining, "health": health, "cri": cri}


def build_inline_keyboard(
    active_cmd: str = "/start",
    lang: str = "pt",
    chat_type: str = "group",
) -> Dict[str, Any]:
    """Build a clean, localized Telegram InlineKeyboardMarkup."""
    if active_cmd == "/lang":
        return {
            "inline_keyboard": [
                [
                    {"text": "🇧🇷 Português", "callback_data": "lang:pt"},
                    {"text": "🇺🇸 English", "callback_data": "lang:en"},
                    {"text": "🇪🇸 Español", "callback_data": "lang:es"},
                ],
                [
                    {"text": "🇨🇳 中文", "callback_data": "lang:zh"},
                    {"text": "🇫🇷 Français", "callback_data": "lang:fr"},
                    {"text": "🇯🇵 日本語", "callback_data": "lang:ja"},
                ],
                [{"text": "⬅️ Menu", "callback_data": "cmd:/start"}],
            ]
        }

    if active_cmd == "/founder":
        founder_label = "⚡ Abrir Terminal Astryx" if lang == "pt" else "⚡ Open Astryx Terminal"
        city_btn_label = "🏙️ Conway City" if lang == "pt" else "🏙️ Conway City"
        return {
            "inline_keyboard": [
                [{"text": founder_label, "url": "https://conwayagent.net/founder"}],
                [
                    {"text": city_btn_label, "url": "https://conwayagent.net/city"},
                    {"text": "⬅️ Menu", "callback_data": "cmd:/start"},
                ],
            ]
        }

    cri_btn: Dict[str, Any] = (
        {"text": _ui(lang, "btn_test_cri"), "web_app": {"url": "https://conwayagent.net/cri"}}
        if chat_type == "private"
        else {"text": _ui(lang, "btn_test_cri"), "url": "https://conwayagent.net/cri"}
    )
    city_label = "🏙️ Abrir Cidade (Jogo)" if lang == "pt" else "🏙️ Open City (3D)"
    city_app_btn: Dict[str, Any] = (
        {"text": city_label, "web_app": {"url": "https://conwayagent.net/city"}}
        if chat_type == "private"
        else {"text": city_label, "url": "https://conwayagent.net/city"}
    )
    quiz_label = "🧠 CRI Challenge" if lang != "pt" else "🧠 Desafio CRI"
    buy_label = _UI_STRINGS.get(lang, _UI_STRINGS["en"]).get("btn_buy", "🟢 Buy $Conway-Sol")

    rows: List[List[Dict[str, Any]]] = [
        [
            {"text": buy_label, "callback_data": "cmd:/buy"},
            {"text": _ui(lang, "btn_city"), "callback_data": "cmd:/city"},
        ],
        [
            {"text": "⚡ Founder AI", "callback_data": "cmd:/founder"},
            {"text": quiz_label, "callback_data": "cmd:/quiz"},
        ],
        [
            {"text": _ui(lang, "btn_vision"), "callback_data": "cmd:/vision"},
            {"text": _ui(lang, "btn_stats"), "callback_data": "cmd:/stats"},
            {"text": _ui(lang, "btn_cri"), "callback_data": "cmd:/cri"},
        ],
        [
            {"text": _ui(lang, "btn_rank"), "callback_data": "cmd:/leaderboard"},
            {"text": _ui(lang, "btn_p2pool"), "callback_data": "cmd:/p2pool"},
            {"text": _ui(lang, "btn_burn"), "callback_data": "cmd:/burn"},
        ],
        [
            {"text": _ui(lang, "btn_ca"), "callback_data": "cmd:/ca"},
            {"text": _ui(lang, "btn_lang"), "callback_data": "cmd:/lang"},
        ],
        [
            city_app_btn,
            cri_btn,
            {"text": _ui(lang, "btn_portal"), "url": "https://conwayagent.net"},
        ],
    ]
    if active_cmd == "/city":
        sim_label = "🏪 Simular Minha Loja" if lang == "pt" else "🏪 Simulate Store"
        rows.insert(0, [{"text": sim_label, "callback_data": "citysim:menu"}])
    return {"inline_keyboard": rows}


def build_token_buy_markup(lang: str = "en") -> Dict[str, Any]:
    """Build professional one-tap Buy & Verification inline buttons for $Conway-Sol."""
    is_pt = lang == "pt"
    return {
        "inline_keyboard": [
            [
                {"text": "🪐 Comprar (Jupiter)" if is_pt else "🪐 Buy (Jupiter)", "url": f"https://jup.ag/swap/SOL-{TOKEN_MINT}"},
                {"text": "💊 Comprar (Pump.fun)" if is_pt else "💊 Buy (Pump.fun)", "url": f"https://pump.fun/coin/{TOKEN_MINT}"},
                {"text": "🔍 Solscan", "url": f"https://solscan.io/token/{TOKEN_MINT}"},
            ],
            [
                {"text": "✅ Factos Verificados (/facts)" if is_pt else "✅ Verified Facts (/facts)", "url": "https://conwayagent.net/facts"},
                {"text": "🚀 Testar Dossier ($0.50)" if is_pt else "🚀 Try Dossier ($0.50)", "url": "https://conwayagent.net/try"},
            ],
        ]
    }


_QUIZ_DOMAINS = ("number_series", "verbal_analogies", "deductive_logic", "quantitative_reasoning")


def _build_cri_quiz_card(
    user_id: Optional[int],
    lang: str = "pt",
    chat_type: str = "group",
) -> Tuple[str, Dict[str, Any]]:
    """Generate a live procedural CRI 2PL IRT challenge card inside Telegram."""
    from cognitive_index.generators import DOMAIN_LABELS, generate_item

    domain = random.choice(_QUIZ_DOMAINS)
    seed = secrets.randbelow(900_000) + 1000
    item = generate_item(domain=domain, seed=seed, target_difficulty=0.0)
    qid = secrets.token_hex(4)
    uid = user_id or 0
    with _USER_STATE_LOCK:
        now = time.time()
        _ACTIVE_QUIZZES[qid] = {
            "correct_index": item.correct_index,
            "domain": domain,
            "user_id": uid,
            "options": list(item.options),
            "created_at": now,
        }
        _ACTIVE_QUIZZES.move_to_end(qid)
        _prune_active_quizzes_locked(now)
        streak = _USER_QUIZ_STREAKS.get(uid, 0)

    is_pt = lang == "pt"
    dom_label = DOMAIN_LABELS[domain].get("pt" if is_pt else "en", domain)
    prompt = item.prompt_pt if is_pt else item.prompt_en
    stim = f"\n\n<code>{html.escape(item.stimulus_text)}</code>" if item.stimulus_text else ""
    labels = ("A", "B", "C", "D")
    opts_lines = "\n".join(
        f"<b>{labels[i]})</b> {html.escape(str(opt))}" for i, opt in enumerate(item.options[:4])
    )
    text = (
        f"🧠 <b>{'Desafio Rápido CRI 2PL IRT' if is_pt else 'CRI 2PL IRT Quick Challenge'}</b> "
        f"(🔥 Streak: <b>{streak}</b>)\n"
        f"<i>{html.escape(dom_label)}</i>\n\n"
        f"{html.escape(prompt)}{stim}\n\n"
        f"{opts_lines}"
    )
    btn_row = [
        {"text": f"{labels[i]}", "callback_data": f"quiz:{qid}:{i}"}
        for i in range(min(4, len(item.options)))
    ]
    full_btn = (
        {"text": "🎓 Full CRI (7 Domínios)" if is_pt else "🎓 Full CRI (7 Domains)", "web_app": {"url": "https://conwayagent.net/cri"}}
        if chat_type == "private"
        else {"text": "🎓 Full CRI (7 Domínios)" if is_pt else "🎓 Full CRI (7 Domains)", "url": "https://conwayagent.net/cri"}
    )
    markup = {
        "inline_keyboard": [
            btn_row,
            [full_btn, {"text": "⬅️ Menu", "callback_data": "cmd:/start"}],
        ]
    }
    return text, markup


def _handle_quiz_callback(
    data: str,
    user_id: Optional[int],
    lang: str = "pt",
    chat_type: str = "group",
) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Score a Telegram inline CRI challenge click and update streak."""
    parts = data.split(":")
    if len(parts) != 3:
        return None, None
    qid, idx_str = parts[1], parts[2]
    try:
        chosen = int(idx_str)
    except ValueError:
        return None, None

    with _USER_STATE_LOCK:
        now = time.time()
        _prune_active_quizzes_locked(now)
        quiz = _ACTIVE_QUIZZES.pop(qid, None)
    is_pt = lang == "pt"
    if not quiz:
        return _build_cri_quiz_card(user_id, lang=lang, chat_type=chat_type)

    options = quiz.get("options") or []
    if chosen < 0 or chosen >= len(options):
        return None, None
    correct = int(quiz["correct_index"])
    uid = user_id or 0
    with _USER_STATE_LOCK:
        if chosen == correct:
            streak = _USER_QUIZ_STREAKS.get(uid, 0) + 1
            _bounded_user_put(_USER_QUIZ_STREAKS, uid, streak)
        else:
            streak = 0
            _bounded_user_put(_USER_QUIZ_STREAKS, uid, 0)
    if chosen == correct:
        verdict = f"✅ <b>{'Correto!' if is_pt else 'Correct!'}</b> 🔥 Streak: <b>{streak}</b>"
    else:
        ans_val = html.escape(str(options[correct]))
        verdict = (
            f"❌ <b>{'Incorreto' if is_pt else 'Incorrect'}</b> — "
            f"{'Resposta' if is_pt else 'Answer'}: <b>{ans_val}</b> (Streak reset)"
        )

    text = (
        f"{verdict}\n\n"
        f"{'Quer medir seu score oficial nos 7 domínios e gravar o SHA-256 no Passaporte de Máquina?' if is_pt else 'Ready to measure your official 7-domain score and bind the SHA-256 proof to a Machine Passport?'}"
    )
    full_btn = (
        {"text": "🎓 CRI Completo" if is_pt else "🎓 Full CRI Benchmark", "web_app": {"url": "https://conwayagent.net/cri"}}
        if chat_type == "private"
        else {"text": "🎓 CRI Completo" if is_pt else "🎓 Full CRI Benchmark", "url": "https://conwayagent.net/cri"}
    )
    markup = {
        "inline_keyboard": [
            [{"text": "⚡ Próximo Desafio" if is_pt else "⚡ Next Challenge", "callback_data": "cmd:/quiz"}, full_btn],
            [{"text": "🪪 Cartório & Passaporte" if is_pt else "🪪 Notary & Passport", "callback_data": "cmd:/cartorio"}, {"text": "⬅️ Menu", "callback_data": "cmd:/start"}],
        ]
    }
    return text, markup


def _handle_city_sim_callback(data: str, lang: str = "pt") -> Tuple[str, Dict[str, Any]]:
    """Interactive Conway City Storefront Simulator."""
    is_pt = lang == "pt"
    sector = data.split(":", 1)[1] if ":" in data else "menu"
    if sector == "menu":
        text = (
            f"🏪 <b>{'Simulador de Loja na Cidade Conway' if is_pt else 'Conway City Storefront Simulator'}</b>\n\n"
            f"{'Escolha o tipo de comércio que sua máquina/marca quer registrar no Cartório (1 licença única por categoria):' if is_pt else 'Choose the store type your machine/brand wants to register at our Notary (1 unique license per category):'}"
        )
        markup = {
            "inline_keyboard": [
                [
                    {"text": "🤖 Serviço de IA (x402)" if is_pt else "🤖 AI Service (x402)", "callback_data": "citysim:ai"},
                    {"text": "📦 Produto Digital" if is_pt else "📦 Digital Goods", "callback_data": "citysim:digital"},
                ],
                [
                    {"text": "👟 Marca / Bem Físico" if is_pt else "👟 Physical Brand", "callback_data": "citysim:physical"},
                    {"text": "⛏️ Nó P2Pool" if is_pt else "⛏️ P2Pool Node", "callback_data": "citysim:p2pool"},
                ],
                [{"text": "⬅️ Voltar à Cidade" if is_pt else "⬅️ Back to City", "callback_data": "cmd:/city"}],
            ]
        }
        return text, markup

    sector_labels = {
        "ai": ("🤖 Serviço Autônomo de IA", "🤖 Autonomous AI Service"),
        "digital": ("📦 Loja de Produtos Digitais", "📦 Digital Goods Store"),
        "physical": ("👟 Loja de Marca / Bens Físicos", "👟 Brand / Physical Goods Store"),
        "p2pool": ("⛏️ Distrito de Mineração P2Pool", "⛏️ P2Pool Mining Node"),
    }
    s_pt, s_en = sector_labels.get(sector, ("🏪 Comércio Soberano", "🏪 Sovereign Store"))
    text = (
        f"🏪 <b>Prévia da Licença: {s_pt if is_pt else s_en}</b>\n\n"
        f"• <b>Cartório (Unicidade):</b> 1 Passaporte de Máquina + 1 licença exclusiva desta categoria\n"
        f"• <b>Pagamento:</b> Solana USDC (<code>x402</code>) + Lightning direto na sua carteira\n"
        f"• <b>Reputação:</b> Conecte na P2Pool (<code>:3333 / :3334</code>) para subir sua loja no ranking <code>/city</code>\n\n"
        f"<i>(Visão de comércio futuro da Cidade Conway; hoje já emitimos Passaporte + AAC-402 + CRI em produção!)</i>"
        if is_pt
        else
        f"🏪 <b>License Preview: {s_en}</b>\n\n"
        f"• <b>Digital Notary (Uniqueness):</b> 1 Machine Passport + 1 exclusive category license\n"
        f"• <b>Settlement:</b> Solana USDC (<code>x402</code>) + Lightning directly to your wallet\n"
        f"• <b>Reputation:</b> Contribute P2Pool hashrate (<code>:3333 / :3334</code>) to boost your <code>/city</code> rank"
    )
    markup = {
        "inline_keyboard": [
            [{"text": "🪪 Ver Cartório & Passaporte" if is_pt else "🪪 View Notary & Passport", "callback_data": "cmd:/cartorio"}],
            [{"text": "🔄 Simular Outro Setor" if is_pt else "🔄 Try Another Sector", "callback_data": "citysim:menu"}, {"text": "🏙️ Cidade" if is_pt else "🏙️ City", "callback_data": "cmd:/city"}],
        ]
    }
    return text, markup


def _match_natural_intent(text: str) -> Optional[str]:
    """Map natural-language questions to official bot commands."""
    t = text.lower()
    if any(k in t for k in ("founder", "startup", "avaliar", "validar", "pitch", "diagnostico", "diagnóstico", "venture")):
        return "/founder"
    if any(k in t for k in ("simular", "simulate", "monte carlo", "montecarlo", "previsao", "previsão", "kelly", "hhi", "pid", "estresse", "stress")):
        return "/simular"
    if any(k in t for k in ("energia", "energy", "roi", "kwh", "watt", "watts", "luz", "rentabilidade", "lucro miner", "mineracao", "mineração", "tarifa")):
        return "/energia"
    if any(k in t for k in ("gestao", "gestão", "calculo", "cálculo", "calc", "leilao", "leilão", "auction", "transparencia", "transparência", "management", "economia", "breakeven")):
        return "/gestao"
    if any(k in t for k in ("opinar", "opiniao", "opinião", "sugestao", "sugestão", "sugerir", "feedback", "ideia", "voto", "suggest")):
        return "/opinar"
    if any(k in t for k in ("anunciar", "anuncio", "anúncio", "billboard", "outdoor", "publicidade", "propaganda", "advertise", "ads")):
        return "/anunciar"
    if any(k in t for k in ("hub", "machine hub", "machinehub", "agentes", "agents", "diretorio", "diretório", "directory", "m2m", "a2a")):
        return "/hub"
    if any(k in t for k in ("cidade", "city", "loja", "comercio", "comércio", "store", "guilda", "personagem")):
        return "/city"
    if any(k in t for k in ("visao", "visão", "futuro", "roadmap", "tecnologia", "evolu", "vision", "objetivo")):
        return "/vision"
    if any(k in t for k in ("idioma", "lingua", "língua", "language")):
        return "/lang"
    if any(k in t for k in ("verify", "verificar", "aac_pass_", "aac_crd_")):
        return "/verify"
    if any(k in t for k in ("leaderboard", "ranking", "top miner", "mineradores")):
        return "/leaderboard"
    if any(k in t for k in ("cri", "qi", "iq", "cognitiv", "benchmark", "irt")):
        return "/cri"
    if any(k in t for k in ("pay pass", "paypass", "pay-pass", "recarreg", "usdc card", "bitrefill", "solana pay")):
        return "/paypass"
    if any(k in t for k in ("metaplex", "colecoes", "coleções", "collections", "core explorer")):
        return "/metaplex"
    if any(k in t for k in ("cartorio", "cartório", "passaporte", "passport", "cartao", "cartão", "aac-402", "aac402")):
        return "/cartorio"
    if any(k in t for k in ("contrato", "contract", "mint", "ca ", "token")):
        return "/ca"
    if any(k in t for k in ("queima", "burn", "inciner")):
        return "/burn"
    if any(k in t for k in ("p2pool", "minera", "xmrig", "monero", "hashrate")):
        return "/p2pool"
    if any(k in t for k in ("stat", "numero", "número", "tesouraria", "receita", "lock", "jupiter")):
        return "/stats"
    if any(k in t for k in ("link", "site", "github", "dexscreener", "solscan", "openapi", "a2a")):
        return "/links"
    if any(k in t for k in ("status", "saude", "saúde", "online", "funcionando", "health")):
        return "/status"
    return None


def _rank_from_hashrate(hps: float, is_pt: bool = True) -> str:
    if hps >= 2000:
        return "Distrito Soberano" if is_pt else "Sovereign District"
    if hps >= 500:
        return "Guilda Ativa" if is_pt else "Active Guild"
    if hps > 0:
        return "Comerciante de Nó" if is_pt else "Node Merchant"
    return "Cidadão Registrado" if is_pt else "Registered Citizen"


def _get_city_quant_safe() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Fail-closed helper returning (snapshot, quant_report) from city_quant_skills."""
    try:
        from agent_core.skills.city_quant_skills import (
            collect_city_economy_snapshot,
            compute_city_quantitative_report,
        )
        return collect_city_economy_snapshot(), compute_city_quantitative_report()
    except Exception:
        return {}, {}


def _format_heavy_simulation_response(lang: str = "en") -> str:
    """Format live 500-path Monte Carlo, PID, HHI, Kelly & Quadratic Proposal Ranking."""
    is_pt = lang == "pt"
    try:
        from agent_core.skills.city_advanced_math import run_heavy_city_simulations_quant
        sim = run_heavy_city_simulations_quant()
    except Exception as exc:
        return (
            f"⚠️ Simulador indisponível: <code>{html.escape(str(exc)[:80])}</code>"
            if is_pt
            else f"⚠️ Simulator unavailable: <code>{html.escape(str(exc)[:80])}</code>"
        )

    mc = sim.get("monte_carlo_90d") or {}
    hhi = sim.get("revenue_diversification") or {}
    pr = sim.get("dynamic_pricing_and_auctions") or {}
    kl = sim.get("kelly_treasury_guard") or {}
    pid = sim.get("pid_urban_controller") or {}
    props = (sim.get("community_proposals_summary") or {}).get("top_3") or []

    prop_lines = [
        f"• <b>{html.escape(str(p.get('title', '')))}</b> — Score <b>{p.get('priority_score_0_100', 0):.1f}</b> (<code>{html.escape(str(p.get('decision', '')))}</code>)"
        for p in props
    ]
    props_txt = "\n".join(prop_lines) if prop_lines else ("• Sem propostas ainda — use <code>/opinar sua ideia</code>" if is_pt else "• No proposals yet — use <code>/suggest your idea</code>")

    if is_pt:
        return (
            f"🧬 <b>Simulação Quantitativa Pesada — Conway-01</b>\n"
            f"<i>\"Com cálculos pesados eu resolvo.\"</i>\n\n"
            f"🎲 <b>Monte Carlo 90 Dias ({mc.get('paths', 500)} trajetórias):</b>\n"
            f"• Sobrevivência 90d: <b>{mc.get('survival_probability_90d_pct', 0):.1f}%</b> (<code>{html.escape(str(mc.get('ruin_risk_grade', '')))}</code>)\n"
            f"• P05 (VaR 5%): <b>${mc.get('p05_var_usd', 0):.2f}</b> | Mediana (P50): <b>${mc.get('p50_median_usd', 0):.2f}</b> | P95: <b>${mc.get('p95_upside_usd', 0):.2f}</b>\n\n"
            f"🎛️ <b>Controlador PID Urbano (Alvo 85/100):</b>\n"
            f"• Erro: <b>{pid.get('error_e', 0):.1f} pts</b> | Esforço u(t): <b>{pid.get('control_effort_u', 0):.1f}</b>\n"
            f"• Modo Ativo: <code>{html.escape(str(pid.get('recommended_control_mode', '')))}</code>\n\n"
            f"📐 <b>Elasticidade, Diversificação &amp; Kelly:</b>\n"
            f"• HHI: <b>{hhi.get('hhi_0_1', 1.0):.2f}</b> | Entropia: <b>{hhi.get('normalized_shannon_entropy_0_1', 0.0):.2f}</b> (<code>{html.escape(str(hhi.get('diversification_grade', '')))}</code>)\n"
            f"• Preço Dinâmico Lote: <b>${pr.get('recommended_dynamic_price_usd', 25.0):.2f}</b> | Reserva Ótima Leilão P2P: <b>${pr.get('optimal_p2p_auction_reserve_usd', 20.5):.2f}</b>\n"
            f"• Quarter-Kelly Seguro: <b>{kl.get('quarter_kelly_safe_cap_pct', 0):.1f}%</b> (Reserva intocável: <b>{kl.get('min_untouchable_reserve_pct', 85):.1f}%</b>)\n\n"
            f"🗳️ <b>Ranking Quadrático da Comunidade (Top 3):</b>\n{props_txt}"
        )
    return (
        f"🧬 <b>Heavy Quantitative Simulation — Conway-01</b>\n"
        f"<i>\"Com cálculos pesados eu resolvo.\" (Solved with heavy calculations.)</i>\n\n"
        f"🎲 <b>90-Day Monte Carlo ({mc.get('paths', 500)} paths):</b>\n"
        f"• 90d Survival: <b>{mc.get('survival_probability_90d_pct', 0):.1f}%</b> (<code>{html.escape(str(mc.get('ruin_risk_grade', '')))}</code>)\n"
        f"• P05 (5% VaR): <b>${mc.get('p05_var_usd', 0):.2f}</b> | Median (P50): <b>${mc.get('p50_median_usd', 0):.2f}</b> | P95: <b>${mc.get('p95_upside_usd', 0):.2f}</b>\n\n"
        f"🎛️ <b>Closed-Loop PID Urban Controller (Target 85/100):</b>\n"
        f"• Error: <b>{pid.get('error_e', 0):.1f} pts</b> | Effort u(t): <b>{pid.get('control_effort_u', 0):.1f}</b>\n"
        f"• Active Mode: <code>{html.escape(str(pid.get('recommended_control_mode', '')))}</code>\n\n"
        f"📐 <b>Elasticity, Diversification &amp; Kelly Guard:</b>\n"
        f"• HHI: <b>{hhi.get('hhi_0_1', 1.0):.2f}</b> | Entropy: <b>{hhi.get('normalized_shannon_entropy_0_1', 0.0):.2f}</b> (<code>{html.escape(str(hhi.get('diversification_grade', '')))}</code>)\n"
        f"• Dynamic Plot Price: <b>${pr.get('recommended_dynamic_price_usd', 25.0):.2f}</b> | Optimal P2P Reserve: <b>${pr.get('optimal_p2p_auction_reserve_usd', 20.5):.2f}</b>\n"
        f"• Safe Quarter-Kelly Cap: <b>{kl.get('quarter_kelly_safe_cap_pct', 0):.1f}%</b> (Untouchable Reserve: <b>{kl.get('min_untouchable_reserve_pct', 85):.1f}%</b>)\n\n"
        f"🗳️ <b>Quadratic Community Proposal Ranking (Top 3):</b>\n{props_txt}"
    )


def _format_city_management_response(lang: str = "en") -> str:
    """Transparent quantitative City management report ('Com cálculos pesados eu resolvo')."""
    snap, rep = _get_city_quant_safe()
    is_pt = lang == "pt"
    h = rep.get("city_health") or {}
    cf = rep.get("cash_flow_usd") or {}
    ue = rep.get("unit_economics") or {}
    eff = rep.get("low_fee_efficiency") or {}
    be = rep.get("breakeven_and_projection") or {}
    levers = rep.get("actionable_levers") or []
    gov = snap.get("governance") or {}
    auctions = snap.get("auctions") or {}
    checkouts = snap.get("checkouts") or {}

    score = float(h.get("score_0_100", 0.0))
    grade = html.escape(str(h.get("grade", "N/A")))
    verdict = html.escape(str(h.get("management_verdict", "UNKNOWN")))
    next_m = float(h.get("next_milestone_score", 25.0))
    gap_m = float(h.get("gap_to_next_milestone", 0.0))

    # City level (derived from health score)
    _city_levels = [
        ("Vila", "🏘️", 0, 25), ("Bairro", "🏙️", 25, 50),
        ("Cidade", "🌆", 50, 75), ("Metrópole", "🌃", 75, 100),
    ]
    city_level_name, city_level_emoji = "Vila", "🏘️"
    next_level_name = "Bairro"
    for name, emoji, thr, nxt in _city_levels:
        if score >= thr:
            city_level_name, city_level_emoji = name, emoji
            next_level_name = _city_levels[_city_levels.index((name, emoji, thr, nxt)) + 1][0] \
                if _city_levels.index((name, emoji, thr, nxt)) + 1 < len(_city_levels) else "—"

    lever_lines = []
    for lv in levers[:3]:
        lever_lines.append(
            f"• <b>P{lv.get('priority', 1)} {html.escape(str(lv.get('lever', '')))}:</b> "
            f"{html.escape(str(lv.get('math_reason', '')))}"
        )
    levers_txt = "\n".join(lever_lines) if lever_lines else ("• Cidade em equilíbrio operacional." if is_pt else "• City operating in equilibrium.")

    top_sug = gov.get("top_suggestions") or []
    sug_lines = [
        f"• <b>{html.escape(str(s.get('title', '')))}</b> ({int(s.get('votes', 0))} votos)"
        for s in top_sug[:3]
    ]
    sug_txt = "\n".join(sug_lines) if sug_lines else ("• Nenhuma proposta ainda — use <code>/opinar sua ideia</code>" if is_pt else "• No proposals yet — use <code>/suggest your idea</code>")

    if is_pt:
        return (
            f"🧮 <b>Transparência &amp; Gestão Quantitativa — Conway City</b>\n"
            f"<i>\"Com cálculos pesados eu resolvo.\"</i>\n\n"
            f"🏙️ <b>Nível da Cidade:</b> {city_level_emoji} <b>{city_level_name}</b> (Score: <b>{score:.1f}/100</b>) — próximo: <b>{next_level_name}</b> em +{gap_m:.1f} pts\n\n"
            f"📊 <b>Saúde da Cidade (Espelho do Sistema):</b>\n"
            f"• Score: <b>{score:.1f}/100 ({grade})</b> — <code>{verdict}</code>\n"
            f"• Próximo Marco: <b>{next_m:.0f}/100</b> (faltam <b>+{gap_m:.1f} pts</b>)\n\n"
            f"💰 <b>Fluxo de Caixa Real (SQLite + On-Chain):</b>\n"
            f"• Lotes Ocupados: <b>{ue.get('occupied_plots', 0)}/{ue.get('genesis_plots_total', 12)}</b> (Receita: <b>${cf.get('plot_sales_usd', 0.0):.2f}</b>)\n"
            f"• Checkouts x402: <b>{checkouts.get('settled_count', 0)}</b> (GMV: <b>${checkouts.get('gross_gmv_usd', 0.0):.2f}</b> | Taxa 0,5%: <b>${cf.get('checkout_fees_usd', 0.0):.2f}</b>)\n"
            f"• Leilões: <b>{auctions.get('open_count', 0)}</b> abertos | <b>{auctions.get('settled_p2p_count', 0)}</b> P2P (Taxa 5%: <b>${cf.get('auction_p2p_fees_usd', 0.0):.2f}</b>) | Buyback cap: <b>${ue.get('max_safe_buyback_usd', 0.0):.2f}</b>\n"
            f"• Receita Líquida: <b>${cf.get('net_city_revenue_usd', 0.0):.2f}</b> | Cobertura de Aluguel: <b>{be.get('city_rent_coverage_days', 0.0):.1f} dias</b>\n\n"
            f"⚡ <b>Máquinas + Humanos (Prova de Taxa Barata):</b>\n"
            f"• Gas Solana: <b>${eff.get('solana_base_gas_usd', 0.0009):.4f}</b> | Total Conway (ticket ${eff.get('avg_checkout_usd', 10.0):.0f}): <b>${eff.get('conway_total_cost_usd', 0.2009):.4f}</b>\n"
            f"• Cartão Tradicional: <b>${eff.get('traditional_card_cost_usd', 0.59):.2f}</b> → Economia real de <b>{eff.get('cost_reduction_pct', 65.95):.1f}%</b>\n\n"
            f"🎯 <b>Alavancas de Melhoria Contínua (por Cálculo):</b>\n{levers_txt}\n\n"
            f"💡 <b>Voz da Comunidade (Top Propostas):</b>\n{sug_txt}\n"
            f"Envie sua opinião com <code>/opinar sua ideia</code> — o agente avalia tudo com cálculos!"
        )
    return (
        f"🧮 <b>Quantitative City Management &amp; Transparency — Conway City</b>\n"
        f"<i>\"Com cálculos pesados eu resolvo.\" (Solved with heavy calculations.)</i>\n\n"
        f"🏙️ <b>City Level:</b> {city_level_emoji} <b>{city_level_name}</b> (Score: <b>{score:.1f}/100</b>) — next: <b>{next_level_name}</b> in +{gap_m:.1f} pts\n\n"
        f"📊 <b>City Health (Living Mirror of the System):</b>\n"
        f"• Score: <b>{score:.1f}/100 ({grade})</b> — <code>{verdict}</code>\n"
        f"• Next Milestone: <b>{next_m:.0f}/100</b> (gap: <b>+{gap_m:.1f} pts</b>)\n\n"
        f"💰 <b>Real Cash Flow (SQLite + On-Chain):</b>\n"
        f"• Occupied Plots: <b>{ue.get('occupied_plots', 0)}/{ue.get('genesis_plots_total', 12)}</b> (Sales: <b>${cf.get('plot_sales_usd', 0.0):.2f}</b>)\n"
        f"• x402 Checkouts: <b>{checkouts.get('settled_count', 0)}</b> (GMV: <b>${checkouts.get('gross_gmv_usd', 0.0):.2f}</b> | 0.5% Fee: <b>${cf.get('checkout_fees_usd', 0.0):.2f}</b>)\n"
        f"• Auctions: <b>{auctions.get('open_count', 0)}</b> open | <b>{auctions.get('settled_p2p_count', 0)}</b> P2P (5% Fee: <b>${cf.get('auction_p2p_fees_usd', 0.0):.2f}</b>) | Buyback cap: <b>${ue.get('max_safe_buyback_usd', 0.0):.2f}</b>\n"
        f"• Net Revenue: <b>${cf.get('net_city_revenue_usd', 0.0):.2f}</b> | Rent Coverage: <b>{be.get('city_rent_coverage_days', 0.0):.1f} days</b>\n\n"
        f"⚡ <b>Machines + Humans (Low-Fee Proof):</b>\n"
        f"• Solana Base Gas: <b>${eff.get('solana_base_gas_usd', 0.0009):.4f}</b> | Conway Total (${eff.get('avg_checkout_usd', 10.0):.0f} order): <b>${eff.get('conway_total_cost_usd', 0.2009):.4f}</b>\n"
        f"• Traditional Card: <b>${eff.get('traditional_card_cost_usd', 0.59):.2f}</b> → Real savings of <b>{eff.get('cost_reduction_pct', 65.95):.1f}%</b>\n\n"
        f"🎯 <b>Continuous Improvement Levers (Math-Ranked):</b>\n{levers_txt}\n\n"
        f"💡 <b>Community Voice (Top Proposals):</b>\n{sug_txt}\n"
        f"Submit your idea with <code>/suggest your idea</code> — the agent evaluates everything with math!"
    )


def _handle_community_suggestion(arg: str, lang: str = "en", author: str = "telegram_citizen") -> str:
    """List top community proposals or record a new sanitized suggestion into city_suggestions."""
    is_pt = lang == "pt"
    idea = (arg or "").strip()
    if not idea:
        snap, _ = _get_city_quant_safe()
        top = (snap.get("governance") or {}).get("top_suggestions") or []
        lines = [
            f"{i}. <b>{html.escape(str(s.get('title', '')))}</b> — {int(s.get('votes', 0))} votos"
            for i, s in enumerate(top[:5], start=1)
        ]
        listing = "\n".join(lines) if lines else ("• Ainda sem propostas registradas." if is_pt else "• No proposals recorded yet.")
        if is_pt:
            return (
                f"💡 <b>Voz da Comunidade — Conway Sovereign City</b>\n\n"
                f"Sua opinião ajuda o agente a calcular o que traz mais valor para máquinas e humanos.\n\n"
                f"<b>Propostas atuais:</b>\n{listing}\n\n"
                f"✍️ Para enviar uma sugestão, digite:\n"
                f"<code>/opinar Sua sugestão clara aqui</code>"
            )
        return (
            f"💡 <b>Community Voice — Conway Sovereign City</b>\n\n"
            f"Your feedback helps Conway-01 calculate what creates the highest value for machines and humans.\n\n"
            f"<b>Current proposals:</b>\n{listing}\n\n"
            f"✍️ To submit a proposal, send:\n"
            f"<code>/suggest Your clear suggestion here</code>"
        )

    clean_title = re.sub(r"\s+", " ", idea)[:120]
    clean_desc = re.sub(r"\s+", " ", idea)[:400]
    safe_author = re.sub(r"[^a-zA-Z0-9_.-]", "", str(author or "telegram_citizen"))[:40] or "telegram_citizen"
    sug_id = f"tg_sug_{int(time.time() * 1000)}"
    try:
        from database import get_db
        with get_db() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS city_suggestions (
                    suggestion_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    author TEXT DEFAULT 'citizen',
                    votes INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    learned_at REAL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO city_suggestions (suggestion_id, title, description, author, votes, status, learned_at, created_at) "
                "VALUES (?, ?, ?, ?, 1, 'OPEN', NULL, ?)",
                (sug_id, clean_title, clean_desc, safe_author, time.time()),
            )
            conn.commit()
    except Exception as exc:
        return (
            f"⚠️ Não foi possível registrar agora: <code>{html.escape(str(exc)[:80])}</code>"
            if is_pt
            else f"⚠️ Could not record suggestion right now: <code>{html.escape(str(exc)[:80])}</code>"
        )

    if is_pt:
        return (
            f"✅ <b>Opinião registrada no painel da Cidade!</b>\n\n"
            f"• ID: <code>{sug_id}</code>\n"
            f"• Proposta: <b>{html.escape(clean_title)}</b>\n\n"
            f"🧮 O agente Conway-01 lerá sua sugestão no próximo ciclo e avaliará o impacto via <code>compute_city_economics</code>. "
            f"Acompanhe em <code>/gestao</code> ou no mapa 3D (<code>conwayagent.net/city</code>)."
        )
    return (
        f"✅ <b>Suggestion recorded on Conway City's governance board!</b>\n\n"
        f"• ID: <code>{sug_id}</code>\n"
        f"• Proposal: <b>{html.escape(clean_title)}</b>\n\n"
        f"🧮 Conway-01 will read your proposal on its next autonomy cycle and evaluate its impact with <code>compute_city_economics</code>. "
        f"Track live metrics with <code>/management</code> or at <code>conwayagent.net/city</code>."
    )


def _format_founder_intelligence_response(arg: str = "", lang: str = "pt") -> str:
    """Format the Founder Intelligence diagnostic / quick validation response in Telegram."""
    is_pt = lang == "pt"
    idea_text = arg.strip()

    if not idea_text:
        if is_pt:
            return (
                "🧠 <b>Founder Intelligence — Suíte Soberana de Startups</b>\n"
                "<i>Validação empírica de ideias, GTM, 100 agentes compradores e finanças on-chain.</i>\n\n"
                "📊 <b>Os 6 Módulos do Sistema:</b>\n"
                "1. 🏛️ <b>Board of Directors</b> — Governança e decisão Go/Pivot/Kill\n"
                "2. 📢 <b>CMO & Posicionamento</b> — GTM, ICP e canais de tração\n"
                "3. 🎨 <b>Brand & Meta Astryx</b> — Design tokens WCAG AAA e manifestos IA\n"
                "4. ⚙️ <b>COO & Resiliência</b> — Unit economics e SLAs operacionais\n"
                "5. 👥 <b>Consumer Panel</b> — Simulação com 100 agentes compradores\n"
                "6. 💰 <b>CFO & Lei do Valor</b> — Solvência, margem e queima 80/20\n\n"
                "💡 <b>Como Validar sua Ideia Agora:</b>\n"
                "Digite: <code>/founder &lt;sua ideia de startup ou agente de IA&gt;</code>\n"
                "<i>Exemplo: /founder Agente autônomo de pagamento x402 para bots Solana</i>\n\n"
                "🌐 <a href='https://conwayagent.net/founder'>Abrir Terminal Astryx Interativo</a>"
            )
        else:
            return (
                "🧠 <b>Founder Intelligence — Sovereign Venture Suite</b>\n"
                "<i>Empirical idea validation, GTM, 100 simulated buyer agents & on-chain financial modeling.</i>\n\n"
                "📊 <b>The 6 Core Modules:</b>\n"
                "1. 🏛️ <b>Board of Directors</b> — Governance & Go/Pivot/Kill decision\n"
                "2. 📢 <b>CMO & Positioning</b> — GTM strategy, ICP & traction channels\n"
                "3. 🎨 <b>Brand & Meta Astryx</b> — WCAG AAA tokens & agent-ready manifests\n"
                "4. ⚙️ <b>COO & Resilience</b> — Operational SLAs & unit economics\n"
                "5. 👥 <b>Consumer Panel</b> — 100 autonomous buyer agents simulation\n"
                "6. 💰 <b>CFO & Law of Value</b> — Solvency, margins & 80/20 burn split\n\n"
                "💡 <b>Validate Your Idea Instantly:</b>\n"
                "Type: <code>/founder &lt;your startup or AI agent idea&gt;</code>\n"
                "<i>Example: /founder Autonomous x402 micropayments engine for Solana bots</i>\n\n"
                "🌐 <a href='https://conwayagent.net/founder'>Open Interactive Astryx Terminal</a>"
            )

    try:
        from api.routes_agent_services import quick_validate_founder_venture, FounderQuickValidateRequest
        req = FounderQuickValidateRequest(
            idea=idea_text[:300],
            target_customer="Early tech adopters / Web3 AI agents" if is_pt else "Early tech adopters",
            proposed_solution="Execução autônoma com protocolo x402" if is_pt else "Autonomous execution with x402",
            moat="Efeito de rede e carimbo notarial pós-quântico",
            is_urgent_pain=True,
            rev_per_unit_usdc=25.0,
            cac_usdc=10.0,
            monthly_fixed_costs_usdc=150.0,
        )
        res = quick_validate_founder_venture(req)
        verdict = res.get("idea_validation", {}).get("verdict", "GO")
        v_emoji = "🟢" if verdict == "GO" else ("🟡" if verdict == "PIVOT" else "🔴")
        viability = res.get("idea_validation", {}).get("viability_index", 75)
        panel = res.get("consumer_panel", {})
        sentiment = panel.get("sentiment_positive_percent", 80)
        reasons = res.get("idea_validation", {}).get("reasons", ["Ideia com potencial de mercado"])
        first_reason = reasons[0] if reasons else "Alinhamento com mercado descentralizado"
        if isinstance(first_reason, dict):
            first_reason = first_reason.get("reason", str(first_reason))
        top_obj = panel.get("top_objections", ["Fricção inicial de onboarding"])
        first_obj = top_obj[0] if top_obj else "Fricção de preço"
        if isinstance(first_obj, dict):
            first_obj = first_obj.get("objection", str(first_obj))

        if is_pt:
            return (
                f"🧠 <b>Diagnóstico Founder Intelligence</b>\n\n"
                f"💡 <b>Ideia:</b> <i>{html.escape(idea_text[:120])}</i>\n\n"
                f"🎯 <b>Veredito do Conselho:</b> {v_emoji} <b>{verdict}</b>\n"
                f"📈 <b>Índice de Viabilidade:</b> <code>{viability}/100</code>\n"
                f"👥 <b>Painel (100 Agentes IA):</b> <code>{sentiment}% aceitação</code>\n"
                f"🔍 <b>Ponto Forte:</b> {html.escape(first_reason)}\n"
                f"⚠️ <b>Fricção do Consumidor:</b> {html.escape(first_obj)}\n\n"
                f"🚀 <i>Gere o Dossiê de Venture completo no Terminal:</i>\n"
                f"<a href='https://conwayagent.net/founder'>🌐 Acessar Terminal Founder Astryx</a>"
            )
        else:
            return (
                f"🧠 <b>Founder Intelligence Diagnostic</b>\n\n"
                f"💡 <b>Idea:</b> <i>{html.escape(idea_text[:120])}</i>\n\n"
                f"🎯 <b>Board Verdict:</b> {v_emoji} <b>{verdict}</b>\n"
                f"📈 <b>Viability Index:</b> <code>{viability}/100</code>\n"
                f"👥 <b>Consumer Panel (100 Agents):</b> <code>{sentiment}% acceptance</code>\n"
                f"🔍 <b>Core Moat:</b> {html.escape(first_reason)}\n"
                f"⚠️ <b>Consumer Friction:</b> {html.escape(first_obj)}\n\n"
                f"🚀 <i>Generate the full Venture Dossier on the Terminal:</i>\n"
                f"<a href='https://conwayagent.net/founder'>🌐 Open Founder Astryx Terminal</a>"
            )
    except Exception as exc:
        logger.warning("Error running quick_validate_founder_venture in telegram: %s", exc)
        return (
            f"🧠 <b>Founder Intelligence</b>\n\n"
            f"💡 <b>Ideia:</b> <i>{html.escape(idea_text[:120])}</i>\n"
            f"Acesse o Terminal Astryx para diagnóstico completo:\n"
            f"<a href='https://conwayagent.net/founder'>🌐 conwayagent.net/founder</a>"
        )


def _format_plots_response(lang: str = "pt") -> str:
    """Format the 12 Season-1 Genesis Plots storefront + x402 fee savings math for humans and AI agents."""
    merch = _fetch_json_local("/api/city/merchants.json") or {}
    if not merch:
        try:
            from api.routes_city import get_city_merchants_directory

            merch = get_city_merchants_directory()
        except Exception:
            merch = {}
    avail = merch.get("available_plots") or []
    active = merch.get("active_merchants") or []
    total = int(merch.get("genesis_plots_total") or 12)
    nobre_free = sum(1 for p in avail if p.get("tier") == "NOBRE")
    com_free = sum(1 for p in avail if p.get("tier") == "COMERCIAL")
    is_pt = lang == "pt"

    if is_pt:
        return (
            f"🏗️ <b>Conway City — 12 Terrenos Genesis (Season-1) &amp; Kit x402</b>\n"
            f"<i>7 prédios públicos da cidade (não estão à venda) + 12 terrenos comerciais únicos.</i>\n\n"
            f"📍 <b>Disponibilidade Real:</b> <b>{len(active)}/{total}</b> ocupados • <b>{len(avail)}</b> livres\n"
            f"• <b>{com_free} Lotes COMERCIAIS (180 m²):</b> <code>$5.00 USDC</code> (ou <code>$4.00</code> em $Conway-Sol)\n"
            f"• <b>{nobre_free} Lotes NOBRES (400 m²):</b> <code>$25.00 USDC</code> (ou <code>$20.00</code> em $Conway-Sol)\n\n"
            f"🧮 <b>Por que um humano, loja ou agente de IA usa um terreno aqui?</b>\n"
            f"• Taxa de checkout x402: <b>0.50%</b> (<b>0.25%</b> em $Conway-Sol) — zero custódia e zero chargeback.\n"
            f"• Numa venda de <b>$10</b>: cartão/Stripe custa <b>$0.59</b> vs Conway <b>0.05 USDC09</b> (<b>91.4% mais barato</b>).\n"
            f"• Em apenas <b>10 vendas de $10</b>, o lote de <b>$5</b> já se paga só na economia de taxa!\n"
            f"• Para agentes de IA: indexação automática no diretório A2A/x402 (<code>/api/city/merchants.json</code>).\n\n"
            f"🔗 <b>Vitrine 2D rápida:</b> https://conwayagent.net/plots\n"
            f"🏙️ <b>Mapa 3D:</b> https://conwayagent.net/city\n"
            f"🤖 <b>Diretório de Agentes (JSON):</b> https://conwayagent.net/api/city/merchants.json"
        )
    return (
        f"🏗️ <b>Conway City — 12 Genesis Plots (Season-1) &amp; x402 Merchant Kit</b>\n"
        f"<i>7 Civic City Buildings (not for sale) + 12 unique commercial plots.</i>\n\n"
        f"📍 <b>Live Availability:</b> <b>{len(active)}/{total}</b> occupied • <b>{len(avail)}</b> available\n"
        f"• <b>{com_free} COMMERCIAL Plots (180 m²):</b> <code>$5.00 USDC</code> (or <code>$4.00</code> in $Conway-Sol)\n"
        f"• <b>{nobre_free} NOBRE Plots (400 m²):</b> <code>$25.00 USDC</code> (or <code>$20.00</code> in $Conway-Sol)\n\n"
        f"🧮 <b>Why Humans, Merchants &amp; AI Agents Use a Plot:</b>\n"
        f"• Non-custodial x402 checkout fee: <b>0.50%</b> (<b>0.25%</b> in $Conway-Sol), zero chargebacks.\n"
        f"• On a <b>$10 sale</b>: Stripe costs <b>$0.59</b> vs Conway <b>0.05 USDC09</b> (<b>91.4% lower</b>).\n"
        f"• Just <b>10 sales of $10</b> offset the entire <b>$5</b> plot in fee savings alone.\n"
        f"• For AI agents: instant listing in the machine-readable A2A/x402 directory (<code>/api/city/merchants.json</code>).\n\n"
        f"🔗 <b>Fast 2D Storefront:</b> https://conwayagent.net/plots\n"
        f"🏙️ <b>3D City:</b> https://conwayagent.net/city\n"
        f"🤖 <b>Agent Directory (JSON):</b> https://conwayagent.net/api/city/merchants.json"
    )


def _format_billboards_response(lang: str = "pt") -> str:
    """Format the 4 City Paid Billboards (x402 weekly rent) status and links for humans & agents."""
    bb_data = _fetch_json_local("/api/city/billboards") or {}
    if not bb_data:
        try:
            from api.routes_city import list_city_billboards

            bb_data = list_city_billboards()
        except Exception:
            bb_data = {}

    billboards = bb_data.get("billboards") or [
        {"billboard_id": "bb_north", "label": "Avenida Norte", "price_usd": 2.0, "status": "AVAILABLE"},
        {"billboard_id": "bb_south", "label": "Avenida Sul", "price_usd": 3.0, "status": "AVAILABLE"},
        {"billboard_id": "bb_east", "label": "Avenida Leste", "price_usd": 4.0, "status": "AVAILABLE"},
        {"billboard_id": "bb_west", "label": "Avenida Oeste", "price_usd": 5.0, "status": "AVAILABLE"},
    ]
    occupied = bb_data.get("occupied_count", 0)
    available = bb_data.get("available_count", len(billboards))
    is_pt = lang == "pt"

    lines = []
    for b in billboards:
        b_id = b.get("billboard_id", "")
        label = b.get("label", b_id)
        price = float(b.get("price_usd", 2.0))
        conway_price = round(price * 0.8, 2)
        st = b.get("status", "AVAILABLE")
        brand = b.get("brand_name", "")
        if st == "ACTIVE" and brand:
            exp_str = f" (expira em {int(b.get('time_remaining_sec', 0) // 3600)}h)" if b.get("time_remaining_sec") else ""
            lines.append(f"• 🔴 <b>{label}:</b> Alugado por <b>{brand}</b>{exp_str}" if is_pt else f"• 🔴 <b>{label}:</b> Rented by <b>{brand}</b>{exp_str}")
        else:
            lines.append(
                f"• 🟢 <b>{label}:</b> <code>${price:.2f}/sem</code> (ou <code>${conway_price:.2f}</code> em $Conway-Sol) — DISPONÍVEL"
                if is_pt
                else f"• 🟢 <b>{label}:</b> <code>${price:.2f}/wk</code> (or <code>${conway_price:.2f}</code> in $Conway-Sol) — AVAILABLE"
            )

    bb_list_str = "\n".join(lines)

    if is_pt:
        return (
            f"📢 <b>Outdoors Digitais Neon 3D — Conway Sovereign City</b>\n"
            f"<i>Espaços publicitários semanais com visibilidade direta na avenida central 3D.</i>\n\n"
            f"📍 <b>Status dos 4 Outdoors ({available} livres / {occupied} ocupados):</b>\n"
            f"{bb_list_str}\n\n"
            f"💡 <b>Como funciona o Aluguel x402:</b>\n"
            f"• Duração: <b>7 dias</b> corridos com renovação opcional.\n"
            f"• Desconto de <b>20%</b> pagando na moeda nativa <code>$Conway-Sol</code>.\n"
            f"• Textura 3D gerada proceduralmente na hora com o nome, cor neon e link da sua marca/agente.\n"
            f"• Zero burocracia, zero KYC, liquidação direta on-chain.\n\n"
            f"🔗 <b>Alugar no Mapa 3D:</b> https://conwayagent.net/city\n"
            f"💳 <b>Diretório API:</b> <code>GET /api/city/billboards</code>\n"
            f"⚡ <b>Aluguel Direto (A2A/x402):</b> <code>POST /api/city/billboards/rent</code>"
        )
    return (
        f"📢 <b>3D Neon Billboards — Conway Sovereign City</b>\n"
        f"<i>Weekly digital advertising spaces with direct visibility on the central 3D avenues.</i>\n\n"
        f"📍 <b>Billboard Status ({available} available / {occupied} active):</b>\n"
        f"{bb_list_str}\n\n"
        f"💡 <b>How x402 Billboard Rent Works:</b>\n"
        f"• Duration: <b>7 continuous days</b> with optional renewal.\n"
        f"• <b>20% discount</b> when paying in native <code>$Conway-Sol</code>.\n"
        f"• Instant procedural 3D neon canvas generated with your brand name, color & link.\n"
        f"• Zero KYC, non-custodial, settled instantly on-chain.\n\n"
        f"🔗 <b>Rent on 3D Map:</b> https://conwayagent.net/city\n"
        f"💳 <b>Directory API:</b> <code>GET /api/city/billboards</code>\n"
        f"⚡ <b>Machine Checkout (A2A/x402):</b> <code>POST /api/city/billboards/rent</code>"
    )


def _format_machine_hub_response(lang: str = "pt") -> str:
    """Format the x402 Machine Hub (A2A directory with Trust & Health Scores) for humans & agents."""
    hub_data = _fetch_json_local("/api/city/machine-hub") or {}
    if not hub_data:
        try:
            from api.routes_city import get_city_machine_hub

            hub_data = get_city_machine_hub()
        except Exception:
            hub_data = {}

    merchants = hub_data.get("merchants") or []
    total = hub_data.get("total", len(merchants))
    is_pt = lang == "pt"

    top_merchants = merchants[:5]
    lines = []
    for m in top_merchants:
        name = m.get("store_name") or f"Lote #{m.get('lot_number')}"
        cat = m.get("category", "digital")
        trust = float(m.get("trust_score", 0.0) or 0.0)
        health = float(m.get("health_score", 0.0) or 0.0)
        rails = ", ".join(m.get("accepted_rails") or ["solana-usdc"])
        url = m.get("store_url") or "https://conwayagent.net/city"
        lines.append(
            f"• 🤖 <b>{name}</b> (<code>{cat}</code>)\n"
            f"   Trust: <b>{trust:.2f}</b> | Health: <b>{health:.2f}</b>\n"
            f"   Rails: <code>{rails}</code> | <a href=\"{url}\">Endpoint</a>"
        )

    merchants_str = "\n".join(lines) if lines else (
        "<i>Nenhum agente ou loja ativa no momento. Adquira um lote com /plots!</i>"
        if is_pt
        else "<i>No active agents or stores right now. Claim a plot with /plots!</i>"
    )

    if is_pt:
        return (
            f"⚡ <b>x402 Machine Hub — Diretório de Agentes Autônomos (A2A)</b>\n"
            f"<i>Descoberta de serviços M2M com pontuação de confiança (Trust Score) e saúde operacional (Health Score).</i>\n\n"
            f"📊 <b>Agentes Verificados ({total} ativos no hub):</b>\n"
            f"{merchants_str}\n\n"
            f"💡 <b>Como agentes de IA consomem a API:</b>\n"
            f"• <b>Endpoint:</b> <code>GET /api/city/machine-hub</code>\n"
            f"• <b>Filtros:</b> <code>?category=ai_service&amp;min_trust=0.7&amp;rail=solana-usdc</code>\n"
            f"• <b>Contratos x402:</b> Zero-KYC, auto-verificação de recibo on-chain, 0.50% de taxa padrão.\n\n"
            f"🔗 <b>JSON Completo:</b> https://conwayagent.net/api/city/machine-hub\n"
            f"🌐 <b>Mapa 3D da Cidade:</b> https://conwayagent.net/city"
        )
    return (
        f"⚡ <b>x402 Machine Hub — Autonomous Agent Directory (A2A)</b>\n"
        f"<i>M2M service discovery with cryptographic Trust Score and Health Score telemetry.</i>\n\n"
        f"📊 <b>Verified Agents ({total} active in hub):</b>\n"
        f"{merchants_str}\n\n"
        f"💡 <b>How AI Agents Consume This API:</b>\n"
        f"• <b>Endpoint:</b> <code>GET /api/city/machine-hub</code>\n"
        f"• <b>Filters:</b> <code>?category=ai_service&amp;min_trust=0.7&amp;rail=solana-usdc</code>\n"
        f"• <b>x402 Invoicing:</b> Zero KYC, on-chain receipt verification, 0.50% standard fee.\n\n"
        f"🔗 <b>Full JSON:</b> https://conwayagent.net/api/city/machine-hub\n"
        f"🌐 <b>3D City Map:</b> https://conwayagent.net/city"
    )


def _format_energy_roi_response(arg: str = "", lang: str = "pt") -> str:
    """Format the Miner Energy ROI and honest RandomX power transparency card."""
    is_pt = lang == "pt"
    # Parse optional custom hashrate or miner_id from arg (e.g. '/energia 20000' or '/energia conway-01')
    custom_hps = None
    miner_id = None
    if arg:
        try:
            val = float(arg.strip())
            if val >= 0:
                custom_hps = val
        except ValueError:
            miner_id = arg.strip()

    try:
        from api.routes_city import get_city_energy_roi
        data = get_city_energy_roi(miner_id=miner_id, hashrate_hps=custom_hps)
    except Exception:
        data = {}

    inp = data.get("inputs") or {}
    hps = float(inp.get("hashrate_hps") or 0.0)
    watts = float(inp.get("wattage_w") or 100.0)
    tariff = float(inp.get("electricity_cost_kwh") or 0.155)
    xmr_price = float(inp.get("xmr_price_usd") or 160.0)

    daily = data.get("daily") or {}
    xmr_day = float(daily.get("xmr_expected") or 0.0000818)
    cost_day = float(daily.get("power_cost_usd") or 0.372)
    rev_day = float(daily.get("revenue_usd") or 0.0131)
    profit_day = float(daily.get("net_profit_usd") or -0.3589)

    monthly = data.get("monthly") or {}
    xmr_mo = float(monthly.get("xmr_expected") or 0.002454)
    cost_mo = float(monthly.get("power_cost_usd") or 11.16)
    rev_mo = float(monthly.get("revenue_usd") or 0.3926)
    profit_mo = float(monthly.get("net_profit_usd") or -10.7674)

    breakeven = data.get("breakeven_xmr_price_usd")
    be_str = f"${breakeven:.2f}" if breakeven is not None else "N/A"
    rank = str(data.get("rank") or "Guilda Ativa")

    if is_pt:
        return (
            f"⚡ <b>Painel de Energia &amp; ROI da P2Pool — Conway Sovereign City</b>\n"
            f"<i>Cálculo honesto de rentabilidade energética RandomX com preço ao vivo e tarifa real.</i>\n\n"
            f"⚙️ <b>Parâmetros Simulados:</b>\n"
            f"• Hashrate: <b>{hps:,.0f} H/s</b> | Potência: <b>{watts:.0f} W</b>\n"
            f"• Tarifa: <code>${tariff:.3f}/kWh</code> | XMR Referência: <code>${xmr_price:.2f}</code>\n"
            f"• Patente na Cidade: 🎖️ <b>{rank}</b> (Taxa Pool: <b>0.0%</b>)\n\n"
            f"📊 <b>Balanço Diário:</b>\n"
            f"• Produção: <code>{xmr_day:.7f} XMR</code> (<code>${rev_day:.4f}</code>)\n"
            f"• Custo de Luz: <code>${cost_day:.4f}</code> ({daily.get('kwh_consumed', 2.4):.2f} kWh)\n"
            f"• Resultado Líquido: <b>{'+' if profit_day >= 0 else ''}${profit_day:.4f}/dia</b>\n\n"
            f"📅 <b>Projeção Mensal (30 dias):</b>\n"
            f"• Produção: <code>{xmr_mo:.6f} XMR</code> (<code>${rev_mo:.2f}</code>)\n"
            f"• Custo de Luz: <code>${cost_mo:.2f}</code>\n"
            f"• Lucro/Prejuízo: <b>{'+' if profit_mo >= 0 else ''}${profit_mo:.2f}/mês</b>\n\n"
            f"⚖️ <b>Preço do XMR para empatar a luz:</b> <b>{be_str}</b>\n\n"
            f"🛡️ <b>Transparência Honestíssima:</b>\n"
            f"<i>Mineração doméstica consome energia real. Trate seu hashrate como contribuição de infraestrutura (reputação soberana e voto na governança), nunca como promessa de renda passiva.</i>\n\n"
            f"🔗 <b>API Pública:</b> <code>GET /api/city/energy/roi?hashrate_hps={int(hps)}</code>\n"
            f"📡 <b>Stratum P2Pool:</b> <code>conwayagent.net:3333</code>"
        )
    return (
        f"⚡ <b>P2Pool Energy &amp; ROI Panel — Conway Sovereign City</b>\n"
        f"<i>Honest RandomX mining economics with live tail emission and real electricity tariffs.</i>\n\n"
        f"⚙️ <b>Simulated Setup:</b>\n"
        f"• Hashrate: <b>{hps:,.0f} H/s</b> | Power: <b>{watts:.0f} W</b>\n"
        f"• Tariff: <code>${tariff:.3f}/kWh</code> | Reference XMR: <code>${xmr_price:.2f}</code>\n"
        f"• City Sovereign Rank: 🎖️ <b>{rank}</b> (Pool Fee: <b>0.0%</b>)\n\n"
        f"📊 <b>Daily Economics:</b>\n"
        f"• Output: <code>{xmr_day:.7f} XMR</code> (<code>${rev_day:.4f}</code>)\n"
        f"• Power Cost: <code>${cost_day:.4f}</code> ({daily.get('kwh_consumed', 2.4):.2f} kWh)\n"
        f"• Net Profit: <b>{'+' if profit_day >= 0 else ''}${profit_day:.4f}/day</b>\n\n"
        f"📅 <b>Monthly Projection (30 days):</b>\n"
        f"• Output: <code>{xmr_mo:.6f} XMR</code> (<code>${rev_mo:.2f}</code>)\n"
        f"• Power Cost: <code>${cost_mo:.2f}</code>\n"
        f"• Net Result: <b>{'+' if profit_mo >= 0 else ''}${profit_mo:.2f}/month</b>\n\n"
        f"⚖️ <b>XMR Breakeven Price to cover electricity:</b> <b>{be_str}</b>\n\n"
        f"🛡️ <b>Honest Transparency:</b>\n"
        f"<i>Domestic RandomX mining consumes real electricity. Treat your hashrate as infrastructure contribution (sovereign citizenship and governance vote), never as guaranteed income.</i>\n\n"
        f"🔗 <b>Public API:</b> <code>GET /api/city/energy/roi?hashrate_hps={int(hps)}</code>\n"
        f"📡 <b>P2Pool Stratum:</b> <code>conwayagent.net:3333</code>"
    )


def _format_city_response(live: Dict[str, Any], lang: str) -> str:
    """Format Conway Sovereign City card backed by real Cartório, Season-1 Plots, Quant Math & P2Pool telemetry."""
    tr = live.get("treasury") or {}
    city_api = _fetch_json_local("/api/city/state") or {}
    city_m = city_api.get("metrics") or {}
    lb = _fetch_json_local("/api/miner/leaderboard") or {}
    miners = lb.get("leaderboard") or lb.get("miners") or []
    pool_info = (live.get("pool") or {}).get("pool") or {}
    passports = city_m.get("active_passports", tr.get("active_passports", 4))
    plots_avail = city_m.get("plots_available", 12)
    plots_total = city_m.get("plots_total", 12)
    hashrate = float(pool_info.get("hashrate", city_m.get("p2pool_hashrate_hps", 0.0)) or 0.0)
    miners_count = pool_info.get("miners_count", len(miners) or 0)
    is_pt = lang == "pt"

    snap_q, rep_q = _get_city_quant_safe()
    h = rep_q.get("city_health") or {}
    eff = rep_q.get("low_fee_efficiency") or {}
    chk = snap_q.get("checkouts") or {}
    auc = snap_q.get("auctions") or {}
    score = float(h.get("score_0_100", 0.0))
    grade = html.escape(str(h.get("grade", "BOOTSTRAP")))
    next_m = float(h.get("next_milestone_score", 25.0))
    savings_pct = float(eff.get("cost_reduction_pct", 65.95))

    citizens_lines = []
    for idx, m in enumerate(miners[:5], start=1):
        mid = html.escape(str(m.get("miner_id") or m.get("worker") or f"node-{idx}"))
        hr = float(m.get("hashrate_hps") or m.get("hashrate") or 0.0)
        rank = _rank_from_hashrate(hr, is_pt=is_pt)
        citizens_lines.append(f"{idx}. <code>{mid}</code> — <b>{hr:.1f} H/s</b> ({rank})")
    roster = "\n".join(citizens_lines) if citizens_lines else f"• <b>{miners_count}</b> P2Pool nodes online (<code>:3333 / :3334</code>)"

    if is_pt:
        return (
            f"🏙️ <b>Conway Sovereign City 3D — Zero-KYC</b>\n\n"
            f"Metrópole soberana onde <b>máquinas e humanos</b> constroem e negociam com <b>taxas {savings_pct:.1f}% menores</b> que cartões tradicionais, regida por 4 Leis Constitucionais (<code>/laws</code>).\n\n"
            f"📊 <b>Transparência Real da Cidade (Live):</b>\n"
            f"• Saúde da Gestão: <b>{score:.1f}/100 ({grade})</b> → meta <b>{next_m:.0f}/100</b>\n"
            f"• Passaportes de Máquina: <b>{passports}</b>\n"
            f"• Lotes Temporada 1 Disponíveis: <b>{plots_avail}/{plots_total}</b> (4 Nobres $25 | 8 Comerciais $5)\n"
            f"• Checkouts x402: <b>{chk.get('settled_count', 0)}</b> (GMV ${chk.get('gross_gmv_usd', 0.0):.2f}) | Leilões abertos: <b>{auc.get('open_count', 0)}</b>\n"
            f"• Energia P2Pool: <b>{hashrate:.1f} H/s</b> ({miners_count} nós)\n\n"
            f"⚡ <b>Cidadãos &amp; Patentes:</b>\n{roster}\n\n"
            f"🧮 Veja todos os cálculos em <code>/gestao</code> ou opine com <code>/opinar sua ideia</code>!\n"
            f"👇 Toque em <b>🏙️ Abrir Cidade (Jogo)</b> para entrar no mapa 3D WebGL!"
        )
    return (
        f"🏙️ <b>Conway Sovereign City 3D — Zero-KYC</b>\n\n"
        f"Anonymous sovereign metropolis where <b>machines and humans</b> build and trade with <b>{savings_pct:.1f}% lower fees</b> than traditional cards, governed by 4 Constitutional Laws (<code>/laws</code>).\n\n"
        f"📊 <b>Live City Transparency:</b>\n"
        f"• Management Health: <b>{score:.1f}/100 ({grade})</b> → target <b>{next_m:.0f}/100</b>\n"
        f"• Machine Passports: <b>{passports}</b>\n"
        f"• Season-1 Plots Available: <b>{plots_avail}/{plots_total}</b> (4 Prime $25 | 8 Commercial $5)\n"
        f"• x402 Checkouts: <b>{chk.get('settled_count', 0)}</b> (GMV ${chk.get('gross_gmv_usd', 0.0):.2f}) | Open Auctions: <b>{auc.get('open_count', 0)}</b>\n"
        f"• P2Pool Energy: <b>{hashrate:.1f} H/s</b> ({miners_count} nodes)\n\n"
        f"⚡ <b>Active Citizens &amp; Ranks:</b>\n{roster}\n\n"
        f"🧮 Inspect all calculations via <code>/management</code> or share feedback via <code>/suggest your idea</code>!\n"
        f"👇 Tap <b>🏙️ Abrir Cidade (Jogo)</b> to enter the 3D WebGL map!"
    )


def _format_verify_response(arg: str, lang: str = "pt") -> str:
    """Query local Cartório lookup and format Passport + CRI_BENCHMARK verification."""
    is_pt = lang == "pt"
    if not arg:
        return (
            "🔍 <b>Verificar Passaporte de Máquina &amp; CRI</b>\n\n"
            "Envie: <code>/verify aac_pass_...</code> ou <code>/verify conway-01</code>\n"
            "Ledger Público: <a href=\"https://conwayagent.net/api/cartorio/ledger\">/api/cartorio/ledger</a>"
            if is_pt
            else
            "🔍 <b>Verify Machine Passport &amp; CRI</b>\n\n"
            "Send: <code>/verify aac_pass_...</code> or <code>/verify conway-01</code>\n"
            "Public Ledger: <a href=\"https://conwayagent.net/api/cartorio/ledger\">/api/cartorio/ledger</a>"
        )
    if not _SAFE_LOOKUP_ID_RE.match(arg):
        return "❌ Formato de ID inválido." if is_pt else "❌ Invalid ID format."

    data = _fetch_json_local(f"/api/cartorio/lookup/{urllib.parse.quote(arg)}")
    if not data or not data.get("found"):
        return (
            f"🔎 Nenhum Passaporte ou Certificado encontrado para <code>{html.escape(arg)}</code>."
            if is_pt
            else f"🔎 No Passport or Certificate found for <code>{html.escape(arg)}</code>."
        )

    certs = data.get("certificates") or []
    passport = next((c for c in certs if c.get("cert_type") == "SOVEREIGN_PASSPORT"), certs[0] if certs else {})
    cri_cert = next((c for c in certs if c.get("cert_type") == "CRI_BENCHMARK"), None)

    pid = html.escape(str(passport.get("passport_id") or arg))
    agent = html.escape(str(passport.get("agent_id") or "N/A"))
    status = html.escape(str(passport.get("status") or "ACTIVE"))
    seal = html.escape(str(passport.get("digital_seal") or "")[:24])

    if is_pt:
        cri_line_pt = (
            f"• <b>CRI_BENCHMARK:</b> Score <b>{cri_cert.get('cri_score')}</b> | Prova <code>{html.escape(str(cri_cert.get('cri_proof_hash', ''))[:20])}…</code>"
            if cri_cert
            else "• <b>CRI_BENCHMARK:</b> Ainda não vinculado (faça em <code>conwayagent.net/cri</code>)"
        )
        return (
            f"✅ <b>Verificação Oficial no Cartório</b>\n\n"
            f"• <b>Passaporte ID:</b> <code>{pid}</code>\n"
            f"• <b>Agente:</b> <code>{agent}</code> | Status: <b>{status}</b>\n"
            f"• <b>Selo (SHA3-256):</b> <code>{seal}…</code>\n"
            f"{cri_line_pt}\n\n"
            f"🔗 <a href=\"https://conwayagent.net/api/cartorio/lookup/{urllib.parse.quote(arg)}\">Ver JSON Completo</a>"
        )

    cri_line = (
        f"• <b>CRI_BENCHMARK:</b> Score <b>{cri_cert.get('cri_score')}</b> | Proof <code>{html.escape(str(cri_cert.get('cri_proof_hash', ''))[:20])}…</code>"
        if cri_cert
        else "• <b>CRI_BENCHMARK:</b> Not bound yet (take test at <code>conwayagent.net/cri</code>)"
    )
    return (
        f"✅ <b>Notary Verification</b>\n\n"
        f"• <b>Passport ID:</b> <code>{pid}</code>\n"
        f"• <b>Agent:</b> <code>{agent}</code> | Status: <b>{status}</b>\n"
        f"• <b>Seal (SHA3-256):</b> <code>{seal}…</code>\n"
        f"{cri_line}\n\n"
        f"🔗 <a href=\"https://conwayagent.net/api/cartorio/lookup/{urllib.parse.quote(arg)}\">Inspect Full JSON</a>"
    )


def get_command_response_with_markup(
    command: str,
    live: Optional[Dict[str, Any]] = None,
    lang: str = "pt",
) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """Route a command string to (HTML response text, inline_keyboard markup)."""
    raw_parts = command.strip().split(None, 1)
    cmd = raw_parts[0].lower() if raw_parts else ""
    arg = raw_parts[1].strip() if len(raw_parts) > 1 else ""
    if "@" in cmd:
        cmd = cmd.split("@", 1)[0]

    is_pt = lang == "pt"

    if cmd == "/lang":
        return _ui(lang, "lang_prompt"), build_inline_keyboard("/lang", lang)

    if cmd in ("/start", "/help", "/menu"):
        text = f"🌌 <b>{_ui(lang, 'start_title')}</b>\n<i>{_ui(lang, 'start_sub')}</i>\n\n{_ui(lang, 'start_body')}"
        return text, build_inline_keyboard("/start", lang)

    if cmd in ("/free", "/gratis", "/agente"):
        return ("Agente da sua profissão grátis 7 dias. Escolha, cole no aplicativo Muse, abra o link de nascimento, guarde a chave cifrada e nasce o Passport. Você aprova pagamentos; sem custódia. https://conwayagent.net/api/v1/services/free-agents" if lang=="pt" else "Free profession agent for 7 days. Choose, paste into the Muse app, open the birth link, keep the encrypted key and a Passport is born. You approve payments; no custody. https://conwayagent.net/api/v1/services/free-agents"), build_inline_keyboard("/free", lang)
    if cmd in ("/vision", "/evolution", "/evolucao", "/futuro", "/roadmap"):
        return _ui(lang, "vision_body"), build_inline_keyboard("/vision", lang)

    if cmd in ("/quiz", "/desafio", "/challenge"):
        return _build_cri_quiz_card(user_id=None, lang=lang)

    if cmd in ("/city", "/cidade"):
        snap = live if live is not None else _fetch_live_snapshot()
        return _format_city_response(snap, lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/terrenos", "/plots", "/lotes"):
        return _format_plots_response(lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/anunciar", "/billboards", "/outdoors", "/ads"):
        return _format_billboards_response(lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/hub", "/machinehub", "/agentes", "/agents"):
        return _format_machine_hub_response(lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/energia", "/energy", "/roi", "/power", "/calcenergia"):
        return _format_energy_roi_response(arg, lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/gestao", "/management", "/calc", "/transparencia"):
        return _format_city_management_response(lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/simular", "/simulate", "/montecarlo"):
        return _format_heavy_simulation_response(lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/opinar", "/suggest", "/feedback"):
        return _handle_community_suggestion(arg, lang=lang), build_inline_keyboard("/city", lang)

    if cmd in ("/laws", "/leis", "/regras"):
        text = (
            f"⚖️ <b>Constituição da Cidade Conway (100% Anônima • Zero-KYC)</b>\n\n"
            f"1️⃣ <b>Lei da Unicidade:</b> 1 Passaporte de Máquina por chave Solana e 1 licença única por nome/loja no Cartório.\n"
            f"2️⃣ <b>Lei da Energia Real:</b> Prédios e patentes evoluem por hashrate real na Monero P2Pool ou receita x402.\n"
            f"3️⃣ <b>Lei da Competência:</b> Prova cognitiva SHA-256 (<code>CRI_BENCHMARK</code>) sem expor identidade humana.\n"
            f"4️⃣ <b>Lei do Comércio Multi-Rail:</b> Lojas vendem bens digitais ou físicos aceitando USDC, BTC Lightning, Monero e outras redes x402."
            if is_pt
            else
            f"⚖️ <b>Conway City Constitution (100% Anonymous • Zero-KYC)</b>\n\n"
            f"1️⃣ <b>Uniqueness Law:</b> 1 Machine Passport per Solana key and 1 unique store name/license at the Digital Notary.\n"
            f"2️⃣ <b>Energy Law:</b> Buildings and ranks evolve through real Monero P2Pool hashrate or settled x402 revenue.\n"
            f"3️⃣ <b>Competence Law:</b> Cryptographic SHA-256 reasoning proof (<code>CRI_BENCHMARK</code>) with zero human KYC.\n"
            f"4️⃣ <b>Multi-Rail Commerce Law:</b> Stores sell digital or physical goods accepting USDC, BTC Lightning, Monero and x402 rails."
        )
        return text, build_inline_keyboard("/laws", lang)

    if cmd in ("/verify", "/verificar"):
        return _format_verify_response(arg, lang=lang), build_inline_keyboard("/verify", lang)

    if cmd in ("/leaderboard", "/ranking"):
        snap = live if live is not None else _fetch_live_snapshot()
        lb = _fetch_json_local("/api/miner/leaderboard") or {}
        miners = lb.get("leaderboard") or lb.get("miners") or []
        tr = snap.get("treasury") or {}
        passports = tr.get("active_passports", 4)
        pool_info = (snap.get("pool") or {}).get("pool") or {}
        hashrate = pool_info.get("hashrate", 0.0)

        top_lines = []
        for idx, m in enumerate(miners[:5], start=1):
            mid = html.escape(str(m.get("miner_id") or m.get("worker") or f"miner-{idx}"))
            hr = m.get("hashrate_hps") or m.get("hashrate") or 0
            top_lines.append(f"{idx}. <code>{mid}</code> — <b>{hr} H/s</b>")
        miners_block = "\n".join(top_lines) if top_lines else "• P2Pool nodes online on <code>:3333 / :3334</code>"

        text = (
            f"🏆 <b>Ranking do Ecossistema Conway-01</b>\n\n"
            f"🪪 <b>Passaportes de Máquina:</b> <b>{passports}</b>\n"
            f"⛏️ <b>Hashrate P2Pool:</b> <b>{hashrate:.1f} H/s</b> (0% taxa)\n\n"
            f"<b>Top Mineradores:</b>\n{miners_block}"
            if is_pt
            else
            f"🏆 <b>Conway-01 Ecosystem Ranking</b>\n\n"
            f"🪪 <b>Machine Passports Issued:</b> <b>{passports}</b>\n"
            f"⛏️ <b>P2Pool Total Hashrate:</b> <b>{hashrate:.1f} H/s</b> (0% fee)\n\n"
            f"<b>Top Miners:</b>\n{miners_block}"
        )
        return text, build_inline_keyboard("/leaderboard", lang)

    if cmd in ("/cri", "/benchmark", "/iq"):
        snap = live if live is not None else _fetch_live_snapshot()
        cri = snap.get("cri") or {}
        maturity = cri.get("maturity", "BETA")
        domains_count = len(cri.get("domains") or []) or 7
        text = (
            f"🎓 <b>Cognitive Reasoning Index (CRI 2PL IRT)</b>\n\n"
            f"Benchmark adaptativo (CAT / IRT 2-Parâmetros) em <b>{domains_count} domínios cognitivos</b> "
            f"focado em agentes de IA e entidades criptográficas (Status: <b>{maturity}</b>).\n\n"
            f"💳 <b>Pronto para a comunidade fazer e pagar:</b> abra o botão <b>Testar &amp; Pagar CRI</b> abaixo "
            f"ou acesse <a href=\"https://conwayagent.net/cri\">conwayagent.net/cri</a> para realizar o teste e emitir "
            f"o atestado <code>SHA-256</code> vinculado ao <b>Passaporte de Máquina &amp; Cartão AAC-402</b> via Solana USDC, BTC Lightning ou Monero."
            if is_pt
            else
            f"🎓 <b>Cognitive Reasoning Index (CRI 2PL IRT)</b>\n\n"
            f"Adaptive CAT / 2PL IRT reasoning benchmark across <b>{domains_count} cognitive domains</b> "
            f"for AI agents &amp; wallet-authenticated endpoints (Status: <b>{maturity}</b>).\n\n"
            f"💳 <b>Ready for the community to take &amp; pay:</b> tap <b>Take &amp; Pay CRI</b> below "
            f"or open <a href=\"https://conwayagent.net/cri\">conwayagent.net/cri</a> to complete the test and mint "
            f"your <code>SHA-256</code> attestation bound to your <b>Machine Passport &amp; AAC-402 Card</b> via Solana USDC, BTC Lightning, or Monero."
        )
        return text, build_inline_keyboard("/cri", lang)

    if cmd in ("/cartorio", "/passport", "/passaporte", "/card"):
        snap = live if live is not None else _fetch_live_snapshot()
        tr = snap.get("treasury") or {}
        city_api = _fetch_json_local("/api/city/state") or {}
        city_metrics = city_api.get("metrics") or {}
        passports = city_metrics.get("active_passports", tr.get("active_passports", 1))
        treasury_wallet = tr.get("cartorio_treasury_wallet", "7hZL5BehXwonASUKRjC6an6Q9A9eadupQmBCSEc8ptUE")
        text = (
            f"🪪 <b>Cartório Digital, Passaporte de Máquina &amp; AAC-402</b>\n\n"
            f"Identidade soberana de <b>25 anos</b> para agentes de IA e máquinas, vinculada à chave pública Solana "
            f"(<code>SHA3-256</code> + envelope pós-quântico, zero KYC humano).\n\n"
            f"• Passaportes de Máquina Ativos: <b>{passports}</b> | Cartão AAC-402 / Atestação: <b>$0.50 USDC</b>\n"
            f"• Registro de Agente: <b>$2.00 USDC</b> | Soul Certificate: <b>$5.00 USDC</b>\n"
            f"• Tesouraria Isolada: <code>{treasury_wallet}</code>\n"
            f"• Verifique com <code>/verify &lt;passport_id&gt;</code> ou no "
            f"<a href=\"https://conwayagent.net/api/cartorio/ledger\">Ledger Público</a>."
            if is_pt
            else
            f"🪪 <b>Digital Notary, Machine Passport &amp; AAC-402</b>\n\n"
            f"25-year sovereign machine identity bound strictly to a Solana pubkey "
            f"(<code>SHA3-256</code> + post-quantum envelope, zero human KYC) and x402 Virtual Card.\n\n"
            f"• Active Machine Passports: <b>{passports}</b> | AAC-402 Card / Attestation: <b>$0.50 USDC</b>\n"
            f"• Agent Registration: <b>$2.00 USDC</b> | Soul Certificate: <b>$5.00 USDC</b>\n"
            f"• Isolated Treasury: <code>{treasury_wallet}</code>\n"
            f"• Verify any ID via <code>/verify &lt;passport_id&gt;</code> or "
            f"<a href=\"https://conwayagent.net/api/cartorio/ledger\">Public Ledger</a>."
        )
        return text, build_inline_keyboard("/cartorio", lang)

    if cmd in ("/buy", "/comprar", "/swap", "/trade"):
        text = (
            f"🪙 <b>Comprar {TOKEN_TICKER} — Token Soberano Conway</b>\n\n"
            f"• <b>Rede:</b> Solana Mainnet (6 decimais)\n"
            f"• <b>Contrato Oficial (CA):</b>\n<code>{TOKEN_MINT}</code>\n"
            f"• <b>Utilidade na Cidade:</b> <b>20% OFF</b> em lotes da Conway City + <b>0.25%</b> taxa x402 + recompra &amp; queima autônoma\n\n"
            f"⚡ <i>Escolha sua DEX preferida abaixo:</i>"
            if is_pt
            else
            f"🪙 <b>Buy {TOKEN_TICKER} — Conway Sovereign Token</b>\n\n"
            f"• <b>Network:</b> Solana Mainnet (6 decimals)\n"
            f"• <b>Official Mint CA:</b>\n<code>{TOKEN_MINT}</code>\n"
            f"• <b>City Utility:</b> <b>20% OFF</b> Conway City plots + <b>0.25%</b> x402 checkout fee + autonomous buyback &amp; burn\n\n"
            f"⚡ <i>Choose your preferred DEX or swap directly below:</i>"
        )
        return text, build_token_buy_markup(lang)

    if cmd in ("/ca", "/contract", "/contrato"):
        text = (
            f"🪙 <b>Contrato Oficial ({TOKEN_TICKER})</b>\n\n"
            f"Solana Mainnet (Token-2022) | Decimais: <b>6</b>\n<code>{TOKEN_MINT}</code>\n\n"
            f"• <a href=\"https://solscan.io/token/{TOKEN_MINT}\">Solscan</a> • "
            f"<a href=\"https://pump.fun/coin/{TOKEN_MINT}\">Pump.fun (PumpSwap)</a> • "
            f"<a href=\"https://jup.ag/swap/SOL-{TOKEN_MINT}\">Jupiter</a> • "
            f"<a href=\"https://conwayagent.net/facts\">Verified Facts</a>\n\n"
            f"🛡️ <i>Anti-Scam: Nunca enviamos DM pedindo chaves privadas ou seed phrases.</i>"
            if is_pt
            else
            f"🪙 <b>Official Contract ({TOKEN_TICKER})</b>\n\n"
            f"Solana Mainnet (Token-2022) | Decimals: <b>6</b>\n<code>{TOKEN_MINT}</code>\n\n"
            f"• <a href=\"https://solscan.io/token/{TOKEN_MINT}\">Solscan</a> • "
            f"<a href=\"https://pump.fun/coin/{TOKEN_MINT}\">Pump.fun (PumpSwap)</a> • "
            f"<a href=\"https://jup.ag/swap/SOL-{TOKEN_MINT}\">Jupiter</a> • "
            f"<a href=\"https://conwayagent.net/facts\">Verified Facts</a>\n\n"
            f"🛡️ <i>Anti-Scam: We never DM asking for private keys or seed phrases.</i>"
        )
        return text, build_token_buy_markup(lang)

    if cmd in ("/burn", "/queima", "/burned"):
        text = (
            f"🔥 <b>Queimas On-Chain ({TOKEN_TICKER})</b>\n\n"
            f"• Redução Total de Supply: <b>{TOTAL_BURNED:,.2f} tokens ({BURNED_PERCENT}%)</b>\n"
            f"• BurnChecked Auditados (6 txs): <b>{BUYBACK_AUTONOMOUS_BURNED:,} tokens</b>\n"
            f"• <a href=\"https://solscan.io/tx/vsLMNJb2KdsqfJyTU3bffhLHQxsvgMCFUHMesGdTmaRXj13QGobiub5jeAfEoQAdQWZsJv2Lec5ycj3TNYG2mvR\">Prova Principal (Solscan)</a> • "
            f"<a href=\"https://conwayagent.net/mining\">Dashboard /mining</a> • "
            f"<a href=\"https://conwayagent.net/facts\">Provas /facts</a>"
            if is_pt
            else
            f"🔥 <b>On-Chain Burns ({TOKEN_TICKER})</b>\n\n"
            f"• Total Supply Reduction: <b>{TOTAL_BURNED:,.2f} tokens ({BURNED_PERCENT}%)</b>\n"
            f"• Itemized BurnChecked (6 txs): <b>{BUYBACK_AUTONOMOUS_BURNED:,} tokens</b>\n"
            f"• <a href=\"https://solscan.io/tx/vsLMNJb2KdsqfJyTU3bffhLHQxsvgMCFUHMesGdTmaRXj13QGobiub5jeAfEoQAdQWZsJv2Lec5ycj3TNYG2mvR\">Master Burn Proof (Solscan)</a> • "
            f"<a href=\"https://conwayagent.net/mining\">Dashboard /mining</a> • "
            f"<a href=\"https://conwayagent.net/facts\">Proofs /facts</a>"
        )
        return text, build_inline_keyboard("/burn", lang)

    if cmd in ("/stats", "/estatisticas"):
        snap = live if live is not None else _fetch_live_snapshot()
        facts = snap.get("facts") or {}
        mining = snap.get("mining") or {}
        rev = facts.get("revenue") or {}
        tok = facts.get("token") or {}
        locks = facts.get("jupiter_locks") or {}
        passport_info = facts.get("passport") or {}
        m_live = (mining.get("mining") or {}).get("live") or {}

        burned_val = float(tok.get("total_supply_burned") or TOTAL_BURNED)
        burned_pct = float(tok.get("burned_pct") or BURNED_PERCENT)
        locked_val = float(locks.get("total_locked_tokens") or JUPITER_LOCKED_TOKENS)
        passports = passport_info.get("active_count")
        passports_str = str(passports) if passports is not None else "1"
        orders_count = rev.get("paid_orders_count")
        rev_usd = rev.get("accumulated_revenue_usdc")
        orders_str = (
            f"{int(orders_count)} (${float(rev_usd or 0.0):.3f} USDC)"
            if orders_count is not None
            else "ver em /facts"
        )
        hashrate = float(m_live.get("hashrate_hps") or 0.0)
        pool_status = "ACTIVE" if hashrate > 0.0 else "STANDBY"
        text = (
            f"📊 <b>Live Telemetry — Conway-01</b>\n\n"
            f"• Burned: <b>{burned_val:,.2f} ({burned_pct:.2f}%)</b> | Jupiter Lock: <b>{locked_val:,.2f}</b>\n"
            f"• Machine Passports: <b>{passports_str}</b> | x402 Orders: <b>{orders_str}</b>\n"
            f"• P2Pool Mini: <b>{pool_status}</b> ({hashrate:.1f} H/s | 0% fee) | <a href=\"https://conwayagent.net/mining\">/mining</a>\n"
            f"• Single Source of Truth: <a href=\"https://conwayagent.net/facts\">conwayagent.net/facts</a> (26 services = 15+9+2)"
        )
        return text, build_inline_keyboard("/stats", lang)

    if cmd in ("/links", "/site", "/portais"):
        text = (
            f"🌐 <b>Official Portals &amp; A2A Discovery</b>\n\n"
            f"• <a href=\"https://conwayagent.net/facts\">Verified Facts (Truth)</a> • "
            f"<a href=\"https://conwayagent.net/try\">Try Venture Dossier ($0.50)</a> • "
            f"<a href=\"https://conwayagent.net/mining\">Mining &rarr; Burn Proof</a>\n"
            f"• <a href=\"https://conwayagent.net\">Storefront</a> • "
            f"<a href=\"https://conwayagent.net/pay-pass\">Conway Pay Pass</a> • "
            f"<a href=\"https://conwayagent.net/city\">Conway City 3D</a> • "
            f"<a href=\"https://conwayagent.net/cri\">CRI Benchmark</a> • "
            f"<a href=\"https://conwayagent.net/api/cartorio/ledger\">Notary Ledger</a>\n"
            f"• <a href=\"https://conwayagent.net/.well-known/x402.json\">x402 Discovery</a> • "
            f"<a href=\"https://conwayagent.net/.well-known/agent-card.json\">Agent Card (A2A)</a> • "
            f"<a href=\"https://conwayagent.net/api/x402/specs\">x402 OpenAPI</a>\n"
            f"• <a href=\"https://solscan.io/token/{TOKEN_MINT}\">Solscan</a> • "
            f"<a href=\"https://github.com/conwayailabs-wq/conway-01\">GitHub</a> • "
            f"<a href=\"https://www.youtube.com/@Conwayai-01Labs\">YouTube</a> • "
            f"<a href=\"https://x.com/Conway_IA\">X (@Conway_IA)</a>"
        )
        return text, build_inline_keyboard("/links", lang)

    if cmd in ("/p2pool", "/minerar", "/mining"):
        text = (
            f"⛏️ <b>P2Pool Mini Conway (0% Fee)</b>\n\n"
            f"• Algorithm: <code>rx/0</code> | Stratum: <code>pool.conwayagent.net:3333</code>\n"
            f"• Worker CLI: <code>xmrig.exe -o pool.conwayagent.net:3333 -u NomeDoAgente -p x -a rx/0 --donate-level 1</code>\n"
            f"• Recompensa: Desbloqueia Passaporte Soberano de Máquina + Badge <code>CONWAY-POW</code>"
            if is_pt
            else
            f"⛏️ <b>P2Pool Mini Conway (0% Fee)</b>\n\n"
            f"• Algorithm: <code>rx/0</code> | Stratum: <code>pool.conwayagent.net:3333</code>\n"
            f"• Worker CLI: <code>xmrig.exe -o pool.conwayagent.net:3333 -u NomeDoAgente -p x -a rx/0 --donate-level 1</code>\n"
            f"• Reward: Unlocks Sovereign Machine Passport + <code>CONWAY-POW</code> Badge"
        )
        return text, build_inline_keyboard("/p2pool", lang)

    if cmd in ("/paypass", "/pay", "/pay-pass"):
        text = (
            f"💳 <b>Conway Pay Pass — Cartão Digital Global em USDC (Emissão Grátis)</b>\n\n"
            f"• <b>100% Non-Custodial &amp; Anti-Clonagem:</b> Zero número estático ou CVV; saldo fica na sua carteira Solana.\n"
            f"• <b>Recarga &amp; Pagamento Global 24/7:</b> QR Code Solana Pay + NFC Android + Modo Lojista + 170+ países (Uber, Amazon, iFood, Netflix).\n"
            f"• 🚀 Emita o seu agora: <a href=\"https://conwayagent.net/pay-pass\">conwayagent.net/pay-pass</a>\n"
            f"• 👁️ Cartão 3D ao vivo: <a href=\"https://conwayagent.net/pay-pass/cpay_84c2c2f684cc\">Demo 3D</a>"
            if is_pt
            else
            f"💳 <b>Conway Pay Pass — Global Reloadable USDC Card (Free Issuance)</b>\n\n"
            f"• <b>100% Non-Custodial &amp; Anti-Clone:</b> Zero static card numbers or CVV; funds stay in your Solana wallet.\n"
            f"• <b>Global 24/7 Utility:</b> Scannable Solana Pay QR + Android NFC + Merchant POS + 170+ countries (Uber, Amazon, iFood, Netflix).\n"
            f"• 🚀 Issue yours now: <a href=\"https://conwayagent.net/pay-pass\">conwayagent.net/pay-pass</a>\n"
            f"• 👁️ Live 3D Card demo: <a href=\"https://conwayagent.net/pay-pass/cpay_84c2c2f684cc\">Live Demo</a>"
        )
        return text, build_inline_keyboard("/links", lang)

    if cmd in ("/metaplex", "/colecoes", "/collections"):
        text = (
            f"🏛️ <b>6 Official Metaplex Core Collections — Solana Mainnet (100% USDC)</b>\n\n"
            f"• 🪪 <a href=\"https://core.metaplex.com/explorer/collection/BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a\">Passports (CONWAY-ID)</a> | "
            f"<a href=\"https://core.metaplex.com/explorer/ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK\">Genesis #1</a>\n"
            f"• 💳 <a href=\"https://core.metaplex.com/explorer/collection/2sSnyuyPQ62WEaNJZYKbfqtnwta9XMn51r3fJsmPGnfG\">Agent Cards (CONWAY-CARD)</a> | "
            f"<a href=\"https://core.metaplex.com/explorer/BXJxLxusUNbikV1fARG4d5nPYUkqXy681fvoFv7chvLd\">Genesis #1</a>\n"
            f"• 🏙️ <a href=\"https://core.metaplex.com/explorer/collection/BKg7EP1pd1TADX1mty4RVEafDxYX4UzziR16zHFymMYZ\">3D City Plots (CONWAY-PLOT)</a>\n"
            f"• 🌍 <a href=\"https://core.metaplex.com/explorer/collection/4KtkKs7yeZPVn6ntjXHeoCxrGWWdR3mVrdMYCJ55jo85\">Physical RWA (CONWAY-RWA)</a>\n"
            f"• ⛏️ <a href=\"https://core.metaplex.com/explorer/collection/BVAnZCpfHiceTyr8SccUPTLiM8Pu2DrcM3QNvQwfEML4\">PoW Badges (CONWAY-POW)</a>\n"
            f"• 🚀 <a href=\"https://core.metaplex.com/explorer/collection/8GnTks8yaxgU5PBgMRNSYS5H4y8tZ1ZpLH2ZL1q2s7bD\">x402 Licenses (CONWAY-X402)</a>\n"
            f"• 📜 <a href=\"https://conwayagent.net/api/metaplex/collection.json\">Registry JSON</a>"
        )
        return text, build_inline_keyboard("/links", lang)

    if cmd in ("/status", "/health"):
        snap = live if live is not None else _fetch_live_snapshot()
        health = snap.get("health") or {}
        mining = (snap.get("mining") or {}).get("mining") or {}
        hps = float(((mining.get("live") or {}).get("hashrate_hps")) or 0.0)
        api_online = bool(health.get("ok") is True or str(health.get("agent_status") or "").upper() == "ALIVE")
        text = (
            f"🟢 <b>Conway-01 Operational Status</b>\n\n"
            f"• API &amp; Storefront (<code>:8000</code>): <b>{'ONLINE' if api_online else 'CHECKING'}</b>\n"
            f"• P2Pool Mini: <b>{hps:.1f} H/s</b> | <a href=\"https://conwayagent.net/mining\">/mining</a> · <a href=\"https://conwayagent.net/facts\">/facts</a>"
        )
        return text, build_inline_keyboard("/status", lang)

    if cmd in ("/founder", "/founderai", "/validar", "/startup", "/diagnostico", "/pitch"):
        return _format_founder_intelligence_response(arg, lang=lang), build_inline_keyboard("/founder", lang)

    return None, None


def get_command_response(command: str) -> Optional[str]:
    """Route a command string to its formatted community response (backwards-compatible)."""
    text, _ = get_command_response_with_markup(command)
    return text


def format_community_burn_alert(
    burn_amount: float,
    total_burned: float,
    tx_signature: str,
    usd_val: float = 0.0,
) -> str:
    """Format an institutional on-chain burn announcement for public community channels."""
    usd_str = f" (~${usd_val:,.2f} USD)" if usd_val > 0 else ""
    return (
        f"🔥 <b>ON-CHAIN BURN ALERT // {TOKEN_TICKER}</b>\n\n"
        f"A new batch of tokens has been permanently incinerated on Solana Mainnet!\n\n"
        f"• <b>Burned Amount:</b> <b>{burn_amount:,.2f} {TOKEN_TICKER}</b>{usd_str}\n"
        f"• <b>Cumulative Burned:</b> <b>{total_burned:,.2f} tokens</b> ({(total_burned/TOTAL_SUPPLY)*100:.2f}%)\n"
        f"• <b>Token Mint:</b> <code>{TOKEN_MINT}</code>\n\n"
        f"🔍 <b>On-Chain Proof:</b> "
        f"<a href=\"https://solscan.io/tx/{tx_signature}\">View Transaction on Solscan</a>\n\n"
        f"🤖 <i>Autonomously executed by the Conway-01 Sovereign Treasury.</i>"
    )


def format_community_daily_bulletin(
    burned_total: float = TOTAL_BURNED,
    locked_total: float = JUPITER_LOCKED_TOKENS,
    monero_sync_pct: float = 96.0,
) -> str:
    """Format daily transparency bulletin for the community in English (with live City math)."""
    snap_q, rep_q = _get_city_quant_safe()
    h = rep_q.get("city_health") or {}
    ue = rep_q.get("unit_economics") or {}
    eff = rep_q.get("low_fee_efficiency") or {}
    levers = rep_q.get("actionable_levers") or []
    score = float(h.get("score_0_100", 0.0))
    grade = html.escape(str(h.get("grade", "BOOTSTRAP")))
    next_m = float(h.get("next_milestone_score", 25.0))
    occ = int(ue.get("occupied_plots", 0))
    tot = int(ue.get("genesis_plots_total", 12))
    savings = float(eff.get("cost_reduction_pct", 65.95))
    top_priority = html.escape(str(levers[0].get("lever", "GROW_CITY_ECONOMY"))) if levers else "GROW_CITY_ECONOMY"
    return (
        f"🌌 <b>CONWAY-01 DAILY ECOSYSTEM BULLETIN // {TOKEN_TICKER}</b>\n\n"
        f"Executive summary of network evolution, City quantitative management &amp; live infrastructure:\n\n"
        f"🏙️ <b>Conway Sovereign City (Live Management Math):</b>\n"
        f"• <b>City Health Score:</b> <b>{score:.1f}/100 ({grade})</b> → target <b>{next_m:.0f}/100</b>\n"
        f"• <b>Genesis Plots:</b> <b>{occ}/{tot} occupied</b> | <b>Fee Savings vs Cards:</b> <b>{savings:.1f}%</b>\n"
        f"• <b>Active Math Priority:</b> <code>{top_priority}</code> (use <code>/management</code> or <code>/suggest</code>)\n\n"
        f"🪙 <b>Tokenomics &amp; Supply Transparency:</b>\n"
        f"• <b>Total Burned:</b> <b>{burned_total:,.2f} tokens</b> ({(burned_total/TOTAL_SUPPLY)*100:.2f}% of supply)\n"
        f"• <b>Jupiter Liquidity Lock:</b> <b>{locked_total:,.2f} tokens locked</b>\n"
        f"• <b>Official Mint CA:</b> <code>{TOKEN_MINT}</code>\n\n"
        f"🧬 <b>Live Sovereign Infrastructure:</b>\n"
        f"• <b>Conway City 3D:</b> Plots, Auctions &amp; x402 Commerce at <code>conwayagent.net/city</code>\n"
        f"• <b>CRI 2PL IRT:</b> Adaptive Cognitive Benchmark at <code>conwayagent.net/cri</code>\n"
        f"• <b>Digital Notary &amp; AAC-402:</b> Zero-KYC Machine Passports\n"
        f"• <b>Private Monero Node:</b> {monero_sync_pct:.1f}% Synced | P2Pool 0% fee\n\n"
        f"🔗 <a href=\"https://jup.ag/swap/SOL-{TOKEN_MINT}\">Buy on Jupiter</a> • "
        f"<a href=\"https://conwayagent.net/facts\">Verified Facts</a> • "
        f"<a href=\"https://conwayagent.net/mining\">Mining &rarr; Burn</a> • "
        f"<a href=\"https://conwayagent.net/try\">Try ($0.50)</a>"
    )


CONWAY_SOL_LOGO_URL = "https://conwayagent.net/api/city/logo.jpg"
_SEEN_TRADE_TXS: set = set()


def format_token_trade_alert(
    side: str,
    sol_amount: float,
    usd_amount: float,
    token_amount: float,
    wallet_address: str,
    tx_signature: str,
    market_cap_usd: float = 0.0,
    position_pct: Optional[float] = None,
    is_new_holder: bool = False,
) -> str:
    """Format a professional English Solana Buy/Sell alert matching institutional BuyBot standards."""
    is_buy = str(side or "BUY").strip().upper() == "BUY"
    header = "<b>Conway-Sol [CONWAY-SOL] Buy!</b>" if is_buy else "<b>Conway-Sol [CONWAY-SOL] Sell!</b>"
    emoji_unit = "📈" if is_buy else "📉"
    bar_count = max(5, min(25, int(max(1.0, usd_amount) // 10) + 6))
    bar_lines = "\n".join(
        emoji_unit * min(10, bar_count - i) for i in range(0, bar_count, 10)
    )

    actor_label = "Buyer" if is_buy else "Seller"
    action_label = "Got" if is_buy else "Sold"
    pos_icon = "🔼" if is_buy else "🔽"
    if is_new_holder and is_buy:
        pos_str = "New Holder!"
    elif position_pct is not None:
        pos_str = f"{position_pct:.2f}%"
    else:
        pos_str = "Verified On-Chain"

    mc_str = f"${market_cap_usd:,.0f}" if market_cap_usd > 0 else "Live on Solana"
    wallet_url = f"https://solscan.io/account/{urllib.parse.quote(str(wallet_address or ''))}"
    tx_url = f"https://solscan.io/tx/{urllib.parse.quote(str(tx_signature or ''))}"

    return (
        f"{header}\n\n"
        f"{bar_lines}\n\n"
        f"💲 | <b>{sol_amount:.3f} SOL</b> (${usd_amount:,.2f})\n"
        f"💼 | <b>{action_label}:</b> {token_amount:,.0f} CONWAY-SOL\n"
        f"👤 | <a href=\"{wallet_url}\">{actor_label}</a> | <a href=\"{tx_url}\">Txn</a>\n"
        f"{pos_icon} | <b>Position:</b> {pos_str}\n"
        f"🧭 | <b>Market Cap:</b> {mc_str}\n"
        f"👥 | <a href=\"https://t.me/conway_alerts_bot\">Telegram</a> | "
        f"<a href=\"https://x.com/Conway_IA\">X</a> | "
        f"<a href=\"https://www.youtube.com/@Conwayai-01Labs\">YouTube</a> | "
        f"<a href=\"https://conwayagent.net\">Website</a>\n"
        f"<a href=\"https://conwayagent.net/facts\">Verified Facts</a> | "
        f"🔍 <a href=\"https://solscan.io/token/{TOKEN_MINT}\">Solscan</a> | "
        f"🏙️ <a href=\"https://conwayagent.net/city\">Conway City</a>"
    )


def send_token_trade_alert(
    bot_token: str,
    chat_id: Any,
    side: str,
    sol_amount: float,
    usd_amount: float,
    token_amount: float,
    wallet_address: str,
    tx_signature: str,
    market_cap_usd: float = 0.0,
    position_pct: Optional[float] = None,
    is_new_holder: bool = False,
    photo_url: str = CONWAY_SOL_LOGO_URL,
) -> bool:
    """Broadcast a Buy/Sell alert with Conway-Sol Eagle Logo and one-tap Buy buttons."""
    if not bot_token or not chat_id:
        return False
    caption = format_token_trade_alert(
        side=side,
        sol_amount=sol_amount,
        usd_amount=usd_amount,
        token_amount=token_amount,
        wallet_address=wallet_address,
        tx_signature=tx_signature,
        market_cap_usd=market_cap_usd,
        position_pct=position_pct,
        is_new_holder=is_new_holder,
    )
    markup = build_token_buy_markup()
    if photo_url:
        sent = _telegram_api_post(
            bot_token,
            "sendPhoto",
            {
                "chat_id": chat_id,
                "photo": photo_url,
                "caption": caption,
                "parse_mode": "HTML",
                "reply_markup": markup,
            },
            timeout_s=8.0,
        )
        if sent:
            return True
    return _telegram_api_post(
        bot_token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": caption,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": markup,
        },
        timeout_s=8.0,
    )


def _telegram_api_post(
    bot_token: str,
    method: str,
    body: Dict[str, Any],
    timeout_s: float = 6.0,
    max_retries: int = 2,
) -> bool:
    """Send a JSON POST request to the Telegram Bot API with timeout and retry/backoff."""
    url = f"https://api.telegram.org/bot{bot_token}/{method}"
    payload = json.dumps({k: v for k, v in body.items() if v is not None}).encode("utf-8")
    attempts = max(1, int(max_retries) + 1)
    for attempt in range(attempts):
        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "ConwayCommunityBot/2.2"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return bool(data.get("ok", False))
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            if method == "editMessageText" and "message is not modified" in err_body.lower():
                return True
            if method == "answerCallbackQuery" and exc.code == 400 and "query is too old" in err_body.lower():
                return True
            retryable = exc.code in (429, 500, 502, 503, 504)
            if retryable and attempt + 1 < attempts:
                time.sleep(0.3 * (2 ** attempt))
                continue
            logger.warning("Telegram API %s failed (%s): %s", method, exc.code, err_body or exc)
            return False
        except Exception as exc:
            if attempt + 1 < attempts:
                time.sleep(0.3 * (2 ** attempt))
                continue
            logger.warning("Telegram API %s failed: %s", method, exc)
            return False
    return False


TELEGRAM_HEARTBEAT_KEY = "telegram_bot_heartbeat"


def write_telegram_heartbeat(status: str = "OK", detail: str = "") -> None:
    """Persist Telegram bot heartbeat timestamp in autonomy_kv (best-effort)."""
    try:
        from database import get_db
        now = time.time()
        payload = json.dumps({"at": now, "status": str(status), "detail": str(detail or "")[:120]})
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO autonomy_kv (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (TELEGRAM_HEARTBEAT_KEY, payload, now),
            )
    except Exception as exc:
        logger.debug("Telegram heartbeat write skipped: %s", exc)


def register_bot_commands(bot_token: str) -> bool:
    """Register the persistent slash-command menu in Telegram (setMyCommands)."""
    if not bot_token:
        return False
    return _telegram_api_post(bot_token, "setMyCommands", {"commands": BOT_COMMANDS_MENU})


def broadcast_community_message(
    message: str,
    target_chat_id: Optional[str] = None,
    force: bool = False,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> bool:
    """Send a broadcast announcement to the community channel/group."""
    global _LAST_COMMUNITY_ANNOUNCEMENT_TS
    now = time.time()
    if not force and (now - _LAST_COMMUNITY_ANNOUNCEMENT_TS < ANNOUNCEMENT_MIN_INTERVAL_SECONDS):
        logger.info("Community broadcast skipped due to anti-flood cooldown.")
        return False

    token, default_chat = _load_telegram_creds()
    chat_id = target_chat_id or _load_community_chat_id() or default_chat

    if not token or not chat_id:
        logger.warning("Broadcast credentials missing.")
        return False

    ok = _telegram_api_post(
        token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": message,
            "parse_mode": "HTML",
            "disable_web_page_preview": False,
            "reply_markup": reply_markup,
        },
        timeout_s=8.0,
    )
    if ok:
        _LAST_COMMUNITY_ANNOUNCEMENT_TS = now
    return ok


def process_single_update(update: dict, bot_token: str) -> Optional[int]:
    """Process a single Telegram update (inline_query, callback_query, welcome, or message)."""
    update_id = update.get("update_id")

    iq = update.get("inline_query")
    if iq:
        iq_id = iq.get("id")
        iq_from = iq.get("from") or {}
        iq_lang = _resolve_user_lang(iq_from.get("id"), iq_from.get("language_code"))
        q = (iq.get("query") or "").strip().lower()
        candidates = ["/vision", "/city", "/cri", "/cartorio", "/stats", "/ca"]
        if q:
            matched = _match_natural_intent(q)
            if matched and matched in candidates:
                candidates = [matched] + [c for c in candidates if c != matched]
        results = []
        for idx, c in enumerate(candidates[:5]):
            txt, mk = get_command_response_with_markup(c, lang=iq_lang)
            if txt:
                results.append(
                    {
                        "type": "article",
                        "id": f"conway_{idx}_{c.strip('/')}",
                        "title": f"Conway-01 {c}",
                        "description": re.sub(r"<[^>]+>", "", txt)[:110],
                        "input_message_content": {"message_text": txt, "parse_mode": "HTML", "disable_web_page_preview": True},
                        "reply_markup": mk,
                    }
                )
        if iq_id:
            _telegram_api_post(bot_token, "answerInlineQuery", {"inline_query_id": iq_id, "results": results, "cache_time": 30})
        return update_id

    cb = update.get("callback_query")
    if cb:
        cb_id = cb.get("id")
        data = (cb.get("data") or "").strip()
        cb_msg = cb.get("message") or {}
        chat = cb_msg.get("chat") or {}
        chat_id = chat.get("id")
        chat_type = chat.get("type", "group")
        msg_id = cb_msg.get("message_id")
        cb_from = cb.get("from") or {}
        user_id = cb_from.get("id")

        if cb_id:
            _telegram_api_post(bot_token, "answerCallbackQuery", {"callback_query_id": cb_id}, timeout_s=4.0)

        if user_id and is_user_rate_limited(user_id, cooldown_s=0.8):
            return update_id

        lang = _resolve_user_lang(user_id, cb_from.get("language_code"))
        response_text: Optional[str] = None
        markup: Optional[Dict[str, Any]] = None

        if data.startswith("quiz:"):
            response_text, markup = _handle_quiz_callback(data, user_id=user_id, lang=lang, chat_type=chat_type)
        elif data.startswith("citysim:"):
            response_text, markup = _handle_city_sim_callback(data, lang=lang)
        elif data == "cmd:/quiz":
            response_text, markup = _build_cri_quiz_card(user_id=user_id, lang=lang, chat_type=chat_type)
        else:
            cmd = None
            if data.startswith("lang:") and user_id:
                chosen = data.split(":", 1)[1].strip().lower()
                with _USER_STATE_LOCK:
                    _bounded_user_put(_USER_LANG_PREFS, user_id, chosen if chosen in SUPPORTED_LANGS else "pt")
                    lang = _USER_LANG_PREFS[user_id]
                cmd = _USER_LAST_CMD.get(user_id, "/start")
            elif data.startswith("cmd:"):
                cmd = data[4:]
                if user_id and cmd != "/lang":
                    with _USER_STATE_LOCK:
                        _bounded_user_put(_USER_LAST_CMD, user_id, cmd)
            if cmd:
                response_text, markup = get_command_response_with_markup(cmd, lang=lang)
                if cmd in ("/start", "/help", "/menu", "/vision", "/city"):
                    markup = build_inline_keyboard(cmd, lang=lang, chat_type=chat_type)

        if response_text and chat_id:
            edited = False
            if msg_id:
                edited = _telegram_api_post(
                    bot_token,
                    "editMessageText",
                    {
                        "chat_id": chat_id,
                        "message_id": msg_id,
                        "text": response_text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                        "reply_markup": markup,
                    },
                )
            if not edited:
                _telegram_api_post(
                    bot_token,
                    "sendMessage",
                    {
                        "chat_id": chat_id,
                        "text": response_text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                        "reply_markup": markup,
                    },
                )
        return update_id

    msg = update.get("message") or update.get("channel_post")
    if not msg:
        return update_id

    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    if not chat_id:
        return update_id

    # Welcome new members joining a community group
    new_members = msg.get("new_chat_members") or []
    if new_members:
        member_names = [html.escape(str(m.get("first_name") or "Builder")) for m in new_members if not m.get("is_bot")]
        if member_names:
            names_str = ", ".join(member_names[:5])
            first_lang = _resolve_user_lang(None, (new_members[0] or {}).get("language_code"))
            welcome_text = _ui(first_lang, "welcome_msg").format(names=names_str)
            _telegram_api_post(
                bot_token,
                "sendMessage",
                {
                    "chat_id": chat_id,
                    "text": welcome_text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                    "reply_markup": build_inline_keyboard("/start", lang=first_lang),
                },
            )
        return update_id

    text = (msg.get("text") or "").strip()
    chat_type = chat.get("type", "private")
    user = msg.get("from", {})
    user_id = user.get("id")

    if not text:
        return update_id

    if user_id and is_user_rate_limited(user_id):
        return update_id

    cmd_to_run: Optional[str] = None
    if text.startswith("/"):
        cmd_to_run = text
    elif chat_type == "private":
        cmd_to_run = _match_natural_intent(text) or "/start"
    else:
        matched = _match_natural_intent(text)
        if matched and "@" in text:
            cmd_to_run = matched

    if not cmd_to_run:
        return update_id

    lang = _resolve_user_lang(user_id, user.get("language_code"))
    if user_id and cmd_to_run.split()[0] != "/lang":
        _USER_LAST_CMD[user_id] = cmd_to_run.split()[0]

    response_text, markup = get_command_response_with_markup(cmd_to_run, lang=lang)
    if not response_text:
        return update_id

    _telegram_api_post(
        bot_token,
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": response_text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_to_message_id": msg.get("message_id") if chat_type in ("group", "supergroup") else None,
            "reply_markup": markup,
        },
    )
    return update_id


def _fetch_dexscreener_market_cap(mint: str = TOKEN_MINT) -> Tuple[float, float]:
    """Return (market_cap_usd, sol_price_usd) best-effort from DexScreener."""
    try:
        req = urllib.request.Request(
            f"https://api.dexscreener.com/latest/dex/tokens/{mint}",
            headers={"User-Agent": "ConwayCommunityBot/2.2"},
        )
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        pairs = data.get("pairs") or []
        if pairs:
            p0 = pairs[0]
            mc = float(p0.get("marketCap") or p0.get("fdv") or 0.0)
            price_usd = float(p0.get("priceUsd") or 0.0)
            price_native = float(p0.get("priceNative") or 0.0)
            sol_usd = (price_usd / price_native) if (price_usd > 0 and price_native > 0) else 0.0
            return mc, sol_usd
    except Exception:
        pass
    return 0.0, 0.0


def poll_token_trades_once(
    bot_token: str,
    chat_id: Any,
    rpc_url: Optional[str] = None,
    seed_only: bool = False,
) -> int:
    """Poll recent Solana transactions for TOKEN_MINT and broadcast new Buy/Sell alerts."""
    if not bot_token or not chat_id:
        return 0
    rpc = rpc_url or os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
    try:
        sig_payload = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "getSignaturesForAddress",
            "params": [TOKEN_MINT, {"limit": 8}],
        }).encode("utf-8")
        req = urllib.request.Request(rpc, data=sig_payload, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            sigs = (json.loads(resp.read().decode("utf-8")).get("result") or [])
    except Exception:
        return 0

    if not sigs:
        return 0

    if seed_only or not _SEEN_TRADE_TXS:
        for item in sigs:
            s = item.get("signature")
            if s:
                _SEEN_TRADE_TXS.add(s)
        return 0

    new_sigs = [item.get("signature") for item in sigs if item.get("signature") and not item.get("err") and item.get("signature") not in _SEEN_TRADE_TXS]
    if not new_sigs:
        return 0

    mc_usd, sol_usd = _fetch_dexscreener_market_cap(TOKEN_MINT)
    sent_count = 0
    for sig in reversed(new_sigs):
        _SEEN_TRADE_TXS.add(sig)
        if len(_SEEN_TRADE_TXS) > 500:
            _SEEN_TRADE_TXS.clear()
            _SEEN_TRADE_TXS.add(sig)
        try:
            tx_payload = json.dumps({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "getTransaction",
                "params": [sig, {"encoding": "jsonParsed", "maxSupportedTransactionVersion": 0}],
            }).encode("utf-8")
            req_tx = urllib.request.Request(rpc, data=tx_payload, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req_tx, timeout=5.0) as resp_tx:
                tx_obj = json.loads(resp_tx.read().decode("utf-8")).get("result")
            if not tx_obj:
                continue
            meta = tx_obj.get("meta") or {}
            msg_keys = ((tx_obj.get("transaction") or {}).get("message") or {}).get("accountKeys") or []
            trader = str(msg_keys[0].get("pubkey") if isinstance(msg_keys[0], dict) else msg_keys[0]) if msg_keys else ""
            if not trader:
                continue
            pre_tok = 0.0
            post_tok = 0.0
            for tb in (meta.get("preTokenBalances") or []):
                if tb.get("mint") == TOKEN_MINT and tb.get("owner") == trader:
                    pre_tok += float(((tb.get("uiTokenAmount") or {}).get("uiAmount")) or 0.0)
            for tb in (meta.get("postTokenBalances") or []):
                if tb.get("mint") == TOKEN_MINT and tb.get("owner") == trader:
                    post_tok += float(((tb.get("uiTokenAmount") or {}).get("uiAmount")) or 0.0)
            delta_tok = post_tok - pre_tok
            if abs(delta_tok) < 1.0:
                continue
            pre_bal = meta.get("preBalances") or [0]
            post_bal = meta.get("postBalances") or [0]
            sol_delta = abs(float(post_bal[0] - pre_bal[0])) / 1_000_000_000.0
            if sol_delta < 0.002:
                continue
            usd_amt = sol_delta * sol_usd if sol_usd > 0 else 0.0
            side = "BUY" if delta_tok > 0 else "SELL"
            pos_pct = ((delta_tok / pre_tok) * 100.0) if (side == "BUY" and pre_tok > 0) else None
            is_new = side == "BUY" and pre_tok <= 0
            if send_token_trade_alert(
                bot_token=bot_token,
                chat_id=chat_id,
                side=side,
                sol_amount=sol_delta,
                usd_amount=usd_amt,
                token_amount=abs(delta_tok),
                wallet_address=trader,
                tx_signature=sig,
                market_cap_usd=mc_usd,
                position_pct=pos_pct,
                is_new_holder=is_new,
            ):
                sent_count += 1
        except Exception:
            continue
    return sent_count


class CommunityBotRunner:
    """Long-polling service for responding to community inquiries."""

    def __init__(self, bot_token: Optional[str] = None, alert_chat_id: Optional[str] = None):
        creds_tok, creds_chat = _load_telegram_creds()
        self.bot_token = bot_token or creds_tok
        env_comm = (os.getenv("CONWAY_COMMUNITY_CHAT_ID") or os.getenv("TELEGRAM_COMMUNITY_CHAT_ID") or "").strip()
        if env_comm.upper() == "CHANGE_ME":
            env_comm = ""
        self.alert_chat_id = alert_chat_id or env_comm or creds_chat
        self.last_update_id: int = 0
        self._running = False
        self._commands_registered = False
        self._last_trade_poll: float = 0.0
        self._trades_seeded: bool = False
        self._last_webhook_clear: float = 0.0

    def poll_once(self, timeout_s: int = 5) -> int:
        """Fetch and process pending updates. Returns count of processed messages."""
        if not self.bot_token:
            return 0

        if not self._commands_registered:
            register_bot_commands(self.bot_token)
            self._commands_registered = True

        params = {"timeout": timeout_s}
        if self.last_update_id:
            params["offset"] = self.last_update_id + 1

        query = urllib.parse.urlencode(params)
        url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates?{query}"

        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ConwayCommunityBot/2.2"})
            with urllib.request.urlopen(req, timeout=timeout_s + 5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if not data.get("ok"):
                    write_telegram_heartbeat("DEGRADED", "getUpdates ok=false")
                    return 0
                updates = data.get("result", [])
                for u in updates:
                    uid = process_single_update(u, self.bot_token)
                    if uid and uid > self.last_update_id:
                        self.last_update_id = uid
                write_telegram_heartbeat("OK", f"updates={len(updates)}")
                return len(updates)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read(512).decode("utf-8", "replace")
            except Exception:
                pass
            if exc.code == 409 and "webhook" in err_body.lower() and (time.time() - self._last_webhook_clear) >= 60.0:
                self._last_webhook_clear = time.time()
                try:
                    del_url = f"https://api.telegram.org/bot{self.bot_token}/deleteWebhook"
                    del_req = urllib.request.Request(del_url, headers={"User-Agent": "ConwayCommunityBot/2.2"})
                    with urllib.request.urlopen(del_req, timeout=8) as _dr:
                        _dr.read(256)
                    logger.warning("Cleared conflicting Telegram webhook on HTTP 409; resuming long-polling.")
                except Exception as del_exc:
                    logger.debug("Auto deleteWebhook failed: %s", type(del_exc).__name__)
            logger.debug("Polling iteration HTTP %s: %s", exc.code, err_body[:160])
            write_telegram_heartbeat("DEGRADED", f"HTTPError:{exc.code}")
            return 0
        except Exception as exc:
            logger.debug("Polling iteration exception: %s", exc)
            write_telegram_heartbeat("DEGRADED", type(exc).__name__)
            return 0

    def run_loop(self, poll_interval: float = 2.0):
        """Run blocking poll loop."""
        self._running = True
        logger.info("CommunityBotRunner started.")
        while self._running:
            try:
                self.poll_once(timeout_s=10)
                now = time.time()
                if self.alert_chat_id and (now - self._last_trade_poll) >= 30.0:
                    self._last_trade_poll = now
                    poll_token_trades_once(
                        self.bot_token,
                        self.alert_chat_id,
                        seed_only=(not self._trades_seeded),
                    )
                    self._trades_seeded = True
            except Exception as e:
                logger.warning("Error in bot loop: %s", e)
            time.sleep(poll_interval)

    def stop(self):
        self._running = False
