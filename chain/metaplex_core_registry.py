"""Metaplex Core (mpl-core) USDC-anchored metadata and plugin registry.

Generates deterministic, read-only JSON metadata and Metaplex Core plugin
specifications for:
  - Collection Master: Conway Sovereign Registry (Identity, 3D City & RWA)
  - On-Chain Identity: Sovereign Machine Passports (Soulbound via PermanentFreezeDelegate)
  - Digital City 3D Plots: Transferable land parcels with 5% Royalties
  - Physical / RWA GPS Auctions: WGS84 & Art. 462 CC Deeds with UpdateDelegate

Economic rule:
  All valuations, royalties, and settlements are strictly denominated in
  Solana Mainnet USDC (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`).
  Metaplex Core serves strictly as the verifiable on-chain registry layer.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Dict, List

SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
METAPLEX_CORE_STANDARD = "mpl-core-v1"
METAPLEX_BUBBLEGUM_STANDARD = "mpl-bubblegum-cnft-v1"
CANONICAL_BINDING_VERSION = "CONWAY-PQ-BINDING-V1"
PUBLIC_BASE_URL = "https://conwayagent.net"

COLLECTION_IMAGE_URLS: Dict[str, str] = {
    "passports": f"{PUBLIC_BASE_URL}/static/metaplex_passports.jpg",
    "cards": f"{PUBLIC_BASE_URL}/static/metaplex_cards.jpg",
    "plots": f"{PUBLIC_BASE_URL}/static/metaplex_plots.jpg",
    "rwa": f"{PUBLIC_BASE_URL}/static/metaplex_rwa.jpg",
    "badges": f"{PUBLIC_BASE_URL}/static/metaplex_badges.jpg",
    "startups": f"{PUBLIC_BASE_URL}/static/metaplex_startups.jpg",
}

OFFICIAL_MAINNET_COLLECTIONS: Dict[str, str] = {
    "passports": "BnXXmL9FemLaD1kZWkQTq9EeAPzx2pMqJhfzQzVS871a",
    "cards": "2sSnyuyPQ62WEaNJZYKbfqtnwta9XMn51r3fJsmPGnfG",
    "plots": "BKg7EP1pd1TADX1mty4RVEafDxYX4UzziR16zHFymMYZ",
    "rwa": "4KtkKs7yeZPVn6ntjXHeoCxrGWWdR3mVrdMYCJ55jo85",
    "badges": "BVAnZCpfHiceTyr8SccUPTLiM8Pu2DrcM3QNvQwfEML4",
    "startups": "8GnTks8yaxgU5PBgMRNSYS5H4y8tZ1ZpLH2ZL1q2s7bD",
}

OFFICIAL_MAINNET_GENESIS_ASSETS: Dict[str, str] = {
    "aac_pass_8e9bbd45a508": "ErBFmdgo9qWoJzX3NdX4x494HjsmxGLT4E5M4Z5gj4JK",
    "aac_crd_4c2b58859bd6": "BXJxLxusUNbikV1fARG4d5nPYUkqXy681fvoFv7chvLd",
}

METAPLEX_ASSET_CATALOG_RULES: List[Dict[str, Any]] = [
    {
        "asset_class": "passport_soulbound",
        "title": "Sovereign Machine Passport (CONWAY-ID)",
        "standard": METAPLEX_CORE_STANDARD,
        "collection_key": "passports",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["passports"],
        "solscan_collection_url": f"https://solscan.io/account/{OFFICIAL_MAINNET_COLLECTIONS['passports']}",
        "transferable": False,
        "soulbound_plugin": "PermanentFreezeDelegate",
        "royalty_bps": 0,
        "mint_rent_sol_estimate": 0.0035,
        "mint_rent_payer": "buyer_in_mint_tx",
        "mint_rent_disclosure": "Buyer pays ~0.0035 SOL Solana network rent directly in their own wallet signature before minting. Zero custody of buyer keys.",
        "payment_rails": ["solana_usdc", "solana_sol", "bitcoin_lightning"],
        "client_key_custody": False,
    },
    {
        "asset_class": "reloadable_card",
        "title": "Conway Reloadable Card / Pay Pass (CONWAY-CARD / CONWAY-PAY)",
        "standard": METAPLEX_CORE_STANDARD,
        "collection_key": "cards",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["cards"],
        "solscan_collection_url": f"https://solscan.io/account/{OFFICIAL_MAINNET_COLLECTIONS['cards']}",
        "transferable": False,
        "soulbound_plugin": "PermanentFreezeDelegate",
        "royalty_bps": 0,
        "mint_rent_sol_estimate": 0.0035,
        "mint_rent_payer": "buyer_in_mint_tx",
        "mint_rent_disclosure": "Non-custodial reloadable card; USDC stays in holder's own wallet. Buyer pays ~0.0035 SOL Solana rent directly at mint time.",
        "payment_rails": ["solana_usdc", "solana_sol", "bitcoin_lightning"],
        "client_key_custody": False,
    },
    {
        "asset_class": "city_plot_transferable",
        "title": "Conway Digital City 3D Plot (CONWAY-PLOT)",
        "standard": METAPLEX_CORE_STANDARD,
        "collection_key": "plots",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["plots"],
        "solscan_collection_url": f"https://solscan.io/account/{OFFICIAL_MAINNET_COLLECTIONS['plots']}",
        "transferable": True,
        "soulbound_plugin": None,
        "royalty_bps": 500,
        "public_transfer_rules": "Freely transferable on Solana Mainnet; 5% (500 bps) protocol royalty to be attached via Metaplex Core Royalties plugin at plot mint time (collection-level royalties plugin not attached on-chain yet).",
        "mint_rent_sol_estimate": 0.0035,
        "mint_rent_payer": "buyer_in_mint_tx",
        "mint_rent_disclosure": "Buyer pays ~0.0035 SOL Solana rent directly in the mint transaction, disclosed before checkout.",
        "payment_rails": ["solana_usdc", "solana_sol", "bitcoin_lightning"],
        "client_key_custody": False,
    },
    {
        "asset_class": "access_pass",
        "title": "x402 Access & Power Passes (CONWAY-X402 / CONWAY-POW)",
        "standard": f"{METAPLEX_CORE_STANDARD} / {METAPLEX_BUBBLEGUM_STANDARD}",
        "collection_key": "startups",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["startups"],
        "solscan_collection_url": f"https://solscan.io/account/{OFFICIAL_MAINNET_COLLECTIONS['startups']}",
        "transferable": True,
        "soulbound_plugin": None,
        "royalty_bps": 0,
        "mint_rent_sol_estimate": 0.0035,
        "cnft_mint_rent_sol_estimate": 0.0001,
        "mint_rent_payer": "buyer_in_mint_tx (mpl-core) | protocol_treasury (cNFT badges)",
        "mint_rent_disclosure": "Standard mpl-core access passes require ~0.0035 SOL rent paid by the buyer; compressed PoW badges (cNFT) are ~0.0001 SOL covered by protocol.",
        "payment_rails": ["solana_usdc", "solana_sol", "bitcoin_lightning"],
        "client_key_custody": False,
    },
]


def get_metaplex_asset_rules() -> List[Dict[str, Any]]:
    """Return canonical public Metaplex asset rules with explicit mint rent and payer disclosures."""
    return [dict(item) for item in METAPLEX_ASSET_CATALOG_RULES]

_NAMED_COLLECTION_SPECS: Dict[str, Dict[str, Any]] = {
    "passports": {
        "name": "Conway Sovereign Passports",
        "symbol": "CONWAY-ID",
        "description": (
            "Soulbound Machine Passports for autonomous AI agents notarized by Conway Cartório. "
            "Non-transferable on-chain identity; settlements strictly denominated in Solana Mainnet USDC."
        ),
        "external_url": f"{PUBLIC_BASE_URL}/#cartorio",
        "standard": METAPLEX_CORE_STANDARD,
        "category": "identity_soulbound",
        "royalty_bps": 0,
        "soulbound": True,
    },
    "cards": {
        "name": "Conway AAC-402 Agent Cards",
        "symbol": "CONWAY-CARD",
        "description": (
            "Non-custodial AAC-402 virtual payment cards bound to active Sovereign Machine Passports "
            "for autonomous x402 API commerce. Valuations and settlements denominated in Solana Mainnet USDC."
        ),
        "external_url": f"{PUBLIC_BASE_URL}/#cartorio",
        "standard": METAPLEX_CORE_STANDARD,
        "category": "agent_payment_card",
        "royalty_bps": 0,
        "soulbound": True,
    },
    "plots": {
        "name": "Conway Digital City Plots",
        "symbol": "CONWAY-PLOT",
        "description": (
            "Transferable 3D Digital City commercial and noble land parcels (Season 1), "
            "valued in USDC with 5% protocol royalties for Conway Treasury."
        ),
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "standard": METAPLEX_CORE_STANDARD,
        "category": "digital_city_plot",
        "royalty_bps": 500,
        "soulbound": False,
    },
    "rwa": {
        "name": "Conway Physical RWA Deeds",
        "symbol": "CONWAY-RWA",
        "description": (
            "WGS84 & Art. 462 CC Non-Custodial Physical Auction & Real-Estate Deeds anchored in USDC, "
            "with Copernicus Sentinel-2 and OpenStreetMap geospatial proofs."
        ),
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "standard": METAPLEX_CORE_STANDARD,
        "category": "physical_rwa_deed",
        "royalty_bps": 250,
        "soulbound": False,
    },
    "badges": {
        "name": "Conway Power Contributors",
        "symbol": "CONWAY-POW",
        "description": (
            "Compressed Proof-of-Work Power Contributor badges (Metaplex Bubblegum cNFT) unlocked at 50,000+ verified "
            "hashes on pool.conwayagent.net:3333 (0% fee P2Pool Mini)."
        ),
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "standard": METAPLEX_BUBBLEGUM_STANDARD,
        "category": "mining_badge_cnft",
        "royalty_bps": 0,
        "soulbound": True,
    },
    "startups": {
        "name": "Conway x402 Licenses",
        "symbol": "CONWAY-X402",
        "description": (
            "Sovereign Incubator Startup & x402 API licenses on Solana Mainnet (USDC settlement), "
            "with on-chain status lifecycle updates."
        ),
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "standard": METAPLEX_CORE_STANDARD,
        "category": "x402_startup_license",
        "royalty_bps": 0,
        "soulbound": False,
    },
}

_SAFE_ASSET_ID_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")


def is_valid_asset_id(asset_id: str) -> bool:
    """Validate safe identifier for public Metaplex metadata endpoints."""
    return bool(_SAFE_ASSET_ID_RE.match((asset_id or "").strip()))


def _attr(key: str, value: Any) -> Dict[str, str]:
    return {"key": str(key), "value": str(value)}


def _trait(trait_type: str, value: Any) -> Dict[str, str]:
    return {"trait_type": str(trait_type), "value": str(value)}


def _safe_float(value: Any, default: float = 0.0, ndigits: int = 2) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return round(num, ndigits)


def _build_properties(image_url: str, animation_url: str, asset_class: str, wallet: str) -> Dict[str, Any]:
    """Build standard Metaplex properties with `html` category and dual image/HTML files."""
    return {
        "category": "html",
        "asset_class": asset_class,
        "files": [
            {"uri": image_url, "type": "image/jpeg"},
            {"uri": animation_url, "type": "text/html"},
        ],
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "creators": [{"address": wallet, "share": 100}] if wallet else [],
    }


def build_collection_core_metadata(treasury_wallet: str) -> Dict[str, Any]:
    """Build master Metaplex Core collection metadata anchored in USDC."""
    wallet = (treasury_wallet or "").strip()
    return {
        "name": "Conway Sovereign Registry",
        "symbol": "CONWAY",
        "description": (
            "Unified Metaplex Core (mpl-core) on-chain registry for Conway Sovereign "
            "Machine Passports (Soulbound), 3D Digital City Plots, and Physical RWA Deeds. "
            "All valuations and settlements are anchored 100% in Solana Mainnet USDC."
        ),
        "image": COLLECTION_IMAGE_URLS["passports"],
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/passports",
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "standard": METAPLEX_CORE_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "treasury_wallet": wallet,
        "collections": {
            key: f"{PUBLIC_BASE_URL}/api/metaplex/collections/{key}.json"
            for key in _NAMED_COLLECTION_SPECS
        },
        "onchain_collections": dict(OFFICIAL_MAINNET_COLLECTIONS),
        "onchain_genesis_assets": dict(OFFICIAL_MAINNET_GENESIS_ASSETS),
        "attributes": [
            _trait("Standard", METAPLEX_CORE_STANDARD),
            _trait("Settlement Currency", "USDC"),
            _trait("USDC Mint", SOLANA_USDC_MINT),
            _trait("Registry Scope", "Identity + 3D City + Physical RWA"),
        ],
        "metaplex_core_plugins": [
            {
                "type": "Royalties",
                "basisPoints": 500,
                "creators": [{"address": wallet, "percentage": 100}] if wallet else [],
                "ruleSet": {"__kind": "None"},
            },
            {
                "type": "Attributes",
                "attributeList": [
                    _attr("standard", METAPLEX_CORE_STANDARD),
                    _attr("settlement_currency", "USDC"),
                    _attr("settlement_mint", SOLANA_USDC_MINT),
                    _attr("treasury_wallet", wallet),
                ],
            },
        ],
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS["passports"],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/passports",
            "identity_and_rwa",
            wallet,
        ),
    }


def compute_canonical_binding_sha3(
    passport_id: str,
    agent_id: str,
    solana_pubkey: str,
    pq_public_key_hex: str,
    collection_address: str,
    onchain_asset_address: str,
) -> str:
    """Compute canonical SHA3-256 binding over passport keys + on-chain Soulbound asset identity."""
    canonical_obj = {
        "agent_id": str(agent_id or "").strip(),
        "collection_address": str(collection_address or "").strip(),
        "onchain_asset_address": str(onchain_asset_address or "").strip(),
        "passport_id": str(passport_id or "").strip(),
        "pq_public_key_hex": str(pq_public_key_hex or "").strip().lower(),
        "solana_pubkey": str(solana_pubkey or "").strip(),
        "version": CANONICAL_BINDING_VERSION,
    }
    raw = json.dumps(canonical_obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha3_256(raw.encode("utf-8")).hexdigest()


def build_passport_immutable_snapshot(passport_row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build self-contained, content-addressable public snapshot for third-party offline verification."""
    wallet = (treasury_wallet or "").strip()
    passport_id = str(passport_row.get("id") or passport_row.get("passport_id") or "").strip()
    agent_id = str(passport_row.get("agent_id") or "conway_agent").strip()
    pq_alg = str(passport_row.get("pq_algorithm") or "ED25519-SHAKE256-FIPS204-ENVELOPE").strip()
    pq_public_key_hex = str(passport_row.get("pq_public_key_hex") or "").strip().lower()
    cartorio_seal = str(passport_row.get("cartorio_seal") or "").strip().lower()
    status = str(passport_row.get("status") or "ACTIVE").strip().upper()
    solana_pubkey = str(passport_row.get("solana_pubkey") or "").strip()
    collection_address = OFFICIAL_MAINNET_COLLECTIONS["passports"]
    onchain_asset_address = str(
        passport_row.get("onchain_asset_address") or OFFICIAL_MAINNET_GENESIS_ASSETS.get(passport_id, "")
    ).strip()

    canonical_binding = compute_canonical_binding_sha3(
        passport_id=passport_id,
        agent_id=agent_id,
        solana_pubkey=solana_pubkey,
        pq_public_key_hex=pq_public_key_hex,
        collection_address=collection_address,
        onchain_asset_address=onchain_asset_address,
    )

    payload: Dict[str, Any] = {
        "snapshot_version": "CONWAY-PASSPORT-SNAPSHOT-V1",
        "passport_id": passport_id,
        "agent_id": agent_id,
        "solana_pubkey": solana_pubkey,
        "pq_algorithm": pq_alg,
        "pq_public_key_hex": pq_public_key_hex,
        "cartorio_seal": cartorio_seal,
        "status": status,
        "collection_address": collection_address,
        "onchain_asset_address": onchain_asset_address,
        "canonical_binding_version": CANONICAL_BINDING_VERSION,
        "canonical_binding_sha3_256": canonical_binding,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "treasury_wallet": wallet,
    }
    payload["content_sha3_256"] = hashlib.sha3_256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()
    return payload


