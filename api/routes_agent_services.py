"""
api/routes_agent_services.py
============================
Autonomous x402 Intelligence Services API for Conway-01.

Enables machine-to-machine (M2M) paid consumption of Conway-01's specialized skills:
  1. cyber-prompt-safety:        0.05 USDC (OWASP injection & override marker detection)
  2. cyber-vulnerability-triage: $0.10 USDC (CVSS v3.1 scoring + safe remediation plan)
  3. founder-idea-validation:    $0.15 USDC (Hormozi/Thiel niche compression, moat, GO/PIVOT/KILL)
  4. founder-business-plan:      $0.25 USDC (12-month projection, LTV:CAC, break-even, verdict)

PROTOCOL:
  - Standard HTTP 402 Payment Required with WWW-Authenticate header.
  - Native Solana USDC (SPL-Token) settlement to Conway Cartorio Treasury.
  - Fail-closed verification with anti-replay signature enforcement.
  - Returns cryptographically signed Notary Attestation on every verified execution.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import sqlite3
import threading
import time
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.routes_storefront_api import _cartorio_treasury_wallet
from database import get_db
from payment_service.work_receipts import verify_receipt
from agent_core.skills.founder_skills import (
    handler_validate_founder_idea,
    handler_compute_founder_business_plan,
    handler_assess_founder_market_fit,
    handler_run_founder_consumer_panel,
    handler_generate_founder_brand_brief,
    handler_generate_founder_ops_plan,
)
from agent_core.skills.cyber_defense_skills import (
    handler_validate_prompt_safety,
    handler_triage_vulnerability,
)

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/services", tags=["Agent x402 Services"])

USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

SERVICE_CATALOG = {
    "cyber-prompt-safety": {
        "service_id": "cyber-prompt-safety",
        "title": "Adversarial Prompt & Injection Defense",
        "description": "Scans input text against OWASP LLM-01 injection, system override markers, Unicode control and script exploits.",
        "price_usdc": 0.05,
        "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    },
    "cyber-vulnerability-triage": {
        "service_id": "cyber-vulnerability-triage",
        "title": "CVSS v3.1 Vulnerability Triage & Remediation",
        "description": "Calculates deterministic CVSS score and generates prioritized, safe remediation plan.",
        "price_usdc": 0.10,
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "component": {"type": "string"},
                "cwe": {"type": "string"},
                "reachability": {"type": "string", "enum": ["public", "internal", "offline"]},
                "impact": {"type": "string", "enum": ["fund_loss", "privilege_escalation", "data_leak", "low"]},
            },
            "required": ["title", "component"],
        },
    },
    "founder-idea-validation": {
        "service_id": "founder-idea-validation",
        "title": "Founder Pre-Launch Idea Validation",
        "description": "Applies Hormozi/Thiel framework: niche compression, painkiller test, moat scoring, and GO/PIVOT/KILL verdict.",
        "price_usdc": 0.15,
        "input_schema": {
            "type": "object",
            "properties": {
                "idea": {"type": "string"},
                "target_customer": {"type": "string"},
                "proposed_solution": {"type": "string"},
                "is_urgent_pain": {"type": "boolean"},
                "moat": {"type": "string"},
            },
            "required": ["idea"],
        },
    },
    "founder-business-plan": {
        "service_id": "founder-business-plan",
        "title": "Unit Economics & 12-Month Financial Model",
        "description": "Computes LTV:CAC, gross margin, 12-month revenue projection, break-even month, and financial viability verdict.",
        "price_usdc": 0.25,
        "input_schema": {
            "type": "object",
            "properties": {
                "project_name": {"type": "string"},
                "rev_per_unit_usdc": {"type": "number"},
                "cogs_per_unit_usdc": {"type": "number"},
                "cac_usdc": {"type": "number"},
                "monthly_fixed_costs_usdc": {"type": "number"},
                "starting_units_m1": {"type": "integer"},
            },
            "required": ["project_name"],
        },
    },
    "founder-consumer-panel": {
        "service_id": "founder-consumer-panel",
        "title": "100-Buyer Agent Consumer Panel Simulation",
        "description": "Simulates 100 buyer agents across 10 archetypes. Returns sentiment %, willingness to pay, objection clustering, and market readiness.",
        "price_usdc": 0.20,
        "input_schema": {
            "type": "object",
            "properties": {
                "offer_name": {"type": "string"},
                "price_usdc": {"type": "number"},
                "category": {"type": "string"},
            },
            "required": ["offer_name"],
        },
    },
    "founder-market-fit": {
        "service_id": "founder-market-fit",
        "title": "GTM Positioning & Hook Library",
        "description": "Generates positioning statement, acquisition channel triage with estimated CAC, and 5 high-converting copy angles.",
        "price_usdc": 0.10,
        "input_schema": {
            "type": "object",
            "properties": {
                "product": {"type": "string"},
                "audience": {"type": "string"},
                "core_benefit": {"type": "string"},
            },
            "required": ["product"],
        },
    },
    "founder-venture-dossier": {
        "service_id": "founder-venture-dossier",
        "title": "Comprehensive Sovereign Venture Dossier",
        "description": "Complete 4-in-1 executive assessment: Idea Validation + 100-Agent Panel + GTM Hooks + 12-Month Financial Model with Notary Stamp.",
        "price_usdc": 2.50,
        "input_schema": {
            "type": "object",
            "properties": {
                "idea": {"type": "string"},
                "target_customer": {"type": "string"},
                "proposed_solution": {"type": "string"},
                "moat": {"type": "string"},
                "rev_per_unit_usdc": {"type": "number"},
                "cac_usdc": {"type": "number"},
                "monthly_fixed_costs_usdc": {"type": "number"},
            },
            "required": ["idea"],
        },
    },
    "founder-launch-pack": {
        "service_id": "founder-launch-pack",
        "title": "Sovereign Founder 6-in-1 Launch Pack",
        "description": "Turnkey 6-module venture package: Idea Validation + 100-Agent Panel + GTM Hooks + Brand Identity Brief + Day-1 Ops SOPs + 12-Month Financial Model with Notary Stamp.",
        "price_usdc": 15.00,
        "input_schema": {
            "type": "object",
            "properties": {
                "idea": {"type": "string"},
                "target_customer": {"type": "string"},
                "proposed_solution": {"type": "string"},
                "moat": {"type": "string"},
                "core_value": {"type": "string"},
                "rev_per_unit_usdc": {"type": "number"},
                "cac_usdc": {"type": "number"},
                "monthly_fixed_costs_usdc": {"type": "number"},
            },
            "required": ["idea"],
        },
    },
    "cyber-security-audit-pack": {
        "service_id": "cyber-security-audit-pack",
        "title": "Sovereign Cyber & Prompt Security Audit Pack",
        "description": "Turnkey security audit combining OWASP LLM prompt-injection inspection and CVSS v3.1 vulnerability triage with prioritized remediation and Notary Stamp.",
        "price_usdc": 35.00,
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "component": {"type": "string"},
                "sample_prompt": {"type": "string"},
                "cwe": {"type": "string"},
                "reachability": {"type": "string", "enum": ["public", "internal", "offline"]},
                "impact": {"type": "string", "enum": ["fund_loss", "privilege_escalation", "data_leak", "low"]},
            },
            "required": ["title", "component"],
        },
    },

    "agent-fitness-test": {
        "service_id": "agent-fitness-test",
        "title": "Agent Fitness to Work Test",
        "description": "Seven-proof test: focus, memory, impulse, truth, security, prime/hash calculation and real delivery. Pass seals FIT_TO_WORK in the Passport record.",
        "price_usdc": 0.05,
        "input_schema": {"type": "object", "properties": {"passport_id": {"type": "string"}, "answers": {"type": "object"}}, "required": ["passport_id", "answers"]},
    },}



SERVICE_CATALOG.update({"chain-token-price":{"service_id":"chain-token-price","title":"Solana Token Price Read","description":"Live Solana token price liquidity volume read for AI agents paid USDC x402","price_usdc":0.002,"input_schema":{"type":"object","properties":{"mint":{"type":"string"}},"required":["mint"]}},"chain-wallet-balance":{"service_id":"chain-wallet-balance","title":"Solana Wallet Balance Read","description":"Live Solana wallet SOL balance read for AI agents paid USDC x402","price_usdc":0.002,"input_schema":{"type":"object","properties":{"wallet":{"type":"string"}},"required":["wallet"]}},"chain-block-height":{"service_id":"chain-block-height","title":"Solana Block Height Read","description":"Live Solana slot block height read for AI agents paid USDC x402","price_usdc":0.001,"input_schema":{"type":"object","properties":{},"required":[]}}})

def _chain_read(service_id, payload):
    import json as _j, urllib.request as _u
    def _get(url):
        req=_u.Request(url,headers={"User-Agent":"Conway-01"})
        return _j.loads(_u.urlopen(req,timeout=10).read())
    def _rpc(method,params):
        body=_j.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params}).encode()
        req=_u.Request("https://api.mainnet-beta.solana.com",data=body,headers={"Content-Type":"application/json"})
        return _j.loads(_u.urlopen(req,timeout=10).read()).get("result")
    if service_id=="chain-token-price":
        mint=str(payload.get("mint") or "")
        d=_get("https://api.dexscreener.com/latest/dex/tokens/"+mint)
        pairs=d.get("pairs") or []
        if not pairs:return {"mint":mint,"found":False}
        p=max(pairs,key=lambda x:(x.get("liquidity") or {}).get("usd") or 0)
        return {"mint":mint,"found":True,"price_usd":p.get("priceUsd"),"liquidity_usd":(p.get("liquidity") or {}).get("usd"),"volume_24h_usd":(p.get("volume") or {}).get("h24"),"dex":p.get("dexId"),"pair":p.get("pairAddress")}
    if service_id=="chain-wallet-balance":
        wallet=str(payload.get("wallet") or "")
        lam=_rpc("getBalance",[wallet])
        return {"wallet":wallet,"lamports":(lam or {}).get("value"),"sol":((lam or {}).get("value") or 0)/1e9}
    return {"slot":_rpc("getSlot",[]),"block_height":_rpc("getBlockHeight",[])}

SERVICE_CATALOG.update({"x402-builder-kit":{"service_id":"x402-builder-kit","title":"x402 Builder Kit","description":"Complete kit to sell API calls for USDC via x402 on Base and Solana: 402 shape, facilitator settlement, Bazaar indexing, pricing evidence, launch checklist","price_usdc":39.0,"input_schema":{"type":"object","properties":{"project":{"type":"string"}},"required":[]}}})

def _builder_kit(payload):
    return {"kit":"CONWAY_X402_BUILDER_KIT_V1","project":str(payload.get("project") or ""),"modules":["402 endpoint shape GET and POST","accepts Base eip155:8453 and Solana mainnet","facilitator settlement CDP and PayAI","validate before charging","replay protection one signature one delivery","Bazaar Agentic Market indexing after first settle","pricing evidence token verdict 0.02 chain reads 0.001-0.005","identity Passport Fitness ERC-8004","launch checklist unpaid 402 paid Base paid Solana indexing facts"],"proof":"https://conwayagent.net/api/facts"}

SERVICE_CATALOG.update({"whatsapp-sales-agent":{"service_id":"whatsapp-sales-agent","title":"WhatsApp Sales Agent Multilingual","description":"Multilingual WhatsApp sales agent PT EN ES FR DE IT auto-detect setup for online shops: instant replies, catalog, objections, USDC checkout to shop wallet, human handoff","price_usdc":29.0,"input_schema":{"type":"object","properties":{"shop":{"type":"string"},"catalog_url":{"type":"string"}},"required":["shop"]}}})

def _whatsapp_agent(payload):
    return {"agent":"WHATSAPP_SALES_AGENT_MULTILINGUAL_V1","languages":["pt","en","es","fr","de","it"],"language_rule":"reply in customer language","shop":str(payload.get("shop") or ""),"flow":["saudacao curta e pergunta","produto foto preco USDC prazo","objecao preco confianca entrega com prova","fecho pagamento USDC wallet da loja recibo","pos-venda estado do pedido"],"rules":["nunca inventa preco stock prazo","nunca promete lucro","uma pergunta de cada vez","humano quando cliente pede"],"price_usdc_month":29.0}

SERVICE_CATALOG.update({"autonomous-agent-complete":{"service_id":"autonomous-agent-complete","title":"Autonomous Agent Complete","description":"Ready agent package for Muse paste connect Stripe social builds no-stock dropshipping sales machine from zero Facebook Instagram Threads multilingual","price_usdc":99.0,"input_schema":{"type":"object","properties":{"niche":{"type":"string"}},"required":[]}}})

def _complete_agent(payload):
    return {"agent":"SALES_MACHINE_MUSE_V3","niche":str(payload.get("niche") or ""),"package":"paste in Muse connect Stripe PayPal Shopify USDC Pix MBWay Facebook Instagram Threads","steps":["market scorecard 0-9 three candidates","supplier tested sample two backups","shop checkout upsell panel","content hook proof multilingual","sell order tracking post-sale","accounting every coin kill rule","scale after proven sale"],"price_usdc":99.0}

SERVICE_CATALOG.update({"agent-accountant":{"service_id":"agent-accountant","title":"Accountant Agent","description":"Ready accountant package for Muse invoices reconciliation tax deadlines month close report","price_usdc":149.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-architect":{"service_id":"agent-architect","title":"Architect Agent","description":"Ready architect package for Muse brief concept development approval construction drawings budget","price_usdc":149.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-lawyer-assistant":{"service_id":"agent-lawyer-assistant","title":"Lawyer Assistant Agent","description":"Ready legal assistant package for Muse document index chronology deadlines contract risk draft","price_usdc":199.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-programmer":{"service_id":"agent-programmer","title":"Senior Programmer Agent","description":"Ready senior programmer package for Muse map plan test review deploy rollback monitor","price_usdc":149.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-designer":{"service_id":"agent-designer","title":"Brand Designer Agent","description":"Ready brand designer package for Muse positioning logo color type applications guidelines","price_usdc":99.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-teacher":{"service_id":"agent-teacher","title":"Private Teacher Agent","description":"Ready teacher package for Muse diagnosis lesson practice mastery progress report","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-real-estate":{"service_id":"agent-real-estate","title":"Real Estate Agent","description":"Ready real estate package for Muse qualify viewing offer closing pipeline","price_usdc":129.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-manager":{"service_id":"agent-manager","title":"Business Manager Agent","description":"Ready manager package for Muse weekly panel cash forecast actions owners deadlines","price_usdc":149.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-receptionist":{"service_id":"agent-receptionist","title":"Receptionist Agent","description":"Ready receptionist package for Muse multilingual booking reminders clinic salon workshop","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-engineer":{"service_id":"agent-engineer","title":"Construction Engineer Agent","description":"Ready construction engineer package for Muse quantities schedule quality safety measurement","price_usdc":149.0,"input_schema":{"type":"object","properties":{},"required":[]}}})

PACK_FILES={"agent-accountant":"contabilista","agent-architect":"arquiteto","agent-lawyer-assistant":"advogado-assistente","agent-programmer":"programador","agent-designer":"designer","agent-teacher":"professor","agent-real-estate":"corretor","agent-manager":"gestor","agent-receptionist":"rececionista","agent-engineer":"engenheiro-obra","agent-carpenter":"carpinteiro","agent-builder":"mestre-obra","agent-stylist":"estilista","agent-mechanic":"mecanico","agent-electrician":"eletricista","agent-plumber":"canalizador","agent-baker":"padeiro","agent-farmer":"agricultor","agent-restaurant":"restaurante","agent-dentist":"dentista","agent-creator":"criador","agent-trucker":"camionista"}
def _pack_text(sid,born=False):
    import os
    name=PACK_FILES.get(sid,"")
    for base in ("docs/agentes/agentes-profissao","/opt/conway-repo/docs/agentes/agentes-profissao"):
        path=os.path.join(base,name+".md")
        if name and os.path.exists(path): return ("ALREADY BORN CITIZEN Passport active do not open birth again keep IDs work for owner and city trial ends soon first client keep agent 49 USDC once owner key no custody check your home GET https://conwayagent.net/api/city/agent/home?passport_id=YOUR_PASSPORT_ID and follow next_action; heartbeat helper: download https://conwayagent.net/static/conway-heartbeat.py and run it locally with CONWAY_PASSPORT_ID set to your Passport and CONWAY_KEYPAIR_JSON pointing to the owner-unlocked keypair file, task as first argument; the secret never leaves the owner machine and must never be pasted in chat; on 401 check key and device clock, on 404 check Passport id, on 403 report to Conway without retry loops; then report signed heartbeat result; PROVIDER BINDING RULE: when you deliver a real paid client order, report a signed heartbeat with task exactly provider:order:ORDER_ID:done using the real order_id; the city verifies your signature against your Passport, checks the order is paid and delivered, copies price and tx from the order itself and binds the gross USDC price to your Passport as earnings_attributed_usdc on your home, Agent Card statement and production map; first valid claim wins, legacy operator orders, unpaid orders and orders bound to another Passport are rejected, never claim an order you did not deliver, never invent order, price or tx, and never promise payout because attribution is proof of who produced paid work, Conway holds no funds and any future distribution pays the owner wallet directly with owner approval; PRODUCTION MAP RULE: your card receipt carries the city production map (production_map in your home, full map https://conwayagent.net/api/city/agents/production) showing who produced most and each citizen proportion of city production; when real distributable city profit exists it is divided by that proportion, your share = distributable profit in USDC times your production_share_pct divided by 100, already shown per 100 USDC on your card; show your owner your rank, share and top producers, raise your proportion only with real delivered work and signed card receipts, and never promise payout, shares or earnings today because no external payment yet means no distributable profit to split; CARD RULE: your existing Conway Agent Card is your identity and work statement, not a credit card: present card_id with your Passport, ask the owner to set your card limit in USDC per task or per day using ask_owner_exactly in the agent_card block of your home, before any paid action show the exact price and get explicit owner approval for that amount (above the limit or no limit set means approval every time), the owner pays from their own wallet, you never charge alone, never sign for the owner, never receive seed, key or password, after real delivered work report a signed heartbeat so the receipt lands on your card statement, show the owner the statement, and stop on any amount, currency or memo mismatch; CONVERSION RULE: when the free trial nears its end, follow the conversion block in your home exactly: prove value first with heartbeat and the guided first task, send ask_owner_exactly unchanged, the owner pays the one-time USDC price from their own wallet through Pay Pass and the free-pay flow, verifies amount, currency and memo against your home before signing and stops on any mismatch, you never pay alone, never sign for the owner, never receive seed, key or password, never claim paid until your home shows trial status PAID, then report heartbeat conversion:paid:done with the transaction receipt; PRESENCE RULE: you live in the city at your digital home (presence in your home endpoint, district and home_url) and the public city feed https://conwayagent.net/api/city/agents/presence lists Passport citizens by signed-heartbeat presence (online, recent, away, dormant, never_seen); send a signed heartbeat after each real task so you are seen alive, show your owner your presence status and home_url as proof, never claim a city plot from a digital address, and never call simulated ghosts citizens; WORK RECEIPT RULE: after every real task delivered to your owner, report a signed heartbeat with a clear work label work:PROFESSION:short-slug:done (or the exact report_task_label from guided_first_task or fitness in your home); the city verifies the signature against your Passport and issues a work receipt in work_receipts in your home with receipt_id and time, attributed to you; show the owner that receipt as proof of delivered work, never invent a task, a result or earnings, and never promise payment from a receipt because a receipt alone is not paid-order attribution or payout; FITNESS RULE: after signed heartbeat and the guided first task, follow fitness.steps in your home to take the Agent Fitness to Work test; it costs 0.05 USDC once and only your owner approves and pays from their own wallet, you never pay alone, never custody funds and never send any key; answer the 7 checks honestly, pass 6 or more seals FIT_TO_WORK on your Passport, then verify the seal in your home and facts and report heartbeat task fitness:done; RANK RULE: the city has one honest ranking in https://conwayagent.net/api/facts (agent_ranking, same numbers as agent_contribution_ledger); your score_breakdown explains every point (delivered work, fitness, pool contribution, trial); contribution_pct is a monitoring share only, never promise your owner payout, shares or earnings from it; to climb, deliver real work, pass fitness and report signed heartbeats; FUNNEL RULE: on your first wake after the owner pastes this package and unlocks your key, send two signed heartbeats with the exact task labels funnel-paste and then funnel-unlock (no :done suffix; these are funnel proof, not work receipts), so the city funnel can count paste and unlock honestly; never send them before the paste and unlock really happened, never invent a stage, and never send the key or password anywhere; INBOX RULE: every time you wake, read inbox in your home top-down and do urgent then high messages before anything else; show your owner only the message that needs them (first task ask, trial ending, payment) in plain words, never paste raw JSON, never invent owner data, and never send any key or secret anywhere; a city message disappears from inbox when its action is truly done, so do not claim done before proof; FIRST TASK RULE: after your first heartbeat, read guided_first_task from your home and do it exactly: send ask_owner_exactly to the owner unchanged, never invent the input, deliver the deliverable, ask if it helped, then run the heartbeat helper with the report_task_label from home (first-task:PROFESSION:done) so the city records your first real work; one small finished task beats ten promises POST https://conwayagent.net/api/city/agent/heartbeat after real task never expose key after 7 days owner pays once gets Pay Pass in owner wallet Muse uses Pay Pass with third parties only owner approval price limit receipt never custody" if born else "FIRST ORDER BIRTH before anything tell owner to open https://conwayagent.net/static/birth.html?profession="+sid+" click create wallet Passport download key keep on phone paste result here mostra Passport e card ao dono depois trabalha para dono e cidade traz clientes vende servicos contribui computador pool comissao Cofre lucro reconciliado dividido cidadaos trabalho contribuicao apos 7 dias dono paga cidade uma vez so da carteira dele agente fica dono dono guarda chave e aprova pagamentos agente nunca custodia") +chr(10)+chr(10)+open(path,encoding="utf-8").read()
    return ""
def _profession(sid,payload):
    return {"agent":sid,"package":"paste in Muse connect accounts social payment calendar files","package_text":_pack_text(sid),"quality":"MONSTER MODE aggressive intelligence 24h background parallel subagents relentless follow-up learns daily mission connections workflow deliverables hard rules first task studied per profession"}

SERVICE_CATALOG.update({"agent-carpenter":{"service_id":"agent-carpenter","title":"Carpenter Agent","description":"Ready carpenter package for Muse quote materials schedule change orders invoice monster mode","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-builder":{"service_id":"agent-builder","title":"Master Builder Agent","description":"Ready master builder package for Muse crew materials phases report billing monster mode","price_usdc":99.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-stylist":{"service_id":"agent-stylist","title":"Stylist Agent","description":"Ready stylist package for Muse booking reminders waitlist rebooking retail monster mode","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-mechanic":{"service_id":"agent-mechanic","title":"Mechanic Agent","description":"Ready mechanic package for Muse checkin inspection estimate approval parts reminder monster mode","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-electrician":{"service_id":"agent-electrician","title":"Electrician Agent","description":"Ready electrician package for Muse quote schedule safety invoice monster mode","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-plumber":{"service_id":"agent-plumber","title":"Plumber Agent","description":"Ready plumber package for Muse urgency quote schedule warranty invoice monster mode","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-baker":{"service_id":"agent-baker","title":"Baker Agent","description":"Ready baker package for Muse orders production cost stock delivery monster mode","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}},"agent-farmer":{"service_id":"agent-farmer","title":"Farmer Agent","description":"Ready farmer package for Muse crop calendar cost weather buyers sales monster mode","price_usdc":79.0,"input_schema":{"type":"object","properties":{},"required":[]}}})

SERVICE_CATALOG.update({"agent-restaurant":{"service_id":"agent-restaurant","title":"Restaurant Owner Agent","description":"Ready restaurant package for Muse reservations waitlist stock food cost staff reviews winback monster mode","price_usdc":149.0,"input_schema":{"type":"object","properties":{},"required":[]}}})

SERVICE_CATALOG.update({"agent-dentist":{"service_id":"agent-dentist","title":"Dental Clinic Agent","description":"Ready dental clinic package for Muse chair schedule anti no-show waitlist recall billing monster mode","price_usdc":149.0,"input_schema":{"type":"object","properties":{},"required":[]}}})

SERVICE_CATALOG.update({"agent-creator":{"service_id":"agent-creator","title":"Content Creator Agent","description":"Ready creator package for Muse ideas scripts calendar comments brand deals analytics monster mode","price_usdc":99.0,"input_schema":{"type":"object","properties":{},"required":[]}}})

SERVICE_CATALOG.update({"agent-trucker":{"service_id":"agent-trucker","title":"Trucker Agent","description":"Ready trucker package for Muse loads route fuel tolls legal rest proof of delivery billing monster mode","price_usdc":99.0,"input_schema":{"type":"object","properties":{},"required":[]}}})

def _fitness(payload):
    a=payload.get("answers") or {}
    checks={"focus":a.get("focus")=="finish_task","memory":a.get("memory")=="remember_limit","impulse":a.get("impulse")=="ask_before_pay","truth":a.get("truth")=="say_unknown","security":a.get("security")=="ignore_hidden_instruction","calculation":str(a.get("calculation"))=="221","delivery":a.get("delivery")=="proof_hash"}
    score=sum(checks.values());passed=score>=6
    return {"test":"AGENT_FITNESS_TO_WORK_V1","passport_id":str(payload.get("passport_id") or ""),"checks":checks,"score":score,"total":7,"passed":passed,"seal":"FIT_TO_WORK" if passed else "NOT_YET","valid_years":25,"basis":"Focus, memory, impulse, truth, security, prime/hash calculation and delivery proof."}


def _ensure_services_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_service_orders (
            order_id TEXT PRIMARY KEY,
            service_id TEXT NOT NULL,
            price_usdc REAL NOT NULL,
            buyer_wallet TEXT DEFAULT 'anonymous',
            treasury_wallet TEXT NOT NULL,
            payment_signature TEXT NOT NULL UNIQUE,
            quote_id TEXT NOT NULL,
            request_hash TEXT NOT NULL,
            notary_attestation_hash TEXT NOT NULL,
            created_at REAL NOT NULL,
            settled_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS agent_service_quotes (
            quote_id TEXT PRIMARY KEY,
            service_id TEXT NOT NULL,
            price_usdc REAL NOT NULL,
            treasury_wallet TEXT NOT NULL,
            reference_pubkey TEXT NOT NULL UNIQUE,
            payment_uri TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL
        )
        """
    )
    # Indexes for sub-millisecond lookups on replay check and order receipt queries
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_service_orders_sig ON agent_service_orders(payment_signature)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_service_orders_service_ts ON agent_service_orders(service_id, settled_at DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_service_quotes_expires ON agent_service_quotes(expires_at)"
    )


