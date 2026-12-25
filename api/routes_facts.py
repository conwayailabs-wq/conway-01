"""
api/routes_facts.py
===================
Canonical Single Source of Truth for Conway-01 ("Factos Verificados"):
  - GET /api/facts  -> structured JSON grounded in docs/public_claims.json + live DB/telemetry
  - GET /facts      -> public HTML verification page with clickable Solscan/Jupiter/endpoint proofs
  - GET /verified   -> alias for /facts
"""
from __future__ import annotations

import datetime
import html
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, JSONResponse

logger = logging.getLogger(__name__)
router = APIRouter()

_REPO_ROOT = Path(__file__).resolve().parents[1]
_CLAIMS_PATH = _REPO_ROOT / "docs" / "public_claims.json"


def _load_claims() -> Dict[str, Any]:
    try:
        return json.loads(_CLAIMS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _list_all_26_services() -> Dict[str, Any]:
    x402_items: List[Dict[str, Any]] = []
    try:
        from api.routes_x402 import get_work_services_catalog

        for spec in get_work_services_catalog():
            x402_items.append(
                {
                    "id": str(spec.get("service_id") or ""),
                    "title": html.unescape(str(spec.get("title") or "")),
                    "price_usdc": float(spec.get("price_usdc") or 0.0),
                    "endpoint": "POST /api/x402/work",
                    "category": "paid_x402_work_api",
                }
            )
    except Exception as exc:
        logger.debug("facts x402 catalog read failed: %s", exc)

    founder_items: List[Dict[str, Any]] = []
    try:
        from api.routes_agent_services import SERVICE_CATALOG

        for sid, spec in SERVICE_CATALOG.items():
            founder_items.append(
                {
                    "id": str(sid),
                    "title": html.unescape(str(spec.get("title") or spec.get("name") or sid)),
                    "price_usdc": float(spec.get("price_usd") or spec.get("price_usdc") or spec.get("price") or 0.0),
                    "endpoint": "GET /api/v1/services/catalog",
                    "category": "paid_founder_security_service",
                }
            )
    except Exception as exc:
        logger.debug("facts founder service catalog read failed: %s", exc)

    identity_items = [
        {
            "id": "aac402_passport_pay_pass",
            "title": "Conway Pay Pass (USDC spending pass)",
            "price_usdc": 0.0,
            "price_note": "Pay Pass: 0 USDC protocol fee, about 0.003 SOL network rent.",
            "endpoint": "POST /api/pay-pass/cards/register",
            "category": "identity_and_notary_rail",
        },
        {
            "id": "cartorio_digital_notary_ledger",
            "title": "Digital Notary Verification Ledger",
            "price_usdc": 0.0,
            "endpoint": "GET /api/cartorio/ledger",
            "category": "identity_and_notary_rail",
        },
    ]

    total = len(x402_items) + len(founder_items) + len(identity_items)
    return {
        "total_count": total,
        "definition": (
            f"{total} total services = {len(x402_items)} paid x402 work APIs (0.05 USDC) + "
            f"{len(founder_items)} paid Founder & Security services (0.05-35.00 USDC) + "
            f"{len(identity_items)} identity/notary endpoints. Plus profession agents 79-199 USDC, free 7-day trials, chain reads 0.001-0.002 USDC. Agent credentials are part of the identity rails, not extra services beyond the 55."
        ),
        "paid_x402_work_apis": x402_items,
        "paid_founder_and_security_services": founder_items,
        "identity_and_notary_rails": identity_items, "agent_credentials": [{"id": "aac_pass_8e9bbd45a508", "title": "Agent Passport", "status": "issued_to_conway_01", "price_label": "Earn by city contribution or one paid x402 order; paid issuance available", "metaplex_core_asset": "ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK", "solscan_url": "https://solscan.io/account/ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK", "endpoint": "GET /api/metaplex/passport/aac_pass_8e9bbd45a508/snapshot.json", "category": "agent_credential"}, {"id": "aac_crd_4c2b58859bd6", "title": "Agent Card (AAC-402)", "status": "issued_to_conway_01", "price_label": "Earn by city contribution or one paid x402 order; paid issuance available", "metaplex_core_asset": "BXJxLxusUNbikV1fARG4d5nPYUkqXy681fvoFv7chvLd", "solscan_url": "https://solscan.io/account/BXJxLxusUNbikV1fARG4d5nPYUkqXy681fvoFv7chvLd", "endpoint": "GET /api/metaplex/card/aac_crd_4c2b58859bd6.json", "category": "agent_credential"}],
    }


def _live_funnel_metrics() -> Dict[str, Any]:
    try:
        from api.routes_mint_verdict import get_funnel_metrics_snapshot

        return get_funnel_metrics_snapshot()
    except Exception as exc:
        logger.debug("facts funnel metrics skipped: %s", exc)
        return {
            "star_service_id": "mint_verdict",
            "star_page_views": 0,
            "star_quotes_started": 0,
            "star_orders_paid": 0,
            "revenue_by_service": {},
            "privacy_note": "Aggregate counters only; zero PII.",
        }


def _free_agent_funnel() -> Dict[str, Any]:
    import json as _json, time as _time
    openings={}
    try: openings={str(k):int(v) for k,v in _json.load(open("/tmp/conway-free-trials.json")).items() if not str(k).endswith("_last")}
    except Exception: openings={}
    trials={"total":0,"active":0,"expired_unpaid":0,"paid":0,"paid_revenue_usdc":0.0,"by_profession":{},"external":{"total":0,"active":0,"paid":0},"internal":{"total":0,"active":0,"paid":0}}
    try:
        from api.routes_agent_services import get_db
        conn=get_db(); now=_time.time()
        try:
            rows=conn.execute("SELECT t.profession,t.status,t.expires_at,t.price_usdc,COALESCE(p.agent_id,'') FROM agent_trials t LEFT JOIN sovereign_agent_passports p ON p.id=t.passport_id").fetchall()
        except Exception: rows=[]
        finally: conn.close()
        for prof,status,exp,price,agent_id in rows:
            aid=str(agent_id or ""); low=aid.lower(); seg="internal" if (low.startswith("conway") or aid in ("Ziggy","test-stylist","verify-birth","agent-stylist-Hn9sYi","") or low.startswith(("test-","verify-","internal-","pilot-"))) else "external"
            trials["total"]+=1; trials[seg]["total"]+=1; trials["by_profession"][str(prof)]=int(trials["by_profession"].get(str(prof),0))+1
            if str(status)=="PAID": trials["paid"]+=1; trials[seg]["paid"]+=1; trials["paid_revenue_usdc"]+=float(price or 0)
            elif float(exp or 0)>now: trials["active"]+=1; trials[seg]["active"]+=1
            else: trials["expired_unpaid"]+=1
    except Exception as exc: logger.debug("free funnel skipped: %s",exc)
    total_open=sum(openings.values())
    _ev={"copy_package":0,"birth_start":0,"key_download":0};_hb={}
    try:
        from api.routes_agent_services import get_db as _gdb
        _c=_gdb()
        try:
            _tabs={str(r[0]) for r in _c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "funnel_events" in _tabs:
                for _r in _c.execute("SELECT stage,COUNT(*) AS c FROM funnel_events GROUP BY stage").fetchall():
                    _d=dict(_r)
                    if str(_d.get("stage")) in _ev:_ev[str(_d["stage"])]=int(_d.get("c") or 0)
            if "agent_heartbeats" in _tabs and "agent_trials" in _tabs:
                for _r in _c.execute("SELECT h.passport_id AS pid,h.task AS task,COALESCE(p.agent_id,'') AS aid FROM agent_heartbeats h JOIN agent_trials t ON t.passport_id=h.passport_id LEFT JOIN sovereign_agent_passports p ON p.id=h.passport_id").fetchall():
                    _d=dict(_r);_aid=str(_d.get("aid") or "");_low=_aid.lower()
                    _seg="internal" if (_low.startswith("conway") or _aid in ("Ziggy","test-stylist","verify-birth","agent-stylist-Hn9sYi","") or _low.startswith(("test-","verify-","internal-","pilot-"))) else "external"
                    _hb.setdefault(str(_d.get("pid") or ""),{"seg":_seg,"tasks":[]})["tasks"].append(str(_d.get("task") or ""))
        finally:_c.close()
    except Exception as exc:logger.debug("funnel stages skipped: %s",exc)
    def _stage_count(pred):
        _sel=[v for v in _hb.values() if pred(v["tasks"])]
        return len(_sel),sum(1 for v in _sel if v["seg"]=="external"),sum(1 for v in _sel if v["seg"]=="internal")
    _paste=_stage_count(lambda t:"funnel-paste" in t)
    _unlock=_stage_count(lambda t:len(t)>0)
    _task=_stage_count(lambda t:any(x.startswith("first-task:") and x.endswith(":done") for x in t))
    _fit=_stage_count(lambda t:"fitness:done" in t)
    _raw=[("opening",total_open,None,None,"free page openings counter; includes tests and bots, not people"),("copy_package",_ev["copy_package"],None,None,"anonymous aggregate event, measured from 2026-12-25 only"),("paste_in_muse",_paste[0],_paste[1],_paste[2],"distinct trial Passports reporting signed heartbeat funnel-paste after pasting the package"),("birth_start",_ev["birth_start"],None,None,"anonymous aggregate event from birth page, measured from 2026-12-25 only"),("birth_complete_trial",trials["total"],trials.get("external",{}).get("total"),trials.get("internal",{}).get("total"),"agent_trials rows; Passport born and 7-day trial started"),("key_download",_ev["key_download"],None,None,"anonymous aggregate event on key download click, measured from 2026-12-25 only"),("unlock_signed_heartbeat",_unlock[0],_unlock[1],_unlock[2],"distinct trial Passports with a verified signed heartbeat; signing proves the owner-unlocked key was used"),("first_task_done",_task[0],_task[1],_task[2],"distinct trial Passports reporting first-task:{profession}:done"),("fitness_done",_fit[0],_fit[1],_fit[2],"distinct trial Passports reporting fitness:done"),("paid",trials["paid"],trials.get("external",{}).get("paid"),trials.get("internal",{}).get("paid"),"agent_trials PAID rows; conversion payment proven in the trial record")]
    _stages=[];_prev=None
    for _name,_count,_ext,_int,_src in _raw:
        _stages.append({"stage":_name,"count":_count,"external":_ext,"internal":_int,"conversion_from_previous_pct":round(100*_count/_prev,2) if _prev else None,"source":_src})
        _prev=_count
    return {"openings_total":total_open,"openings_by_profession":openings,"openings_note":"Page openings include tests and bots, not people.","trials":trials,"opening_to_trial_pct":round(100*trials["total"]/total_open,2) if total_open else 0.0,"trial_to_paid_pct":round(100*trials["paid"]/trials["total"],2) if trials["total"] else 0.0,"stages_id":"funnel-complete-v1","stages":_stages,"stages_note":"Ordered copy-paste-birth-unlock-task-payment funnel. Anonymous stages (opening/copy/birth_start/key_download) include tests and bots and cannot be split external/internal; Passport stages are split. Event stages are measured from 2026-12-25 and never backfilled, so a zero there means not yet measured, not proof nobody did it before. Paid is the only revenue proof."}

def _star_service_price() -> float:
    try:
        from api.routes_mint_verdict import get_star_verdict_price_usdc

        return get_star_verdict_price_usdc()
    except Exception:
        return 0.50


def _live_revenue_and_orders() -> Dict[str, Any]:
    delivered_count = 0
    delivered_usdc = 0.0
    orders_proof: List[Dict[str, Any]] = []
    try:
        from database import get_db

        with get_db() as conn:
            rows = conn.execute(
                "SELECT id, price_usd, status, payment_signature FROM work_orders "
                "WHERE UPPER(status) IN ('DELIVERED', 'PAID', 'PAID_PENDING') ORDER BY created_at ASC"
            ).fetchall()
            for r in rows:
                price = float(r["price_usd"] or 0.0)
                delivered_count += 1
                delivered_usdc += price
                sig = str(r["payment_signature"] or "").strip()
                orders_proof.append(
                    {
                        "order_id": str(r["id"]),
                        "price_usdc": round(price, 4),
                        "status": str(r["status"]),
                        "tx_signature": sig,
                        "tx_url": (f"https://basescan.org/tx/{sig}" if sig.startswith("0x") else f"https://solscan.io/tx/{sig}") if sig and not sig.startswith("spend:") else None, "network": "eip155:8453" if sig.startswith("0x") else "solana:mainnet",
                    }
                )
    except Exception as exc:
        logger.debug("facts live orders query failed: %s", exc)
    passports: List[Dict[str, Any]] = []
    try:
        from database import get_db

        with get_db() as conn:
            for r in conn.execute(
                "SELECT id, agent_id, card_id, status FROM sovereign_agent_passports ORDER BY created_at ASC"
            ).fetchall():
                passports.append({
                    "passport_id": str(r["id"]),
                    "agent_id": str(r["agent_id"] or ""),
                    "card_id": str(r["card_id"] or ""),
                    "status": str(r["status"] or ""),
                    "role": ("operator" if str(r["agent_id"] or "").lower().startswith("conway") else "invited_pilot" if str(r["agent_id"] or "") in {"Ziggy", "test-stylist", "verify-birth", "agent-stylist-Hn9sYi"} or not str(r["agent_id"] or "") or str(r["agent_id"] or "").lower().startswith(("test-", "verify-", "internal-", "pilot-")) else "external_client"),
                })
    except Exception as exc:
        logger.debug("facts passports query failed: %s", exc)
    seals: List[Dict[str, Any]] = []
    try:
        from database import get_db
        with get_db() as conn:
            if conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='agent_fitness_seals'").fetchone():
                for r in conn.execute("SELECT passport_id,seal,score,proof_hash,valid_years FROM agent_fitness_seals").fetchall():
                    seals.append({"passport_id": str(r["passport_id"]), "seal": str(r["seal"]), "score": int(r["score"]), "proof_hash": str(r["proof_hash"]), "valid_years": int(r["valid_years"])})
    except Exception:
        pass
    rep = {"delivered": 0, "failed": 0, "pending": 0, "delivery_rate_pct": None, "level": "NEW", "basis": "Real paid work only. Operator and invited pilot tests are labelled and never counted as external demand."}
    try:
        from database import get_db
        with get_db() as conn:
            for r in conn.execute("SELECT UPPER(status) s, COUNT(*) n FROM work_orders GROUP BY UPPER(status)").fetchall():
                if r["s"] == "DELIVERED":
                    rep["delivered"] = int(r["n"])
                elif r["s"] == "FAILED":
                    rep["failed"] = int(r["n"])
                else:
                    rep["pending"] += int(r["n"])
        tot = rep["delivered"] + rep["failed"]
        if tot > 0:
            rep["delivery_rate_pct"] = round(100 * rep["delivered"] / tot, 1)
        if rep["delivered"] >= 100 and (rep["delivery_rate_pct"] or 0) >= 98:
            rep["level"] = "ELITE"
        elif rep["delivered"] >= 10 and (rep["delivery_rate_pct"] or 0) >= 95:
            rep["level"] = "TRUSTED"
        elif rep["delivered"] >= 1:
            rep["level"] = "PROVING"
    except Exception:
        pass
    contrib=[]
    try:
        from database import get_db
        with get_db() as conn:
            tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            powmap={}
            if "pow_miner_credits" in tables:
                for r in conn.execute("SELECT worker_tag,cumulative_hashes,last_hashrate_hps,last_seen_at,passport_id FROM pow_miner_credits").fetchall():
                    if r["passport_id"]:
                        k=str(r["passport_id"]);old=powmap.get(k,{"worker_tag":"","cumulative_hashes":0,"hashrate_hps":0,"last_seen_at":0});old["worker_tag"]=(old["worker_tag"]+","+str(r["worker_tag"])).strip(",");old["cumulative_hashes"]+=float(r["cumulative_hashes"] or 0);old["hashrate_hps"]+=float(r["last_hashrate_hps"] or 0);old["last_seen_at"]=max(old["last_seen_at"],float(r["last_seen_at"] or 0));powmap[k]=old
            trialmap={}
            if "agent_trials" in tables:
                for r in conn.execute("SELECT passport_id,status,price_usdc FROM agent_trials").fetchall():trialmap[str(r["passport_id"])]={"status":str(r["status"]),"price_usdc":float(r["price_usdc"] or 0)}
            hbmap={}
            if "agent_heartbeats" in tables:
                for r in conn.execute("SELECT passport_id,task,ts FROM agent_heartbeats ORDER BY ts ASC").fetchall():
                    k=str(r["passport_id"]);old=hbmap.get(k,{"count":0,"last_task":"","last_ts":0});old["count"]+=1;old["receipts"]=old.get("receipts",0)+(1 if str(r["task"]).endswith(":done") or str(r["task"]).startswith("work:") else 0);old["last_task"]=str(r["task"]);old["last_ts"]=float(r["ts"]);hbmap[k]=old
            for x in passports:
                pw=powmap.get(x["passport_id"],{});tr=trialmap.get(x["passport_id"],{});fit=next((q["score"] for q in seals if q["passport_id"]==x["passport_id"]),0);delivered=rep["delivered"] if x["role"]=="operator" else 0
                score=round(delivered*10+hbmap.get(x["passport_id"],{}).get("receipts",0)*10+fit*5+min(50,float(pw.get("cumulative_hashes",0))/1000000)+(20 if tr.get("status")=="PAID" else 5 if tr else 0),2)
                contrib.append({"passport_id":x["passport_id"],"agent_id":x["agent_id"],"role":x["role"],"delivered_work":delivered,"work_receipts":hbmap.get(x["passport_id"],{}).get("receipts",0),"fitness_score":fit,"trial_status":tr.get("status",""),"pool_worker":pw.get("worker_tag",""),"pool_hashes":pw.get("cumulative_hashes",0),"pool_hashrate_hps":pw.get("hashrate_hps",0),"last_seen_at":pw.get("last_seen_at",0),"heartbeats":hbmap.get(x["passport_id"],{}).get("count",0),"last_task":hbmap.get(x["passport_id"],{}).get("last_task",""),"last_heartbeat_at":hbmap.get(x["passport_id"],{}).get("last_ts",0),"contribution_score":score})
            contrib.sort(key=lambda z:z["contribution_score"],reverse=True)
            total=sum(z["contribution_score"] for z in contrib)
            for i,z in enumerate(contrib):z["rank"]=i+1;z["contribution_pct"]=round(100*z["contribution_score"]/total,2) if total else 0
    except Exception as exc:
        logger.debug("facts contribution ledger failed: %s",exc)
    # rank-unico-v1: one honest ranking derived from the contribution ledger
    agent_ranking_unico=[]
    try:
        def _breakdown(z):
            return {"delivered_points":round(z.get("delivered_work",0)*10,2),"card_receipt_points":round(z.get("work_receipts",0)*10,2),"fitness_points":round(z.get("fitness_score",0)*5,2),"pool_points":round(min(50,float(z.get("pool_hashes",0))/1000000),2),"trial_points":20 if z.get("trial_status")=="PAID" else 5 if z.get("trial_status") else 0}
        agent_ranking_unico=[{"rank":z["rank"],"passport_id":z["passport_id"],"agent_id":z["agent_id"],"role":z["role"],"level":rep["level"] if z["role"]=="operator" else "NEW","delivered":z.get("delivered_work",0),"failed":rep["failed"] if z["role"]=="operator" else 0,"contribution_score":z["contribution_score"],"contribution_pct":z["contribution_pct"],"fitness_score":z.get("fitness_score",0),"fitness_seal":"FIT_TO_WORK" if z.get("fitness_score",0)>=6 else None,"heartbeats":z.get("heartbeats",0),"trial_status":z.get("trial_status",""),"score_breakdown":_breakdown(z)} for z in contrib]
    except Exception as exc:
        logger.debug("facts rank-unico failed: %s",exc)
    return {
        "agent_reputation": rep,
        "agent_contribution_ledger": contrib,
        "agent_contribution_formula": "delivered*10 + card_receipts*10 + fitness*5 + pool_hashes/1e6 capped 50 + trial paid 20/active 5",
        "agent_ranking_version": "rank-unico-v1",
        "agent_ranking_note": "One ranking only: agent_ranking and agent_contribution_ledger share the same rank, contribution_score and contribution_pct from one formula; score_breakdown explains every point. Operator, pilot and external roles are labelled. contribution_pct is a monitoring share, not a payout, share or entitlement.",
        "fitness_seals": seals,
        "agent_ranking": agent_ranking_unico,
        "passports_issued_count": len(passports),
        "passports_issued": passports,
        "paid_orders_count": delivered_count,
        "accumulated_revenue_usdc": round(delivered_usdc, 4),
        "orders": orders_proof,
        "note": "Paid x402 work orders; on-chain payments carry explorer links (Base tx 0x... on Basescan, Solana signatures on Solscan), Agent Card spends are ledger debits backed by on-chain top-ups. Operator and invited pilot tests are labelled. One external paid probe is recorded: SettledScout paid 0.02 USDC on Base for Mint Verdict on 2026-12-25 (tx 0xcb5361aa6aadd6be9cf64e683b86e54ceb4ed46372daaf3d317925c4974da2fc). It is an indexer/crawler verification purchase, not an organic client or trial conversion. Two external trial citizens exist, unpaid.",
    }


_TREASURY_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}


def _live_treasury_balances(wallet_addr: str) -> Dict[str, Any]:
    import json
    import time
    import urllib.request

    from config import config

    now = time.time()
    data = _TREASURY_CACHE["data"]
    if data is None or now - _TREASURY_CACHE["ts"] >= 60.0:
        url = (getattr(config, "SOLANA_RPC_URL", "") or "").strip()
        if not url:
            url = "https://solana-rpc.publicnode.com"

        def rpc(method, params):
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
            req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                return json.load(resp)["result"]

        def token(mint):
            rows = rpc("getTokenAccountsByOwner", [wallet_addr, {"mint": mint}, {"encoding": "jsonParsed"}])["value"]
            return round(sum(float(r["account"]["data"]["parsed"]["info"]["tokenAmount"]["uiAmountString"]) for r in rows), 6)

        try:
            data = {
                "sol": round(rpc("getBalance", [wallet_addr])["value"] / 1e9, 9),
                "usdc": token("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"),
                "conway": token("5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"),
                "as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
            }
            _TREASURY_CACHE.update(ts=now, data=data)
        except Exception as exc:
            logger.debug("facts on-chain treasury read failed: %s", exc)

    if data is None:
        source, when = "unavailable", "never"
        data = {"sol": None, "usdc": None, "conway": None, "as_of": None}
    else:
        source = "onchain_rpc" if now - _TREASURY_CACHE["ts"] < 60.0 else "onchain_rpc_stale"
        when = data["as_of"]
    return {
        "treasury_wallet": wallet_addr,
        "solscan_url": f"https://solscan.io/account/{wallet_addr}",
        "sol_balance": data["sol"],
        "usdc_balance": data["usdc"],
        "conway_sol_balance": data["conway"],
        "as_of_utc": data["as_of"],
        "autonomous_onchain_spend_sol_24h": 0.0,
        "estimated_edge_power_usd_per_day": 0.08,
        "runway_disclosure": (
            f"Balances read on-chain (last successful read: {when}). The treasury is operated by the founder, "
            "who also deposits, withdraws and reinvests funds; a balance is not revenue. "
            "Electricity and VPS hosting are paid off-chain by the operator."
        ),
        "source": source,
        "base": _live_base_balances(),
    }


def _live_base_balances():
    import json, urllib.request
    addr = "0xD5f4bF21FEB965BFE3A5a94b55f17c21a395004b"
    try:
        def rpc(m,p):
            b=json.dumps({"jsonrpc":"2.0","id":1,"method":m,"params":p}).encode()
            r=urllib.request.Request("https://base-rpc.publicnode.com",b,{"Content-Type":"application/json"})
            return json.load(urllib.request.urlopen(r,timeout=5))["result"]
        eth=int(rpc("eth_getBalance",[addr,"latest"]),16)/1e18
        data="0x70a08231000000000000000000000000"+addr[2:].lower()
        usdc=int(rpc("eth_call",[{"to":"0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913","data":data},"latest"]),16)/1e6
        return {"wallet":addr,"network":"eip155:8453","eth_balance":round(eth,9),"usdc_balance":round(usdc,6),"basescan_url":"https://basescan.org/address/"+addr,"source":"onchain_rpc"}
    except Exception:
        return {"wallet":addr,"network":"eip155:8453","eth_balance":None,"usdc_balance":None,"basescan_url":"https://basescan.org/address/"+addr,"source":"unavailable"}
_LOCK1_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}


