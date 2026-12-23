"""Conway Pay Pass (CONWAY-PAY) — Non-Custodial USDC Wallet Pass & Directory.

Strictly isolated from AI Agent Passports / Agent Cards (`CONWAY-ID` / `CONWAY-CARD`):
  - Designed for human users worldwide (zero bank, zero Visa/Mastercard custody, zero PII).
  - USDC remains 100% in the holder's own Solana wallet; every spend is confirmed directly
    by Ed25519 signature in the holder's wallet (impossible to clone like static PAN/CVV).
  - Reloadable globally 24/7 via Solana Pay USDC (`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`).
"""

from __future__ import annotations

import hashlib
import html
import json
import math
import os
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

SOLANA_USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
PUBLIC_BASE_URL = "https://conwayagent.net"
PAY_PASS_IMAGE_URL = f"{PUBLIC_BASE_URL}/static/conway_pay_pass.jpg"
PAY_PASS_3D_GLB_URL = f"{PUBLIC_BASE_URL}/static/conway_pay_pass_3d.glb"
METAPLEX_CORE_STANDARD = "mpl-core-v1"

_B58_PUBKEY_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_SAFE_VAULT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
_SAFE_LABEL_RE = re.compile(r"^[A-Za-z0-9 ._-]{2,32}$")
_SAFE_REF_RE = re.compile(r"^[A-Za-z0-9_-]{2,40}$")
DEFAULT_BITREFILL_REF = "mwh99cfc"

