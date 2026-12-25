"""
Configuration Validator — Conway Autonomous Agent

Valida TODAS as interdependências de configuração e falha rápido no boot
se detectar configuração inválida, insegura ou inconsistente.

Audit: P1 fix 2026-09-21 (Issue #1 da auditoria sênior)
"""
import os
import re
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass
from enum import Enum


class Severity(Enum):
    """Severidade de um erro de configuração."""
    BLOCKER = "BLOCKER"     # Boot deve falhar
    ERROR = "ERROR"         # Configuração inválida mas não-fatal
    WARNING = "WARNING"     # Configuração subótima mas funcional
    INFO = "INFO"           # Informativo


@dataclass
class ValidationIssue:
    """Um issue de validação de configuração."""
    severity: Severity
    key: str
    message: str
    suggestion: Optional[str] = None

    def __str__(self) -> str:
        s = f"[{self.severity.value}] {self.key}: {self.message}"
        if self.suggestion:
            s += f"\n  → {self.suggestion}"
        return s


class ConfigValidator:
    """
    Validador de configuração fail-fast.

    Uso:
        from config_validator import ConfigValidator
        from config import config

        validator = ConfigValidator(config)
        issues = validator.validate_all()

        blockers = [i for i in issues if i.severity == Severity.BLOCKER]
        if blockers:
            for issue in blockers:
                print(issue)
            raise SystemExit(f"{len(blockers)} blocker(s) prevent boot")
    """

    def __init__(self, config):
        self.config = config
        self.issues: List[ValidationIssue] = []

    def add_issue(
        self,
        severity: Severity,
        key: str,
        message: str,
        suggestion: Optional[str] = None
    ) -> None:
        """Adiciona um issue à lista."""
        self.issues.append(ValidationIssue(severity, key, message, suggestion))

    def validate_all(self) -> List[ValidationIssue]:
        """Executa todas as validações e retorna issues encontrados."""
        self.issues.clear()

        # Core validations
        self._validate_network_config()
        self._validate_mainnet_gate()
        self._validate_remote_signer()
        self._validate_multisig()
        self._validate_spend_caps()
        self._validate_autonomy_config()
        self._validate_trading_config()
        self._validate_secrets()
        self._validate_creator_payout()
        self._validate_survival_config()
        self._validate_llm_config()
        self._validate_receive_only()

        return self.issues

    def _is_receive_only(self) -> bool:
        """True quando configurado especificamente em modo receive-only no Mainnet."""
        return (
            bool(getattr(self.config, "MAINNET_RECEIVE_ONLY", False))
            and not bool(getattr(self.config, "MAINNET_AUTOMATON_MODE", False))
            and getattr(self.config, "FINANCE_BACKEND", "") != "solana_adapter"
            and not bool(getattr(self.config, "ALLOW_ONCHAIN_BROADCAST", False))
        )

    def _validate_receive_only(self) -> None:
        """Valida requisitos específicos do modo receive-only no Mainnet."""
        if not bool(getattr(self.config, "MAINNET_RECEIVE_ONLY", False)):
            return

        if bool(getattr(self.config, "WORK_FULFILLMENT_ENABLED", False)):
            model = getattr(self.config, "WORK_FULFILLMENT_MODEL", "") or ""
            if not model.strip():
                self.add_issue(
                    Severity.BLOCKER,
                    "WORK_FULFILLMENT_MODEL",
                    "WORK_FULFILLMENT_MODEL must be explicitly set when work fulfillment is enabled in receive-only mode",
                    "Set WORK_FULFILLMENT_MODEL (e.g. qwen3:8b)"
                )

    def _validate_network_config(self) -> None:
        """Valida configuração de rede e RPC."""
        network = self.config.NETWORK
        rpc_url = self.config.SOLANA_RPC_URL

        # Network deve ser devnet ou mainnet
        if network not in ["solana-devnet", "solana-mainnet"]:
            self.add_issue(
                Severity.BLOCKER,
                "NETWORK",
                f"Invalid network: {network}",
                "Set NETWORK=solana-devnet or solana-mainnet"
            )

        # RPC deve corresponder ao network
        is_mainnet_rpc = "mainnet" in rpc_url.lower()
        is_mainnet_net = network == "solana-mainnet"

        if is_mainnet_rpc != is_mainnet_net:
            self.add_issue(
                Severity.BLOCKER,
                "SOLANA_RPC_URL",
                f"RPC URL mismatch: network={network} but RPC={'mainnet' if is_mainnet_rpc else 'devnet'}",
                "Ensure SOLANA_RPC_URL matches NETWORK"
            )

        # SIMULATION_MODE should be true on devnet, false on mainnet autonomous
        if not is_mainnet_net and not self.config.SIMULATION_MODE:
            self.add_issue(
                Severity.WARNING,
                "SIMULATION_MODE",
                "SIMULATION_MODE=false on devnet (real money risk)",
                "Set SIMULATION_MODE=true for safe devnet testing"
            )

    def _validate_mainnet_gate(self) -> None:
        """Valida gates de mainnet."""
        if not self.config.IS_MAINNET:
            return  # Mainnet gates só aplicam em mainnet

        # MAINNET_EXPLICITLY_APPROVED obrigatório
        if not self.config.MAINNET_EXPLICITLY_APPROVED:
            self.add_issue(
                Severity.BLOCKER,
                "MAINNET_EXPLICITLY_APPROVED",
                "Mainnet operation requires explicit approval",
                "Set MAINNET_EXPLICITLY_APPROVED=true after security review"
            )

        # MAINNET_AUTOMATON_MODE se autonomia está ligada
        if self.config.AUTONOMY_ENABLED and not self.config.MAINNET_AUTOMATON_MODE:
            self.add_issue(
                Severity.BLOCKER,
                "MAINNET_AUTOMATON_MODE",
                "Mainnet autonomy requires MAINNET_AUTOMATON_MODE=true",
                "Set MAINNET_AUTOMATON_MODE=true or disable autonomy"
            )

    def _validate_remote_signer(self) -> None:
        """Valida configuração de remote signer."""
        if not self.config.IS_MAINNET:
            return  # Signer remoto só é obrigatório em mainnet

        signer_pubkey = (getattr(self.config, "MAINNET_SIGNER_PUBKEY", "") or "").strip()

        # Pubkey obrigatória (mesmo em receive-only, pois é a carteira que recebe fundos)
        if not signer_pubkey:
            self.add_issue(
                Severity.BLOCKER,
                "MAINNET_SIGNER_PUBKEY",
                "Signer public key is required for mainnet",
                "Set MAINNET_SIGNER_PUBKEY to the signer's public key"
            )

        if self._is_receive_only():
            return  # Em receive-only, nenhuma transação é assinada: URL e token não são necessários

        signer_url = (getattr(self.config, "MAINNET_SIGNER_URL", "") or "").strip()
        signer_token = (getattr(self.config, "MAINNET_SIGNER_TOKEN", "") or "").strip()

        # URL obrigatória
        if not signer_url:
            self.add_issue(
                Severity.BLOCKER,
                "MAINNET_SIGNER_URL",
                "Remote signer URL is required for mainnet",
                "Set MAINNET_SIGNER_URL to your HSM/KMS endpoint"
            )
        elif not signer_url.startswith("https://"):
            # Loopback HTTP is explicitly permitted when operator sets both flags
            allow_http = (getattr(self.config, "MAINNET_SIGNER_ALLOW_HTTP", False)
                          or str(os.getenv("MAINNET_SIGNER_ALLOW_HTTP", "")).lower() == "true")
            explicit_loopback = (getattr(self.config, "MAINNET_SIGNER_EXPLICIT_LOOPBACK", False)
                                 or str(os.getenv("MAINNET_SIGNER_EXPLICIT_LOOPBACK", "")).lower() == "true")
            is_loopback = any(h in signer_url for h in ("127.0.0.1", "localhost", "::1"))
            if not (allow_http and explicit_loopback and is_loopback):
                self.add_issue(
                    Severity.BLOCKER,
                    "MAINNET_SIGNER_URL",
                    f"Signer URL must use HTTPS: {signer_url}",
                    "Change to https:// endpoint or set MAINNET_SIGNER_ALLOW_HTTP=true + MAINNET_SIGNER_EXPLICIT_LOOPBACK=true for loopback"
                )

        # Token obrigatório
        if not signer_token:
            self.add_issue(
                Severity.ERROR,
                "MAINNET_SIGNER_TOKEN",
                "Signer auth token is empty (signer will reject requests)",
                "Set MAINNET_SIGNER_TOKEN to authenticate with remote signer"
            )

    def _validate_multisig(self) -> None:
        """Valida configuração de multisig."""
        if not self.config.IS_MAINNET:
            return  # Multisig só é obrigatório em mainnet

        if self._is_receive_only():
            return  # Em receive-only, spending não é possível: multisig dispensado

        required = getattr(self.config, "MT_MULTISIG_REQUIRED", 1)
        pubkeys = (getattr(self.config, "MT_OPERATOR_PUBKEYS", "") or "").strip()
        ops_list = [o.strip() for o in pubkeys.split(",") if o.strip()]

        # Multisig obrigatório em mainnet
        automaton = bool(getattr(self.config, "MAINNET_AUTOMATON_MODE", False))
        if required < 1 or required > max(len(ops_list), 1):
            self.add_issue(
                Severity.BLOCKER,
                "MT_MULTISIG_REQUIRED",
                f"Invalid multisig requirement: {required} (have {len(ops_list)} operators)",
                "Set 1 <= MT_MULTISIG_REQUIRED <= number of operators"
            )
        elif required < 2 and not automaton:
            self.add_issue(
                Severity.BLOCKER,
                "MT_MULTISIG_REQUIRED",
                f"Multisig requires at least 2 operators, got {required}",
                "Set MT_MULTISIG_REQUIRED=2 (or higher)"
            )

        # Pubkeys obrigatórias
        if not pubkeys:
            self.add_issue(
                Severity.BLOCKER,
                "MT_OPERATOR_PUBKEYS",
                "Operator public keys are empty",
                "Set MT_OPERATOR_PUBKEYS to comma-separated Ed25519 pubkeys"
            )
        else:
            # Conta pubkeys
            keys_list = [k.strip() for k in pubkeys.split(",") if k.strip()]
            if len(keys_list) < required:
                self.add_issue(
                    Severity.BLOCKER,
                    "MT_OPERATOR_PUBKEYS",
                    f"Need {required} operators, got {len(keys_list)}",
                    f"Add {required - len(keys_list)} more operator pubkeys"
                )

    def _validate_spend_caps(self) -> None:
        """Valida caps de gastos."""
        per_tx = self.config.PER_TX_LIMIT_USD
        hourly = self.config.HOURLY_LIMIT_USD
        daily = self.config.DAILY_LIMIT_USD
        monthly = self.config.MONTHLY_LIMIT_USD

        # Caps devem ser positivos
        for name, value in [
            ("PER_TX_LIMIT_USD", per_tx),
            ("HOURLY_LIMIT_USD", hourly),
            ("DAILY_LIMIT_USD", daily),
            ("MONTHLY_LIMIT_USD", monthly),
        ]:
            if value <= 0:
                self.add_issue(
                    Severity.ERROR,
                    name,
                    f"Spend cap must be positive, got {value}",
                    f"Set {name} > 0"
                )

        # Hierarquia de caps deve fazer sentido
        if per_tx > hourly:
            self.add_issue(
                Severity.WARNING,
                "PER_TX_LIMIT_USD",
                f"Per-tx cap ({per_tx}) exceeds hourly cap ({hourly})",
                "Usually per-tx <= hourly"
            )

        if hourly > daily:
            self.add_issue(
                Severity.WARNING,
                "HOURLY_LIMIT_USD",
                f"Hourly cap ({hourly}) exceeds daily cap ({daily})",
                "Usually hourly <= daily"
            )

        if daily > monthly:
            self.add_issue(
                Severity.WARNING,
                "DAILY_LIMIT_USD",
                f"Daily cap ({daily}) exceeds monthly cap ({monthly})",
                "Usually daily * 30 <= monthly"
            )

    def _validate_autonomy_config(self) -> None:
        """Valida configuração de autonomia."""
        if not self.config.AUTONOMY_ENABLED:
            return  # Autonomia desligada, nada a validar

        # Mainnet + autonomia requer MAINNET_AUTOMATON_MODE
        if self.config.IS_MAINNET and not self.config.MAINNET_AUTOMATON_MODE:
            self.add_issue(
                Severity.BLOCKER,
                "MAINNET_AUTOMATON_MODE",
                "Mainnet autonomy blocked without MAINNET_AUTOMATON_MODE=true",
                "Enable MAINNET_AUTOMATON_MODE or disable autonomy"
            )

        # Intervalo de autonomia deve ser razoável
        interval = self.config.AUTONOMY_INTERVAL_SECONDS
        if interval < 10:
            self.add_issue(
                Severity.WARNING,
                "AUTONOMY_INTERVAL_SECONDS",
                f"Very short autonomy interval: {interval}s (may spam)",
                "Consider interval >= 30s"
            )
        elif interval > 600:
            self.add_issue(
                Severity.INFO,
                "AUTONOMY_INTERVAL_SECONDS",
                f"Long autonomy interval: {interval}s (low responsiveness)",
                None
            )

    def _validate_trading_config(self) -> None:
        """Valida configuração de trading."""
        if not self.config.TRADING_ENGINE_ENABLED:
            return

        max_propose = self.config.TRADING_MAX_PROPOSE_SOL
        min_propose = self.config.TRADING_MIN_PROPOSE_SOL

        # Max deve ser >= min
        if max_propose < min_propose:
            self.add_issue(
                Severity.ERROR,
                "TRADING_MAX_PROPOSE_SOL",
                f"Max propose ({max_propose}) < min propose ({min_propose})",
                "Set TRADING_MAX_PROPOSE_SOL >= TRADING_MIN_PROPOSE_SOL"
            )

        # Warn se speculative buys estão ligadas
        if self.config.TRADING_SPECULATIVE_BUYS_ENABLED:
            self.add_issue(
                Severity.WARNING,
                "TRADING_SPECULATIVE_BUYS_ENABLED",
                "Speculative buys are enabled (casino risk)",
                "Set TRADING_SPECULATIVE_BUYS_ENABLED=false for conservative mode"
            )

        # Auto-execute em mainnet deve ser explícito
        if self.config.IS_MAINNET and self.config.TRADING_AUTO_EXECUTE:
            self.add_issue(
                Severity.WARNING,
                "TRADING_AUTO_EXECUTE",
                "Auto-execute trades on mainnet (high risk)",
                "Ensure spend caps and verdicts are configured correctly"
            )

    def _validate_secrets(self) -> None:
        """Valida gestão de secrets."""
        operator_token = (self.config.OPERATOR_TOKEN or "").strip()

        # Operator token não deve ser default em produção
        if operator_token in ["", "local-dev-operator"]:
            severity = Severity.BLOCKER if self.config.IS_MAINNET else Severity.WARNING
            self.add_issue(
                severity,
                "OPERATOR_TOKEN",
                "Operator token is default/empty",
                "Set OPERATOR_TOKEN to a strong random value"
            )

        # Project LLM policy: no hosted-LLM API key is part of the runtime
        # (Ollama is the only real provider; see llm/local_llm_gate.py).

    def _validate_creator_payout(self) -> None:
        """Valida configuração de payout do criador."""
        payout_wallet = (self.config.CREATOR_PAYOUT_WALLET or "").strip()

        # Validar formato base58 (44 chars, base58 alphabet)
        if payout_wallet:
            if len(payout_wallet) < 32 or len(payout_wallet) > 44:
                self.add_issue(
                    Severity.ERROR,
                    "CREATOR_PAYOUT_WALLET",
                    f"Invalid wallet address length: {len(payout_wallet)}",
                    "Solana addresses are typically 32-44 chars"
                )
            elif not re.match(r'^[1-9A-HJ-NP-Za-km-z]+$', payout_wallet):
                self.add_issue(
                    Severity.ERROR,
                    "CREATOR_PAYOUT_WALLET",
                    "Invalid base58 characters in wallet address",
                    "Use valid Solana base58 address"
                )

        # Se profit remit está ligado, wallet é obrigatório
        if self.config.PROFIT_AUTO_REMIT_ENABLED and not payout_wallet:
            self.add_issue(
                Severity.ERROR,
                "CREATOR_PAYOUT_WALLET",
                "Profit remit enabled but payout wallet is empty",
                "Set CREATOR_PAYOUT_WALLET or disable PROFIT_AUTO_REMIT_ENABLED"
            )

    def _validate_survival_config(self) -> None:
        """Valida configuração de survival (rental)."""
        if not self.config.RENTAL_ENFORCE:
            return

        daily_usdc = self.config.RENTAL_DAILY_USDC
        grace_days = self.config.RENTAL_GRACE_DAYS

        # Daily rent deve ser positivo
        if daily_usdc <= 0:
            self.add_issue(
                Severity.ERROR,
                "RENTAL_DAILY_USDC",
                f"Daily rent must be positive, got {daily_usdc}",
                "Set RENTAL_DAILY_USDC > 0"
            )

        # Grace days não pode ser negativo
        if grace_days < 0:
            self.add_issue(
                Severity.ERROR,
                "RENTAL_GRACE_DAYS",
                f"Grace days cannot be negative, got {grace_days}",
                "Set RENTAL_GRACE_DAYS >= 0"
            )

        # Warn se grace é zero (morte imediata)
        if grace_days == 0:
            self.add_issue(
                Severity.WARNING,
                "RENTAL_GRACE_DAYS",
                "Grace days is 0 (agent dies same day rent unpaid)",
                "Consider RENTAL_GRACE_DAYS >= 1 for buffer"
            )

    def _validate_llm_config(self) -> None:
        """Valida configuração de LLM."""
        provider = self.config.LLM_PROVIDER

        from llm.local_llm_gate import ALLOWED_PROVIDERS, local_llm_base_url

        # Project LLM policy: only mock (no LLM) and ollama (local) exist.
        valid_providers = list(ALLOWED_PROVIDERS)
        if provider not in valid_providers:
            self.add_issue(
                Severity.ERROR,
                "LLM_PROVIDER",
                f"Unsupported LLM provider: {provider}",
                f"Use one of: {', '.join(valid_providers)} (Ollama is the only real LLM)"
            )

        # Ollama requires an explicit loopback base URL AND an explicit model.
        if provider == "ollama":
            if not local_llm_base_url():
                self.add_issue(
                    Severity.ERROR,
                    "OLLAMA_BASE_URL",
                    "Ollama provider requires an explicit loopback OLLAMA_BASE_URL",
                    "Set OLLAMA_BASE_URL to the local Ollama server (loopback only)"
                )
            if not (os.getenv("OLLAMA_MODEL") or "").strip():
                self.add_issue(
                    Severity.ERROR,
                    "OLLAMA_MODEL",
                    "Ollama provider requires an explicit OLLAMA_MODEL (no default model)",
                    "Set OLLAMA_MODEL to the model chosen for the project"
                )

    def get_summary(self) -> Dict[str, Any]:
        """Retorna sumário da validação."""
        by_severity = {s: [] for s in Severity}
        for issue in self.issues:
            by_severity[issue.severity].append(issue)

        return {
            "total": len(self.issues),
            "blockers": len(by_severity[Severity.BLOCKER]),
            "errors": len(by_severity[Severity.ERROR]),
            "warnings": len(by_severity[Severity.WARNING]),
            "info": len(by_severity[Severity.INFO]),
            "issues": self.issues,
        }

    def print_report(self) -> None:
        """Imprime relatório de validação no console."""
        summary = self.get_summary()

        print("\n" + "="*70)
        print("  CONFIGURATION VALIDATION REPORT")
        print("="*70)
        print(f"Total issues: {summary['total']}")
        print(f"  🔴 Blockers: {summary['blockers']}")
        print(f"  ⚠️  Errors: {summary['errors']}")
        print(f"  ⚠️  Warnings: {summary['warnings']}")
        print(f"  ℹ️  Info: {summary['info']}")
        print("="*70)

        if summary['blockers'] > 0:
            print("\n🔴 BLOCKER ISSUES (boot will fail):")
            for issue in self.issues:
                if issue.severity == Severity.BLOCKER:
                    print(f"\n{issue}")

        if summary['errors'] > 0:
            print("\n⚠️  ERROR ISSUES:")
            for issue in self.issues:
                if issue.severity == Severity.ERROR:
                    print(f"\n{issue}")

        if summary['warnings'] > 0:
            print("\n⚠️  WARNING ISSUES:")
            for issue in self.issues:
                if issue.severity == Severity.WARNING:
                    print(f"\n{issue}")

        print("\n" + "="*70)

        if summary['blockers'] > 0:
            print(f"❌ VALIDATION FAILED: {summary['blockers']} blocker(s) prevent boot")
            print("Fix all blockers before starting the agent.")
        elif summary['errors'] > 0:
            print(f"⚠️  VALIDATION PASSED WITH ERRORS: {summary['errors']} error(s)")
            print("Agent can start but configuration should be reviewed.")
        elif summary['warnings'] > 0:
            print(f"✅ VALIDATION PASSED: {summary['warnings']} warning(s)")
            print("Configuration is valid but can be improved.")
        else:
            print("✅ VALIDATION PASSED: No issues found")

        print("="*70 + "\n")


def validate_config_or_exit(config) -> None:
    """
    Valida configuração e termina o processo se houver blockers.

    Use no boot do agente:
        from config_validator import validate_config_or_exit
        from config import config

        validate_config_or_exit(config)
    """
    validator = ConfigValidator(config)
    issues = validator.validate_all()

    validator.print_report()

    blockers = [i for i in issues if i.severity == Severity.BLOCKER]
    if blockers:
        raise SystemExit(f"Configuration validation failed with {len(blockers)} blocker(s)")


if __name__ == "__main__":
    # Standalone validation
    try:
        from config import config
        validate_config_or_exit(config)
    except SystemExit as e:
        print(f"\n{e}")
        exit(1)
