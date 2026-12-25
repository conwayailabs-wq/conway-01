"""Telegram Bot HQ — Conway Sovereign City Community Bot.

Nível CEO: comandos ricos em HTML, integração total com a cidade soberana,
portal do constituinte, P2Pool, leilões GPS, boletim diário agendado e
ganchos de eventos para GPS/deeds.

Modos:
  1. Polling listener — recebe comandos da comunidade em background thread.
  2. Broadcast — envia notificações via REST (sem depender do listener ativo).

Comandos disponíveis:
  /start       — boas-vindas com teclado inline
  /ajuda       — menu completo de comandos
  /preco       — preço CONWAY com cap de mercado
  /holders     — portadores únicos de $CONWAY
  /cidade      — estado ao vivo da cidade soberana
  /pool        — telemetria P2Pool em tempo real
  /leiloes     — leilões GPS ativos (imóveis RWA)
  /constituinte <passport_id> — verifica passaporte AAC-402
  /boletim     — gera e envia boletim diário da cidade
  /sobre       — missão e visão Conway Sovereign City

Env vars:
    TELEGRAM_ENABLED=true
    TELEGRAM_BOT_TOKEN=...
    TELEGRAM_CHAT_ID=...   (channel/group numeric id)
"""
from __future__ import annotations

import html
import logging
import math
import os
import sqlite3
import threading
import time
import urllib.parse
from typing import Any, Optional

from config import config
from database import log_audit

log = logging.getLogger(__name__)

_app: Any = None
_loop_thread: Optional[threading.Thread] = None


# ─────────────────────────── helpers ────────────────────────────

def _enabled() -> bool:
    return str(getattr(config, "TELEGRAM_ENABLED", "false")).lower() == "true"


def _city_state_snapshot() -> dict:
    """Busca estado da cidade sem depender de HTTP (import direto)."""
    try:
        from api.routes_city import build_city_state
        return build_city_state()
    except Exception:
        return {}


def _p2pool_snapshot() -> dict:
    """Lê telemetria P2Pool do KV store."""
    try:
        from api.routes_city import autonomy_kv_get
        return {
            "kinetic_charge": autonomy_kv_get("city_kinetic_charge") or 0.0,
            "hashrate_mhs":   autonomy_kv_get("city_hashrate_mhs") or 0.0,
            "fee_pct":        0.0,
            "stratum":        getattr(config, "P2POOL_STRATUM_ENDPOINT",
                                      "stratum+tcp://pool.conwayagent.net:3333"),
        }
    except Exception:
        return {}