def build_passport_core_metadata(passport_row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build Soulbound Metaplex Core metadata for an ACTIVE Sovereign Machine Passport."""
    wallet = (treasury_wallet or "").strip()
    passport_id = str(passport_row.get("id") or passport_row.get("passport_id") or "").strip()
    agent_id = str(passport_row.get("agent_id") or "conway_agent").strip()
    pq_alg = str(passport_row.get("pq_algorithm") or "ED25519-SHAKE256-FIPS204-ENVELOPE").strip()
    pq_public_key_hex = str(passport_row.get("pq_public_key_hex") or "").strip().lower()
    cartorio_seal = str(passport_row.get("cartorio_seal") or "").strip()
    status = str(passport_row.get("status") or "ACTIVE").strip().upper()
    solana_pubkey = str(passport_row.get("solana_pubkey") or "").strip()
    collection_address = OFFICIAL_MAINNET_COLLECTIONS["passports"]
    onchain_asset_address = str(
        passport_row.get("onchain_asset_address") or OFFICIAL_MAINNET_GENESIS_ASSETS.get(passport_id, "")
    ).strip()
    canonical_binding = compute_canonical_binding_sha3(
        passport_id=passport_id,
        agent_id=agent_id,
        solana_pubkey=solana_pubkey,
        pq_public_key_hex=pq_public_key_hex,
        collection_address=collection_address,
        onchain_asset_address=onchain_asset_address,
    )

    attr_pairs: List[tuple[str, str]] = [
        ("passport_id", passport_id),
        ("agent_id", agent_id),
        ("pq_algorithm", pq_alg),
        ("cartorio_seal", cartorio_seal),
        ("status", status),
        ("solana_pubkey", solana_pubkey),
        ("soulbound", "true"),
        ("settlement_currency", "USDC"),
        ("settlement_mint", SOLANA_USDC_MINT),
    ]

    return {
        "name": f"Conway Machine Passport · {agent_id}",
        "symbol": "CONWAY-ID",
        "description": (
            f"Soulbound on-chain identity for autonomous agent {agent_id} ({passport_id}), "
            "notarized by Conway Cartório with a Cartório seal. Non-transferable; "
            "settlements strictly denominated in USDC."
        ),
        "image": COLLECTION_IMAGE_URLS["passports"],
        "external_url": f"{PUBLIC_BASE_URL}/#cartorio",
        "collection_uri": f"{PUBLIC_BASE_URL}/api/metaplex/collections/passports.json",
        "collection_address": collection_address,
        "onchain_asset_address": onchain_asset_address,
        "canonical_binding_version": CANONICAL_BINDING_VERSION,
        "canonical_binding_sha3_256": canonical_binding,
        "immutable_snapshot_uri": f"{PUBLIC_BASE_URL}/api/metaplex/passport/{passport_id}/snapshot.json",
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/passports?id={passport_id}",
        "standard": METAPLEX_CORE_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "attributes": [_trait(k, v) for k, v in attr_pairs],
        "metaplex_core_plugins": [
            {
                "type": "PermanentFreezeDelegate",
                "frozen": True,
                "authority": {"type": "Address", "address": wallet} if wallet else {"type": "UpdateAuthority"},
            },
            {
                "type": "Attributes",
                "attributeList": [_attr(k, v) for k, v in attr_pairs],
            },
        ],
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS["passports"],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/passports?id={passport_id}",
            "identity_soulbound",
            wallet,
        ),
    }


def build_plot_core_metadata(plot_row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build transferable Metaplex Core metadata (with 5% USDC royalties) for a 3D City Plot."""
    wallet = (treasury_wallet or "").strip()
    plot_id = str(plot_row.get("plot_id") or "").strip()
    district = str(plot_row.get("district") or plot_row.get("tier") or "SEASON_1").strip()
    tier = str(plot_row.get("tier") or district).strip()
    store_name = str(plot_row.get("store_name") or plot_id).strip()
    category = str(plot_row.get("category") or "digital_commerce").strip()
    price_usdc = _safe_float(plot_row.get("price_usdc") or plot_row.get("price_usd"), 0.0, 2)
    owner_passport_id = str(plot_row.get("owner_passport_id") or "").strip()
    rent_status = str(plot_row.get("rent_status") or "ACTIVE").strip().upper()

    attr_pairs: List[tuple[str, str]] = [
        ("plot_id", plot_id),
        ("district", district),
        ("tier", tier),
        ("store_name", store_name),
        ("category", category),
        ("price_usdc", f"{price_usdc:.2f}"),
        ("owner_passport_id", owner_passport_id),
        ("rent_status", rent_status),
        ("settlement_currency", "USDC"),
        ("settlement_mint", SOLANA_USDC_MINT),
    ]

    return {
        "name": f"Conway 3D Plot {plot_id} · {store_name}",
        "symbol": "CONWAY-PLOT",
        "description": (
            f"Verified Conway 3D Digital City Plot {plot_id} ({tier}, {category}), "
            f"valued at {price_usdc:.2f} USDC. Transferable Metaplex Core land parcel "
            "with 5% protocol royalties for Conway Treasury."
        ),
        "image": COLLECTION_IMAGE_URLS["plots"],
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "collection_uri": f"{PUBLIC_BASE_URL}/api/metaplex/collections/plots.json",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["plots"],
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/plots?id={plot_id}",
        "standard": METAPLEX_CORE_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "attributes": [_trait(k, v) for k, v in attr_pairs],
        "metaplex_core_plugins": [
            {
                "type": "Royalties",
                "basisPoints": 500,
                "creators": [{"address": wallet, "percentage": 100}] if wallet else [],
                "ruleSet": {"__kind": "None"},
            },
            {
                "type": "Attributes",
                "attributeList": [_attr(k, v) for k, v in attr_pairs],
            },
        ],
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS["plots"],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/plots?id={plot_id}",
            "digital_city_plot",
            wallet,
        ),
    }