GLOBAL_SPEND_CATALOG = (
    ("Global eSIM", "esim", "📶", "Travel & eSIM", "Prepaid global data eSIM in 180+ countries (zero roaming)", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("PlayStation (GTA 6)", "", "🎮", "Gaming & GTA 6", "Search 'PlayStation' in your region on Bitrefill & pay in USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("Xbox", "xbox-gift-card", "🟩", "Gaming & GTA 6", "Xbox Series X/S & Game Pass credits via USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("Steam", "steam-gift-card", "🕹️", "Gaming & PC", "PC games & Steam Wallet top-up via USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("NordVPN", "", "🛡️", "Privacy & Infra", "Search 'NordVPN' on Bitrefill (no-KYC VPN) & pay in USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("Uber", "", "🚗", "Daily & Mobility", "Search 'Uber' in your region on Bitrefill & pay in USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("Amazon", "amazon", "📦", "Daily & Retail", "Global online shopping gift cards via USDC", ("ALL", "US", "ES", "GB")),
    ("iFood", "br/en/gift-cards/ifood-brazil", "🍔", "Daily & Food", "Food delivery gift cards (Brazil) via USDC", ("ALL", "BR")),
    ("Netflix", "", "🎬", "Streaming", "Search 'Netflix' in your region on Bitrefill & pay in USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("Apple", "apple-gift-card", "🍎", "Apps & Devices", "App Store & Apple services via USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("Google Play", "google-play-gift-card", "▶️", "Apps & Games", "Android apps, subscriptions & games via USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
    ("Airbnb", "airbnb-gift-card", "🏠", "Travel & Stays", "Global travel & stays via USDC", ("ALL", "BR", "PT", "US", "ES", "GB")),
)

GLOBAL_SPEND_BRANDS = tuple(
    (name, slug, icon) for name, slug, icon, _category, _note, _countries in GLOBAL_SPEND_CATALOG
)

SUPPORTED_MALL_COUNTRIES: Tuple[Tuple[str, str, str], ...] = (
    ("ALL", "Global", "🌍"),
    ("BR", "Brasil", "🇧🇷"),
    ("PT", "Portugal", "🇵🇹"),
    ("US", "USA", "🇺🇸"),
    ("ES", "España", "🇪🇸"),
    ("GB", "UK", "🇬🇧"),
)
_SUPPORTED_COUNTRY_CODES = frozenset(code for code, _label, _flag in SUPPORTED_MALL_COUNTRIES)

DIRECT_USDC_PROVIDERS: Tuple[Dict[str, str], ...] = (
    {
        "name": "Cryptorefills",
        "icon": "✈️",
        "category": "Travel & eSIM",
        "note": "Flights, hotels, eSIMs & gift cards paying USDC on Solana",
        "url": "https://www.cryptorefills.com/",
    },
    {
        "name": "Travala",
        "icon": "🏨",
        "category": "Travel & eSIM",
        "note": "Hotels, flights & activities worldwide via USDC / crypto",
        "url": "https://www.travala.com/",
    },
    {
        "name": "Coinsbee",
        "icon": "📲",
        "category": "Travel & eSIM",
        "note": "Gift cards & Airalo/Holafly eSIMs across 185+ countries",
        "url": "https://www.coinsbee.com/",
    },
    {
        "name": "NordVPN Direct",
        "icon": "🛡️",
        "category": "Privacy & VPN",
        "note": "Official no-KYC VPN checkout accepting crypto",
        "url": "https://nordvpn.com/",
    },
    {
        "name": "Surfshark VPN",
        "icon": "🦈",
        "category": "Privacy & VPN",
        "note": "Privacy VPN supporting crypto checkout",
        "url": "https://surfshark.com/",
    },
    {
        "name": "HostMeNow",
        "icon": "🖥️",
        "category": "VPS & Infra",
        "note": "Offshore VPS, RDP & domains accepting Solana / USDC",
        "url": "https://hostmenow.org/",
    },
    {
        "name": "AlexHost",
        "icon": "🌐",
        "category": "VPS & Infra",
        "note": "European VPS, dedicated servers & domains via crypto",
        "url": "https://alexhost.com/",
    },
    {
        "name": "Hosterbox",
        "icon": "📦",
        "category": "VPS & Infra",
        "note": "Domains & cloud hosting accepting Solana",
        "url": "https://hosterbox.com/",
    },
    {
        "name": "Evolution Host (FiveM / GTA RP)",
        "icon": "🎮",
        "category": "Gaming & GTA 6",
        "note": "FiveM GTA RP & Minecraft game servers accepting Solana",
        "url": "https://evolution-host.com/",
    },
    {
        "name": "Propy (Real Estate & Title)",
        "icon": "🏠",
        "category": "Real Estate & Physical",
        "note": "Real-world properties & deed escrow settling with USDC",
        "url": "https://propy.com/",
    },
    {
        "name": "Newegg (Hardware & Tech)",
        "icon": "📦",
        "category": "Physical Goods & Retail",
        "note": "PC hardware, GPUs, laptops & electronics via crypto checkout",
        "url": "https://www.newegg.com/",
    },
)

_BITREFILL_V2_CACHE: Dict[str, Tuple[float, List[Dict[str, str]]]] = {}
_BITREFILL_V2_LOCK = threading.Lock()
_BITREFILL_V2_TTL_SEC = 900.0


def normalize_mall_country(country: Optional[str]) -> str:
    """Normalize country code to an allowlisted ISO code or 'ALL' (fail-closed)."""
    raw = (country or "ALL").strip().upper()
    return raw if raw in _SUPPORTED_COUNTRY_CODES else "ALL"


def _fetch_bitrefill_v2_products(country: str) -> List[Dict[str, str]]:
    """Fetch live in-stock country catalog from Bitrefill API v2 when BITREFILL_API_TOKEN is set."""
    token = (os.getenv("BITREFILL_API_TOKEN") or "").strip()
    if not token:
        return []

    iso = "XI" if country == "ALL" else country
    now = time.time()
    with _BITREFILL_V2_LOCK:
        cached = _BITREFILL_V2_CACHE.get(iso)
        if cached and (now - cached[0]) < _BITREFILL_V2_TTL_SEC:
            return cached[1]

    url = f"https://api.bitrefill.com/v2/products?limit=24&country={urllib.parse.quote(iso)}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "User-Agent": "ConwayPayPass/1.0",
        },
        method="GET",
    )
    items: List[Dict[str, str]] = []
    try:
        with urllib.request.urlopen(req, timeout=4.0) as resp:
            if getattr(resp, "status", 200) != 200:
                return []
            payload = json.loads(resp.read(262_144).decode("utf-8", errors="replace"))
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            return []
        ref = _get_bitrefill_ref()
        for prod in rows:
            if not isinstance(prod, dict) or prod.get("in_stock") is False:
                continue
            name = str(prod.get("name") or "").strip()
            pid = str(prod.get("id") or "").strip()
            if not name or not pid:
                continue
            cats = prod.get("categories") if isinstance(prod.get("categories"), list) else []
            cat = str(cats[0]).strip().title() if cats else f"Bitrefill ({iso})"
            cur = str(prod.get("currency") or "USD").strip().upper()
            target_url = f"https://www.bitrefill.com/invite/{ref}" if ref else "https://www.bitrefill.com/"
            raw_slug = str(prod.get("slug") or "").strip().lower()
            if raw_slug and re.match(r"^[a-z0-9-]+$", raw_slug):
                target_url = build_brand_spend_url(raw_slug)
            items.append(
                {
                    "name": name[:48],
                    "icon": "🎁",
                    "category": cat[:32],
                    "note": f"{iso} · {cur} · Live Bitrefill stock (USDC)",
                    "url": target_url,
                }
            )
    except Exception:
        return []

    if items:
        with _BITREFILL_V2_LOCK:
            if len(_BITREFILL_V2_CACHE) >= 12:
                oldest_key = next(iter(_BITREFILL_V2_CACHE))
                _BITREFILL_V2_CACHE.pop(oldest_key, None)
            _BITREFILL_V2_CACHE[iso] = (now, items)
    return items


def _get_bitrefill_ref() -> str:
    """Return validated Bitrefill partner ref ID from `CONWAY_BITREFILL_REF`, defaulting to `mwh99cfc`."""
    env_val = os.getenv("CONWAY_BITREFILL_REF")
    if env_val is None:
        return DEFAULT_BITREFILL_REF
    raw = env_val.strip()
    return raw if _SAFE_REF_RE.match(raw) else ""


def build_brand_spend_url(brand_slug: str = "") -> str:
    """Build Bitrefill global spend URL with validated partner `ref` / `/invite/` tracking."""
    raw = (brand_slug or "").strip().lower().split("?", 1)[0].split("#", 1)[0]
    raw = raw.replace("..", "")
    clean_path = re.sub(r"/+", "/", re.sub(r"[^a-z0-9/-]", "", raw)).strip("/")
    ref = _get_bitrefill_ref()
    if clean_path:
        base = f"https://www.bitrefill.com/{clean_path}"
        return f"{base}?ref={ref}" if ref else base
    return f"https://www.bitrefill.com/invite/{ref}" if ref else "https://www.bitrefill.com/"


def build_pay_pass_mall_catalog(country: str = "ALL") -> Dict[str, Any]:
    """Return the unified country-aware & multi-provider catalog for Conway City and Pay Pass."""
    clean_country = normalize_mall_country(country)
    live_items = _fetch_bitrefill_v2_products(clean_country)
    if live_items:
        goods = live_items
        catalog_source = "bitrefill_v2_live"
    else:
        goods = [
            {
                "name": name,
                "icon": icon,
                "category": category,
                "note": note,
                "url": build_brand_spend_url(slug),
            }
            for name, slug, icon, category, note, countries in GLOBAL_SPEND_CATALOG
            if clean_country == "ALL" or clean_country in countries
        ]
        catalog_source = "curated_country_safe"

    return {
        "country": clean_country,
        "catalog_source": catalog_source,
        "supported_countries": [
            {"code": code, "label": label, "flag": flag}
            for code, label, flag in SUPPORTED_MALL_COUNTRIES
        ],
        "pay_pass_url": f"{PUBLIC_BASE_URL}/pay-pass",
        "sample_card_url": f"{PUBLIC_BASE_URL}/pay-pass/cpay_cd25a084ea24",
        "settlement_currency": "USDC",
        "usdc_mint": SOLANA_USDC_MINT,
        "protocol_issuance_fee_usdc": 0.0,
        "real_world_goods": goods,
        "direct_usdc_providers": [dict(item) for item in DIRECT_USDC_PROVIDERS],
        "full_catalog_url": build_brand_spend_url(""),
        "three_doors": {
            "humans": {"label": "Conway Pay Pass", "url": f"{PUBLIC_BASE_URL}/pay-pass"},
            "merchants": {"label": "Conway x402 Checkout & Plots", "url": f"{PUBLIC_BASE_URL}/plots"},
            "agents_devs": {"label": "15 x402 APIs + npm Plugin", "url": "https://www.npmjs.com/package/plugin-conway-x402"},
        },
        "in_city_rails": {
            "x402_work_url": f"{PUBLIC_BASE_URL}/#services",
            "x402_endpoints_count": 15,
            "npm_plugin": "https://www.npmjs.com/package/plugin-conway-x402",
            "store_checkout_fee_pct": 0.50,
            "p2pool_stratum": "pool.conwayagent.net:3333",
        },
    }


def is_valid_vault_id(vault_id: str) -> bool:
    """Validate safe identifier for Conway Pay Pass routes."""
    return bool(_SAFE_VAULT_ID_RE.match((vault_id or "").strip()))


def build_solana_pay_usdc_uri(recipient_wallet: str, amount_usdc: Optional[float] = None, label: str = "Conway Pay Pass") -> str:
    """Build a canonical Solana Pay SPL-USDC URI."""
    clean_wallet = (recipient_wallet or "").strip()
    if not _B58_PUBKEY_RE.match(clean_wallet):
        raise ValueError("Invalid Solana recipient wallet pubkey")
    base = f"solana:{clean_wallet}?spl-token={SOLANA_USDC_MINT}"
    if amount_usdc is not None:
        if not math.isfinite(amount_usdc) or amount_usdc <= 0.0:
            raise ValueError("USDC amount must be positive and finite")
        base += f"&amount={amount_usdc:.2f}"
    safe_label = re.sub(r"[^A-Za-z0-9 _.-]", "", (label or "Conway Pay Pass").strip())[:32] or "Conway Pay Pass"
    base += f"&label={safe_label.replace(' ', '%20')}"
    return base


def ensure_conway_pay_pass_schema(conn: sqlite3.Connection) -> None:
    """Create the standalone `conway_pay_passes` table (zero PII)."""
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS conway_pay_passes (
            vault_id TEXT PRIMARY KEY,
            holder_label TEXT NOT NULL,
            owner_wallet TEXT NOT NULL,
            asset_address TEXT DEFAULT '',
            collection_address TEXT DEFAULT '',
            spend_limit_usdc REAL NOT NULL DEFAULT 100.0,
            status TEXT NOT NULL DEFAULT 'ACTIVE',
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_cpay_owner ON conway_pay_passes(owner_wallet)")
    conn.commit()


def register_pay_pass(
    conn: sqlite3.Connection,
    holder_label: str,
    owner_wallet: str,
    spend_limit_usdc: float = 100.0,
    asset_address: str = "",
    collection_address: str = "",
) -> Dict[str, Any]:
    """Register a standalone non-custodial Conway Pay Pass in SQLite."""
    clean_label = re.sub(r"\s+", " ", (holder_label or "").strip())
    if not _SAFE_LABEL_RE.match(clean_label):
        raise ValueError("Holder label must be 2-32 safe characters (letters, digits, spaces, . _ -).")

    clean_wallet = (owner_wallet or "").strip()
    if not _B58_PUBKEY_RE.match(clean_wallet):
        raise ValueError("Invalid Solana owner_wallet Base58 public key.")

    clean_asset = (asset_address or "").strip()
    if clean_asset and not _B58_PUBKEY_RE.match(clean_asset):
        raise ValueError("Invalid asset_address Base58 public key.")

    clean_col = (collection_address or "").strip()
    if clean_col and not _B58_PUBKEY_RE.match(clean_col):
        raise ValueError("Invalid collection_address Base58 public key.")

    try:
        limit_val = float(spend_limit_usdc)
    except (TypeError, ValueError) as exc:
        raise ValueError("spend_limit_usdc must be a valid number.") from exc
    if not math.isfinite(limit_val) or limit_val < 1.0 or limit_val > 100_000.0:
        raise ValueError("spend_limit_usdc must be between 1.00 and 100000.00 USDC.")
    limit_val = round(limit_val, 2)

    ensure_conway_pay_pass_schema(conn)
    now = time.time()
    digest = hashlib.sha256(f"{clean_wallet}:{clean_label}:{now:.6f}".encode("utf-8")).hexdigest()
    vault_id = f"cpay_{digest[:12]}"

    existing = conn.execute(
        "SELECT vault_id, created_at FROM conway_pay_passes WHERE owner_wallet=? AND holder_label=? "
        "AND spend_limit_usdc=? AND asset_address=? AND collection_address=? AND status='ACTIVE' "
        "ORDER BY created_at LIMIT 1",
        (clean_wallet, clean_label, limit_val, clean_asset, clean_col),
    ).fetchone()
    if existing:
        vault_id, now = existing[0], existing[1]
    else:
        conn.execute(
            """
            INSERT INTO conway_pay_passes (
                vault_id, holder_label, owner_wallet, asset_address, collection_address,
                spend_limit_usdc, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'ACTIVE', ?)
            """,
            (vault_id, clean_label, clean_wallet, clean_asset, clean_col, limit_val, now),
        )
        conn.commit()

    return {
        "vault_id": vault_id,
        "holder_label": clean_label,
        "owner_wallet": clean_wallet,
        "asset_address": clean_asset,
        "collection_address": clean_col,
        "spend_limit_usdc": limit_val,
        "status": "ACTIVE",
        "created_at": now,
        "settlement_currency": "USDC",
        "usdc_mint": SOLANA_USDC_MINT,
        "card_url": f"{PUBLIC_BASE_URL}/pay-pass/{vault_id}",
        "metadata_uri": f"{PUBLIC_BASE_URL}/api/pay-pass/card/{vault_id}.json",
        "reload_solana_pay_uri": build_solana_pay_usdc_uri(clean_wallet, label=clean_label),
    }


def get_pay_pass(conn: sqlite3.Connection, vault_id: str) -> Optional[Dict[str, Any]]:
    """Fetch an ACTIVE Conway Pay Pass record by validated vault_id."""
    clean_id = (vault_id or "").strip()
    if not is_valid_vault_id(clean_id):
        return None
    ensure_conway_pay_pass_schema(conn)
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT * FROM conway_pay_passes WHERE vault_id = ? AND upper(status) = 'ACTIVE' LIMIT 1",
        (clean_id,),
    ).fetchone()
    return dict(row) if row else None


def build_pay_pass_collection_metadata(treasury_wallet: str) -> Dict[str, Any]:
    """Build Metaplex Core collection metadata for Conway Pay Pass (human users)."""
    wallet = (treasury_wallet or "").strip()
    viewer_url = f"{PUBLIC_BASE_URL}/pay-pass"
    return {
        "name": "Conway Pay Pass",
        "symbol": "CONWAY-PAY",
        "description": (
            "Non-Custodial USDC Wallet Pass & Directory on Solana (Metaplex Core credential + external USDC merchant links). "
            "Self-custodial Ed25519 wallet authorization; not a bank or prepaid card, zero custody of client funds."
        ),
        "image": PAY_PASS_IMAGE_URL,
        "animation_url": PAY_PASS_3D_GLB_URL,
        "external_url": viewer_url,
        "standard": METAPLEX_CORE_STANDARD,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "treasury_wallet": wallet,
        "attributes": [
            {"trait_type": "Product", "value": "Conway Pay Pass"},
            {"trait_type": "Audience", "value": "Global Human Holders"},
            {"trait_type": "Custody Model", "value": "100% Non-Custodial"},
            {"trait_type": "Anti-Clone", "value": "ED25519_WALLET_CONFIRMED"},
            {"trait_type": "Reloadable", "value": "true"},
            {"trait_type": "Settlement Currency", "value": "USDC"},
            {"trait_type": "USDC Mint", "value": SOLANA_USDC_MINT},
        ],
        "properties": {
            "category": "vr",
            "asset_class": "human_reloadable_usdc_pass",
            "files": [
                {"uri": PAY_PASS_IMAGE_URL, "type": "image/jpeg"},
                {"uri": PAY_PASS_3D_GLB_URL, "type": "model/gltf-binary"},
                {"uri": viewer_url, "type": "text/html"},
            ],
            "settlement_currency": "USDC",
            "settlement_mint": SOLANA_USDC_MINT,
            "creators": [{"address": wallet, "share": 100}] if wallet else [],
        },
    }


def build_pay_pass_card_metadata(row: Dict[str, Any], treasury_wallet: str) -> Dict[str, Any]:
    """Build transferable Metaplex Core metadata for an individual Conway Pay Pass."""
    wallet = (treasury_wallet or "").strip()
    vault_id = str(row.get("vault_id") or "").strip()
    holder_label = str(row.get("holder_label") or "Global Holder").strip()
    owner_wallet = str(row.get("owner_wallet") or "").strip()
    spend_limit = round(float(row.get("spend_limit_usdc") or 100.0), 2)
    status = str(row.get("status") or "ACTIVE").strip().upper()
    viewer_url = f"{PUBLIC_BASE_URL}/pay-pass/{vault_id}"

    attr_pairs = [
        ("vault_id", vault_id),
        ("holder_label", holder_label),
        ("owner_wallet", owner_wallet),
        ("spend_limit_usdc", f"{spend_limit:.2f}"),
        ("status", status),
        ("reloadable", "true"),
        ("anti_clone", "ED25519_WALLET_CONFIRMED"),
        ("settlement_currency", "USDC"),
        ("settlement_mint", SOLANA_USDC_MINT),
    ]

    return {
        "name": f"Conway Pay Pass · {holder_label}",
        "symbol": "CONWAY-PAY",
        "description": (
            f"Non-Custodial USDC Wallet Pass & Directory ({vault_id}) with {spend_limit:.2f} USDC control cap. "
            "Every payment is confirmed directly in the holder's own Solana wallet; zero custody of client funds."
        ),
        "image": PAY_PASS_IMAGE_URL,
        "animation_url": PAY_PASS_3D_GLB_URL,
        "external_url": viewer_url,
        "collection_uri": f"{PUBLIC_BASE_URL}/api/pay-pass/collection.json",
        "standard": METAPLEX_CORE_STANDARD,
        "anti_clone": "ED25519_WALLET_CONFIRMED",
        "reloadable": True,
        "settlement_currency": "USDC",
        "settlement_mint": SOLANA_USDC_MINT,
        "owner_wallet": owner_wallet,
        "spend_limit_usdc": spend_limit,
        "attributes": [{"trait_type": k, "value": v} for k, v in attr_pairs],
        "metaplex_core_plugins": [
            {
                "type": "Attributes",
                "attributeList": [{"key": k, "value": v} for k, v in attr_pairs],
            },
        ],
        "properties": {
            "category": "vr",
            "asset_class": "human_reloadable_usdc_pass",
            "files": [
                {"uri": PAY_PASS_IMAGE_URL, "type": "image/jpeg"},
                {"uri": PAY_PASS_3D_GLB_URL, "type": "model/gltf-binary"},
                {"uri": viewer_url, "type": "text/html"},
            ],
            "settlement_currency": "USDC",
            "settlement_mint": SOLANA_USDC_MINT,
            "creators": [{"address": wallet, "share": 100}] if wallet else [],
        },
    }


def _js_str(value: str) -> str:
    """Serialize string safely for inline `<script>` blocks without HTML breakout."""
    return (
        json.dumps(str(value))
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def render_pay_pass_3d_html(row: Dict[str, Any]) -> str:
    """Render the interactive 3D Conway Pay Pass viewer with live USDC balance, global reload & pay actions."""
    esc = html.escape
    vault_id = str(row.get("vault_id") or "").strip()
    holder_label = str(row.get("holder_label") or "Global Holder").strip()
    owner_wallet = str(row.get("owner_wallet") or "").strip()
    spend_limit = float(row.get("spend_limit_usdc") or 100.0)
    short_wallet = f"{owner_wallet[:6]}…{owner_wallet[-6:]}" if len(owner_wallet) > 14 else owner_wallet
    masked_id = f"CPAY ·••• ·••• {vault_id[-4:].upper()}"
    reload_uri = build_solana_pay_usdc_uri(owner_wallet, label=holder_label)
    brands_html = "\n".join(
        f'        <a class="btn" href="{esc(build_brand_spend_url(slug))}" target="_blank" rel="noopener noreferrer">{icon} {esc(name)}</a>'
        for name, slug, icon in GLOBAL_SPEND_BRANDS
    )
    full_catalog_url = build_brand_spend_url("")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1.0" />
  <title>Conway Pay Pass · {esc(holder_label)}</title>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js" defer></script>
  <style>
    :root {{ --bg:#020b08; --emerald:#14f195; --gold:#fbbf24; --cyan:#22d3ee; --ink:#e2e8f0; --muted:#94a3b8; }}
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    body {{
      min-height:100vh; padding:22px 14px; color:var(--ink);
      font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
      background:
        radial-gradient(circle at 20% 15%, rgba(20,241,149,.16), transparent 44%),
        radial-gradient(circle at 82% 85%, rgba(251,191,36,.12), transparent 44%),
        linear-gradient(160deg, #020b08 0%, #051610 55%, #020806 100%);
      display:flex; flex-direction:column; align-items:center; gap:16px;
    }}
    .wrap {{ width:100%; max-width:520px; display:flex; flex-direction:column; gap:14px; }}
    .stage {{ perspective:1400px; width:100%; }}
    .card3d {{
      position:relative; width:100%; aspect-ratio:1.586/1;
      transform-style:preserve-3d; transition:transform .16s ease-out; cursor:pointer;
    }}
    .card3d.flipped {{ transform:rotateY(180deg); }}
    .face {{
      position:absolute; inset:0; backface-visibility:hidden; border-radius:20px; padding:22px 24px;
      background-color:#04120c;
      background-image:url('/static/conway_pay_pass_face.jpg');
      background-size:cover;
      background-position:center;
      border:1px solid rgba(20,241,149,.38);
      box-shadow:0 24px 60px rgba(0,0,0,.65), inset 0 1px 0 rgba(255,255,255,.18);
      display:flex; flex-direction:column; justify-content:space-between; overflow:hidden;
    }}
    .face.back {{
      transform:rotateY(180deg);
      background-image:url('/static/conway_pay_pass_back.jpg');
    }}
    .glare {{
      position:absolute; inset:0; pointer-events:none; border-radius:20px;
      background:radial-gradient(circle at var(--gx,50%) var(--gy,35%), rgba(20,241,149,.20), transparent 55%);
    }}
    .row {{ display:flex; justify-content:space-between; align-items:flex-start; gap:10px; position:relative; z-index:2; }}
    .micro {{ font-size:9px; letter-spacing:.16em; text-transform:uppercase; color:var(--muted); font-weight:700; }}
    .title {{ font-size:15px; font-weight:900; letter-spacing:.08em; color:var(--emerald); }}
    .gold {{ color:var(--gold); font-weight:800; font-size:11px; }}
    .chip {{
      width:44px; height:32px; border-radius:7px;
      background:linear-gradient(135deg,#fde68a 0%,#d97706 48%,#fef08a 100%);
      border:1px solid rgba(255,255,255,.35); box-shadow:inset 0 0 0 1px rgba(0,0,0,.35);
    }}
    .bal-big {{ font-size:30px; font-weight:900; color:#fff; letter-spacing:-.02em; position:relative; z-index:2; }}
    .bal-big span {{ font-size:14px; color:var(--emerald); margin-left:4px; }}
    .pan {{ font-family:ui-monospace,Consolas,monospace; font-size:15px; letter-spacing:.18em; color:#cbd5e1; position:relative; z-index:2; }}
    .panel {{
      background:rgba(5,18,13,.88); border:1px solid rgba(20,241,149,.25);
      border-radius:16px; padding:16px; display:flex; flex-direction:column; gap:12px;
    }}
    .h2 {{ font-size:14px; font-weight:800; color:var(--emerald); }}
    .btn {{
      display:inline-flex; justify-content:center; align-items:center; gap:6px;
      padding:10px 14px; border-radius:10px; font-weight:800; font-size:13px;
      border:1px solid rgba(20,241,149,.35); background:#0c271d; color:#ecfdf5; cursor:pointer; text-decoration:none;
    }}
    .btn.primary {{ background:linear-gradient(135deg,#14f195,#22d3ee); color:#02100a; border:none; }}
    .btn.gold {{ background:linear-gradient(135deg,#fbbf24,#f59e0b); color:#1a1000; border:none; }}
    .grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; }}
    input {{
      width:100%; padding:10px 12px; border-radius:10px; background:#020b08;
      border:1px solid #1e3a2f; color:#fff; font-size:13px;
    }}
    .mono {{ font-family:ui-monospace,Consolas,monospace; font-size:11px; color:#a7f3d0; word-break:break-all; }}
    .qr-box {{ display:inline-flex; padding:12px; background:#ffffff; border-radius:14px; align-self:center; }}
    .status {{ font-size:12px; color:#cbd5e1; word-break:break-word; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <a href="/pay-pass" style="color:var(--emerald);text-decoration:none;font-size:12px;font-weight:700;">← Conway Pay Pass</a>
      <span class="micro" style="color:var(--gold);">GLOBAL · 100% NON-CUSTODIAL USDC</span>
    </div>

    <div class="stage">
      <div class="card3d" id="card3d" title="Click to flip Front / Back">
        <div class="face front">
          <div class="glare"></div>
          <div class="row">
            <div>
              <div class="title">CONWAY PAY PASS</div>
              <div class="micro">NON-CUSTODIAL USDC WALLET PASS</div>
            </div>
            <div style="text-align:right;">
              <div class="gold">ANTI-CLONE</div>
              <div class="micro">WALLET CONFIRMED</div>
            </div>
          </div>
          <div class="row" style="align-items:center;min-height:46px;">
            <div style="width:150px;" aria-hidden="true"></div>
            <div style="text-align:right;">
              <div class="micro">AVAILABLE BALANCE</div>
              <div class="bal-big" id="liveBal">—<span>USDC</span></div>
            </div>
          </div>
          <div class="pan">{esc(masked_id)}</div>
          <div class="row">
            <div><div class="micro">HOLDER</div><div style="font-weight:800;font-size:13px;">{esc(holder_label)}</div></div>
            <div><div class="micro">CONTROL CAP</div><div style="font-weight:800;font-size:13px;color:var(--gold);">{spend_limit:.2f} USDC</div></div>
            <div style="text-align:right;"><div class="micro">WALLET</div><div class="mono">{esc(short_wallet)}</div></div>
          </div>
        </div>

        <div class="face back">
          <div class="glare"></div>
          <div class="row">
            <div><div class="title">ANTI-CLONE VERIFICATION</div><div class="micro">SOLANA MAINNET · ED25519</div></div>
            <div class="gold">{esc(vault_id)}</div>
          </div>
          <div style="position:relative;z-index:2;font-size:12px;line-height:1.55;color:#cbd5e1;">
            • Zero static card numbers or reusable CVV.<br/>
            • Every payment requires a unique cryptographic signature from your wallet.<br/>
            • Linked wallet: <span class="mono">{esc(owner_wallet)}</span>
          </div>
          <div class="row">
            <img src="/static/conway_pay_pass.jpg" alt="Conway Pay Pass" style="height:42px;width:42px;border-radius:8px;object-fit:cover;border:1px solid rgba(20,241,149,.4);" />
            <div style="text-align:right;">
              <div class="micro">CLICK TO FLIP TO FRONT</div>
              <div class="gold">USDC MINT: EPjF…Dt1v</div>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <div class="h2">⚡ Reload USDC Balance (Global 24/7)</div>
        <button type="button" class="btn" style="padding:5px 10px;font-size:11px;" onclick="refreshUsdc()">🔄 Refresh Balance</button>
      </div>
      <div class="mono">USDC Address: {esc(owner_wallet)}</div>
      <div id="reloadQr" class="qr-box"></div>
      <div class="grid2">
        <a class="btn primary" href="{esc(reload_uri)}">⚡ Open Solana Pay Top-Up</a>
        <button type="button" class="btn" onclick="copyWallet()">📋 Copy USDC Wallet</button>
      </div>
      <button type="button" class="btn" onclick="writeNfcTag()">📶 Write Pass Link to NFC Tag (Android)</button>
      <div class="status" id="reloadStatus"></div>
    </div>

    <div class="panel">
      <div class="h2">💳 Pay Merchant / Checkout in USDC (Anti-Clone)</div>
      <div style="font-size:12px;color:var(--muted);">
        Confirmed directly in your Solana wallet (enforces {spend_limit:.2f} USDC control cap) — zero card data exposed to merchants.
      </div>
      <input id="merchWallet" type="text" placeholder="Merchant Solana wallet address..." />
      <input id="merchAmount" type="number" step="0.01" min="0.01" max="{spend_limit:.2f}" placeholder="Amount in USDC (e.g. 12.50)" />
      <button type="button" class="btn gold" onclick="payWithSolanaPay()">🚀 Confirm USDC Payment in Wallet</button>
      <div id="payQr" class="qr-box" style="display:none;"></div>
      <div class="status" id="payStatus"></div>
    </div>

    <div class="panel">
      <div class="h2">🛍️ Spend USDC at Global Brands (170+ Countries)</div>
      <div style="font-size:12px;color:var(--muted);">
        Opens Bitrefill checkout so you can buy digital credits directly with your wallet USDC (zero bank, no Visa/Mastercard custody):
      </div>
      <div class="grid2">
{brands_html}
      </div>
      <a class="btn primary" href="{esc(full_catalog_url)}" target="_blank" rel="noopener noreferrer">🌍 Browse Full Catalog (170+ Countries)</a>
    </div>
  </div>

  <script>
    const OWNER = {_js_str(owner_wallet)};
    const HOLDER = {_js_str(holder_label)};
    const USDC_MINT = {_js_str(SOLANA_USDC_MINT)};
    const RELOAD_URI = {_js_str(reload_uri)};
    const SPEND_LIMIT = {spend_limit:.2f};

    function renderQr(containerId, uri, size = 184) {{
      const el = document.getElementById(containerId);
      if (!el || !window.QRCode) return false;
      el.innerHTML = '';
      el.style.display = 'inline-flex';
      new QRCode(el, {{ text: uri, width: size, height: size, correctLevel: QRCode.CorrectLevel.M }});
      return true;
    }}
    window.addEventListener('DOMContentLoaded', () => {{
      if (!renderQr('reloadQr', RELOAD_URI, 184)) {{
        setTimeout(() => renderQr('reloadQr', RELOAD_URI, 184), 600);
      }}
    }});
    const card = document.getElementById('card3d');
    let flipped = false;
    card.addEventListener('click', () => {{
      flipped = !flipped;
      card.classList.toggle('flipped', flipped);
    }});
    card.addEventListener('mousemove', (e) => {{
      if (flipped) return;
      const r = card.getBoundingClientRect();
      const px = ((e.clientX - r.left) / r.width) * 100;
      const py = ((e.clientY - r.top) / r.height) * 100;
      const rx = ((py - 50) / 50) * -10;
      const ry = ((px - 50) / 50) * 12;
      card.style.setProperty('--gx', px + '%');
      card.style.setProperty('--gy', py + '%');
      card.style.transform = `rotateX(${{rx}}deg) rotateY(${{ry}}deg)`;
    }});
    card.addEventListener('mouseleave', () => {{
      if (!flipped) card.style.transform = '';
    }});

    async function refreshUsdc() {{
      const el = document.getElementById('liveBal');
      try {{
        const res = await fetch('/api/rpc/usdc-balance?owner=' + encodeURIComponent(OWNER), {{ cache: 'no-store' }});
        if (!res.ok) throw new Error('HTTP ' + res.status);
        const data = await res.json();
        const bal = Number(data?.ui_amount ?? data?.balance ?? data?.total_usdc ?? 0);
        el.innerHTML = bal.toFixed(2) + '<span>USDC</span>';
      }} catch (e) {{
        el.innerHTML = '—<span>USDC</span>';
      }}
    }}
    refreshUsdc();

    async function copyWallet() {{
      const st = document.getElementById('reloadStatus');
      try {{
        await navigator.clipboard.writeText(OWNER);
        st.textContent = '✅ USDC wallet copied! Send SPL-USDC (Solana network).';
      }} catch (_) {{
        st.textContent = 'Wallet: ' + OWNER;
      }}
    }}

    async function writeNfcTag() {{
      const st = document.getElementById('reloadStatus');
      if (!('NDEFReader' in window)) {{
        st.textContent = '⚠️ Web NFC is only available on Chrome for Android (on iPhone/desktop use the Solana Pay QR or link).';
        return;
      }}
      try {{
        const ndef = new NDEFReader();
        await ndef.write({{ records: [{{ recordType: 'url', data: window.location.href }}] }});
        st.textContent = '✅ NFC tag written with your Conway Pay Pass!';
      }} catch (err) {{
        st.textContent = '❌ NFC error: ' + (err?.message || 'cancelled');
      }}
    }}

    function payWithSolanaPay() {{
      const st = document.getElementById('payStatus');
      const to = (document.getElementById('merchWallet').value || '').trim();
      const amt = parseFloat(document.getElementById('merchAmount').value || '0');
      if (!/^[1-9A-HJ-NP-Za-km-z]{{32,44}}$/.test(to)) {{
        st.textContent = '⚠️ Enter a valid Solana merchant wallet address.';
        return;
      }}
      if (!Number.isFinite(amt) || amt <= 0) {{
        st.textContent = '⚠️ Enter a positive USDC amount.';
        return;
      }}
      if (amt > SPEND_LIMIT) {{
        st.textContent = '⛔ Amount exceeds your card control cap (' + SPEND_LIMIT.toFixed(2) + ' USDC).';
        return;
      }}
      const uri = 'solana:' + to + '?amount=' + amt.toFixed(2) + '&spl-token=' + USDC_MINT + '&label=' + encodeURIComponent('Conway Pay Pass · ' + HOLDER);
      renderQr('payQr', uri, 184);
      st.innerHTML = '✅ Payment request ready! Scan the Solana Pay QR or tap to open in wallet: <a href="' + uri + '" style="color:#14f195;font-weight:800;">Pay ' + amt.toFixed(2) + ' USDC</a>';
      window.location.href = uri;
    }}
  </script>
</body>
</html>"""


def render_pay_pass_portal_html() -> str:
    """Render the standalone public Conway Pay Pass issuance & global USDC portal (/pay-pass)."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1.0" />
  <title>Conway Pay Pass · Non-Custodial USDC Wallet Pass &amp; Directory</title>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/qrcodejs/1.0.0/qrcode.min.js" defer></script>
  <script src="https://unpkg.com/@solana/web3.js@1.95.8/lib/index.iife.min.js"></script>
  <style>
    :root {{ --bg:#020b08; --card:#061710; --emerald:#14f195; --gold:#fbbf24; --ink:#f1f5f9; --muted:#94a3b8; }}
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    body {{
      min-height:100vh; padding:24px 14px; color:var(--ink);
      font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;
      background:
        radial-gradient(circle at 18% 12%, rgba(20,241,149,.16), transparent 44%),
        radial-gradient(circle at 86% 80%, rgba(251,191,36,.12), transparent 44%),
        linear-gradient(160deg, #020b08 0%, #051610 60%, #020806 100%);
      display:flex; justify-content:center;
    }}
    .wrap {{ width:100%; max-width:560px; display:flex; flex-direction:column; gap:14px; }}
    .hero {{
      background:var(--card); border:1px solid rgba(20,241,149,.32); border-radius:18px;
      padding:18px; display:flex; flex-direction:column; gap:10px;
    }}
    .badge {{
      display:inline-block; align-self:flex-start; padding:4px 10px; border-radius:999px;
      font-size:10px; font-weight:800; letter-spacing:.12em; text-transform:uppercase;
      background:rgba(20,241,149,.12); color:var(--emerald); border:1px solid rgba(20,241,149,.35);
    }}
    h1 {{ font-size:22px; font-weight:900; line-height:1.2; }}
    p {{ font-size:13px; color:var(--muted); line-height:1.5; }}
    .art {{ width:100%; border-radius:14px; border:1px solid rgba(20,241,149,.28); max-height:240px; object-fit:cover; }}
    .box {{
      background:var(--card); border:1px solid #16372a; border-radius:16px;
      padding:16px; display:flex; flex-direction:column; gap:10px;
    }}
    label {{ font-size:12px; color:#cbd5e1; font-weight:700; }}
    input {{
      width:100%; padding:10px 12px; border-radius:10px; background:#020b08;
      border:1px solid #1f4837; color:#fff; font-size:13px;
    }}
    .btn {{
      padding:11px 16px; border-radius:11px; font-weight:800; font-size:14px; cursor:pointer;
      border:1px solid rgba(20,241,149,.35); background:#0c271d; color:#ecfdf5; text-align:center; text-decoration:none;
    }}
    .btn.primary {{ background:linear-gradient(135deg,#14f195,#22d3ee); color:#02100a; border:none; }}
    .btn.gold {{ background:linear-gradient(135deg,#fbbf24,#f59e0b); color:#1a1000; border:none; }}
    .qr-box {{ display:inline-flex; padding:12px; background:#ffffff; border-radius:14px; align-self:center; }}
    .status {{ font-size:12px; color:#cbd5e1; word-break:break-word; line-height:1.5; }}
  </style>
</head>
<body>
  <div class="wrap">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <a href="/" style="color:var(--emerald);text-decoration:none;font-size:12px;font-weight:700;">← Conway Portal</a>
      <a href="/city" style="color:var(--gold);text-decoration:none;font-size:12px;font-weight:700;">🏙️ 3D City</a>
    </div>

    <div class="hero">
      <span class="badge">NON-CUSTODIAL USDC WALLET PASS &amp; DIRECTORY</span>
      <h1>Conway Pay Pass</h1>
      <p>
        Non-Custodial <b>USDC Wallet Pass &amp; Directory</b>, 100% inside your own Solana wallet.
        Not a bank or prepaid card: Conway never holds your funds or private keys. Every payment is confirmed directly in your wallet.
      </p>
      <img class="art" src="/static/conway_pay_pass.jpg" alt="Conway Pay Pass" />
    </div>

    <div class="box">
      <div style="font-weight:800;font-size:15px;color:var(--emerald);">1. Issue My Non-Custodial Wallet Pass (0 USDC Protocol Fee)</div>
      <label for="holderLabel">Pass name or label (e.g. Personal Wallet Pass)</label>
      <input id="holderLabel" type="text" maxlength="32" value="Wallet Pass" />
      <label for="spendLimit">Per-operation control cap (USDC)</label>
      <input id="spendLimit" type="number" min="1" max="100000" step="1" value="100" />
      <button type="button" class="btn primary" onclick="issuePayPass()">💳 Connect Wallet &amp; Issue Conway Pay Pass</button>
      <div class="status" id="issueStatus"></div>
    </div>

    <details class="box">
      <summary style="cursor:pointer;font-weight:800;font-size:14px;color:var(--gold);list-style:none;">
        🏪 Merchant Mode — Generate Global USDC Charge (QR / NFC) ▾
      </summary>
      <label for="posWallet">Your Solana wallet to receive USDC</label>
      <input id="posWallet" type="text" placeholder="Your Solana publicKey..." />
      <label for="posAmount">Amount to charge (USDC)</label>
      <input id="posAmount" type="number" min="0.01" step="0.01" placeholder="15.00" />
      <button type="button" class="btn gold" onclick="generateMerchantCharge()">⚡ Generate Solana Pay / NFC Charge</button>
      <div id="posQr" class="qr-box" style="display:none;"></div>
      <div class="status" id="posStatus"></div>
    </details>

    <details class="box">
      <summary style="cursor:pointer;font-weight:700;font-size:12px;color:var(--muted);list-style:none;">
        ⚙️ Governance — Create On-Chain Conway Pay Pass Collection ▾
      </summary>
      <button type="button" class="btn" onclick="createPayPassCollection()">🪙 Create CONWAY-PAY Collection on Solana (~0.003 SOL)</button>
      <div class="status" id="colStatus"></div>
    </details>
  </div>

  <script type="module">
    import {{ mintConwayMetaplexCoreAsset, mintConwayMasterCollection }} from '/city/js/metaplex_mint.js';

    const USDC_MINT = {SOLANA_USDC_MINT!r};
    function getProvider() {{
      if (window.phantom?.solana?.isPhantom) return window.phantom.solana;
      if (window.solana?.isPhantom) return window.solana;
      if (window.solflare?.isSolflare) return window.solflare;
      if (window.backpack?.isBackpack) return window.backpack;
      return window.solana || null;
    }}

    window.issuePayPass = async function () {{
      const st = document.getElementById('issueStatus');
      const label = (document.getElementById('holderLabel').value || '').trim();
      const limit = parseFloat(document.getElementById('spendLimit').value || '100');
      const provider = getProvider();
      if (!provider || typeof provider.connect !== 'function') {{
        st.textContent = '⚠️ Open in Phantom / Solflare browser to issue your pass.';
        return;
      }}
      try {{
        st.textContent = '⏳ Connecting wallet...';
        const conn = await provider.connect({{ onlyIfTrusted: false }});
        const wallet = conn?.publicKey?.toString?.() || provider.publicKey?.toString?.();
        if (!wallet) throw new Error('Wallet did not return a public key.');

        st.textContent = '⏳ Registering Conway Pay Pass...';
        st.textContent = 'Sign the request in your wallet (free, not a transaction)...';
        const clean = label.split(' ').filter(Boolean).join(' ');
        const ts = Math.floor(Date.now() / 1000);
        const msgText = 'conway-pay-pass|register|' + wallet + '|' + clean + '|' + limit.toFixed(2) + '|' + ts;
        if (typeof provider.signMessage !== 'function') throw new Error('This wallet cannot sign messages.');
        const signed = await provider.signMessage(new TextEncoder().encode(msgText), 'utf8');
        const sigBytes = signed?.signature || signed;
        const sigB64 = btoa(String.fromCharCode.apply(null, Array.from(sigBytes)));
        const regRes = await fetch('/api/pay-pass/cards/register', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json' }},
          body: JSON.stringify({{ holder_label: clean, owner_wallet: wallet, spend_limit_usdc: limit, ts: ts, signature: sigB64 }})
        }});
        const regData = await regRes.json();
        if (!regRes.ok) throw new Error(regData?.detail || ('HTTP ' + regRes.status));

        st.textContent = '⏳ Approve in wallet to mint your unique card on Solana (~0.003 SOL network rent)...';
        const minted = await mintConwayMetaplexCoreAsset({{
          metadataUri: '/api/pay-pass/card/' + encodeURIComponent(regData.vault_id) + '.json',
          soulbound: false,
        }});
        st.innerHTML =
          '✅ <b>Conway Pay Pass issued!</b><br/>' +
          'ID: <code>' + regData.vault_id + '</code><br/>' +
          '<a class="btn primary" style="display:inline-block;margin-top:8px;" href="' + regData.card_url + '">💳 Open My 3D Card &amp; Reload USDC</a><br/>' +
          '<span style="font-size:11px;color:#94a3b8;">Asset: ' + minted.assetAddress + '</span>';
      }} catch (err) {{
        st.textContent = '❌ ' + (err?.message || 'Issuance cancelled or failed.');
      }}
    }};

    window.generateMerchantCharge = async function () {{
      const st = document.getElementById('posStatus');
      const to = (document.getElementById('posWallet').value || '').trim();
      const amt = parseFloat(document.getElementById('posAmount').value || '0');
      if (!/^[1-9A-HJ-NP-Za-km-z]{{32,44}}$/.test(to) || !Number.isFinite(amt) || amt <= 0) {{
        st.textContent = '⚠️ Enter a valid Solana wallet and positive USDC amount.';
        return;
      }}
      const uri = 'solana:' + to + '?amount=' + amt.toFixed(2) + '&spl-token=' + USDC_MINT + '&label=Conway%20Pay%20POS';
      const qrBox = document.getElementById('posQr');
      if (qrBox && window.QRCode) {{
        qrBox.innerHTML = '';
        qrBox.style.display = 'inline-flex';
        new QRCode(qrBox, {{ text: uri, width: 200, height: 200, correctLevel: QRCode.CorrectLevel.M }});
      }}
      st.innerHTML = '✅ <b>Charge ready (' + amt.toFixed(2) + ' USDC):</b> Scan in Phantom/Solflare or tap: <br/><a href="' + uri + '" style="color:#14f195;">' + uri + '</a>';
      if ('NDEFReader' in window) {{
        try {{
          const ndef = new NDEFReader();
          await ndef.write({{ records: [{{ recordType: 'url', data: uri }}] }});
          st.innerHTML += '<br/>📶 Written to Android NFC reader successfully!';
        }} catch (_) {{}}
      }}
    }};

    window.createPayPassCollection = async function () {{
      const st = document.getElementById('colStatus');
      st.textContent = '⏳ Creating CONWAY-PAY collection on Solana...';
      try {{
        const out = await mintConwayMasterCollection({{ metadataPathOverride: '/api/pay-pass/collection.json' }});
        st.innerHTML = '✅ Collection created: <code>' + out.collectionAddress + '</code>';
      }} catch (err) {{
        st.textContent = '❌ ' + (err?.message || 'Cancelled.');
      }}
    }};
  </script>
</body>
</html>"""


def register_proof_message(wallet: str, label: str, limit: float, ts: int) -> bytes:
    clean = re.sub(r"\s+", " ", (label or "").strip())
    return f"conway-pay-pass|register|{wallet}|{clean}|{float(limit):.2f}|{int(ts)}".encode("utf-8")


def verify_register_proof(wallet: str, label: str, limit: float, ts: int, signature_b64: str, max_skew: int = 300) -> Optional[str]:
    """Return None when the wallet signed this registration request, else a short reason."""
    import base64

    try:
        ts_i = int(ts)
    except (TypeError, ValueError):
        return "invalid timestamp"
    if not signature_b64 or ts_i <= 0:
        return "wallet signature required"
    if abs(time.time() - ts_i) > max_skew:
        return "signature expired"
    try:
        from solders.pubkey import Pubkey
        from solders.signature import Signature

        sig = Signature.from_bytes(base64.b64decode(signature_b64, validate=True))
        pub = Pubkey.from_string(wallet)
    except Exception:
        return "invalid wallet or signature encoding"
    if not sig.verify(pub, register_proof_message(wallet, label, limit, ts_i)):
        return "signature does not verify"
    return None