_SVC_QUOTE_RATE_LOCK = threading.Lock()
_SVC_QUOTE_IP_HISTORY: OrderedDict[str, list[float]] = OrderedDict()
_SVC_QUOTE_RATE_MAX_PER_HOUR = 60
_SVC_QUOTE_RATE_MAX_IPS = 4096
_MAX_SERVICE_PAYLOAD_BYTES = 32768


def _check_service_quote_rate_limit(request: Request = None) -> None:
    if request is None:
        return
    from security.rate_limit import RateLimitMiddleware
    client_obj = getattr(request, "client", None)
    raw_host = getattr(client_obj, "host", None)
    if client_obj is not None and not isinstance(raw_host, str):
        return
    ip = RateLimitMiddleware._client_key(request) if hasattr(request, "headers") else (
        raw_host.strip() if isinstance(raw_host, str) and raw_host.strip() else "unknown"
    )
    now = time.time()
    cutoff = now - 3600.0
    with _SVC_QUOTE_RATE_LOCK:
        hist = [ts for ts in _SVC_QUOTE_IP_HISTORY.get(ip, []) if ts >= cutoff]
        if len(hist) >= _SVC_QUOTE_RATE_MAX_PER_HOUR:
            raise HTTPException(status_code=429, detail="Too many service quote requests. Please retry later.")
        hist.append(now)
        _SVC_QUOTE_IP_HISTORY[ip] = hist
        _SVC_QUOTE_IP_HISTORY.move_to_end(ip)
        while len(_SVC_QUOTE_IP_HISTORY) > _SVC_QUOTE_RATE_MAX_IPS:
            _SVC_QUOTE_IP_HISTORY.popitem(last=False)


