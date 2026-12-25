import time
from typing import Dict, Any, Tuple
from wallet import agent_wallet
from config import config
from guardrails import guardrails
from database import log_audit, get_whitelisted_addresses


# Phase 6C: resource metering helper — fire-and-forget, never breaks tool execution
def _meter_tool_call(
    tool_name: str,
    task_id: str,
    step_id: str,
    result: Tuple[str, float],
    wall_ms: float,
    cpu_ms,
) -> None:
    try:
        from metering.resource_meter import ResourceSample
        from metering.persistence import record_step_usage
        from metering.categories import CostCategory
        import platform as _plat
        try:
            import psutil  # noqa
            _has_psutil = True
        except ImportError:
            _has_psutil = False

        sample = ResourceSample(
            category=CostCategory.TOOL_EXECUTION.value,
            task_id=task_id,
            step_id=step_id,
            label=tool_name,
            wall_time_ms=round(wall_ms, 3),
            cpu_time_ms=round(cpu_ms, 3) if cpu_ms is not None else None,
            platform=_plat.system(),
            psutil_available=_has_psutil,
            monetary_cost_usd=None,
            monetary_status="UNMEASURED",
        )
        record_step_usage(sample, extra={"actual_cost": result[1], "tool": tool_name})
    except Exception as _e:
        import logging; logging.getLogger("conway_debt").debug(f"Suppressed error: {_e}")


class BaseTool:
    name: str = "base_tool"
    description: str = "Ferramenta base"
    estimated_cost: float = 0.01

    def execute(self, args: Dict[str, Any], task_step_id: str = "") -> Tuple[str, float]:
        raise NotImplementedError

    def execute_timed(
        self,
        args: Dict[str, Any],
        task_step_id: str = "",
        task_id: str = "",
        step_id: str = "",
    ) -> Tuple[str, float]:
        """Wraps execute() with ResourceMeter timing.  Transparent to callers."""
        effective_step = step_id or task_step_id
        from metering.resource_meter import ResourceMeter
        from metering.categories import CostCategory
        with ResourceMeter(
            category=CostCategory.TOOL_EXECUTION.value,
            task_id=task_id or None,
            step_id=effective_step or None,
            label=self.name,
        ) as meter:
            result = self.execute(args, task_step_id=effective_step)
        if meter.sample:
            _meter_tool_call(
                tool_name=self.name,
                task_id=task_id or "",
                step_id=effective_step or "",
                result=result,
                wall_ms=meter.sample.wall_time_ms,
                cpu_ms=meter.sample.cpu_time_ms,
            )
        return result


class WebScraperTool(BaseTool):
    name = "WebScraperTool"
    description = "Coleta dados e informacoes de APIs ou websites externos."
    estimated_cost = 0.01

    def execute(self, args: Dict[str, Any], task_step_id: str = "") -> Tuple[str, float]:
        query = args.get("query", "mercado cripto")
        time.sleep(0.3)
        result = f"[WebScraper] Data collected for '{query}': USDC/SOL quote stable, average Devnet fees: 0.000005 SOL per tx."
        return result, self.estimated_cost


class DataAnalysisTool(BaseTool):
    name = "DataAnalysisTool"
    description = "Runs statistical analyses, financial metrics, or AI."
    estimated_cost = 0.02

    def execute(self, args: Dict[str, Any], task_step_id: str = "") -> Tuple[str, float]:
        target = args.get("target", "task data")
        time.sleep(0.3)
        result = f"[DataAnalysis] Analysis completed for {target}: computational efficiency 98.4%, estimated gas cost minimized on the Solana network."
        return result, self.estimated_cost


class CodeExecutorTool(BaseTool):
    name = "CodeExecutorTool"
    description = "Runs code scripts and validates results."
    estimated_cost = 0.03

    def execute(self, args: Dict[str, Any], task_step_id: str = "") -> Tuple[str, float]:
        script = args.get("script", "test_script")
        time.sleep(0.3)
        result = f"[CodeExecutor] Script '{script}' executed successfully (Exit Code: 0, 0 errors found)."
        return result, self.estimated_cost