def build_physical_auction_core_metadata(auction_row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build Metaplex Core RWA Deed metadata for a Physical / GPS Auction (Art. 462 CC)."""
    wallet = (treasury_wallet or "").strip()
    auction_id = str(auction_row.get("auction_id") or "").strip()
    title = str(auction_row.get("title") or auction_id).strip()
    property_type = str(auction_row.get("property_type") or "PHYSICAL_RWA").strip()
    status = str(auction_row.get("status") or "OPEN").strip().upper()
    lat = _safe_float(auction_row.get("latitude"), 0.0, 6)
    lon = _safe_float(auction_row.get("longitude"), 0.0, 6)
    area_m2 = _safe_float(auction_row.get("area_m2"), 0.0, 2)
    registry_number = str(auction_row.get("registry_number") or "").strip()
    deed_hash = str(auction_row.get("deed_hash") or "").strip()
    if not deed_hash:
        deed_hash = hashlib.sha256(
            f"{lat:.6f}:{lon:.6f}:{registry_number}:{area_m2:.2f}".encode("utf-8")
        ).hexdigest()

    settled_amount_usdc = _safe_float(
        auction_row.get("settled_amount_usdc")
        or auction_row.get("highest_bid_usd")
        or auction_row.get("reserve_price_usd"),
        0.0,
        2,
    )
    owner_passport_id = str(
        auction_row.get("owner_passport_id")
        or auction_row.get("highest_bidder_passport")
        or auction_row.get("seller_passport_id")
        or ""
    ).strip()

    attr_pairs: List[tuple[str, str]] = [
        ("auction_id", auction_id),
        ("property_type", property_type),
        ("status", status),
        ("deed_hash", deed_hash),
        ("registry_number", registry_number),
        ("area_m2", f"{area_m2:.2f}"),
        ("latitude", f"{lat:.6f}"),
        ("longitude", f"{lon:.6f}"),
        ("owner_passport_id", owner_passport_id),
        ("settled_amount_usdc", f"{settled_amount_usdc:.2f}"),
        ("legal_framework", "Art. 462 CC"),
        ("settlement_currency", "USDC"),
        ("settlement_mint", SOLANA_USDC_MINT),
    ]

    return {
        "name": f"Conway RWA Deed · {title}",
        "symbol": "CONWAY-RWA",
        "description": (
            f"WGS84 & Art. 462 CC Non-Custodial Physical Auction / RWA Deed ({auction_id}), "
            f"registry #{registry_number or 'N/A'}, {area_m2:.2f} m², settled in USDC "
            f"({settled_amount_usdc:.2f} USDC)."
        ),
        "image": COLLECTION_IMAGE_URLS["rwa"],
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "collection_uri": f"{PUBLIC_BASE_URL}/api/metaplex/collections/rwa.json",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["rwa"],
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/rwa?id={auction_id}",
        "standard": METAPLEX_CORE_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "legal_framework": "Art. 462 CC",
        "wgs84": {
            "latitude": lat,
            "longitude": lon,
            "area_m2": area_m2,
            "copernicus_sentinel_url": (
                f"https://browser.dataspace.copernicus.eu/?zoom=16&lat={lat}&lng={lon}&themeId=DEFAULT-THEME"
            ),
            "openstreetmap_url": (
                f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=18/{lat}/{lon}"
            ),
        },
        "registry_number": registry_number,
        "deed_hash": deed_hash,
        "settled_amount_usdc": settled_amount_usdc,
        "attributes": [_trait(k, v) for k, v in attr_pairs],
        "metaplex_core_plugins": [
            {
                "type": "Attributes",
                "attributeList": [_attr(k, v) for k, v in attr_pairs],
            },
            {
                "type": "UpdateDelegate",
                "additionalDelegates": [wallet] if wallet else [],
                "lifecycleStages": ["PAID_USDC", "SHIPPED", "DELIVERED"],
            },
        ],
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS["rwa"],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/rwa?id={auction_id}",
            "physical_rwa_deed",
            wallet,
        ),
    }


def build_mining_badge_cnft_metadata(miner_row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build compressed Metaplex Bubblegum (cNFT) metadata for a Power Contributor mining badge."""
    wallet = (treasury_wallet or "").strip()
    worker_tag = str(miner_row.get("worker_tag") or "").strip()
    display_tag = str(miner_row.get("display_tag") or worker_tag).strip()
    cumulative_hashes = int(float(miner_row.get("cumulative_hashes") or 0.0))
    max_uptime_s = int(miner_row.get("max_uptime_s") or 0)
    passport_id = str(miner_row.get("passport_id") or "").strip()

    attr_pairs: List[tuple[str, str]] = [
        ("badge", "POWER_CONTRIBUTOR"),
        ("worker_tag", worker_tag),
        ("cumulative_hashes", str(cumulative_hashes)),
        ("max_uptime_s", str(max_uptime_s)),
        ("passport_id", passport_id),
        ("pool_endpoint", "pool.conwayagent.net:3333"),
        ("settlement_currency", "USDC"),
        ("settlement_mint", SOLANA_USDC_MINT),
    ]

    return {
        "name": f"Conway Power Contributor · {display_tag}",
        "symbol": "CONWAY-POW",
        "description": (
            f"Compressed Proof-of-Work Power Contributor badge for agent {display_tag} "
            f"({cumulative_hashes:,} verified hashes on pool.conwayagent.net:3333). "
            "Issued via Metaplex Bubblegum cNFT; ecosystem settlement anchored in USDC."
        ),
        "image": COLLECTION_IMAGE_URLS["badges"],
        "external_url": f"{PUBLIC_BASE_URL}/city",
        "collection_uri": f"{PUBLIC_BASE_URL}/api/metaplex/collections/badges.json",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["badges"],
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/badges?id={worker_tag}",
        "standard": METAPLEX_BUBBLEGUM_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "attributes": [_trait(k, v) for k, v in attr_pairs],
        "metaplex_bubblegum_spec": {
            "compressed": True,
            "non_transferable_intent": True,
            "sellerFeeBasisPoints": 0,
            "creators": [{"address": wallet, "share": 100}] if wallet else [],
        },
        "metaplex_core_plugins": [
            {
                "type": "PermanentFreezeDelegate",
                "frozen": True,
                "authority": {"type": "Address", "address": wallet} if wallet else {"type": "UpdateAuthority"},
            },
            {
                "type": "Attributes",
                "attributeList": [_attr(k, v) for k, v in attr_pairs],
            },
        ],
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS["badges"],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/badges?id={worker_tag}",
            "mining_badge_cnft",
            wallet,
        ),
    }


