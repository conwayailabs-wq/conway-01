"""finance/spend_valuation.py — the value of a spend, in one common unit.

Spend caps and the multisig threshold are expressed in USD. Before this module
the wallet compared the RAW amount of a transaction against them: a SOL_TRANSFER
of 9 SOL counted as "$9", and the hourly/daily windows added SOL and USDC
amounts together. Every check that decides whether money may leave now goes
through ``value_spend`` instead:

* amounts become integer base units (lamports, USDC 6-decimal units); more
  precision than the asset has, non-finite, non-positive or > u64 => refused;
* USDC is worth its face value ONLY for the canonical mint of the configured
  network (6 decimals); any other mint/decimals => refused, never "USDC";
* SOL is valued with a fresh Jupiter quote (economic_core.sol_price
  .get_sol_spend_quote); no valid quote => refused, never a default price;
* USD values are integer micro-dollars, rounded UP (a spend is never
  understated).

Read-only: no signing, no broadcast, no DB writes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Optional

LAMPORTS_PER_SOL = 10**9
SOL_DECIMALS = 9
USDC_DECIMALS = 6
USD_MICROS = 10**6
U64_MAX = 2**64 - 1

#: Canonical USDC mint per network: face value is granted to nothing else.
CANONICAL_USDC_MINTS = {
    "mainnet": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "devnet": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
}

SOL_TX_TYPES = frozenset({"SOL_TRANSFER"})
#: Labels the `transactions.token` column uses for USDC rows (legacy "USDC-MOCK").
USDC_TOKEN_LABELS = frozenset({"", "USDC", "USDC-MOCK"})


class ValuationError(ValueError):
    """The spend cannot be valued safely: the caller must block it."""


@dataclass(frozen=True)
class SpendValue:
    asset: str               # "SOL" | "USDC"
    mint: Optional[str]      # USDC mint; None for native SOL
    base_units: int          # lamports or USDC base units
    decimals: int
    usd_micros: int          # value in 1e-6 USD, rounded up
    price_source: str        # "usdc_face" | quote source
    priced_at: Optional[float]

    @property
    def usd(self) -> float:
        return self.usd_micros / USD_MICROS


def usd_to_micros(usd: Any) -> int:
    """A USD limit as integer micro-dollars (rounded DOWN: a cap is never raised)."""
    d = _decimal(usd, "limit")
    if d < 0:
        raise ValuationError("negative USD limit")
    return int((d * USD_MICROS).to_integral_value(rounding="ROUND_FLOOR"))


def _decimal(amount: Any, what: str = "amount") -> Decimal:
    if isinstance(amount, bool) or not isinstance(amount, (int, float, Decimal, str)):
        raise ValuationError(f"{what} is not a number")
    if isinstance(amount, float) and not math.isfinite(amount):
        raise ValuationError(f"{what} is not finite")
    try:
        d = Decimal(str(amount)) if isinstance(amount, float) else Decimal(amount)
    except (InvalidOperation, ValueError) as exc:
        raise ValuationError(f"{what} is malformed") from exc
    if not d.is_finite():
        raise ValuationError(f"{what} is not finite")
    return d


def to_base_units(amount: Any, decimals: int) -> int:
    """Exact integer base units of a positive native amount (strict)."""
    if isinstance(decimals, bool) or not isinstance(decimals, int) or not (0 <= decimals <= 18):
        raise ValuationError("invalid decimals")
    d = _decimal(amount)
    if d <= 0:
        raise ValuationError("amount must be positive")
    scaled = d.scaleb(decimals)
    if scaled != scaled.to_integral_value():
        raise ValuationError(f"amount has more than {decimals} decimals")
    units = int(scaled)
    if units > U64_MAX:
        raise ValuationError("amount too large")
    return units


def ceil_base_units(amount: Any, decimals: int) -> int:
    """Base units of an amount already recorded (window sums): rounded UP, never
    refused for float noise, but still finite, non-negative and bounded."""
    d = _decimal(amount)
    if d < 0:
        raise ValuationError("recorded amount is negative")
    units = int(d.scaleb(decimals).to_integral_value(rounding=ROUND_CEILING))
    if units > U64_MAX:
        raise ValuationError("recorded amount too large")
    return units


def expected_usdc_mint() -> str:
    """The configured USDC mint, accepted only if canonical for its network."""
    from config import config

    network = "mainnet" if config.IS_MAINNET else "devnet"
    mint = str(getattr(config, "USDC_MINT", "") or "")
    if mint != CANONICAL_USDC_MINTS[network]:
        raise ValuationError(f"configured USDC mint is not the canonical {network} USDC mint")
    return mint


def asset_of(tx_type: str, token: Optional[str] = None, mint: Optional[str] = None) -> str:
    """"SOL" or "USDC" for a transaction row; inconsistent rows are refused."""
    t = (tx_type or "").upper()
    label = (token or "").upper()
    if t in SOL_TX_TYPES:
        if label not in ("", "SOL") or mint:
            raise ValuationError("SOL transfer row carries a token/mint")
        return "SOL"
    if label == "SOL":
        raise ValuationError(f"{t or 'transaction'} labelled SOL is not a SOL transfer")
    if label not in USDC_TOKEN_LABELS:
        raise ValuationError(f"unsupported token {token!r}")
    return "USDC"


def _quote_provider() -> Optional[Mapping[str, Any]]:
    from economic_core.sol_price import get_sol_spend_quote

    return get_sol_spend_quote()


def _usd_micros_for_lamports(lamports: int, quote: Optional[Mapping[str, Any]]) -> int:
    from economic_core.sol_price import validate_spend_quote

    q = validate_spend_quote(dict(quote) if quote else None)
    if q is None:
        raise ValuationError("no fresh SOL/USD quote: SOL spend cannot be valued")
    price = _decimal(q["price"], "quote price")
    if price <= 0:
        raise ValuationError("quote price must be positive")
    return int((Decimal(lamports) * price * USD_MICROS / LAMPORTS_PER_SOL)
               .to_integral_value(rounding=ROUND_CEILING))


def value_spend(tx_type: str, amount: Any, *, token: Optional[str] = None,
                mint: Optional[str] = None, decimals: Optional[int] = None,
                quote: Optional[Mapping[str, Any]] = None,
                quote_provider: Optional[Callable[[], Optional[Mapping[str, Any]]]] = None) -> SpendValue:
    """Value ONE new spend. Raises ValuationError whenever it cannot be proven."""
    asset = asset_of(tx_type, token, mint)
    if asset == "USDC":
        expected = expected_usdc_mint()
        if mint and mint != expected:
            raise ValuationError("USDC transfer mint is not the expected USDC mint")
        if decimals is not None and decimals != USDC_DECIMALS:
            raise ValuationError("USDC decimals mismatch")
        units = to_base_units(amount, USDC_DECIMALS)
        return SpendValue("USDC", expected, units, USDC_DECIMALS, units, "usdc_face", None)
    if decimals is not None and decimals != SOL_DECIMALS:
        raise ValuationError("SOL decimals mismatch")
    lamports = to_base_units(amount, SOL_DECIMALS)
    q = quote if quote is not None else (quote_provider or _quote_provider)()
    usd = _usd_micros_for_lamports(lamports, q)
    return SpendValue("SOL", None, lamports, SOL_DECIMALS, usd, str(q["source"]), float(q["fetched_at"]))


def recorded_usd_micros(row: Mapping[str, Any],
                        quote_provider: Optional[Callable[[], Optional[Mapping[str, Any]]]] = None) -> int:
    """USD value of a transaction ALREADY counted in a spend window.

    Rows reserved by the wallet carry the value computed at reservation
    (`spend_usd_micros`). Older rows are valued now: USDC at face (rounded up),
    SOL with a fresh quote — none available => ValuationError (block)."""
    stored = row.get("spend_usd_micros")
    if stored is not None:
        if isinstance(stored, bool) or not isinstance(stored, int) or stored < 0:
            raise ValuationError("stored spend value is malformed")
        return stored
    amount = row.get("locked_amount")
    if amount is None:
        amount = row.get("amount")
    if amount is None:
        return 0
    token = row.get("token")
    if (token or "").upper() == "USDC-DEVNET":  # chain/devnet_tx rows: canonical devnet mint only
        from config import config
        if (row.get("mint") or getattr(config, "DEVNET_USDC_MINT", "")) != CANONICAL_USDC_MINTS["devnet"]:
            raise ValuationError("USDC-DEVNET row is not the canonical devnet USDC mint")
        token = "USDC"
    asset = asset_of(row.get("tx_type") or "", token, row.get("mint"))
    if asset == "USDC":
        return ceil_base_units(amount, USDC_DECIMALS)
    lamports = ceil_base_units(amount, SOL_DECIMALS)
    return _usd_micros_for_lamports(lamports, (quote_provider or _quote_provider)())


def value_sol(amount_sol: Any, *, quote: Optional[Mapping[str, Any]] = None,
              quote_provider: Optional[Callable[[], Optional[Mapping[str, Any]]]] = None) -> SpendValue:
    """Value a spend given in SOL (whole SOL, not lamports, not USD)."""
    return value_spend("SOL_TRANSFER", amount_sol, quote=quote, quote_provider=quote_provider)


def value_lamports(lamports: Any, *, quote: Optional[Mapping[str, Any]] = None,
                   quote_provider: Optional[Callable[[], Optional[Mapping[str, Any]]]] = None) -> SpendValue:
    """Value a spend given in lamports (integer, 1 SOL = 10**9 lamports)."""
    if isinstance(lamports, bool) or not isinstance(lamports, int):
        raise ValuationError("lamports must be an integer")
    return value_sol(Decimal(lamports) / LAMPORTS_PER_SOL, quote=quote, quote_provider=quote_provider)


def value_usdc(amount_usdc: Any, *, mint: Optional[str] = None) -> SpendValue:
    """Value a spend given in USDC (whole USDC, canonical mint of the network only)."""
    return value_spend("USDC_TRANSFER", amount_usdc, token="USDC", mint=mint)


__all__ = ["ValuationError", "SpendValue", "value_spend", "value_sol", "value_lamports", "value_usdc",
           "recorded_usd_micros", "usd_to_micros",
           "to_base_units", "ceil_base_units", "asset_of", "expected_usdc_mint",
           "CANONICAL_USDC_MINTS", "LAMPORTS_PER_SOL", "USD_MICROS", "U64_MAX"]