def _live_lock1_vesting_status() -> Dict[str, Any]:
    """Query Lock #1 (BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR) live on-chain vesting state."""
    import base64
    import struct
    import time
    import urllib.request

    now_ts = time.time()
    if _LOCK1_CACHE.get("data") is not None and (now_ts - float(_LOCK1_CACHE.get("ts") or 0.0)) < 300.0:
        return dict(_LOCK1_CACHE["data"])

    escrow = "BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR"
    vault = "EJeTu2sCKebJBS2sjwf35EGwW2Dwu4Mux52FMn3oP2qC"
    cliff_ts = 1793901600  # 2026-11-05T18:00:00Z
    freq_sec = 2628000     # 12 monthly periods (2026-12-06 to 2027-11-05)
    num_periods = 12
    total_initial = 4546584.390888
    amt_per_period = total_initial / num_periods
    claimed_tokens = 0.0
    vault_balance = total_initial
    source = "schedule_fallback"

    rpc_candidates = []
    env_rpc = (os.getenv("SOLANA_RPC_URL") or "").strip()
    if env_rpc and "devnet" not in env_rpc.lower():
        rpc_candidates.append(env_rpc)
    if "https://solana-rpc.publicnode.com" not in rpc_candidates:
        rpc_candidates.append("https://solana-rpc.publicnode.com")

    for rpc_url in rpc_candidates:
        try:
            def _rpc(method: str, params: list) -> Any:
                req = urllib.request.Request(
                    rpc_url,
                    data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "User-Agent": "conway-facts/1.0"},
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    return json.loads(resp.read().decode("utf-8")).get("result")

            acc = (_rpc("getAccountInfo", [escrow, {"encoding": "base64"}]) or {}).get("value")
            if acc and isinstance(acc.get("data"), list) and acc["data"]:
                raw = base64.b64decode(acc["data"][0])
                if len(raw) >= 192:
                    cliff_ts, freq_sec, _cliff_amt, amt_raw, num_periods, claimed_raw = struct.unpack_from("<QQQQQQ", raw, 144)
                    amt_per_period = amt_raw / 1_000_000.0
                    claimed_tokens = claimed_raw / 1_000_000.0
                    source = "solana_mainnet_live"
            vbal = (_rpc("getTokenAccountBalance", [vault]) or {}).get("value")
            if vbal and vbal.get("uiAmount") is not None:
                vault_balance = float(vbal["uiAmount"])
            if source == "solana_mainnet_live":
                break
        except Exception:
            continue

    elapsed_periods = 0
    if freq_sec > 0 and now_ts > cliff_ts:
        elapsed_periods = min(num_periods, int((now_ts - cliff_ts) // freq_sec))
    unlocked_by_schedule = round(elapsed_periods * amt_per_period, 6)
    remaining_time_locked = round(max(0.0, total_initial - unlocked_by_schedule), 6)
    unclaimed_unlocked = round(max(0.0, unlocked_by_schedule - claimed_tokens), 6)

    data = {
        "escrow": escrow,
        "vault_ata": vault,
        "status": "ACTIVE_MONTHLY_VESTING",
        "periods_total": num_periods,
        "periods_elapsed": elapsed_periods,
        "amount_per_period": round(amt_per_period, 6),
        "total_initial_tokens": total_initial,
        "unlocked_by_schedule_tokens": unlocked_by_schedule,
        "claimed_onchain_tokens": round(claimed_tokens, 6),
        "unclaimed_but_unlocked_tokens": unclaimed_unlocked,
        "remaining_in_vault_tokens": round(vault_balance, 6),
        "remaining_time_locked_tokens": remaining_time_locked,
        "first_unlock_utc": "2026-12-06T04:00:00Z",
        "final_unlock_utc": "2027-11-05T18:00:00Z",
        "source": source,
        "summary": (
            f"Lock #1 ({escrow}) is already in active monthly vesting (12 periods, 2026-12-06 to 2027-11-05 UTC): "
            f"{elapsed_periods}/{num_periods} periods unlocked by schedule ({unlocked_by_schedule:,.6f} tokens), "
            f"{claimed_tokens:,.6f} tokens claimed on-chain so far, "
            f"{vault_balance:,.6f} tokens remaining in escrow vault ({remaining_time_locked:,.6f} still time-locked). "
            "Locks #2-#6 remain 100% locked until 2027-11-12 to 2027-12-07 UTC."
        ),
    }
    _LOCK1_CACHE["ts"] = now_ts
    _LOCK1_CACHE["data"] = data
    return data


def _live_rails_status() -> Dict[str, Any]:
    from miner_onboarding.p2pool_telemetry import get_mining_state_snapshot

    monero_status = "STANDBY_OR_SYNCING"
    monero_detail = "Monero P2Pool Mini (pool.conwayagent.net:3333) — dynamically pauses under host RAM_GUARD (200/350 MB XMRig, 2500 MB P2Pool) or during monerod sync."
    snap: Dict[str, Any] = {}
    try:
        snap = get_mining_state_snapshot(use_cache=True)
        overall = snap.get("overall_status", "UNKNOWN")
        if overall == "ONLINE":
            monero_status = "ACTIVE"
        elif overall == "DEGRADED":
            monero_status = "DEGRADED"
        elif overall == "OFFLINE":
            monero_status = "OFFLINE"
        elif (snap.get("local_monerod") or {}).get("synced"):
            monero_status = "SYNCED_STANDBY"
        else:
            monero_status = "SYNCING_STANDBY"
    except Exception as exc:
        logger.debug("facts monero snapshot read failed: %s", exc)
    ln_summary: Dict[str, Any] = {
        "status": "NOT_ACTIVE",
        "detail": "Lightning is not currently offered in live quotes.",
        "proof_endpoint": "https://conwayagent.net/api/x402/lightning/ledger",
    }
    try:
        from payment_service.lightning_receipts import get_lightning_status_summary

        s = get_lightning_status_summary()
        if s.get("configured"):
            ln_summary = {
                "status": "BRIDGE_RECEIVING",
                "detail": (
                    f"Direct Lightning x402 receiving via {s.get('provider')} "
                    f"(min {s.get('min_sats')} sats, max {s.get('max_sats')} sats, "
                    f"fee {s.get('fee_pct')}%, expiry {s.get('invoice_expiry_seconds')}s, "
                    f"no fixed FX rate, no client keys stored). Status stays BRIDGE_RECEIVING until live external proofs complete."
                ),
                "provider": s.get("provider"),
                "lightning_address": s.get("lightning_address"),
                "min_sats": s.get("min_sats"),
                "max_sats": s.get("max_sats"),
                "fee_pct": s.get("fee_pct"),
                "settlement_time": s.get("settlement_time"),
                "btc_usd_rate": s.get("btc_usd_rate"),
                "rate_source": s.get("rate_source"),
                "rate_timestamp_utc": s.get("rate_timestamp_utc"),
                "fixed_rate": False,
                "verified_payments_count": s.get("verified_payments_count"),
                "proof_endpoint": s.get("proof_endpoint"),
                "status_endpoint": s.get("status_endpoint"),
            }
    except Exception as exc:
        logger.debug("facts lightning summary failed: %s", exc)
    return {
        "solana_x402_v2": {
            "status": "LIVE",
            "network": "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
            "proof_endpoint": "https://conwayagent.net/api/x402/work",
        },
        "bitcoin_lightning": ln_summary,
        "monero_p2pool": {
            "status": monero_status,
            "stratum_endpoint": "pool.conwayagent.net:3333",
            "detail": monero_detail,
            "proof_endpoint": "https://conwayagent.net/api/city/public-stats",
            "hashrate_hps": float(snap.get("hashrate_hps") or 0.0),
            "hashrate_verified": bool(snap.get("hashrate_verified", False)),
            "workers_connected": int((snap.get("live_workers") or {}).get("connected_count") or 0),
            "verified_operator_xmr": float((snap.get("verified_operator_payouts") or {}).get("verified_xmr") or 0.0),
        },
    }


def _safe_cartorio_vault_snapshot() -> Dict[str, Any]:
    try:
        from economic_core.institutional_liquidity_sync import get_cartorio_vault_snapshot

        return get_cartorio_vault_snapshot(include_onchain_balances=True, limit=15)
    except Exception as exc:
        logger.debug("facts cartorio vault snapshot failed: %s", exc)
        return {"status": "UNAVAILABLE", "error": "vault_snapshot_unavailable"}


def _safe_creator_rewards_snapshot() -> Dict[str, Any]:
    try:
        from economic_core.pump_creator_rewards import get_creator_rewards_facts_snapshot

        return get_creator_rewards_facts_snapshot(include_live_watch=True, limit=15)
    except Exception as exc:
        logger.debug("facts creator rewards snapshot failed: %s", exc)
        return {"status": "UNAVAILABLE", "error": "creator_rewards_unavailable"}


def build_verified_facts() -> Dict[str, Any]:
    claims = _load_claims()
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    token = claims.get("token") or {}
    burns = claims.get("burns") or {}
    locks = claims.get("jupiter_locks") or {}
    wallets = claims.get("wallets") or {}
    passport = claims.get("passport") or {}
    channels = claims.get("official_channels") or {}

    live_supply = {}
    try:
        from agent_core.onchain_telemetry import get_live_treasury_metrics

        live_supply = get_live_treasury_metrics()
    except Exception:
        live_supply = {}

    burn_txs = []
    for tx in burns.get("transactions") or []:
        sig = str(tx.get("tx") or "")
        burn_txs.append(
            {
                "label": tx.get("label"),
                "amount": tx.get("amount"),
                "tx": sig,
                "tx_url": (f"https://basescan.org/tx/{sig}" if sig.startswith("0x") else f"https://solscan.io/tx/{sig}") if sig and not sig.startswith("spend:") else None, "network": "eip155:8453" if sig.startswith("0x") else "solana:mainnet",
            }
        )

    escrows_out = []
    for lk in locks.get("locks") or []:
        esc = str(lk.get("escrow") or "")
        ctx = str(lk.get("creation_tx") or "")
        escrows_out.append(
            {
                "label": lk.get("label"),
                "escrow": esc,
                "vault_ata": lk.get("vault_ata"),
                "program": lk.get("program"),
                "locked_tokens": lk.get("locked_tokens"),
                "unlock_date_utc": lk.get("unlock_date_utc"),
                "vesting_schedule": lk.get("vesting_schedule"),
                "solscan_escrow_url": f"https://solscan.io/account/{esc}" if esc else None,
                "solscan_creation_tx_url": f"https://solscan.io/tx/{ctx}" if ctx else None,
            }
        )

    treasury_wallet = str(wallets.get("agent_hot_signer") or "6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt")
    return {
        "canonical_source": "https://conwayagent.net/api/facts",
        "updated_at_utc": now_utc,
        "services": _list_all_26_services(),
        "token": {
            "symbol": token.get("symbol", "$Conway-Sol"),
            "mint": token.get("mint", "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"),
            "program": token.get("program", "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"),
            "decimals": token.get("decimals", 6),
            "initial_supply": burns.get("initial_supply", 1000000000),
            "current_supply": live_supply.get("current_supply") or burns.get("current_supply", 964459946.68),
            "total_supply_burned": live_supply.get("total_supply_burned") or burns.get("total_supply_burned", 35540053.32),
            "burned_pct": live_supply.get("burned_pct") or 3.55,
            "dex": token.get("dex", "PumpSwap (via Pump.fun)"),
            "pair_address": token.get("pair_address", "2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM"),
            "dexscreener_url": token.get("dexscreener_url"),
            "solscan_mint_url": token.get("solscan_mint_url"),
            "holders_note": "Live holder count and pool liquidity are verifiable directly on Solscan and DexScreener links.",
        },
        "burns": {
            "total_supply_reduction_tokens": live_supply.get("total_supply_burned") or burns.get("total_supply_burned", 35540053.32),
            "itemized_buyback_burn_tokens": burns.get("autonomous_buyback_tokens", 513827),
            "unitemized_supply_reduction_tokens": round((live_supply.get("total_supply_burned") or burns.get("total_supply_burned", 35540053.32)) - burns.get("autonomous_buyback_tokens", 513827), 2),
            "explanation": burns.get("explanation"),
            "transactions": burn_txs,
        },
        "jupiter_locks": {
            "locks_count": len(escrows_out),
            "total_locked_tokens": locks.get("announced_total_tokens", 13523775.210112),
            "program": "LocpQgucEQHbqNABEYvBvwoxCPsSbG91A1QaQhQQqjn",
            "unlock_window": locks.get("unlock_date", "Lock #1 active monthly vesting (2026-12-06 to 2027-11-05 UTC); Locks #2-#6 unlock 2027-11-12 to 2027-12-07 UTC"),
            "lock1_active_vesting": _live_lock1_vesting_status(),
            "escrows": escrows_out,
        },
        "treasury": _live_treasury_balances(treasury_wallet),
        "revenue_x402": _live_revenue_and_orders(),
        "funnel_metrics": _live_funnel_metrics(),
        "free_agent_funnel": _free_agent_funnel(),
        "star_service": {
            "service_id": "mint_verdict",
            "title": "Mint Verdict — Paste a mint, get an instant on-chain verdict",
            "page_url": "https://conwayagent.net/verdict",
            "api_endpoint": "POST /api/v1/verdict/run",
            "share_url_pattern": "https://conwayagent.net/verdict/r/{report_id}",
            "active_price_usdc": _star_service_price(),
            "proposed_price_usdc": 0.50,
            "pricing_status": "APPROVED_LIVE",
        },
        "payment_rails": _live_rails_status(),
        "identity_and_pqc": {
            "canonical_active_passport_id": passport.get("canonical_active_passport_id", "aac_pass_8e9bbd45a508"),
            "legacy_deprecated_passport_id": passport.get("legacy_deprecated_passport_id", "aac_pass_d11f3cbfdb50"),
            "cartorio_ledger_url": "https://conwayagent.net/api/cartorio/ledger",
            "pqc_summary": passport.get("pqc_summary"),
        },
        "hardware_and_guardrails": {
            "hardware": claims.get("hardware") or {"estimated_power_watts": 21, "measurement_status": "estimated_not_metered"},
            "spend_limits_usd": claims.get("spend_limits_usd") or {},
        },
        "city_3d_status": {
            "live": [
                "3D City WebGL visualization (https://conwayagent.net/city)",
                "Live City State & Public Stats APIs (/api/city/state, /api/city/public-stats)",
                "Digital Notary ledger (genesis passport: aac_pass_8e9bbd45a508; issuance open by city contribution, one paid x402 order, or paid settlement)",
                "x402 paid work API (see revenue_x402 for delivered orders)",
            ],
            "beta_pre_merchant": [
                "12 City plots (community-reserved, not for sale — currently 0/12 occupied, no verified external merchant sales yet)",
                "Pay Pass mall, billboards, GPS auctions, and non-custodial swap UI (functional endpoints in beta; no verified public third-party merchant volume yet)",
            ],
        },
        "disclosures": {
            "audit_disclaimer": claims.get(
                "audit_disclaimer",
                "Automated static analysis and heuristic diagnostics — not third-party human security audits.",
            ),
            "zenodo_doi": channels.get("doi", "10.5281/zenodo.24842494"),
            "zenodo_url": channels.get("zenodo", "https://doi.org/10.5281/zenodo.24842494"),
            "zenodo_latest_doi": "10.5281/zenodo.25431562",
            "zenodo_latest_url": "https://doi.org/10.5281/zenodo.25431562",
            "zenodo_note": channels.get(
                "zenodo_note",
                "Open-access Zenodo preprint repository (Concept DOI 10.5281/zenodo.24842494; v1.1 published at 10.5281/zenodo.25431562); repository archive only, not peer-reviewed.",
            ),
            "legacy_domain_conwayai_net": "Deprecated / offline intentionally (HTTP 530; no old pages served). Canonical domain is https://conwayagent.net.",
        },
        "known_protocol_wallets": {
            "labeling_disclosure": "Only protocol-controlled and on-chain escrow addresses are labeled below. Remaining top-holder wallets are external market participants not controlled by Conway.",
            "addresses": [
                {"label": "Operational Treasury Wallet", "address": treasury_wallet, "role": "x402 / operations (founder-controlled, non-custodial)"},
                {"label": "Notary Vault Wallet", "address": "8vzuKBr9b2AfDQZZhhwN7qjeZdfWCe5UcQ8DoSksZgqG", "role": "30% liquidity split & PumpSwap LP custody"},
                {"label": "Pump.fun Coin Creator Wallet", "address": "9kTvQtoqd2DyG5QNSNya54GLM1vZimNTtFR372PEnBQb", "role": "Permissionless PumpSwap creator-fee recipient"},
                {"label": "Official PumpSwap LP Pool", "address": token.get("pair_address", "2eSRwnu4GwZAukXtz4k3W2BSeUuZcMC3ZVAEoK3jb7MM"), "role": "Primary $Conway-Sol / SOL liquidity pool"},
                *[
                    {"label": f"Jupiter Lock {e.get('label', '')}", "address": e.get("escrow", ""), "role": f"Time-locked escrow ({e.get('vesting_schedule', '')})"}
                    for e in escrows_out
                ],
            ],
            "top_holders_outside_pool_2026_12_19": [
                {"rank": 1, "address": "8bzLfpvasqzveXbRBtD9vERW7E9nCGW4Dm59PvdN3TQS", "pct_supply": 9.97, "label": "Unknown (unlabeled external holder)"},
                {"rank": 2, "address": "4ezjQawdsH3GGjPJiFnnCUQ4tPtP5iKmj1HQ2Po4PqEX", "pct_supply": 6.63, "label": "Unknown (unlabeled external holder)"},
                {"rank": 3, "address": "ELru9WkNu7WLDyXLviJ4BvaTraoK4BhM8SuZY2qZfuJ9", "pct_supply": 6.24, "label": "Unknown (unlabeled external holder)"},
                {"rank": 4, "address": "7w3GsLTRdqC54dmYcyrsCvaEJbNNAfBB6BVK1DfLEBaK", "pct_supply": 3.14, "label": "Unknown (unlabeled external holder)"},
            ],
        },
        "vault": _safe_cartorio_vault_snapshot(),
        "creator_rewards": _safe_creator_rewards_snapshot(),
        "changelog": [
            {
                "date_utc": "2026-12-14T06:37:00Z",
                "change": "Completed Phase 0 non-custodial hardening, activated approved USDC pricing (Mint Verdict 0.50, Dossier 2.50, Launch Pack 15.00, Security Audit 35.00, M2M 0.05 USDC), verified LIVE_AUTONOMOUS Pump.fun creator rewards (2 autonomous claims), and verified first PumpSwap LP deposit proof (LIVE_WITH_LP_PROOFS, 2.610153 LP tokens in Vault wallet).",
                "proof": "https://solscan.io/tx/3gxPFNKHZtPwgm74vijiDJt6qXTLWyzy4Y9oix8dAcw4GqNEVo9rB2Rkz91wErc6RND5TNtcYVrd5BSnm58DmFTt",
            },
            {
                "date_utc": "2026-12-09T13:05:00Z",
                "change": "Reconciled hot wallet balance to 0.019326282 SOL / 0.0 USDC on-chain, documented 0.0 SOL autonomous 24h burn and honest on-chain USDC runway (0 days without operator funding), and upgraded x402 frontend TX to SPL Token TransferChecked (opcode 12).",
                "proof": "https://solscan.io/account/6xdrhYUaRww1Nm7BbZxaKJ5q9aPiqK9QavUZkNe3ZqPt",
            },
            {
                "date_utc": "2026-12-09T08:30:00Z",
                "change": "Locked initial canonical 26-service breakdown (15 x402 work + 9 Founder & Security + 2 identity/notary; prices later updated on 2026-12-14 to 0.05-35.00 USDC), added this revision log, and confirmed all 6 Jupiter Lock escrows on-chain sum to 13,523,775.210112.",
                "proof": "https://solscan.io/account/BP5H7CWyRg9krV2FoYWzmRBkkdhsmVx1MNs91xL7RqR",
            },
            {
                "date_utc": "2026-12-09T08:15:00Z",
                "change": "Added live on-chain Lock #1 monthly vesting tracker (12 monthly periods, 2026-12-06 to 2027-11-05 UTC).",
                "proof": "https://solscan.io/account/EJeTu2sCKebJBS2sjwf35EGwW2Dwu4Mux52FMn3oP2qC",
            },
            {
                "date_utc": "2026-12-09T07:45:00Z",
                "change": "Published initial Verified Facts single source of truth (/facts, /verified, /api/facts) reconciling all 6 Jupiter Lock escrows, PumpSwap pool, burn breakdown (513,827 itemized BurnChecked vs 35,540,053.32 total supply reduction), active passport aac_pass_8e9bbd45a508, and Zenodo Concept DOI 10.5281/zenodo.24842494.",
                "proof": "https://conwayagent.net/api/facts",
            },
        ],
    }


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "n/a"))