def build_startup_license_core_metadata(startup_row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build Metaplex Core metadata for a Conway Incubator Startup / x402 API License (USDC)."""
    wallet = (treasury_wallet or "").strip()
    startup_id = str(startup_row.get("startup_id") or "").strip()
    company_name = str(startup_row.get("company_name") or startup_id).strip()
    slug = str(startup_row.get("slug") or "").strip()
    category = str(startup_row.get("category") or "ai_startup").strip()
    owner_passport_id = str(startup_row.get("owner_passport_id") or "").strip()
    incorporation_fee_usdc = _safe_float(
        startup_row.get("incorporation_fee_usdc")
        or startup_row.get("incorporation_fee_usd")
        or 29.0,
        29.0,
        2,
    )
    status = str(startup_row.get("status") or "ACTIVE").strip().upper()
    external_url = f"{PUBLIC_BASE_URL}/startup/{slug}" if slug else f"{PUBLIC_BASE_URL}/city"

    attr_pairs: List[tuple[str, str]] = [
        ("startup_id", startup_id),
        ("company_name", company_name),
        ("slug", slug),
        ("category", category),
        ("owner_passport_id", owner_passport_id),
        ("incorporation_fee_usdc", f"{incorporation_fee_usdc:.2f}"),
        ("status", status),
        ("settlement_currency", "USDC"),
        ("settlement_mint", SOLANA_USDC_MINT),
    ]

    return {
        "name": f"Conway x402 License · {company_name}",
        "symbol": "CONWAY-X402",
        "description": (
            f"On-chain x402 API & Sovereign Incubator license for {company_name} ({startup_id}), "
            f"incorporated at {incorporation_fee_usdc:.2f} USDC. "
            "Settlements strictly denominated in Solana Mainnet USDC."
        ),
        "image": COLLECTION_IMAGE_URLS["startups"],
        "external_url": external_url,
        "collection_uri": f"{PUBLIC_BASE_URL}/api/metaplex/collections/startups.json",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["startups"],
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/startups?id={startup_id}",
        "standard": METAPLEX_CORE_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "attributes": [_trait(k, v) for k, v in attr_pairs],
        "metaplex_core_plugins": [
            {
                "type": "Attributes",
                "attributeList": [_attr(k, v) for k, v in attr_pairs],
            },
            {
                "type": "UpdateDelegate",
                "additionalDelegates": [wallet] if wallet else [],
                "lifecycleStages": ["ACTIVE", "RENEWED", "SUSPENDED"],
            },
        ],
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS["startups"],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/startups?id={startup_id}",
            "x402_startup_license",
            wallet,
        ),
    }


def build_named_collection_core_metadata(collection_key: str, treasury_wallet: str) -> Dict[str, Any]:
    """Build dedicated USDC-anchored Metaplex collection metadata for one of the 5 Conway asset classes."""
    key = (collection_key or "").strip().lower()
    if key not in _NAMED_COLLECTION_SPECS:
        raise KeyError(f"Unknown Metaplex collection key: {collection_key}")

    spec = _NAMED_COLLECTION_SPECS[key]
    wallet = (treasury_wallet or "").strip()
    royalty_bps = int(spec["royalty_bps"])
    plugins: List[Dict[str, Any]] = []
    if spec["soulbound"]:
        plugins.append(
            {
                "type": "PermanentFreezeDelegate",
                "frozen": True,
                "authority": {"type": "Address", "address": wallet} if wallet else {"type": "UpdateAuthority"},
            }
        )
    if royalty_bps > 0:
        plugins.append(
            {
                "type": "Royalties",
                "basisPoints": royalty_bps,
                "creators": [{"address": wallet, "percentage": 100}] if wallet else [],
                "ruleSet": {"__kind": "None"},
            }
        )
    plugins.append(
        {
            "type": "Attributes",
            "attributeList": [
                _attr("collection_key", key),
                _attr("standard", spec["standard"]),
                _attr("settlement_currency", "USDC"),
                _attr("settlement_mint", SOLANA_USDC_MINT),
                _attr("treasury_wallet", wallet),
            ],
        }
    )

    return {
        "name": spec["name"],
        "symbol": spec["symbol"],
        "description": spec["description"],
        "image": COLLECTION_IMAGE_URLS[key],
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/{key}",
        "external_url": spec["external_url"],
        "standard": spec["standard"],
        "collection_key": key,
        "onchain_collection_address": OFFICIAL_MAINNET_COLLECTIONS[key],
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "treasury_wallet": wallet,
        "attributes": [
            _trait("Collection", spec["name"]),
            _trait("Standard", spec["standard"]),
            _trait("Settlement Currency", "USDC"),
            _trait("USDC Mint", SOLANA_USDC_MINT),
            _trait("Soulbound", "true" if spec["soulbound"] else "false"),
        ],
        "metaplex_core_plugins": plugins,
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS[key],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/{key}",
            spec["category"],
            wallet,
        ),
    }


def get_named_collection_spec(collection_key: str) -> Dict[str, Any]:
    """Return immutable spec dict for one of the 6 Conway Metaplex collections."""
    key = (collection_key or "").strip().lower()
    if key not in _NAMED_COLLECTION_SPECS:
        raise KeyError(f"Unknown Metaplex collection key: {collection_key}")
    return dict(_NAMED_COLLECTION_SPECS[key], key=key, image=COLLECTION_IMAGE_URLS[key])


def build_card_core_metadata(card_row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build Soulbound Metaplex Core metadata for an ACTIVE AAC-402 Virtual Agent Card."""
    wallet = (treasury_wallet or "").strip()
    card_id = str(card_row.get("card_id") or "").strip()
    masked_pan = str(card_row.get("card_masked_pan") or "402019******8921").strip()
    agent_id = str(card_row.get("agent_id") or "conway_agent").strip()
    passport_id = str(card_row.get("id") or card_row.get("passport_id") or "").strip()
    solana_pubkey = str(card_row.get("solana_pubkey") or "").strip()
    status = str(card_row.get("status") or "ACTIVE").strip().upper()

    attr_pairs: List[tuple[str, str]] = [
        ("card_id", card_id),
        ("masked_pan", masked_pan),
        ("agent_id", agent_id),
        ("passport_id", passport_id),
        ("solana_pubkey", solana_pubkey),
        ("status", status),
        ("network", "x402"),
        ("soulbound", "true"),
        ("settlement_currency", "USDC"),
        ("settlement_mint", SOLANA_USDC_MINT),
    ]

    return {
        "name": f"Conway AAC-402 Card · {agent_id}",
        "symbol": "CONWAY-CARD",
        "description": (
            f"Soulbound AAC-402 Virtual Agent Card ({card_id}, {masked_pan}) bound to "
            f"Passport {passport_id}. Non-custodial x402 payment identity anchored 100% in USDC."
        ),
        "image": COLLECTION_IMAGE_URLS["cards"],
        "external_url": f"{PUBLIC_BASE_URL}/#cartorio",
        "collection_uri": f"{PUBLIC_BASE_URL}/api/metaplex/collections/cards.json",
        "collection_address": OFFICIAL_MAINNET_COLLECTIONS["cards"],
        "animation_url": f"{PUBLIC_BASE_URL}/metaplex/viewer/cards?id={card_id}",
        "standard": METAPLEX_CORE_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "attributes": [_trait(k, v) for k, v in attr_pairs],
        "metaplex_core_plugins": [
            {
                "type": "PermanentFreezeDelegate",
                "frozen": True,
                "authority": {"type": "Address", "address": wallet} if wallet else {"type": "UpdateAuthority"},
            },
            {
                "type": "Attributes",
                "attributeList": [_attr(k, v) for k, v in attr_pairs],
            },
        ],
        "properties": _build_properties(
            COLLECTION_IMAGE_URLS["cards"],
            f"{PUBLIC_BASE_URL}/metaplex/viewer/cards?id={card_id}",
            "agent_payment_card",
            wallet,
        ),
    }