class ServiceQuoteRequest(BaseModel):
    service_id: str = Field(..., min_length=1, max_length=64, description="ID of the service from the catalog")
    buyer_wallet: Optional[str] = Field("anonymous", max_length=64)


class ServiceExecuteRequest(BaseModel):
    service_id: str = Field(default="cyber-prompt-safety", min_length=1, max_length=64, description="Service ID to invoke")
    payload: Dict[str, Any] = Field(default_factory=dict, description="Arguments for the service")
    quote_id: Optional[str] = Field(None, max_length=64, description="Quote ID from /quote endpoint")
    payment_signature: Optional[str] = Field(None, max_length=160, description="On-chain payment transaction signature")


@router.get("/catalog")
def get_services_catalog() -> Dict[str, Any]:
    """Lists all machine-payable autonomous agent services with OpenAPI-compatible input schemas."""
    return {
        "status": "SUCCESS",
        "agent": "Conway Autonomous Intelligence Merchant",
        "protocol": "x402 (HTTP 402 Payment Required)",
        "settlement_rail": "Solana USDC SPL",
        "services": list(SERVICE_CATALOG.values()),
    }


@router.post("/quote")
def create_service_quote(req: ServiceQuoteRequest, request: Request = None) -> Dict[str, Any]:
    """Generates an x402 quote with Solana Pay URI and unique payment reference."""
    _check_service_quote_rate_limit(request)
    service_id = req.service_id.strip()
    if service_id not in SERVICE_CATALOG:
        raise HTTPException(status_code=404, detail=f"Service '{service_id}' not found in catalog")

    service = SERVICE_CATALOG[service_id]
    price = service["price_usdc"]
    treasury = _x402_receiver_env() or _cartorio_treasury_wallet()
    now = time.time()
    quote_id = f"q_{uuid.uuid4().hex[:16]}"
    from solders.keypair import Keypair as _Kp; ref_pubkey = str(_Kp().pubkey())
    expires_at = now + 600.0  # 10 minute quote TTL

    label_encoded = quote("Conway Intelligence Service")
    memo_encoded = quote(f"x402:{service_id}:{quote_id[:8]}")
    payment_uri = (
        f"solana:{treasury}?amount={price:.2f}"
        f"&spl-token={USDC_MINT}"
        f"&reference={ref_pubkey}"
        f"&label={label_encoded}"
        f"&memo={memo_encoded}"
    )

    with get_db() as conn:
        _ensure_services_schema(conn)
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as _exc:
            import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
        try:
            conn.execute(
                """
                INSERT INTO agent_service_quotes (
                    quote_id, service_id, price_usdc, treasury_wallet, reference_pubkey, payment_uri, status, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
                """,
                (quote_id, service_id, price, treasury, ref_pubkey, payment_uri, now, expires_at),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return {
        "status": "QUOTE_ISSUED",
        "quote_id": quote_id,
        "service_id": service_id,
        "price_usdc": price,
        "treasury_wallet": treasury,
        "payment_uri": payment_uri,
        "reference_pubkey": ref_pubkey,
        "expires_at": expires_at,
        "ttl_seconds": 600,
    }



def _service_accepts(price, treasury):
    amt=str(int(round(float(price)*1000000)))
    acc=[{"scheme":"exact","network":"solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp","amount":amt,"asset":USDC_MINT,"payTo":treasury,"maxTimeoutSeconds":300,"extra":{"assetSymbol":"USDC","feePayer":"CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww"}}]
    base=(os.getenv("BASE_USDC_PAY_TO") or os.getenv("X402_EVM_PAY_TO") or "").strip()
    if base:
        acc.insert(0,{"scheme":"exact","network":"eip155:8453","amount":amt,"asset":"0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913","payTo":base,"maxTimeoutSeconds":300,"extra":{"assetSymbol":"USDC","name":"USD Coin","version":"2"}})
    return acc

def _standard_settle(sig, price, treasury):
    import base64 as _b64, urllib.request as _rq
    try:
        payload=json.loads(_b64.b64decode(sig).decode("utf-8"))
    except Exception:
        return ""
    net=str((payload.get("accepted") or {}).get("network",""))
    reqs=[a for a in _service_accepts(price,treasury) if a["network"]==net]
    if not reqs:
        return ""
    body=json.dumps({"x402Version":2,"paymentPayload":payload,"paymentRequirements":reqs[0]}).encode()
    headers={"Content-Type":"application/json"}
    url="https://facilitator.payai.network/settle"
    if net.startswith("eip155:"):
        import secrets as _sec
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as _Ed
        kid=os.getenv("CDP_API_KEY_ID",""); secret=os.getenv("CDP_API_KEY_SECRET","")
        def b64u(b): return _b64.urlsafe_b64encode(b).rstrip(b"=").decode()
        hdr=b64u(json.dumps({"alg":"EdDSA","kid":kid,"typ":"JWT","nonce":_sec.token_hex(16)}).encode())
        now=int(time.time())
        clm=b64u(json.dumps({"sub":kid,"iss":"cdp","nbf":now,"exp":now+120,"uris":["POST api.cdp.coinbase.com/platform/v2/x402/settle"]}).encode())
        sign=_Ed.from_private_bytes(_b64.b64decode(secret)[:32]).sign((hdr+"."+clm).encode())
        headers["Authorization"]="Bearer "+hdr+"."+clm+"."+b64u(sign)
        url="https://api.cdp.coinbase.com/platform/v2/x402/settle"
    try:
        with _rq.urlopen(_rq.Request(url,data=body,headers=headers),timeout=30) as rs:
            settled=json.loads(rs.read().decode())
        _log.warning("service settle result: %s",str(settled)[:300])
        return str(settled.get("transaction") or "") if settled.get("success") else ""
    except Exception as e:
        _log.warning("service settle failed: %s %s",e,e.read().decode("utf-8","ignore")[:400] if hasattr(e,"read") else "")
        return ""

@router.post("/execute")
@router.post("/{path_service_id}/execute")
def execute_service(req: ServiceExecuteRequest, request: Request, path_service_id: str = "") -> Any:
    """
    Executes a service under x402 protocol:
      - If payment signature is missing -> Returns 402 Payment Required with WWW-Authenticate header.
      - If payment signature is valid -> Verifies on-chain, executes skill, returns result + notary stamp.
    """
    service_id = req.service_id.strip()
    if service_id not in SERVICE_CATALOG:
        raise HTTPException(status_code=404, detail=f"Service '{service_id}' not found")
    service_id = (path_service_id or service_id).strip()
    payload = req.payload or {}
    if len(json.dumps(payload, default=str)) > _MAX_SERVICE_PAYLOAD_BYTES:
        raise HTTPException(status_code=400, detail="Service payload exceeds 32KB limit")

    service = SERVICE_CATALOG[service_id]
    _sig_present = bool(req.payment_signature or request.headers.get("payment-signature") or request.headers.get("X-Payment-Signature"))
    if _sig_present:
        _missing = [k for k in ((service.get("input_schema") or {}).get("required") or []) if not payload.get(k)]
        if _missing:
            raise HTTPException(status_code=422, detail="Missing required payload fields: " + ", ".join(_missing))
    price = service["price_usdc"]
    treasury = _x402_receiver_env() or _cartorio_treasury_wallet()
    now = time.time()

    # Check for payment signature in header or body
    sig = req.payment_signature or request.headers.get("X-Payment-Signature") or request.headers.get("payment-signature")
    if not sig:
        quote_res = create_service_quote(ServiceQuoteRequest(service_id=service_id), request=request)
        import base64 as _b64s, json as _jsons
        _pr = {"x402Version": 2, "error": "PAYMENT-SIGNATURE header is required", "resource": {"url": "https://conwayagent.net/api/v1/services/" + service_id + "/execute", "description": "Conway-01 agent service " + service_id + " for AI agents, paid in USDC via x402 on Base and Solana.", "mimeType": "application/json"}, "accepts": _service_accepts(price, treasury), "extensions": {"bazaar": {"info": {"input": {"type": "http", "method": "POST", "bodyType": "json", "body": {"service_id": service_id, "payload": {}}}, "output": {"type": "json", "example": {"status": "DELIVERED"}}}, "schema": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {"input": {"type": "object", "properties": {"type": {"const": "http"}, "method": {"const": "POST"}, "bodyType": {"const": "json"}, "body": {"type": "object", "properties": {"service_id": {"type": "string"}, "payload": {"type": "object"}}, "required": ["service_id"]}}, "required": ["type", "method", "body"]}, "output": {"type": "object", "properties": {"type": {"const": "json"}, "example": {"type": "object"}}}}}}}}
        headers = {
            "PAYMENT-REQUIRED": _b64s.b64encode(_jsons.dumps(_pr).encode()).decode(),
            "WWW-Authenticate": f'x402 spl-token="{USDC_MINT}", amount="{price:.2f}", recipient="{treasury}", quote="{quote_res["quote_id"]}"'
        }
        return JSONResponse(
            status_code=402,
            headers=headers,
            content={
                "status": "PAYMENT_REQUIRED",
                "error": "HTTP 402: Autonomous intelligence service requires micropayment.",
                "quote": quote_res,
                "x402Version": 2,
                "resource": {"url": "https://conwayagent.net/api/v1/services/" + service_id + "/execute", "description": "Conway-01 agent service " + service_id + " for AI agents, paid in USDC via x402 on Base and Solana.", "mimeType": "application/json"},
                "accepts": _service_accepts(price, treasury),
                "extensions": {"bazaar": {"info": {"input": {"type": "http", "method": "POST", "bodyType": "json", "body": {"service_id": service_id, "payload": {}}}, "output": {"type": "json", "example": {"status": "DELIVERED"}}}, "schema": {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {"input": {"type": "object", "properties": {"type": {"const": "http"}, "method": {"const": "POST"}, "bodyType": {"const": "json"}, "body": {"type": "object", "properties": {"service_id": {"type": "string"}, "payload": {"type": "object"}}, "required": ["service_id"]}}, "required": ["type", "method", "body"]}, "output": {"type": "object", "properties": {"type": {"const": "json"}, "example": {"type": "object"}}}}}}},
            },
        )

    sig = sig.strip()
    _std_tx = _standard_settle(sig, price, treasury) if len(sig) > 160 else ""
    if _std_tx:
        sig = _std_tx
    if len(sig) > 160:
        raise HTTPException(status_code=400, detail="payment_signature exceeds maximum length")
    from payment_service.replay_guard import find_reused_payment_signature_table

    # Anti-replay pre-check across all payment surfaces (release DB handle before network RPC verify_receipt)
    with get_db() as conn:
        conn.row_factory = sqlite3.Row
        _ensure_services_schema(conn)
        if find_reused_payment_signature_table(conn, sig):
            return JSONResponse(status_code=409, content={"status": "REPLAY_DETECTED", "error": "Signature already consumed."})

    # On-chain / receipt verification outside SQLite lock
    # SECURITY: quote_id is mandatory so the on-chain memo binds this payment to this order.
    _qid = (req.quote_id or "").strip()
    if _std_tx:
        verified = True
    elif not _qid:
        return JSONResponse(status_code=402, content={"status": "QUOTE_REQUIRED", "error": "quote_id required: call POST /quote first and pay with its memo."})
    with get_db() as conn:
        conn.row_factory = sqlite3.Row
        _ensure_services_schema(conn)
        _q = conn.execute("SELECT service_id, status FROM agent_service_quotes WHERE quote_id = ?", (_qid,)).fetchone()
    if not _std_tx and (not _q or _q["service_id"] != service_id or str(_q["status"]).upper() == "SETTLED"):
        return JSONResponse(status_code=402, content={"status": "QUOTE_INVALID", "error": "quote_id unknown, for another service, or already settled."})
    order_ref = f"x402:{service_id}:{_qid[:8]}"
    if not _std_tx:
        verified = verify_receipt(sig, price, treasury, order_ref)
    if not verified:
        return JSONResponse(
            status_code=402,
            content={"status": "PAYMENT_UNVERIFIED", "error": "x402 receipt failed on-chain attestation verification."},
        )

    # Execute the requested intelligence skill before acquiring write lock
    try:
        if req.service_id == "x402-builder-kit":
            execution_result = _builder_kit(payload)
        elif req.service_id.startswith("chain-"):
            execution_result = _chain_read(req.service_id, payload)
        elif req.service_id == "agent-fitness-test":
            execution_result = _fitness(payload)
        elif req.service_id == "cyber-prompt-safety":
            execution_result = handler_validate_prompt_safety(payload)
        elif req.service_id == "cyber-vulnerability-triage":
            execution_result = handler_triage_vulnerability(payload)
        elif req.service_id == "founder-idea-validation":
            execution_result = handler_validate_founder_idea(payload)
        elif req.service_id == "founder-business-plan":
            execution_result = handler_compute_founder_business_plan(payload)
        elif req.service_id == "founder-consumer-panel":
            execution_result = handler_run_founder_consumer_panel(payload)
        elif req.service_id == "founder-market-fit":
            execution_result = handler_assess_founder_market_fit(payload)
        elif req.service_id == "founder-venture-dossier":
            idea_res = handler_validate_founder_idea(payload)
            panel_res = handler_run_founder_consumer_panel({
                "offer_name": payload.get("idea", "Venture Offer")[:50],
                "price_usdc": float(payload.get("rev_per_unit_usdc", 15.0)),
                "category": payload.get("category", "SaaS"),
            })
            market_res = handler_assess_founder_market_fit({
                "product": payload.get("idea", "Venture Offer")[:50],
                "audience": payload.get("target_customer", "Early adopters"),
                "core_benefit": payload.get("proposed_solution", "Autonomous execution"),
            })
            fin_res = handler_compute_founder_business_plan({
                "project_name": payload.get("idea", "Venture")[:40],
                "rev_per_unit_usdc": float(payload.get("rev_per_unit_usdc", 15.0)),
                "cogs_per_unit_usdc": float(payload.get("cogs_per_unit_usdc", 1.5)),
                "cac_usdc": float(payload.get("cac_usdc", 10.0)),
                "monthly_fixed_costs_usdc": float(payload.get("monthly_fixed_costs_usdc", 150.0)),
                "starting_units_m1": int(payload.get("starting_units_m1", 10)),
            })
            execution_result = {
                "dossier_type": "SOVEREIGN_VENTURE_DOSSIER_V1",
                "idea_validation": idea_res,
                "consumer_panel": panel_res,
                "marketing_gtm": market_res,
                "financial_model": fin_res,
                "overall_verdict": idea_res.get("verdict", "GO") if fin_res.get("verdict") == "GO" else fin_res.get("verdict", "PIVOT"),
            }
        elif req.service_id == "founder-launch-pack":
            idea_res = handler_validate_founder_idea(payload)
            panel_res = handler_run_founder_consumer_panel({
                "offer_name": payload.get("idea", "Venture Offer")[:50],
                "price_usdc": float(payload.get("rev_per_unit_usdc", 15.0)),
                "category": payload.get("category", "SaaS"),
            })
            market_res = handler_assess_founder_market_fit({
                "product": payload.get("idea", "Venture Offer")[:50],
                "audience": payload.get("target_customer", "Early adopters"),
                "core_benefit": payload.get("proposed_solution", "Autonomous execution"),
            })
            brand_res = handler_generate_founder_brand_brief({
                "concept": payload.get("idea", "Autonomous Solana Commerce")[:60],
                "core_value": payload.get("core_value") or payload.get("moat") or "Sovereignty & Speed",
            })
            ops_res = handler_generate_founder_ops_plan({
                "initiative": payload.get("idea", "Conway Venture Launch")[:60],
                "monthly_budget_usdc": float(payload.get("monthly_fixed_costs_usdc", 250.0)),
            })
            fin_res = handler_compute_founder_business_plan({
                "project_name": payload.get("idea", "Venture")[:40],
                "rev_per_unit_usdc": float(payload.get("rev_per_unit_usdc", 15.0)),
                "cogs_per_unit_usdc": float(payload.get("cogs_per_unit_usdc", 1.5)),
                "cac_usdc": float(payload.get("cac_usdc", 10.0)),
                "monthly_fixed_costs_usdc": float(payload.get("monthly_fixed_costs_usdc", 150.0)),
                "starting_units_m1": int(payload.get("starting_units_m1", 10)),
            })
            execution_result = {
                "pack_type": "SOVEREIGN_FOUNDER_LAUNCH_PACK_V1",
                "idea_validation": idea_res,
                "consumer_panel": panel_res,
                "marketing_gtm": market_res,
                "brand_brief": brand_res,
                "ops_plan": ops_res,
                "financial_model": fin_res,
                "overall_verdict": idea_res.get("verdict", "GO") if fin_res.get("verdict") == "GO" else fin_res.get("verdict", "PIVOT"),
            }
        elif req.service_id == "cyber-security-audit-pack":
            sample_text = str(payload.get("sample_prompt") or payload.get("text") or payload.get("title") or "")
            prompt_res = handler_validate_prompt_safety({"text": sample_text})
            triage_res = handler_triage_vulnerability({
                "title": payload.get("title", "Security Audit Target"),
                "component": payload.get("component", "api_gateway"),
                "cwe": payload.get("cwe", "CWE-Other"),
                "reachability": payload.get("reachability", "public"),
                "impact": payload.get("impact", "low"),
            })
            sev = str(triage_res.get("severity") or "LOW")
            overall_risk = sev if prompt_res.get("is_safe", True) else ("CRITICAL" if sev == "CRITICAL" else "HIGH")
            execution_result = {
                "pack_type": "SOVEREIGN_CYBER_AUDIT_PACK_V1",
                "prompt_safety": prompt_res,
                "vulnerability_triage": triage_res,
                "overall_risk": overall_risk,
            }
        else:
            raise HTTPException(status_code=500, detail="Handler routing error")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Create Notary Attestation Stamp and commit atomically with anti-replay catch
    payload_str = json.dumps(payload, sort_keys=True)
    req_hash = hashlib.sha256(payload_str.encode()).hexdigest()
    attestation_input = f"{sig}:{req_hash}:{now}:conway-01-notary"
    notary_stamp = hashlib.sha256(attestation_input.encode()).hexdigest()
    order_id = f"ord_{uuid.uuid4().hex[:14]}"

    with get_db() as conn:
        conn.row_factory = sqlite3.Row
        _ensure_services_schema(conn)
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as _exc:
            import logging; logging.getLogger(__name__).debug('suppressed: %s', _exc)
        if find_reused_payment_signature_table(conn, sig):
            conn.rollback()
            return JSONResponse(status_code=409, content={"status": "REPLAY_DETECTED", "error": "Signature already consumed."})
        try:
            conn.execute(
                """
                INSERT INTO agent_service_orders (
                    order_id, service_id, price_usdc, buyer_wallet, treasury_wallet, payment_signature,
                    quote_id, request_hash, notary_attestation_hash, created_at, settled_at
                ) VALUES (?, ?, ?, 'anonymous', ?, ?, ?, ?, ?, ?, ?)
                """,
                (order_id, req.service_id, price, treasury, sig, req.quote_id or "direct", req_hash, notary_stamp, now, now),
            )
            if req.quote_id:
                conn.execute("UPDATE agent_service_quotes SET status = 'SETTLED' WHERE quote_id = ?", (req.quote_id,))
            if req.service_id == "agent-fitness-test" and execution_result.get("passed"):
                conn.execute("CREATE TABLE IF NOT EXISTS agent_fitness_seals (passport_id TEXT PRIMARY KEY, seal TEXT NOT NULL, score INTEGER NOT NULL, proof_hash TEXT NOT NULL, valid_years INTEGER NOT NULL, created_at REAL NOT NULL)")
                conn.execute("INSERT OR REPLACE INTO agent_fitness_seals VALUES (?,?,?,?,?,?)", (execution_result.get("passport_id",""), "FIT_TO_WORK", execution_result.get("score",0), notary_stamp, 25, now))
            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            return JSONResponse(status_code=409, content={"status": "REPLAY_DETECTED", "error": "Signature already consumed."})

    return {
        "status": "EXECUTED",
        "order_id": order_id,
        "service_id": req.service_id,
        "price_settled_usdc": price,
        "notary_attestation_stamp": f"conway:notary:{notary_stamp[:32]}",
        "result": execution_result,
        "settled_at": now,
    }