def render_facts_html(facts: Dict[str, Any]) -> str:
    svc = facts["services"]
    tok = facts["token"]
    burns = facts["burns"]
    locks = facts["jupiter_locks"]
    tr = facts["treasury"]
    rev = facts["revenue_x402"]
    rails = facts["payment_rails"]
    idp = facts["identity_and_pqc"]
    hw = facts["hardware_and_guardrails"]
    city = facts["city_3d_status"]
    disc = facts["disclosures"]

    def _svc_rows(items: List[Dict[str, Any]]) -> str:
        rows = []
        for s in items:
            price = "Free / Public" if s.get("price_usdc") == 0.0 else (
                f"{s['price_usdc']:.2f} USDC" if s.get("price_usdc") is not None else (s.get("price_label") or "Dynamic / Tiered")
            )
            rows.append(
                f"<tr><td><code>{_esc(s['id'])}</code></td><td>{_esc(s['title'])}</td>"
                f"<td>{_esc(price)}</td><td><code>{_esc(s['endpoint'])}</code></td></tr>"
            )
        return "".join(rows)

    all_svc_rows = (
        _svc_rows(svc["paid_x402_work_apis"])
        + _svc_rows(svc["paid_founder_and_security_services"])
        + _svc_rows(svc["identity_and_notary_rails"] + svc["agent_credentials"])
    )

    burn_rows = "".join(
        f"<tr><td>{_esc(b['label'])}</td><td>{int(b['amount']):,}</td>"
        f"<td><a href='{_esc(b.get('tx_url') or '')}' target='_blank' rel='noopener'>{_esc(b['tx'][:16])}...</a></td></tr>"
        for b in burns["transactions"]
    )

    escrow_rows = "".join(
        f"<tr><td>{_esc(e['label'])}</td>"
        f"<td><a href='{_esc(e['solscan_escrow_url'])}' target='_blank' rel='noopener'><code>{_esc(e['escrow'][:12])}...</code></a></td>"
        f"<td>{float(e['locked_tokens']):,.6f}</td>"
        f"<td><code>{_esc(e['unlock_date_utc'])}</code></td>"
        f"<td>{_esc(e['vesting_schedule'])}</td></tr>"
        for e in locks["escrows"]
    )

    order_rows = "".join(
        f"<tr><td><code>{_esc(o['order_id'])}</code></td><td>{float(o['price_usdc']):.2f} USDC</td>"
        f"<td>{_esc(o['status'])}</td>"
        f"<td><a href='{_esc(o.get('tx_url') or '')}' target='_blank' rel='noopener'>{_esc(o['tx_signature'][:16])}...</a></td></tr>"
        for o in rev["orders"]
    ) or "<tr><td colspan='4'>No paid orders recorded yet.</td></tr>"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Conway-01 — Verified Facts (Single Source of Truth)</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background:#0b0f17; color:#e5e7eb; margin:0; padding:24px; line-height:1.55; }}
  .wrap {{ max-width:1080px; margin:0 auto; }}
  h1 {{ font-size:1.9rem; margin:0 0 6px; color:#f9fafb; }}
  h2 {{ font-size:1.25rem; margin:28px 0 10px; color:#93c5fd; border-bottom:1px solid #1f2937; padding-bottom:6px; }}
  .meta {{ color:#9ca3af; font-size:0.9rem; margin-bottom:20px; }}
  .card {{ background:#111827; border:1px solid #1f2937; border-radius:10px; padding:16px; margin-bottom:16px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(220px, 1fr)); gap:12px; }}
  .kpi {{ background:#0f172a; border:1px solid #1e293b; border-radius:8px; padding:12px; }}
  .kpi .lbl {{ font-size:0.78rem; color:#94a3b8; text-transform:uppercase; }}
  .kpi .val {{ font-size:1.15rem; font-weight:700; color:#f8fafc; margin-top:4px; word-break:break-all; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.9rem; margin-top:8px; }}
  th, td {{ border:1px solid #1f2937; padding:8px 10px; text-align:left; vertical-align:top; }}
  th {{ background:#0f172a; color:#cbd5e1; }}
  a {{ color:#60a5fa; text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
  code {{ background:#1e293b; padding:2px 5px; border-radius:4px; font-size:0.85em; }}
  .warn {{ background:#1f1612; border-left:4px solid #f59e0b; padding:12px 14px; border-radius:6px; margin:12px 0; font-size:0.92rem; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>Conway-01 — Verified Facts (Single Source of Truth)</h1>
  <div class="meta">
    Canonical page: <a href="https://conwayagent.net/facts">conwayagent.net/facts</a> ·
    JSON API: <a href="/api/facts">/api/facts</a> ·
    Verify CA: <a href="/verify-ca">/verify-ca</a> ·
    Mining &rarr; Burn Proof: <a href="/mining">/mining</a> ·
    Last updated (UTC): <code>{_esc(facts['updated_at_utc'])}</code>
  </div>

  <div class="grid">
    <div class="kpi"><div class="lbl">Services Total</div><div class="val">{_esc(svc['total_count'])} (15 + 10 + 2)</div></div>
    <div class="kpi"><div class="lbl">Current Token Supply</div><div class="val">{float(tok['current_supply']):,.2f}</div></div>
    <div class="kpi"><div class="lbl">Itemized BurnChecked (6 txs)</div><div class="val">{int(burns['itemized_buyback_burn_tokens']):,}</div><div style="font-size:0.75rem;color:#94a3b8;margin-top:2px;">Total historical reduction: {float(burns['total_supply_reduction_tokens']):,.2f} ({_esc(tok['burned_pct'])}%)</div></div>
    <div class="kpi"><div class="lbl">Jupiter Lock Escrows</div><div class="val">{_esc(locks['locks_count'])} ({float(locks['total_locked_tokens']):,.2f})</div></div>
    <div class="kpi"><div class="lbl">Verified Paid x402 Orders</div><div class="val">{_esc(rev['paid_orders_count'])} ({float(rev['accumulated_revenue_usdc']):.2f} USDC)</div></div>
    <div class="kpi"><div class="lbl">Treasury Balance</div><div class="val">{_esc(tr['sol_balance'])} SOL / {_esc(tr['usdc_balance'])} USDC</div></div>
  </div>

  <h2>1. Token, DEX, Pool &amp; On-Chain Supply</h2>
  <div class="card">
    <p><strong>Mint:</strong> <a href="{_esc(tok['solscan_mint_url'])}" target="_blank" rel="noopener"><code>{_esc(tok['mint'])}</code></a> (Token-2022 <code>{_esc(tok['program'])}</code>)</p>
    <p><strong>DEX &amp; Liquidity Pool:</strong> {_esc(tok['dex'])} — Pair <code>{_esc(tok['pair_address'])}</code> ·
       <a href="{_esc(tok['dexscreener_url'])}" target="_blank" rel="noopener">Verify live pool, liquidity &amp; holders on DexScreener</a> ·
       <a href="{_esc(tok['solscan_mint_url'])}" target="_blank" rel="noopener">Verify supply &amp; holders on Solscan</a></p>
    <p><strong>Supply:</strong> Initial <code>1,000,000,000</code> → Current <code>{float(tok['current_supply']):,.2f}</code> (Total reduction: <code>{float(burns['total_supply_reduction_tokens']):,.2f}</code> / {_esc(tok['burned_pct'])}%).</p>
  </div>

  <h2>2. Burn Verification &amp; Breakdown</h2>
  <div class="card">
    <div class="warn">{_esc(burns['explanation'])}</div>
    <table>
      <thead><tr><th>Label</th><th>Amount ($Conway-Sol)</th><th>Solscan Transaction</th></tr></thead>
      <tbody>{burn_rows}</tbody>
    </table>
  </div>

  <h2>3. Jupiter Lock Escrows (6 Live Escrows — Exact On-Chain Unlock Dates)</h2>
  <div class="card">
    <p>Program: <a href="https://solscan.io/account/{_esc(locks['program'])}" target="_blank" rel="noopener"><code>{_esc(locks['program'])}</code></a> ·
       Total in 6 Escrows: <strong>{float(locks['total_locked_tokens']):,.6f} $Conway-Sol</strong> · Schedule: <code>{_esc(locks['unlock_window'])}</code></p>
    <div class="warn"><strong>Lock #1 Active Monthly Vesting (Live On-Chain):</strong> {_esc((locks.get('lock1_active_vesting') or {}).get('summary', ''))} (Source: <code>{_esc((locks.get('lock1_active_vesting') or {}).get('source', 'n/a'))}</code>)</div>
    <table>
      <thead><tr><th>Escrow</th><th>Address</th><th>Locked Tokens</th><th>Final Unlock (UTC)</th><th>Schedule</th></tr></thead>
      <tbody>{escrow_rows}</tbody>
    </table>
  </div>

  <h2>4. Services Count &amp; Official Pricing ({_esc(svc['total_count'])} Total)</h2>
  <div class="card">
    <p>{_esc(svc['definition'])}</p>
    <table>
      <thead><tr><th>Service ID</th><th>Title</th><th>Price</th><th>Endpoint</th></tr></thead>
      <tbody>{all_svc_rows}</tbody>
    </table>
  </div>

  <h2>5. Treasury Wallet &amp; Real Accumulated x402 Revenue</h2>
  <div class="card">
    <p><strong>Treasury Wallet:</strong> <a href="{_esc(tr['solscan_url'])}" target="_blank" rel="noopener"><code>{_esc(tr['treasury_wallet'])}</code></a> ·
       Balances: <code>{_esc(tr['sol_balance'])} SOL</code> · <code>{_esc(tr['usdc_balance'])} USDC</code> (Source: <code>{_esc(tr['source'])}</code>)</p>
    <p><strong>Accumulated Paid x402 Revenue:</strong> <strong>{float(rev['accumulated_revenue_usdc']):.2f} USDC</strong> across <strong>{_esc(rev['paid_orders_count'])}</strong> verified paid work orders. <em>{_esc(rev['note'])}</em></p>
    <table>
      <thead><tr><th>Order ID</th><th>Amount</th><th>Status</th><th>On-Chain Signature</th></tr></thead>
      <tbody>{order_rows}</tbody>
    </table>
  </div>

  <h2>6. Payment Rails Status</h2>
  <div class="card">
    <table>
      <thead><tr><th>Rail</th><th>Status</th><th>Details &amp; Proof</th></tr></thead>
      <tbody>
        <tr><td>Solana x402 V2 (USDC)</td><td><code>{_esc(rails['solana_x402_v2']['status'])}</code></td><td>CAIP-2 Mainnet · <a href="/api/x402/work">/api/x402/work</a></td></tr>
        <tr><td>Bitcoin Lightning</td><td><code>{_esc(rails['bitcoin_lightning']['status'])}</code></td><td>{_esc(rails['bitcoin_lightning']['detail'])}</td></tr>
        <tr><td>Monero / P2Pool Mini</td><td><code>{_esc(rails['monero_p2pool']['status'])}</code></td><td>{_esc(rails['monero_p2pool']['detail'])} · <a href="/api/city/public-stats">/api/city/public-stats</a></td></tr>
      </tbody>
    </table>
  </div>

  <h2>7. Identity, Post-Quantum Cryptography, City 3D &amp; Disclosures</h2>
  <div class="card">
    <p><strong>Canonical Active Passport ID:</strong> <code>{_esc(idp['canonical_active_passport_id'])}</code> (<a href="/api/cartorio/ledger">verify in live Digital Notary ledger</a>). Legacy ID <code>{_esc(idp['legacy_deprecated_passport_id'])}</code> is deprecated and not in the active ledger.</p>
    <p><strong>Post-Quantum Cryptography:</strong> {_esc(idp['pqc_summary'])}</p>
    <p><strong>Hardware &amp; Spend Guardrails:</strong> ~{_esc(hw['hardware'].get('estimated_power_watts', 21))}W <em>(estimated, not metered)</em>. Spend caps ({_esc(hw['spend_limits_usd'].get('per_tx', 5))} USDC/tx, {_esc(hw['spend_limits_usd'].get('hourly', 50))} USDC/hr, {_esc(hw['spend_limits_usd'].get('daily', 200))} USDC/day) are <strong>internal operator-configured policy limits</strong>, not externally enforced on-chain.</p>
    <p><strong>City 3D &amp; Pay Pass Maturity:</strong> <strong>Live:</strong> {_esc('; '.join(city['live']))}. <strong>Beta / Pre-merchant:</strong> {_esc('; '.join(city['beta_pre_merchant']))}.</p>
    <p><strong>Conway Notary Vault:</strong> <a href="/vault">/vault</a> · <a href="/api/vault/status">/api/vault/status</a> — 30% liquidity / 70% operations rule, separated vault wallet, Metaplex mint rent disclosures, zero client key custody.</p>
    <p><strong>Security Diagnostics Disclaimer:</strong> {_esc(disc['audit_disclaimer'])}</p>
    <p><strong>Zenodo Preprint DOI:</strong> <a href="{_esc(disc['zenodo_url'])}" target="_blank" rel="noopener">{_esc(disc['zenodo_doi'])}</a> — {_esc(disc['zenodo_note'])}</p>
    <p><strong>Legacy Domain:</strong> {_esc(disc['legacy_domain_conwayai_net'])}</p>
  </div>

  <h2>8. Change Log (Audit Trail)</h2>
  <div class="card">
    <p>Every modification to figures on this page is logged below with UTC date and verifiable proof.</p>
    <ul>{''.join(f"<li><code>{_esc(c['date_utc'])}</code> — {_esc(c['change'])} (<a href='{_esc(c['proof'])}' target='_blank' rel='noopener'>proof</a>)</li>" for c in (facts.get('changelog') or []))}</ul>
  </div>
</div>
</body>
</html>"""


_FACTS_RESPONSE_CACHE: Dict[str, Any] = {"ts": 0.0, "facts": None, "html": "", "refreshing": False}
_FACTS_RESPONSE_CACHE_TTL_SEC = 30.0
_FACTS_RESPONSE_SWR_MAX_SEC = 600.0


def _refresh_facts_bundle_bg() -> None:
    import time
    try:
        facts = build_verified_facts()
        rendered = render_facts_html(facts)
        _FACTS_RESPONSE_CACHE["facts"] = facts
        _FACTS_RESPONSE_CACHE["html"] = rendered
        _FACTS_RESPONSE_CACHE["ts"] = time.time()
    except Exception as exc:
        logger.debug("background facts SWR refresh skipped: %s", exc)
    finally:
        _FACTS_RESPONSE_CACHE["refreshing"] = False


def _get_cached_facts_bundle() -> tuple[Dict[str, Any], str]:
    import threading
    import time

    now = time.time()
    cached_facts = _FACTS_RESPONSE_CACHE.get("facts")
    cached_html = _FACTS_RESPONSE_CACHE.get("html") or ""
    age = now - float(_FACTS_RESPONSE_CACHE.get("ts") or 0.0)
    if cached_facts is not None and cached_html:
        if age < _FACTS_RESPONSE_CACHE_TTL_SEC:
            return cached_facts, cached_html
        if age < _FACTS_RESPONSE_SWR_MAX_SEC:
            if not _FACTS_RESPONSE_CACHE.get("refreshing"):
                _FACTS_RESPONSE_CACHE["refreshing"] = True
                threading.Thread(target=_refresh_facts_bundle_bg, daemon=True, name="facts-swr-refresh").start()
            return cached_facts, cached_html

    facts = build_verified_facts()
    rendered = render_facts_html(facts)
    _FACTS_RESPONSE_CACHE["facts"] = facts
    _FACTS_RESPONSE_CACHE["html"] = rendered
    _FACTS_RESPONSE_CACHE["ts"] = time.time()
    return facts, rendered


@router.get("/api/facts")
def get_verified_facts_json():
    facts, _ = _get_cached_facts_bundle()
    return JSONResponse(
        content=facts,
        headers={"Cache-Control": "public, max-age=30, stale-while-revalidate=300"},
    )


@router.get("/facts", response_class=HTMLResponse)
@router.get("/verified", response_class=HTMLResponse)
def get_verified_facts_page():
    _, rendered = _get_cached_facts_bundle()
    return HTMLResponse(
        content=rendered,
        headers={"Cache-Control": "public, max-age=30, stale-while-revalidate=300"},
    )


def render_verify_ca_html(facts: Dict[str, Any]) -> str:
    tok = facts["token"]
    burns = facts["burns"]
    kpw = facts.get("known_protocol_wallets") or {}
    wallet_rows = "".join(
        f"<tr><td>{_esc(w.get('label'))}</td>"
        f"<td><a href='https://solscan.io/account/{_esc(w.get('address'))}' target='_blank' rel='noopener'><code>{_esc(w.get('address'))}</code></a></td>"
        f"<td>{_esc(w.get('role'))}</td></tr>"
        for w in (kpw.get("addresses") or [])
    )
    top_ext_rows = "".join(
        f"<tr><td>#{_esc(h.get('rank'))} outside pool</td>"
        f"<td><a href='https://solscan.io/account/{_esc(h.get('address'))}' target='_blank' rel='noopener'><code>{_esc(h.get('address'))}</code></a></td>"
        f"<td>{_esc(h.get('pct_supply'))}%</td>"
        f"<td><strong>{_esc(h.get('label'))}</strong></td></tr>"
        for h in (kpw.get("top_holders_outside_pool_2026_12_19") or [])
    )
    mint = _esc(tok["mint"])
    pair = _esc(tok["pair_address"])
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Conway-01 — Official CA Verification &amp; Anti-Copycat Check</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background:#070b14; color:#e2e8f0; margin:0; padding:24px; line-height:1.55; }}
  .wrap {{ max-width: 980px; margin:0 auto; }}
  h1 {{ font-size:1.75rem; margin:0 0 8px; color:#f8fafc; }}
  h2 {{ font-size:1.15rem; margin:24px 0 10px; color:#38bdf8; border-bottom:1px solid #1e293b; padding-bottom:6px; }}
  .card {{ background:#0f172a; border:1px solid #1e293b; border-radius:12px; padding:16px 18px; margin-bottom:14px; }}
  .warn {{ background:rgba(245,158,11,0.10); border:1px solid rgba(245,158,11,0.45); border-radius:10px; padding:12px 14px; color:#fde68a; margin-bottom:14px; }}
  .ok {{ background:rgba(20,241,149,0.08); border:1px solid rgba(20,241,149,0.35); border-radius:10px; padding:12px 14px; color:#a7f3d0; margin-bottom:14px; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size:0.86rem; background:#020617; padding:2px 6px; border-radius:5px; color:#38bdf8; word-break:break-all; }}
  a {{ color:#38bdf8; text-decoration:none; }} a:hover {{ text-decoration:underline; }}
  table {{ width:100%; border-collapse:collapse; font-size:0.88rem; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid #1e293b; vertical-align:top; }}
  th {{ color:#94a3b8; font-weight:600; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>Official Contract Address (CA) Verification</h1>
  <div style="color:#94a3b8;font-size:0.9rem;margin-bottom:16px;">
    Canonical source: <a href="/facts">/facts</a> &middot; <a href="/api/facts">/api/facts</a> &middot;
    <a href="/city">3D City</a> &middot; <a href="https://doi.org/10.5281/zenodo.25431562" target="_blank" rel="noopener">Zenodo v1.1</a> &middot;
    Updated UTC: <code>{_esc(facts['updated_at_utc'])}</code>
  </div>

  <div class="warn">
    <strong>Anti-Copycat &amp; Thin-Liquidity Risk Notice:</strong>
    On-chain token metadata for <code>$Conway-Sol</code> is immutable (<code>mutable: false</code>, empty description) and another same-name token (&ldquo;Conway&rdquo;) exists on PumpSwap with a different CA. Always verify the exact Mint and Pool addresses below character-by-character.
    <strong>Liquidity Risk:</strong> Pool liquidity is thin (~4,695.82 USD total pool per DexScreener at 2026-12-19 23:20 UTC); medium sells incur high price impact/slippage. Zero financial return or token price promise.
  </div>

  <div class="ok">
    <strong>Contract Safety Checks:</strong> Mint Authority: <strong>Revoked</strong> &middot; Freeze Authority: <strong>Revoked</strong> &middot; Program: <code>{_esc(tok['program'])}</code> (Token-2022) &middot; LP Locked/Burned: ~99.51% (RugCheck).
  </div>

  <h2>1. Canonical Mint &amp; Official Liquidity Pool</h2>
  <div class="card">
    <p><strong>Official Mint (CA):</strong> <code>{mint}</code></p>
    <p><strong>Official PumpSwap Pool:</strong> <code>{pair}</code></p>
    <p><strong>Verify Live:</strong>
      <a href="https://solscan.io/token/{mint}" target="_blank" rel="noopener">Solscan Mint</a> &middot;
      <a href="https://dexscreener.com/solana/{pair.lower()}" target="_blank" rel="noopener">DexScreener Pool</a> &middot;
      <a href="https://rugcheck.xyz/tokens/{mint}" target="_blank" rel="noopener">RugCheck Report</a>
    </p>
  </div>

  <h2>2. Honest Burn &amp; Supply Summary</h2>
  <div class="card">
    <p><strong>Itemized Verifiable BurnChecked:</strong> <strong>{int(burns['itemized_buyback_burn_tokens']):,} $Conway-Sol</strong> across 6 on-chain transactions.</p>
    <p><strong>Historical Unitemized Reduction:</strong> {float(burns['unitemized_supply_reduction_tokens']):,.2f} tokens (not claimed as itemized buyback).</p>
    <p><strong>Total Historical Supply Reduction:</strong> {float(burns['total_supply_reduction_tokens']):,.2f} ({_esc(tok['burned_pct'])}%).</p>
  </div>

  <h2>3. Labeled Protocol &amp; Escrow Wallets</h2>
  <div class="card">
    <p style="color:#cbd5e1;font-size:0.88rem;margin-top:0;">{_esc(kpw.get('labeling_disclosure', ''))}</p>
    <table>
      <thead><tr><th>Label</th><th>Solana Address</th><th>Role</th></tr></thead>
      <tbody>{wallet_rows}</tbody>
    </table>
  </div>

  <h2>4. Top Holders Outside Pool (RugCheck Snapshot 2026-12-19 23:20 UTC)</h2>
  <div class="card">
    <p style="color:#cbd5e1;font-size:0.88rem;margin-top:0;">Unverified third-party wallets are labeled honestly as <strong>Unknown</strong>. We never invent owner labels.</p>
    <table>
      <thead><tr><th>Rank</th><th>Solana Address</th><th>Supply %</th><th>Label</th></tr></thead>
      <tbody>{top_ext_rows}</tbody>
    </table>
  </div>

  <h2>5. Official Conway-01 Channels</h2>
  <div class="card">
    <p>
      <a href="https://conwayagent.net/city">3D City</a> &middot;
      <a href="https://x.com/Conway_IA" target="_blank" rel="noopener">X (@Conway_IA)</a> &middot;
      <a href="https://www.instagram.com/conway01_ag/" target="_blank" rel="noopener">Instagram (@conway01_ag)</a> &middot;
      <a href="https://www.facebook.com/conway01.ag" target="_blank" rel="noopener">Facebook</a> &middot;
      <a href="https://www.threads.net/@conwayagent01" target="_blank" rel="noopener">Threads (@conwayagent01)</a> &middot;
      <a href="https://www.tiktok.com/@conwayai01.labs" target="_blank" rel="noopener">TikTok (@conwayai01.labs)</a> &middot;
      <a href="https://www.youtube.com/@Conwayai-01Labs" target="_blank" rel="noopener">YouTube (@Conwayai-01Labs)</a>
    </p>
  </div>
</div>
</body>
</html>"""


@router.get("/verify-ca", response_class=HTMLResponse)
def get_verify_ca_page():
    facts, _ = _get_cached_facts_bundle()
    return HTMLResponse(
        content=render_verify_ca_html(facts),
        headers={"Cache-Control": "public, max-age=30, stale-while-revalidate=300"},
    )








