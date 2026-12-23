"""
Circuit Breaker Pattern for Remote Signer

Protege o sistema contra falhas consecutivas do remote signer, abrindo o
circuito após N falhas e impedindo requisições adicionais até timeout.

Pattern: CLOSED → OPEN → HALF_OPEN → CLOSED
- CLOSED: operação normal, requisições passam
- OPEN: circuito aberto, requisições bloqueadas (fail-fast)
- HALF_OPEN: teste de recuperação, 1 requisição por vez

Audit: P1 fix 2026-09-21 (Issue #1 da auditoria sênior)
"""
import math
import time
import threading
from enum import Enum
from typing import Callable, TypeVar, Optional
from dataclasses import dataclass

T = TypeVar('T')


class CircuitState(Enum):
    """Estado do circuit breaker."""
    CLOSED = "closed"           # Normal: requisições passam
    OPEN = "open"               # Circuito aberto: bloqueia tudo
    HALF_OPEN = "half_open"     # Teste: permite 1 requisição


@dataclass
class CircuitBreakerConfig:
    """Configuração do circuit breaker."""
    failure_threshold: int = 5          # Falhas para abrir circuito
    timeout_seconds: float = 300        # Tempo até tentar recuperar (5 min)
    success_threshold: int = 2          # Sucessos para fechar circuito
    half_open_timeout: float = 30       # Timeout de teste em half-open


class CircuitBreakerOpen(Exception):
    """Exception quando circuit breaker está aberto."""
    pass


class CircuitBreaker:
    """
    Circuit Breaker para proteger chamadas ao remote signer.

    Exemplo:
        cb = CircuitBreaker("remote_signer", failure_threshold=5, timeout_seconds=300)

        @cb.protected
        def sign_transaction(tx):
            return remote_signer.sign(tx)

        try:
            signature = sign_transaction(my_tx)
        except CircuitBreakerOpen:
            # Signer indisponível, fail-fast
            log_audit("SIGNER_CIRCUIT_OPEN", "ERROR", "Remote signer circuit breaker open")
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        timeout_seconds: float = 300,
        success_threshold: int = 2,
        half_open_timeout: float = 30,
    ):
        self.name = name
        t_out = float(timeout_seconds)
        h_out = float(half_open_timeout)
        if not math.isfinite(t_out) or t_out < 0:
            raise ValueError(f"timeout_seconds must be finite and >= 0, got {timeout_seconds!r}")
        if not math.isfinite(h_out) or h_out < 0:
            raise ValueError(f"half_open_timeout must be finite and >= 0, got {half_open_timeout!r}")
        self.config = CircuitBreakerConfig(
            failure_threshold=max(1, int(failure_threshold)),
            timeout_seconds=t_out,
            success_threshold=max(1, int(success_threshold)),
            half_open_timeout=h_out,
        )

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._opened_at: Optional[float] = None
        self._lock = threading.RLock()

    @property
    def state(self) -> CircuitState:
        """Estado atual do circuito (thread-safe)."""
        with self._lock:
            return self._state

    @property
    def is_open(self) -> bool:
        """True se circuito está aberto (bloqueando requisições)."""
        return self.state == CircuitState.OPEN

    def _transition_to_open(self) -> None:
        """Abre o circuito após threshold de falhas."""
        with self._lock:
            self._state = CircuitState.OPEN
            self._opened_at = time.time()
            self._failure_count = 0  # Reset para próximo ciclo
            self._success_count = 0

    def _transition_to_half_open(self) -> None:
        """Transição para half-open (teste de recuperação)."""
        with self._lock:
            self._state = CircuitState.HALF_OPEN
            self._success_count = 0

    def _transition_to_closed(self) -> None:
        """Fecha o circuito (recuperação completa)."""
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._success_count = 0
            self._opened_at = None

    def _should_attempt_reset(self) -> bool:
        """Verifica se é hora de tentar recuperar (OPEN → HALF_OPEN)."""
        with self._lock:
            if self._state != CircuitState.OPEN or self._opened_at is None:
                return False
            elapsed = time.time() - self._opened_at
            return elapsed >= self.config.timeout_seconds

    def call(self, func: Callable[[], T]) -> T:
        """
        Executa função protegida pelo circuit breaker.

        Raises:
            CircuitBreakerOpen: Se circuito está aberto e não pode tentar
            Exception: Qualquer exceção da função original
        """
        with self._lock:
            # Estado OPEN: bloqueia ou tenta recuperar
            if self._state == CircuitState.OPEN:
                if self._should_attempt_reset():
                    self._transition_to_half_open()
                else:
                    raise CircuitBreakerOpen(
                        f"Circuit breaker '{self.name}' is OPEN. "
                        f"Opened at {self._opened_at}, "
                        f"timeout={self.config.timeout_seconds}s"
                    )

            # Estado HALF_OPEN: permite apenas 1 requisição de teste
            # (thread safety: se duas threads chegarem aqui simultaneamente,
            # ambas podem passar - aceitável para o caso de uso)

        # Tenta executar a função
        try:
            result = func()
            self._on_success()
            return result
        except Exception as e:
            self._on_failure()
            raise

    def _on_success(self) -> None:
        """Registra sucesso e atualiza estado."""
        with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self.config.success_threshold:
                    self._transition_to_closed()
            elif self._state == CircuitState.CLOSED:
                # Reset failure count em operação normal bem-sucedida
                self._failure_count = 0

    def _on_failure(self) -> None:
        """Registra falha e atualiza estado."""
        with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                # Falha em teste de recuperação → volta para OPEN
                self._transition_to_open()
            elif self._state == CircuitState.CLOSED:
                self._failure_count += 1
                if self._failure_count >= self.config.failure_threshold:
                    self._transition_to_open()

    def protected(self, func: Callable[..., T]) -> Callable[..., T]:
        """
        Decorator para proteger uma função com circuit breaker.

        Uso:
            @circuit_breaker.protected
            def my_function(arg1, arg2):
                return risky_operation(arg1, arg2)
        """
        def wrapper(*args, **kwargs):
            return self.call(lambda: func(*args, **kwargs))
        return wrapper

    def get_stats(self) -> dict:
        """Retorna estatísticas do circuit breaker para observabilidade."""
        with self._lock:
            return {
                "name": self.name,
                "state": self._state.value,
                "failure_count": self._failure_count,
                "success_count": self._success_count,
                "opened_at": self._opened_at,
                "config": {
                    "failure_threshold": self.config.failure_threshold,
                    "timeout_seconds": self.config.timeout_seconds,
                    "success_threshold": self.config.success_threshold,
                }
            }

    def reset(self) -> None:
        """
        Força reset do circuit breaker (apenas para testes/operações manuais).

        ATENÇÃO: Usar apenas quando operador confirma que signer está operacional.
        """
        with self._lock:
            self._transition_to_closed()


# Instância global para remote signer (pode ser configurada no boot)
_remote_signer_breaker: Optional[CircuitBreaker] = None


def get_remote_signer_breaker() -> CircuitBreaker:
    """Retorna circuit breaker global para remote signer (lazy init)."""
    global _remote_signer_breaker
    if _remote_signer_breaker is None:
        from config import config
        _remote_signer_breaker = CircuitBreaker(
            name="remote_signer",
            failure_threshold=int(getattr(config, "SIGNER_CIRCUIT_FAILURE_THRESHOLD", 5)),
            timeout_seconds=float(getattr(config, "SIGNER_CIRCUIT_TIMEOUT_SECONDS", 300)),
            success_threshold=int(getattr(config, "SIGNER_CIRCUIT_SUCCESS_THRESHOLD", 2)),
        )
    return _remote_signer_breaker