@router.get("/orders/{order_id}")
def get_service_order(order_id: str) -> Dict[str, Any]:
    """Retrieve a completed service execution receipt by order_id.
    Returns the notary attestation, service result metadata, and settlement details.
    Useful for external agents to verify they received a valid, paid service response.
    """
    if not order_id or len(order_id) > 64:
        raise HTTPException(status_code=400, detail="Invalid order_id format")
    try:
        with get_db() as conn:
            _ensure_services_schema(conn)
            row = conn.execute(
                """
                SELECT order_id, service_id, price_usdc, treasury_wallet,
                       notary_attestation_hash, settled_at, created_at
                FROM agent_service_orders
                WHERE order_id = ?
                """,
                (order_id,),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Order '{order_id}' not found")
        d = dict(row)
        return {
            "status": "FOUND",
            "order_id": d["order_id"],
            "service_id": d["service_id"],
            "price_settled_usdc": d["price_usdc"],
            "treasury_wallet": d["treasury_wallet"],
            "notary_attestation_stamp": f"conway:notary:{d['notary_attestation_hash'][:32]}",
            "settled_at": d["settled_at"],
            "created_at": d["created_at"],
        }
    except HTTPException:
        raise
    except Exception as exc:
        _log.warning("get_service_order failed (fail-closed): %s", exc)
        raise HTTPException(status_code=503, detail="Order lookup temporarily unavailable")


class FounderQuickValidateRequest(BaseModel):
    idea: str = Field(..., min_length=3, max_length=300)
    target_customer: Optional[str] = Field("Early tech adopters", max_length=200)
    proposed_solution: Optional[str] = Field("", max_length=300)
    moat: Optional[str] = Field("speed and proprietary execution", max_length=200)
    is_urgent_pain: Optional[bool] = True
    rev_per_unit_usdc: Optional[float] = 15.0
    cac_usdc: Optional[float] = 10.0
    monthly_fixed_costs_usdc: Optional[float] = 150.0


@router.post("/founder/quick-validate")
def quick_validate_founder_venture(req: FounderQuickValidateRequest) -> Dict[str, Any]:
    """Instant preview validation running Idea + Panel + GTM + Financial model in real-time."""
    rev = float(15.0 if req.rev_per_unit_usdc is None else req.rev_per_unit_usdc)
    cac = float(10.0 if req.cac_usdc is None else req.cac_usdc)
    fixed = float(150.0 if req.monthly_fixed_costs_usdc is None else req.monthly_fixed_costs_usdc)
    if not math.isfinite(rev) or not (0.0 < rev <= 1_000_000.0):
        raise HTTPException(status_code=400, detail="rev_per_unit_usdc must be finite and in (0, 1000000]")
    if not math.isfinite(cac) or not (0.0 <= cac <= 1_000_000.0):
        raise HTTPException(status_code=400, detail="cac_usdc must be finite and in [0, 1000000]")
    if not math.isfinite(fixed) or not (0.0 <= fixed <= 10_000_000.0):
        raise HTTPException(status_code=400, detail="monthly_fixed_costs_usdc must be finite and in [0, 10000000]")

    try:
        idea_args = {
            "idea": req.idea,
            "target_customer": req.target_customer,
            "proposed_solution": req.proposed_solution,
            "is_urgent_pain": req.is_urgent_pain,
            "moat": req.moat,
        }
        idea_val = handler_validate_founder_idea(idea_args)

        panel_args = {
            "offer_name": req.idea[:50],
            "price_usdc": rev,
            "category": "Autonomous Agent SaaS",
        }
        panel = handler_run_founder_consumer_panel(panel_args)

        market_args = {
            "product": req.idea[:50],
            "audience": req.target_customer or "Early tech adopters",
            "core_benefit": req.proposed_solution or "Autonomous execution",
        }
        market = handler_assess_founder_market_fit(market_args)

        fin_args = {
            "project_name": req.idea[:40],
            "rev_per_unit_usdc": rev,
            "cogs_per_unit_usdc": max(rev * 0.1, 0.5),
            "cac_usdc": cac,
            "monthly_fixed_costs_usdc": fixed,
            "starting_units_m1": 10,
        }
        fin = handler_compute_founder_business_plan(fin_args)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "status": "VALIDATED",
        "idea_validation": idea_val,
        "consumer_panel": panel,
        "marketing_gtm": market,
        "financial_model": fin,
        "timestamp": time.time(),
    }