def _active_gps_auctions() -> list:
    """Retorna até 5 leilões GPS abertos."""
    try:
        from database import get_db
        with get_db() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT auction_id,
                          printf('%.4f,%.4f', latitude, longitude) AS coordinates,
                          reserve_price_usd,
                          'USD' AS currency,
                          expires_at AS deadline_ts,
                          status
                   FROM city_gps_auctions
                   WHERE status IN ('OPEN', 'ACTIVE')
                   ORDER BY created_at DESC LIMIT 5"""
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def _active_startups() -> list:
    """Retorna até 5 startups ativas incubadas na cidade."""
    try:
        import sqlite3
        from database import get_db
        with get_db() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """SELECT company_name, slug, category, token_symbol, total_sales_usd
                   FROM sovereign_startups
                   WHERE status = 'ACTIVE'
                   ORDER BY total_sales_usd DESC, created_at DESC LIMIT 5"""
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def _constituent_info(passport_id: str) -> dict:
    """Verifica passaporte AAC-402 e retorna dados."""
    try:
        from database import get_db
        with get_db() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                """SELECT id AS passport_id, agent_id, solana_pubkey, status,
                          created_at AS issued_at, expires_at
                   FROM sovereign_agent_passports
                   WHERE (id=? OR agent_id=?) AND status='ACTIVE'
                   ORDER BY created_at DESC LIMIT 1""",
                (passport_id, passport_id),
            ).fetchone()
        if row:
            return dict(row)
    except Exception:
        pass
    return {}


def _fmt_number(n: Any, decimals: int = 2) -> str:
    try:
        val = float(n or 0.0)
    except (TypeError, ValueError):
        val = 0.0
    if not math.isfinite(val):
        val = 0.0
    return f"{val:,.{decimals}f}"


# ─────────────────────── message builders ───────────────────────

def _build_welcome() -> str:
    return (
        "🏙️ <b>Conway Sovereign City</b> — Bot Oficial\n\n"
        "Bem-vindo à primeira cidade autônoma do mundo.\n"
        "Economias reais, imóveis tokenizados, P2Pool soberano e governança constituinte — tudo on-chain.\n\n"
        "🪪 Passaporte AAC-402 · ⛏️ P2Pool 0% fee · 🏠 Leilões RWA GPS · 💎 $CONWAY\n\n"
        "Use <b>/ajuda</b> para ver todos os comandos."
    )


def _build_help() -> str:
    return (
        "📋 <b>Comandos disponíveis</b>\n\n"
        "💰 <b>Token</b>\n"
        "  /preco — Preço e market cap $CONWAY\n"
        "  /holders — Portadores únicos\n\n"
        "🏙️ <b>Cidade Soberana</b>\n"
        "  /cidade — Estado ao vivo (passaportes, hashrate, receita)\n"
        "  /pool — P2Pool: hashrate, carga cinética, stratum\n"
        "  /leiloes — Leilões GPS imobiliários abertos\n"
        "  /startups — Startups e empresas incubadas na Solana\n\n"
        "🪪 <b>Constituinte</b>\n"
        "  /constituinte <code>&lt;passport_id&gt;</code> — Verifica passaporte AAC-402\n\n"
        "📰 <b>Boletim</b>\n"
        "  /boletim — Boletim diário da cidade (versão texto)\n\n"
        "ℹ️ <b>Sobre</b>\n"
        "  /sobre — Missão e visão da Conway Sovereign City\n"
        "  /ajuda — Este menu"
    )


def _build_price_msg() -> str:
    try:
        from skills.memecoins.tools import fetch_token_price
        q = fetch_token_price("5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump")
        px   = float(q.get("price_usd") or 0)
        mcap = float(q.get("market_cap_usd") or 0)
        vol  = float(q.get("volume_24h_usd") or 0)
        if px > 0:
            return (
                "💎 <b>$CONWAY — Preço ao vivo</b>\n\n"
                f"💵 Preço: <b>${px:.6f}</b>\n"
                f"📊 Market Cap: <b>${_fmt_number(mcap, 0)}</b>\n"
                f"📈 Volume 24h: <b>${_fmt_number(vol, 0)}</b>\n\n"
                f"<a href='https://dexscreener.com/solana/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump'>📉 DexScreener</a>"
            )
    except Exception:
        pass
    return "💎 <b>$CONWAY</b>\n\nPreço indisponível no momento. Tente <a href='https://dexscreener.com'>DexScreener</a>."


def _build_holders_msg() -> str:
    try:
        from skills.community.manager import get_stats
        s = get_stats()
        holders = s.get("unique_holders", 0)
        viewers  = s.get("active_viewers", 0)
        return (
            "👥 <b>Comunidade $CONWAY</b>\n\n"
            f"🏦 Portadores únicos: <b>{holders:,}</b>\n"
            f"👁️ Visitantes ativos: <b>{viewers:,}</b>\n\n"
            "<i>Dados em tempo real via Digital Notary.</i>"
        )
    except Exception:
        return "👥 Dados de holders indisponíveis."


def _build_city_msg() -> str:
    s = _city_state_snapshot()
    if not s:
        return "🏙️ Cidade offline. Servidor indisponível."
    passports = s.get("total_passports", 0)
    plots     = s.get("plots_sold", 0)
    hashrate  = s.get("city_hashrate_mhs", 0)
    revenue   = s.get("x402_revenue_usd", 0)
    kinetic   = s.get("kinetic_charge_pct", 0)
    spectators = s.get("spectators_live", 0)
    return (
        "🏙️ <b>Conway Sovereign City — Estado ao Vivo</b>\n\n"
        f"🪪 Passaportes AAC-402: <b>{passports:,}</b>\n"
        f"🏠 Plots vendidos: <b>{plots}/12</b>\n"
        f"⛏️ Hashrate P2Pool: <b>{_fmt_number(hashrate, 2)} MH/s</b>\n"
        f"⚡ Carga cinética: <b>{_fmt_number(kinetic, 1)}%</b>\n"
        f"💵 Receita x402: <b>${_fmt_number(revenue, 2)}</b>\n"
        f"👁️ Espectadores live: <b>{spectators}</b>\n\n"
        f"<a href='https://conwayagent.net/city'>🌐 Explorar Cidade</a>"
    )


def _build_pool_msg() -> str:
    p = _p2pool_snapshot()
    if not p:
        return "⛏️ P2Pool offline. Servidor indisponível."
    try:
        kinetic = float(p.get("kinetic_charge", 0) or 0)
    except (TypeError, ValueError):
        kinetic = 0.0
    if not math.isfinite(kinetic):
        kinetic = 0.0
    kinetic = max(0.0, min(100.0, kinetic))
    try:
        hashrate = float(p.get("hashrate_mhs", 0) or 0)
    except (TypeError, ValueError):
        hashrate = 0.0
    stratum  = html.escape(str(p.get("stratum", "—")), quote=True)
    bar_len  = max(0, min(20, int(kinetic / 5)))  # 20-block bar
    bar = "█" * bar_len + "░" * (20 - bar_len)
    return (
        "⛏️ <b>Conway P2Pool — Telemetria ao Vivo</b>\n\n"
        f"⚡ Carga cinética: <b>{_fmt_number(kinetic, 1)}%</b>\n"
        f"<code>[{bar}]</code>\n\n"
        f"🔧 Hashrate: <b>{_fmt_number(hashrate, 2)} MH/s</b>\n"
        f"💸 Taxa mineração: <b>0% fee</b>\n"
        f"🔗 Stratum: <code>{stratum}</code>\n\n"
        "🪙 Recompensas enviadas diretamente à sua wallet Solana."
    )


def _build_auctions_msg() -> str:
    auctions = _active_gps_auctions()
    if not auctions:
        return (
            "🏠 <b>Leilões GPS — Conway Sovereign City</b>\n\n"
            "Nenhum leilão aberto no momento.\n"
            f"<a href='https://conwayagent.net/city'>🌐 Explorar Cidade</a>"
        )
    lines = ["🏠 <b>Leilões GPS Ativos — Imóveis RWA</b>\n"]
    for i, a in enumerate(auctions, 1):
        coords = html.escape(str(a.get("coordinates", "N/A")), quote=True)
        reserve = a.get("reserve_price_usd", 0)
        currency = html.escape(str(a.get("currency", "USD")), quote=True)
        deadline = a.get("deadline_ts", 0)
        status = html.escape(str(a.get("status", "")), quote=True)
        dl_str = time.strftime("%d/%m %H:%M UTC", time.gmtime(deadline)) if deadline else "—"
        lines.append(
            f"<b>#{i}</b> 📍 <code>{coords}</code>\n"
            f"   💰 Reserva: <b>{_fmt_number(reserve, 2)} {currency}</b>\n"
            f"   ⏰ Encerra: {dl_str} · {status}\n"
        )
    lines.append(f"\n<a href='https://conwayagent.net/city'>🌐 Ver todos os leilões</a>")
    return "\n".join(lines)


def _build_startups_msg() -> str:
    startups = _active_startups()
    if not startups:
        return (
            "🏢 <b>Conway Sovereign Incubator — Startups On-Chain</b>\n\n"
            "Nenhuma startup incubada no momento.\n"
            "Seja o primeiro a fundar sua empresa na Solana por $29!\n\n"
            "<a href='https://conwayagent.net/city'>🌐 Abrir Minha Empresa</a>"
        )
    lines = ["🏢 <b>Startups Incubadas na Conway Sovereign City</b>\n"]
    for i, s in enumerate(startups, 1):
        name = html.escape(str(s.get("company_name", "Startup")), quote=True)
        sym = html.escape(str(s.get("token_symbol", "TOKEN")), quote=True)
        cat = html.escape(str(s.get("category", "Tech")), quote=True)
        slug = urllib.parse.quote(str(s.get("slug", "")), safe="")
        sales = s.get("total_sales_usd", 0.0)
        lines.append(
            f"<b>#{i} {name}</b> (<code>${sym}</code>)\n"
            f"   🏷️ {cat} · 💵 Vendas: <b>${_fmt_number(sales, 2)}</b>\n"
            f"   🔗 <a href='https://conwayagent.net/city#startup-{slug}'>Acessar Vitrine</a>\n"
        )
    lines.append("\n💡 <i>Funde sua startup on-chain em 3 minutos na Conway City.</i>")
    return "\n".join(lines)


def _build_constituent_msg(passport_id: str) -> str:
    clean_id = passport_id.strip()
    if not clean_id:
        return (
            "🪪 <b>Verificação de Passaporte AAC-402</b>\n\n"
            "Use: <code>/constituinte SEU_PASSPORT_ID</code>\n\n"
            "Obtenha seu passaporte em: <a href='https://conwayagent.net/city'>Conway City</a>"
        )
    safe_id = html.escape(clean_id, quote=True)
    info = _constituent_info(clean_id)
    if not info:
        return (
            f"🪪 <b>Passaporte</b> <code>{safe_id}</code>\n\n"
            "❌ Passaporte não encontrado ou inativo.\n\n"
            "Registre-se em: <a href='https://conwayagent.net/city'>Conway City</a>"
        )
    issued = info.get("issued_at", "")
    if issued:
        try:
            issued = time.strftime("%d/%m/%Y", time.gmtime(float(issued)))
        except Exception:
            pass
    safe_issued = html.escape(str(issued), quote=True)
    return (
        f"🪪 <b>Passaporte AAC-402 — ATIVO</b>\n\n"
        f"🆔 ID: <code>{safe_id}</code>\n"
        f"📅 Emitido: {safe_issued}\n"
        f"✅ Status: <b>CONSTITUINTE VERIFICADO</b>\n\n"
        "Acesse o Portal Constituinte em <a href='https://conwayagent.net/city'>Conway City</a> → Gestão &amp; Pool."
    )


def _build_boletim_msg() -> str:
    """Gera o boletim diário da cidade em formato Telegram HTML."""
    s  = _city_state_snapshot()
    p  = _p2pool_snapshot()
    dt = time.strftime("%d/%m/%Y", time.gmtime())

    passports  = s.get("total_passports", 0)
    plots      = s.get("plots_sold", 0)
    hashrate   = float(p.get("hashrate_mhs", 0))
    kinetic    = float(p.get("kinetic_charge", 0))
    revenue    = s.get("x402_revenue_usd", 0)
    spectators = s.get("spectators_live", 0)

    # Leilões abertos
    auctions = _active_gps_auctions()
    auc_line = f"{len(auctions)} leilão(ões) GPS aberto(s)" if auctions else "Nenhum leilão aberto"

    return (
        f"📰 <b>BOLETIM DIÁRIO — Conway Sovereign City</b>\n"
        f"<i>{dt}</i>\n"
        f"{'─' * 32}\n\n"
        f"🪪 <b>Passaportes AAC-402:</b> {passports:,}\n"
        f"🏠 <b>Plots vendidos:</b> {plots}/12\n"
        f"⛏️ <b>Hashrate P2Pool:</b> {_fmt_number(hashrate, 2)} MH/s\n"
        f"⚡ <b>Carga cinética:</b> {_fmt_number(kinetic, 1)}%\n"
        f"💵 <b>Receita x402:</b> ${_fmt_number(revenue, 2)}\n"
        f"👁️ <b>Espectadores:</b> {spectators}\n"
        f"🏠 <b>Leilões GPS:</b> {auc_line}\n\n"
        f"{'─' * 32}\n"
        "🏙️ <i>Conway Sovereign City — IA autônoma, economia soberana, 100% on-chain.</i>\n"
        "<a href='https://conwayagent.net/city'>🌐 Explorar agora</a>"
    )


def _build_about_msg() -> str:
    return (
        "🌆 <b>Conway Sovereign City</b>\n\n"
        "A primeira cidade soberana digital do mundo, operada por IA autônoma na Solana.\n\n"
        "🏛️ <b>Pilares:</b>\n"
        "  • 🪪 Passaporte AAC-402 — identidade soberana (zero-KYC)\n"
        "  • ⛏️ P2Pool soberano — mineração com 0% de taxa\n"
        "  • 🏠 Leilões GPS/RWA — imóveis tokenizados com escrow x402\n"
        "  • 💎 $CONWAY — token de utilidade na Solana\n"
        "  • 🏛️ Governança constituinte — votação de decretos on-chain\n"
        "  • 📊 Receita x402 — comércio digital multi-rail\n\n"
        "📜 <i>\"Cidade sem fronteiras, economia sem intermediários.\"</i>\n\n"
        "<a href='https://conwayagent.net'>🌐 conwayagent.net</a>"
    )


# ─────────────────────── bot listener ───────────────────────────

def _start_listener() -> None:
    """Inicia o polling do Telegram Bot em thread background."""
    try:
        from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
        from telegram.ext import (
            Application,
            CommandHandler,
            MessageHandler,
            filters,
        )
        from skills.community.manager import (
            get_stats,
            record_viewer_interaction,
        )

        token = getattr(config, "TELEGRAM_BOT_TOKEN", "") or ""
        app   = Application.builder().token(token).build()

        # ── /start ──────────────────────────────────────────────
        async def cmd_start(update: Update, _ctx: Any) -> None:
            keyboard = [
                [
                    InlineKeyboardButton("🏙️ Explorar Cidade", url="https://conwayagent.net/city"),
                    InlineKeyboardButton("⛏️ P2Pool", callback_data="pool"),
                ],
                [
                    InlineKeyboardButton("🪪 Passaporte", url="https://conwayagent.net/city"),
                    InlineKeyboardButton("💎 $CONWAY", url="https://dexscreener.com/solana/5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"),
                ],
            ]
            await update.message.reply_text(
                _build_welcome(),
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(keyboard),
                disable_web_page_preview=True,
            )

        # ── /ajuda ──────────────────────────────────────────────
        async def cmd_ajuda(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_help(), parse_mode="HTML", disable_web_page_preview=True
            )

        # ── /preco ──────────────────────────────────────────────
        async def cmd_preco(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_price_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        # ── /holders ────────────────────────────────────────────
        async def cmd_holders(update: Update, _ctx: Any) -> None:
            s = get_stats()
            await update.message.reply_text(
                _build_holders_msg(), parse_mode="HTML", disable_web_page_preview=True
            )

        # ── /cidade ─────────────────────────────────────────────
        async def cmd_cidade(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_city_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        # ── /pool ───────────────────────────────────────────────
        async def cmd_pool(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_pool_msg(), parse_mode="HTML", disable_web_page_preview=True
            )

        # ── /leiloes ────────────────────────────────────────────
        async def cmd_leiloes(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_auctions_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        # ── /startups ───────────────────────────────────────────
        async def cmd_startups(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_startups_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        # ── /constituinte ───────────────────────────────────────
        async def cmd_constituinte(update: Update, ctx: Any) -> None:
            args = ctx.args or []
            passport_id = args[0] if args else ""
            await update.message.reply_text(
                _build_constituent_msg(passport_id),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )

        # ── /boletim ────────────────────────────────────────────
        async def cmd_boletim(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_boletim_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        # ── /sobre ──────────────────────────────────────────────
        async def cmd_sobre(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_about_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        # ── /price e /about (aliases en) ───────────────────────
        async def cmd_price(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_price_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        async def cmd_about(update: Update, _ctx: Any) -> None:
            await update.message.reply_text(
                _build_about_msg(), parse_mode="HTML", disable_web_page_preview=False
            )

        # ── mensagem genérica ───────────────────────────────────
        async def on_msg(update: Update, _ctx: Any) -> None:
            if update.message and update.message.text:
                user = update.effective_user.username or "anon"
                record_viewer_interaction(user)
                try:
                    from skills.community.content import generate_reply
                    reply = generate_reply(user, update.message.text)
                    await update.message.reply_text(
                        reply[:4096], parse_mode="HTML", disable_web_page_preview=True
                    )
                except Exception as _e:
                    log.debug("Telegram reply suppressed: %s", _e)

        # Registra handlers
        app.add_handler(CommandHandler("start",        cmd_start))
        app.add_handler(CommandHandler("ajuda",        cmd_ajuda))
        app.add_handler(CommandHandler("help",         cmd_ajuda))
        app.add_handler(CommandHandler("preco",        cmd_preco))
        app.add_handler(CommandHandler("price",        cmd_price))
        app.add_handler(CommandHandler("holders",      cmd_holders))
        app.add_handler(CommandHandler("cidade",       cmd_cidade))
        app.add_handler(CommandHandler("pool",         cmd_pool))
        app.add_handler(CommandHandler("leiloes",      cmd_leiloes))
        app.add_handler(CommandHandler("startups",     cmd_startups))
        app.add_handler(CommandHandler("constituinte", cmd_constituinte))
        app.add_handler(CommandHandler("boletim",      cmd_boletim))
        app.add_handler(CommandHandler("sobre",        cmd_sobre))
        app.add_handler(CommandHandler("about",        cmd_about))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_msg))

        global _app
        _app = app
        log_audit("TELEGRAM_START", "INFO", "Telegram bot listener (CEO-level) started")
        app.run_polling(drop_pending_updates=True)

    except ImportError:
        log.warning("python-telegram-bot não instalado — Telegram desativado")
    except Exception as exc:
        log.warning("Telegram listener falhou: %s", exc)


# ─────────────────────────── public API ─────────────────────────

def init() -> None:
    """Inicia o listener Telegram em thread daemon."""
    global _loop_thread
    if not _enabled():
        return
    if _loop_thread and _loop_thread.is_alive():
        return
    _loop_thread = threading.Thread(
        target=_start_listener, daemon=True, name="telegram-bot"
    )
    _loop_thread.start()


def broadcast(
    text: str,
    parse_mode: str = "HTML",
    disable_web_page_preview: bool = True,
    retry: int = 1,
    pin: bool = False,
) -> bool:
    """Envia mensagem para o chat/grupo configurado. Retorna True em sucesso.

    Suporta HTML formatting, preview de links, 1 retry automático em timeout
    e fixação da mensagem no grupo (pinChatMessage).
    """
    if not _enabled() or not text:
        return False
    if os.getenv("PYTEST_CURRENT_TEST") and os.getenv("CONWAY_ALLOW_TEST_TELEGRAM", "") != "1":
        log.debug("Suppressed Telegram broadcast during pytest run.")
        return False
    try:
        import requests
        token   = getattr(config, "TELEGRAM_BOT_TOKEN", "") or ""
        chat_id = getattr(config, "TELEGRAM_CHAT_ID", "") or ""
        if not token or not chat_id:
            return False
        url  = f"https://api.telegram.org/bot{token}/sendMessage"
        payload = {
            "chat_id":                  chat_id,
            "text":                     text[:4096],
            "parse_mode":               parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        for attempt in range(retry + 1):
            try:
                resp = requests.post(url, json=payload, timeout=10)
                if resp.status_code == 200:
                    log_audit("TELEGRAM_BROADCAST", "INFO",
                              f"broadcast ok ({len(text)} chars, attempt {attempt+1})")
                    if pin:
                        try:
                            msg_data = resp.json()
                            msg_id = msg_data.get("result", {}).get("message_id")
                            if msg_id:
                                pin_url = f"https://api.telegram.org/bot{token}/pinChatMessage"
                                requests.post(
                                    pin_url,
                                    json={"chat_id": chat_id, "message_id": msg_id, "disable_notification": False},
                                    timeout=10,
                                )
                                log_audit("TELEGRAM_PIN", "INFO", f"pinned message {msg_id}")
                        except Exception as pin_exc:
                            log.warning("Telegram pinChatMessage falhou: %s", pin_exc)
                    return True
                log.warning("Telegram broadcast HTTP %s: %s", resp.status_code, resp.text[:200])
            except requests.Timeout:
                if attempt < retry:
                    time.sleep(1.5)
                    continue
        return False
    except Exception as exc:
        log.warning("Telegram broadcast falhou: %s", exc)
        return False


# ─────────────── event hooks (chamados pelas rotas) ─────────────

def notify_new_gps_auction(auction_data: dict) -> bool:
    """Notifica o grupo quando um novo leilão GPS é criado."""
    coords  = html.escape(str(auction_data.get("coordinates", "N/A")), quote=True)
    reserve = auction_data.get("reserve_price_usd", 0)
    currency = html.escape(str(auction_data.get("currency", "USD")), quote=True)
    aid     = html.escape(str(auction_data.get("auction_id", "?")), quote=True)
    msg = (
        "🏠 <b>Novo Leilão GPS — Conway Sovereign City</b>\n\n"
        f"📍 Coordenadas: <code>{coords}</code>\n"
        f"💰 Preço de reserva: <b>{_fmt_number(reserve, 2)} {currency}</b>\n"
        f"🆔 ID: <code>{aid}</code>\n\n"
        "<a href='https://conwayagent.net/city'>🌐 Ver leilão ao vivo</a>"
    )
    return broadcast(msg)


def notify_deed_issued(deed_data: dict) -> bool:
    """Notifica o grupo quando uma escritura GPS é emitida."""
    coords = html.escape(str(deed_data.get("coordinates", "N/A")), quote=True)
    buyer  = html.escape(str(deed_data.get("buyer_wallet", "N/A"))[:20], quote=True)
    price  = deed_data.get("final_price_usd", 0)
    deed_id = html.escape(str(deed_data.get("deed_id", "?")), quote=True)
    msg = (
        "📜 <b>Escritura GPS Emitida — Conway Sovereign City</b>\n\n"
        f"📍 Coordenadas: <code>{coords}</code>\n"
        f"💰 Valor final: <b>${_fmt_number(price, 2)}</b>\n"
        f"🏦 Comprador: <code>{buyer}…</code>\n"
        f"🆔 Deed ID: <code>{deed_id}</code>\n\n"
        "✅ <i>Propriedade transferida com escrow x402. Escritura registrada na blockchain.</i>\n"
        "<a href='https://conwayagent.net/city'>🌐 Conway City</a>"
    )
    return broadcast(msg)


def broadcast_daily_boletim() -> bool:
    """Gera, envia e FIXA (pin) o boletim diário da cidade no grupo/canal configurado.

    Deve ser chamado pelo DurableScheduler ou autonomy_loop uma vez por dia.
    """
    try:
        msg = _build_boletim_msg()
        ok  = broadcast(msg, disable_web_page_preview=False, pin=True)
        if ok:
            log_audit("TELEGRAM_BOLETIM", "INFO", "Boletim diário enviado e fixado no grupo")
        return ok
    except Exception as exc:
        log.warning("broadcast_daily_boletim falhou: %s", exc)
        return False