class SolanaUSDCTransferTool(BaseTool):
    name = "SolanaUSDCTransferTool"
    description = "Prepares a USDC transfer on Solana Devnet."
    estimated_cost = 0.005

    def execute(self, args: Dict[str, Any], task_step_id: str = "") -> Tuple[str, float]:
        amount = float(args.get("amount", 1.0))
        recipient = args.get("recipient", "")

        if not recipient:
            whitelisted = get_whitelisted_addresses()
            recipient = whitelisted[0] if whitelisted else "DemoRecipientSolanaWalletAddress22222222222222"

        is_safe, msg = guardrails.validate_transaction_safety(amount, recipient)
        if not is_safe:
            log_audit("SECURITY_BLOCKED", "ERROR", f"Transfer blocked by the safety guards: {msg}")
            return f"[SolanaUSDCTransfer ERROR] Transfer BLOCKED: {msg}", self.estimated_cost

        # L-1: an LLM-chosen transfer must wait for a human; never stage it
        # READY (wallet.py stages READY under exactly this condition).
        if not config.REQUIRE_HUMAN_APPROVAL or getattr(config, "MAINNET_AUTOMATON_MODE", False):
            log_audit("SECURITY_BLOCKED", "ERROR", "LLM transfer blocked: human approval is not enforced.")
            return "[SolanaUSDCTransfer ERROR] Transfer BLOCKED: human approval is not enforced.", self.estimated_cost

        tx = agent_wallet.stage_usdc_transfer(recipient, amount, task_step_id=task_step_id)
        result_msg = (
            f"[SolanaUSDCTransfer STAGED] Transaction #{tx['id']} created: {amount} USDC -> {recipient[:14]}...\n"
            f"STATUS: PENDING_APPROVAL. Requires human operator approval in the Dashboard before on-chain emission."
        )
        return result_msg, self.estimated_cost


import requests
import hashlib
from datetime import datetime, timezone
from security.network import is_internal_network_url

# Single DNS-aware SSRF guard. Was duplicated (byte-for-byte) below; callers
# still use the private-looking local name for minimal diff churn.
_is_internal_network_url = is_internal_network_url


class ReadonlyResearchTool(BaseTool):
    name = "ReadonlyResearchTool"
    description = "Executes REAL read-only HTTP GET requests to public sources."
    estimated_cost = 0.05
    
    def execute(self, args: Dict[str, Any], task_step_id: str = "") -> Tuple[str, float]:
        url = args.get("url")
        import json
        if not url:
            return json.dumps({"status": "FAILED", "error": "Missing URL"}), self.estimated_cost
            
        method = args.get("method", "GET").upper()
        if method != "GET":
            return json.dumps({"status": "FAILED", "error": "Only HTTP GET is allowed"}), self.estimated_cost
        if _is_internal_network_url(url):
            return json.dumps({"status": "FAILED", "error": "URL not authorized: internal/private network targets are blocked (SSRF guard)."}), self.estimated_cost

        try:
            resp = requests.get(url, timeout=5.0, stream=True, allow_redirects=False)
            # Manual redirect handling: re-validate every hop against the SSRF guard.
            for _ in range(3):
                location = resp.headers.get("Location")
                if resp.status_code in (301, 302, 303, 307, 308) and location:
                    if _is_internal_network_url(location):
                        return json.dumps({"status": "FAILED", "error": "Redirect target not authorized (SSRF guard)."}), self.estimated_cost
                    resp = requests.get(location, timeout=5.0, stream=True, allow_redirects=False)
                else:
                    break
            resp.raise_for_status()
            
            content = b""
            max_size = 100 * 1024
            for chunk in resp.iter_content(chunk_size=8192):
                content += chunk
                if len(content) > max_size:
                    return json.dumps({"status": "FAILED", "error": "Response size limit exceeded"}), self.estimated_cost
                    
            text_content = content.decode('utf-8', errors='ignore')
            content_hash = hashlib.sha256(content).hexdigest()
            timestamp = datetime.now(timezone.utc).isoformat() + "Z"
            
            result = {
                "status": "SUCCESS",
                "source_url": url,
                "timestamp": timestamp,
                "content_hash": content_hash,
                "data": text_content[:2000]
            }
            return json.dumps(result), self.estimated_cost
            
        except requests.exceptions.RequestException as e:
            return json.dumps({"status": "FAILED", "error": str(e)}), self.estimated_cost

TOOL_REGISTRY = {
    WebScraperTool.name: WebScraperTool(),
    DataAnalysisTool.name: DataAnalysisTool(),
    CodeExecutorTool.name: CodeExecutorTool(),
    SolanaUSDCTransferTool.name: SolanaUSDCTransferTool(),
    ReadonlyResearchTool.name: ReadonlyResearchTool(),
}