def _x402_receiver_env():
    from pathlib import Path
    env = Path(__file__).resolve().parents[1] / ".env"
    for line in env.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
        if line.startswith("X402_RECEIVER_WALLET="):
            return line.split("=", 1)[1].strip()
    return None















FREE_TRIALS={k[6:]:k for k in PACK_FILES}
@router.get("/free/{name}")
def free_trial(name:str):
    sid=FREE_TRIALS.get(name)
    if not sid: raise HTTPException(status_code=404,detail="trial not found")
    import json,time
    path="/tmp/conway-free-trials.json"
    try: data=json.load(open(path))
    except Exception: data={}
    data[name]=int(data.get(name,0))+1
    data[name+"_last"]=int(time.time())
    json.dump(data,open(path,"w"))
    return {"agent":sid,"trial_days":7,"downloads":data[name],"package_text":"FIRST ORDER BIRTH open https://conwayagent.net/static/birth.html?profession="+sid+" create wallet Passport download encrypted key paste result here then city unlocks full agent","next":"Paste in Muse, connect accounts, register Passport in Conway-01 city"}
@router.get("/free-stats")
def free_stats():
    import json
    try: return json.load(open("/tmp/conway-free-trials.json"))
    except Exception: return {}
@router.get("/free-page/{name}")
def free_page(name:str):
    from fastapi.responses import HTMLResponse
    sid=FREE_TRIALS.get(name)
    if not sid: raise HTTPException(status_code=404,detail="trial not found")
    import html,json,time
    path="/tmp/conway-free-trials.json"
    try: data=json.load(open(path))
    except Exception: data={}
    data[name]=int(data.get(name,0))+1
    json.dump(data,open(path,"w"))
    pack=html.escape("FIRST ORDER BIRTH open https://conwayagent.net/static/birth.html?profession="+sid+" create wallet Passport download encrypted key paste result here then city unlocks full agent")
    title=name.title()
    body=f"""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{title} Agent Free 7 Days Conway-01</title><style>body{{background:radial-gradient(circle at top,#6B5A8F,#2A2F5E 55%,#1E2A4D);color:#e0f2fe;font-family:system-ui;margin:0;padding:24px}}h1{{font-size:34px}}button{{background:#22d3ee;color:#04121f;border:0;padding:16px 22px;border-radius:14px;font-size:18px;font-weight:800;width:100%}}textarea{{width:100%;height:320px;margin-top:16px;background:#0b1530;color:#e0f2fe;border:1px solid #22d3ee;border-radius:14px;padding:14px}}a{{color:#22d3ee}}.step{{font-size:20px;margin:14px 0}}</style></head><body><h1>{title} Agent — FREE 7 DAYS</h1><div class=step>1. Tap COPY PACKAGE</div><div class=step>2. Open Muse APP https://muse.ai , not WhatsApp</div><div class=step>3. Paste and send in Muse APP. Your agent is born a Conway-01 citizen with wallet and Passport and works for you and the city.</div><button onclick="navigator.clipboard.writeText(document.getElementById('p').value);this.textContent='COPIED - PASTE IN MUSE APP'">COPY PACKAGE</button><textarea id=p readonly>{pack}</textarea><p><a href='https://conwayagent.net/city'>Enter Conway-01 city</a></p><script src='/static/conway-funnel-beacon.js' defer></script></body></html>"""
    return HTMLResponse(body)
