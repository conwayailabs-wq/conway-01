"""CLI Runner & Dispatcher for Conway-01 Community Telegram Bot.

Usage:
  python scripts/run_community_bot.py --once
  python scripts/run_community_bot.py --daemon
  python scripts/run_community_bot.py --test-bulletin
"""

import sys
import os
import argparse
import logging

# Ensure project root is in sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_core.community_bot import (
    CommunityBotRunner,
    broadcast_community_message,
    format_community_daily_bulletin,
    format_community_burn_alert,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("run_community_bot")


def main():
    parser = argparse.ArgumentParser(description="Conway-01 Community Telegram Bot Runner")
    parser.add_argument("--once", action="store_true", help="Poll pending updates once and exit")
    parser.add_argument("--daemon", action="store_true", help="Run long-polling service continuously")
    parser.add_argument("--test-bulletin", action="store_true", help="Send a test bulletin broadcast")
    parser.add_argument("--test-burn", action="store_true", help="Send a test burn alert broadcast")

    args = parser.parse_args()

    if args.test_bulletin:
        print("[*] Despachando Boletim Diário de Teste para o canal da comunidade...")
        msg = format_community_daily_bulletin()
        ok = broadcast_community_message(msg, force=True)
        print(f"Resultado do envio: {'✅ Sucesso' if ok else '❌ Falha'}")
        return

    if args.test_burn:
        print("[*] Despachando Alerta de Queima de Teste para o canal da comunidade...")
        msg = format_community_burn_alert(
            burn_amount=25000.0,
            total_burned=35515177.55,
            tx_signature="4uE436QpE4eXo8V7g3L8829vN4aT5a3N7P7qW5y9G8gN",
            usd_val=12.50,
        )
        ok = broadcast_community_message(msg, force=True)
        print(f"Resultado do envio: {'✅ Sucesso' if ok else '❌ Falha'}")
        return

    runner = CommunityBotRunner()
    if not runner.bot_token:
        print("❌ Erro: TELEGRAM_BOT_TOKEN não configurado em .secrets/.env")
        sys.exit(1)

    if args.once:
        print("[*] Verificando mensagens pendentes na API do Telegram...")
        count = runner.poll_once(timeout_s=5)
        print(f"✅ Processadas {count} atualização(ões) pendente(s).")
        return

    if args.daemon:
        print("🤖 Iniciando Conway Community Bot Daemon (long-polling)... Pressione Ctrl+C para encerrar.")
        try:
            runner.run_loop(poll_interval=2.0)
        except KeyboardInterrupt:
            print("\n[*] Parando bot de forma limpa...")
            runner.stop()
            print("✅ Bot finalizado.")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
