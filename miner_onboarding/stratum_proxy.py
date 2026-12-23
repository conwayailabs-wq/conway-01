"""
miner_onboarding/stratum_proxy.py
=================================
Async Stratum TCP Proxy for Monero / RandomX mining (XMRig compatible).
Intercepts stratum JSON-RPC calls, maps machines by miner_id, accounts for
accepted shares with difficulty weighting, and dynamically switches payout
destination between Conway Agent Treasury and the machine's private wallet upon quittance.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Dict, Optional, Tuple

from miner_onboarding.onboarding_service import OnboardingService, CONWAY_AGENT_MONERO_WALLET
from miner_onboarding.models import STATE_PAGANDO, STATE_MINERACAO_LIVRE, DEFAULT_DB_PATH

logger = logging.getLogger("StratumProxy")

UPSTREAM_P2POOL_HOST = "127.0.0.1"
UPSTREAM_P2POOL_PORT = 3333  # Standard local P2Pool Stratum port
LOCAL_PROXY_LISTEN_PORT = 3334  # Dedicated listening port for Conway Onboarding Stratum Proxy
MAX_STRATUM_LINE_BYTES = 16384  # 16 KB hard cap per Stratum JSON-RPC line
STRATUM_PROXY_ENABLED = False
STRATUM_PROXY_DISABLED_REASON = (
    "Stratum onboarding proxy (:3334) is disabled until real upstream P2Pool RandomX PoW verification is integrated."
)


class StratumClientSession:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, service: OnboardingService):
        self.reader = reader
        self.writer = writer
        self.service = service
        self.miner_id: Optional[str] = None
        self.current_upstream_wallet: Optional[str] = None
        self.peer_ip = writer.get_extra_info("peername")[0] if writer.get_extra_info("peername") else "unknown"

    async def handle(self) -> None:
        try:
            while not self.reader.at_eof():
                try:
                    line = await self.reader.readline()
                except (asyncio.LimitOverrunError, ValueError):
                    logger.warning("Stratum line exceeded %d bytes from peer %s; closing session", MAX_STRATUM_LINE_BYTES, self.peer_ip)
                    err_resp = {"id": None, "jsonrpc": "2.0", "error": {"code": -32600, "message": "Message exceeds maximum line length"}}
                    self.writer.write((json.dumps(err_resp) + "\n").encode())
                    await self.writer.drain()
                    break
                if not line:
                    break
                if len(line) > MAX_STRATUM_LINE_BYTES:
                    logger.warning("Stratum line exceeded %d bytes (%d) from peer %s; dropping message", MAX_STRATUM_LINE_BYTES, len(line), self.peer_ip)
                    err_resp = {"id": None, "jsonrpc": "2.0", "error": {"code": -32600, "message": "Message exceeds maximum line length"}}
                    self.writer.write((json.dumps(err_resp) + "\n").encode())
                    await self.writer.drain()
                    continue
                try:
                    payload = json.loads(line.decode("utf-8"))
                except Exception:
                    continue
                if not isinstance(payload, dict):
                    continue

                method = payload.get("method")
                msg_id = payload.get("id")

                if method == "login":
                    resp = await self._handle_login(payload)
                    self.writer.write((json.dumps(resp) + "\n").encode())
                    await self.writer.drain()

                elif method == "submit":
                    resp = await self._handle_submit(payload)
                    self.writer.write((json.dumps(resp) + "\n").encode())
                    await self.writer.drain()

                elif method == "keepalived":
                    self.writer.write((json.dumps({"id": msg_id, "jsonrpc": "2.0", "result": {"status": "KEEPALIVE"}}) + "\n").encode())
                    await self.writer.drain()
        except Exception as e:
            logger.warning(f"Erro na conexão stratum do peer {self.peer_ip}: {e}")
        finally:
            self.writer.close()
            await self.writer.wait_closed()

    async def _handle_login(self, payload: Dict) -> Dict:
        params = payload.get("params", {})
        login_user = params.get("login", "")
        msg_id = payload.get("id")

        self.miner_id = login_user.strip()

        # Check machine status in DB
        try:
            status_data = self.service.get_miner_public_status(self.miner_id)
            current_status = status_data["status"]
        except Exception:
            # Unauthorized or unregistered
            return {
                "id": msg_id,
                "jsonrpc": "2.0",
                "error": {"code": -1, "message": f"Minerador '{self.miner_id}' nao registrado ou nao autorizado. Execute onboarding via /api/miner/register"}
            }

        if current_status not in (STATE_PAGANDO, STATE_MINERACAO_LIVRE):
            return {
                "id": msg_id,
                "jsonrpc": "2.0",
                "error": {"code": -1, "message": f"Status '{current_status}' invalido para mineracao. Bateria de testes pendente ou aprovacao necessaria."}
            }

        # Fail-closed (C-02): do not issue static jobs until upstream P2Pool RandomX verification exists.
        logger.warning("Stratum login rejected (proxy disabled pending P2Pool upstream integration) for miner %s", self.miner_id)
        return {
            "id": msg_id,
            "jsonrpc": "2.0",
            "error": {"code": -32001, "message": STRATUM_PROXY_DISABLED_REASON},
        }

    async def _handle_submit(self, payload: Dict) -> Dict:
        msg_id = payload.get("id")
        logger.warning(
            "Stratum share submit rejected (proxy disabled pending P2Pool PoW verification) from peer %s miner=%s",
            self.peer_ip,
            self.miner_id,
        )
        return {
            "id": msg_id,
            "jsonrpc": "2.0",
            "error": {"code": -32001, "message": STRATUM_PROXY_DISABLED_REASON},
        }


async def start_stratum_proxy_server(host: str = "0.0.0.0", port: int = LOCAL_PROXY_LISTEN_PORT, db_path: str = DEFAULT_DB_PATH):
    logger.error("Refusing to bind Stratum Onboarding Proxy on %s:%s — %s", host, port, STRATUM_PROXY_DISABLED_REASON)
    raise RuntimeError(STRATUM_PROXY_DISABLED_REASON)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )
    logger.error(STRATUM_PROXY_DISABLED_REASON)
    raise SystemExit(1)