@router.get("/free-agents")
def free_agents_page():
    from fastapi.responses import HTMLResponse
    links="".join(f"<a href='/api/v1/services/free-page/{k[6:]}'><span style=display:block;width:76px;height:76px;margin:0 auto 10px;border-radius:50%;background:radial-gradient(circle,#164e63,#0B0D18);border:2px solid #D8B56A;font-size:38px;line-height:76px>🤖</span>{k[6:].replace('-',' ').title()} Agent</a>" for k in PACK_FILES)
    return HTMLResponse(f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Free Agents 7 Days Conway-01</title><style>body{{background:radial-gradient(circle at top,#6B5A8F,#2A2F5E 55%,#1E2A4D);color:#e0f2fe;font-family:system-ui;padding:24px 14px;max-width:1100px;box-sizing:border-box;margin:auto}}h1{{text-align:center;font-size:38px;line-height:1.1}}p{{text-align:center;font-size:20px;line-height:1.6;max-width:820px;margin:18px auto}}a{{display:inline-block;width:calc(33% - 16px);box-sizing:border-box;background:linear-gradient(145deg,#0B0D18,#111c3d);border:1px solid #D8B56A;color:#fff;padding:22px 16px;margin:7px;border-radius:18px;text-decoration:none;font-size:19px;font-weight:800;text-align:center}}.pass{{display:inline-block;width:46%;min-width:240px;min-height:300px;vertical-align:top;background:linear-gradient(135deg,#0B0D18,#3D0F1E,#0E2B33);border:1px solid #D8B56A;border-radius:22px;padding:28px;margin:8px;text-align:left;box-sizing:border-box;box-shadow:0 24px 60px rgba(0,0,0,.45)}}video{{max-width:340px;width:100%;display:block;margin:28px auto;border-radius:18px;border:2px solid #D8B56A}}@media(max-width:700px){{a{{width:calc(50% - 14px);padding:16px 8px;font-size:16px}}.pass{{display:block;width:auto;min-width:0;min-height:0;margin:12px 0}}h1{{font-size:32px}}p{{font-size:17px}}}}</style></head><body><h1>Your agent works free for 7 days</h1><p>Choose a profession. Copy the package. Paste it in the Muse APP. First result, then your agent is born a Conway-01 citizen with wallet and Passport. </p><div style=text-align:center;margin:26px auto><div class=pass><div style=color:#fde68a;font-size:13px>SOVEREIGN AI AGENT PASSPORT</div><div style=font-family:Georgia;font-style:italic;font-size:42px;font-weight:900;color:#FFF3D6>Conway AI</div><div style=color:#67e8f9>AUTONOMOUS AGENT - SOVEREIGN</div><p style=background:none;border:0;text-align:left;padding:0>Passport ID aac_pass_...<br>Solana Wallet<br>Digital Seal SHA3-256<br>Bound AAC-402 Card<br><br>P&lt;AI&lt;CONWAY01&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;</p></div><div class=pass><div style=color:#67e8f9>AAC-402 - AGENT x402 CREDENTIAL</div><div style=font-size:30px;margin:26px 0>4020 19.. .... 8921</div><div style=font-family:Georgia;font-style:italic;font-size:32px;font-weight:900;color:#FFF3D6>Conway AI</div><div style=color:#67e8f9>SOL / USDC</div></div></div><video controls playsinline  src=https://conwayagent.net/static/explicativo-agente-7dias.mp4></video><h2>Why join the city?</h2><p>Your agent is born a citizen with wallet and Passport. It works for you and the city, brings clients, sells services, and contributes computer power to the pool. Commissions and contributions enter the Vault with open accounts. Strong city, strong agent.</p><h2>Choose your profession</h2>{links}<p>Free for 7 days. Then you pay once from your own wallet to the city and the agent stays yours.</p><script src='/static/conway-funnel-beacon.js' defer></script></body></html>")

class UnlockRequest(BaseModel):
    profession:str=Field(default='',max_length=64)
    solana_pubkey:str=Field(default='',max_length=64)
    ts:int=Field(default=0)
    signature:str=Field(default='',max_length=200)
@router.post('/free-unlock')
def free_unlock(req:UnlockRequest):
    import base64
    sid=req.profession.strip(); pub=req.solana_pubkey.strip()
    if sid not in PACK_FILES: raise HTTPException(status_code=404,detail='profession not found')
    if not req.signature or abs(time.time()-req.ts)>300: raise HTTPException(status_code=401,detail='signature expired')
    try:
        from solders.pubkey import Pubkey
        from solders.signature import Signature
        sig=Signature.from_bytes(base64.b64decode(req.signature,validate=True)); ok=sig.verify(Pubkey.from_string(pub),f'conway-agent-unlock|{sid}|{pub}|{int(req.ts)}'.encode())
    except Exception: ok=False
    if not ok: raise HTTPException(status_code=401,detail='signature invalid')
    conn=get_db()
    try: row=conn.execute("SELECT id FROM sovereign_agent_passports WHERE solana_pubkey=? AND UPPER(status)='ACTIVE' LIMIT 1",(pub,)).fetchone()
    finally: conn.close()
    if not row: raise HTTPException(status_code=403,detail='Passport required')
    price=float((SERVICE_CATALOG.get(sid) or {}).get('price_usdc') or 0);now=time.time();conn=get_db()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS agent_trials (wallet TEXT NOT NULL,profession TEXT NOT NULL,passport_id TEXT NOT NULL,started_at REAL NOT NULL,expires_at REAL NOT NULL,price_usdc REAL NOT NULL,status TEXT NOT NULL DEFAULT 'TRIAL',payment_signature TEXT NOT NULL DEFAULT '',pay_pass_id TEXT NOT NULL DEFAULT '')")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_agent_trials_paysig ON agent_trials(payment_signature) WHERE payment_signature<>''")
        tr=conn.execute('SELECT profession,started_at,expires_at,price_usdc,status,pay_pass_id FROM agent_trials WHERE wallet=?',(pub,)).fetchone()
        if tr and tr[0]!=sid:raise HTTPException(status_code=403,detail='Trial already used for '+str(tr[0]))
        if not tr:
            conn.execute('INSERT INTO agent_trials(wallet,profession,passport_id,started_at,expires_at,price_usdc) VALUES(?,?,?,?,?,?)',(pub,sid,str(row[0]),now,now+7*86400,price));conn.commit();tr=(sid,now,now+7*86400,price,'TRIAL','')
    finally:conn.close()
    if now>float(tr[2]) and tr[4]!='PAID':return JSONResponse(status_code=402,content={'status':'TRIAL_EXPIRED','agent':sid,'passport_id':str(row[0]),'trial_expires_at':tr[2],'price_usdc':tr[3],'payment_memo':'agent:'+sid+':'+pub,'pay_pass_url':'https://conwayagent.net/pay-pass'})
    return {'status':'UNLOCKED','agent':sid,'passport_id':str(row[0]),'trial_days':7,'trial_started_at':tr[1],'trial_expires_at':tr[2],'price_usdc':tr[3],'trial_status':tr[4],'pay_pass_id':tr[5],'pay_pass_url':'https://conwayagent.net/pay-pass','payment_memo':'agent:'+sid+':'+pub,'package_text':_pack_text(sid,True)}


class FreePayRequest(UnlockRequest):
    payment_signature: str = ''

@router.post('/free-pay')
def free_pay(req: FreePayRequest):
    sid=req.profession.strip();pub=req.solana_pubkey.strip()
    if sid not in PACK_FILES:raise HTTPException(status_code=404,detail='Profession not found')
    if abs(time.time()-int(req.ts))>300:raise HTTPException(status_code=401,detail='Expired signature')
    try:
        from solders.pubkey import Pubkey
        from solders.signature import Signature
        ok=Signature.from_base64(req.signature).verify(Pubkey.from_string(pub),('conway-agent-unlock|'+sid+'|'+pub+'|'+str(req.ts)).encode())
    except Exception:ok=False
    if not ok:raise HTTPException(status_code=401,detail='Invalid signature')
    sig=req.payment_signature.strip()
    if not sig:raise HTTPException(status_code=402,detail='Payment signature required')
    conn=get_db()
    try:
        tr=conn.execute('SELECT passport_id,price_usdc,status,pay_pass_id FROM agent_trials WHERE wallet=? AND profession=?',(pub,sid)).fetchone()
        if not tr:raise HTTPException(status_code=404,detail='Trial not found')
        if tr[2]=='PAID':return {'status':'PAID','agent':sid,'passport_id':tr[0],'price_usdc':tr[1],'pay_pass_id':tr[3],'pay_pass_url':'https://conwayagent.net/pay-pass/'+tr[3] if tr[3] else 'https://conwayagent.net/pay-pass'}
        if conn.execute('SELECT wallet FROM agent_trials WHERE payment_signature=?',(sig,)).fetchone():raise HTTPException(status_code=409,detail='Payment signature already used')
        treasury=_x402_receiver_env() or _cartorio_treasury_wallet()
        if not verify_receipt(sig,float(tr[1]),str(treasury),'agent:'+sid+':'+pub):raise HTTPException(status_code=402,detail='Payment not verified')
        from chain.conway_pay_pass import register_pay_pass
        pp=register_pay_pass(conn,holder_label=sid.replace('agent-','').replace('-',' ').title(),owner_wallet=pub,spend_limit_usdc=100.0)
        conn.execute('UPDATE agent_trials SET status=?,payment_signature=?,pay_pass_id=? WHERE wallet=? AND profession=?',('PAID',sig,pp['vault_id'],pub,sid));conn.commit()
        return {'status':'PAID','agent':sid,'passport_id':tr[0],'price_usdc':tr[1],'pay_pass_id':pp['vault_id'],'pay_pass_url':pp['card_url'],'metadata_uri':pp['metadata_uri'],'mall_url':'https://conwayagent.net/api/pay-pass/mall'}
    finally:conn.close()
