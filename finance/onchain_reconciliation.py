"""Block 1 — money integrity: reconcile DB records against REAL Solana transactions.

Pure functions only: no network, no signing, no broadcast, no DB writes. The
caller (scripts/reconcile_onchain.py) fetches transactions with READ-ONLY RPC
and decides what to persist (append-only audit trail).

Principles (enforced here and by tests/test_money_integrity.py):
  * the blockchain is the source of truth for on-chain movements;
  * a DB status (EXECUTED / COMPLETED / LAUNCHED ...) is NEVER proof;
  * a signature that cannot be found is UNKNOWN, never success;
  * trading volume is not revenue, a quote is not profit, an executed trade
    is not profit, a withdrawal is PROFIT only up to PROVEN realized profit;
  * amounts are integers in the token's native units (lamports / raw token
    units with the mint's real decimals); missing data => UNKNOWN (None),
    never an invented number.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

SOL = "SOL"
WSOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
QUOTES = (SOL, USDC_MINT)
LAMPORTS_PER_SOL = 1_000_000_000

SYSTEM_PROGRAM = "11111111111111111111111111111111"
SPL_TOKEN = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"  # secret-scan: allow (public SPL program id)
TOKEN_2022 = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"  # secret-scan: allow (public Token-2022 program id)
ATA_PROGRAM = "ATokenGPvbdGVxr1b2hvZbsiqW5xWH25efTNsLJA8knL"
COMPUTE_BUDGET = "ComputeBudget111111111111111111111111111111"
MEMO_PROGRAMS = frozenset({"MemoSq4gqABAXKb96qnH8TysNcWxMyWCqXgDLGmfcHr", "Memo1UhkJRfHyvLMcVucJwxXeuD728EqVDDwQDxFMNo"})
TRANSFER_ONLY_PROGRAMS = frozenset({SYSTEM_PROGRAM, SPL_TOKEN, TOKEN_2022, ATA_PROGRAM, COMPUTE_BUDGET}) | MEMO_PROGRAMS

_SIG_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{86,88}$")

# ── Record classification categories (exactly one per record) ──
CONFIRMED_ONCHAIN = "CONFIRMED_ONCHAIN"
FAILED_ONCHAIN = "FAILED_ONCHAIN"
UNKNOWN_ONCHAIN = "UNKNOWN_ONCHAIN"
DB_ONLY = "DB_ONLY"
NON_FINANCIAL = "NON_FINANCIAL"
CANCELLED = "CANCELLED"
RECORD_CATEGORIES = (CONFIRMED_ONCHAIN, FAILED_ONCHAIN, UNKNOWN_ONCHAIN, DB_ONLY, NON_FINANCIAL, CANCELLED)

#: DB statuses that CLAIM a movement happened (never accepted as proof).
CLAIMS_EXECUTION = frozenset({"EXECUTED", "COMPLETED", "SOLD", "LAUNCHED", "CONFIRMED", "FINALIZED", "PAID"})
#: DB statuses where a signed tx may have been sent but the outcome is open.
IN_FLIGHT = frozenset({"SUBMITTED", "BROADCAST", "SENT"})
CANCELLED_STATUSES = frozenset({"REJECTED", "CANCELLED", "CANCELED", "EXPIRED"})


def is_signature(value: Any) -> bool:
    """True only for a syntactically valid base58 Solana signature."""
    return isinstance(value, str) and bool(_SIG_RE.match(value))


# ── Transaction view (decoded from getTransaction jsonParsed) ────────────────


@dataclass(frozen=True)
class TxView:
    signature: str
    slot: Optional[int]
    block_time: Optional[int]
    ok: bool
    fee_lamports: int
    fee_payer_is_wallet: bool
    wallet_signed: bool
    programs: Tuple[str, ...]
    wallet_lamport_delta: int                    # raw lamport change of the wallet account
    rent_delta_lamports: int                     # lamports moved into(+)/out of(-) wallet-owned token accounts (excl. wrapped SOL)
    token_deltas: Mapping[str, int] = field(default_factory=dict)   # mint -> raw units (owner == wallet), excl. WSOL
    wsol_delta: int = 0                          # wrapped-SOL raw delta owned by the wallet
    decimals: Mapping[str, int] = field(default_factory=dict)
    counterparty_gains: Mapping[str, Tuple[str, ...]] = field(default_factory=dict)  # mint -> owners whose balance rose

    def economic_flow(self) -> Dict[str, int]:
        """Wallet value change per asset EXCLUDING the network fee and the
        (recoverable) token-account rent: what the operation itself moved."""
        sol = self.wallet_lamport_delta + self.rent_delta_lamports + self.wsol_delta
        if self.fee_payer_is_wallet:
            sol += self.fee_lamports
        out = {m: v for m, v in self.token_deltas.items() if v}
        if sol:
            out[SOL] = sol
        return out

    def network_fee_paid(self) -> int:
        return self.fee_lamports if self.fee_payer_is_wallet else 0


def _key(k: Any) -> str:
    return k["pubkey"] if isinstance(k, dict) else str(k)


def view_from_rpc(signature: str, tx: Mapping[str, Any], wallet: str) -> Optional[TxView]:
    """Decode a getTransaction(jsonParsed) result. None if unusable (=> UNKNOWN)."""
    if not isinstance(tx, Mapping) or not tx.get("transaction") or not isinstance(tx.get("meta"), Mapping):
        return None
    meta, msg = tx["meta"], tx["transaction"]["message"]
    keys = [_key(k) for k in msg.get("accountKeys", [])]
    signers = {k["pubkey"] for k in msg.get("accountKeys", []) if isinstance(k, dict) and k.get("signer")}
    pre_b, post_b = meta.get("preBalances") or [], meta.get("postBalances") or []
    if len(pre_b) != len(keys) or len(post_b) != len(keys):
        return None
    programs: Set[str] = set()
    for ix in msg.get("instructions", []):
        if ix.get("programId"):
            programs.add(ix["programId"])
    for inner in meta.get("innerInstructions") or []:
        for ix in inner.get("instructions", []):
            if ix.get("programId"):
                programs.add(ix["programId"])

    wallet_delta = 0
    if wallet in keys:
        i = keys.index(wallet)
        wallet_delta = int(post_b[i]) - int(pre_b[i])

    def bal(side: str) -> Dict[int, Tuple[str, str, int, int]]:
        out = {}
        for b in meta.get(side) or []:
            amt = b.get("uiTokenAmount") or {}
            out[int(b["accountIndex"])] = (b.get("mint"), b.get("owner"), int(amt.get("amount") or 0), int(amt.get("decimals") or 0))
        return out

    pre_t, post_t = bal("preTokenBalances"), bal("postTokenBalances")
    token: Dict[str, int] = {}
    decimals: Dict[str, int] = {}
    gains: Dict[str, Set[str]] = {}
    rent = 0
    wsol = 0
    for idx in set(pre_t) | set(post_t):
        mint, owner, pre_amt, dec = pre_t.get(idx, (None, None, 0, 0))
        mint2, owner2, post_amt, dec2 = post_t.get(idx, (None, None, 0, 0))
        mint = mint or mint2
        owner = owner2 or owner
        decimals[mint] = dec2 if idx in post_t else dec
        d = post_amt - pre_amt
        if owner == wallet:
            if mint == WSOL_MINT:
                wsol += d
            else:
                token[mint] = token.get(mint, 0) + d
            if idx < len(keys):
                lam = int(post_b[idx]) - int(pre_b[idx])
                rent += lam - (d if mint == WSOL_MINT else 0)
        elif d > 0 and owner:
            gains.setdefault(mint, set()).add(owner)
    return TxView(
        signature=signature, slot=tx.get("slot"), block_time=tx.get("blockTime"),
        ok=meta.get("err") is None, fee_lamports=int(meta.get("fee") or 0),
        fee_payer_is_wallet=bool(keys) and keys[0] == wallet, wallet_signed=wallet in signers,
        programs=tuple(sorted(programs)), wallet_lamport_delta=wallet_delta, rent_delta_lamports=rent,
        token_deltas={m: v for m, v in token.items() if v}, wsol_delta=wsol, decimals=decimals,
        counterparty_gains={m: tuple(sorted(o)) for m, o in gains.items()},
    )


# ── Flow classification of one on-chain transaction ──────────────────────────

FLOW_FAILED = "FAILED"
FLOW_CAPITAL_IN = "CAPITAL_IN"            # value received from outside, wallet did not sign
FLOW_THIRD_PARTY = "THIRD_PARTY"          # touches the wallet, wallet did not sign, no value change
FLOW_FEE_ONLY = "NETWORK_FEE_ONLY"        # e.g. memo anchors: only the network fee moved
FLOW_SWAP = "SWAP"                        # value out in one asset, in in another
FLOW_TRANSFER_OUT = "TRANSFER_OUT"        # plain outgoing transfer (withdrawal / payment)
FLOW_TRANSFER_IN_SIGNED = "TRANSFER_IN_SIGNED"
FLOW_OTHER = "OTHER"


def classify_flow(v: TxView) -> str:
    if not v.ok:
        return FLOW_FAILED
    flow = v.economic_flow()
    pos = {a for a, x in flow.items() if x > 0}
    neg = {a for a, x in flow.items() if x < 0}
    if not v.wallet_signed:
        if pos and not neg:
            return FLOW_CAPITAL_IN
        return FLOW_THIRD_PARTY if not flow else FLOW_OTHER
    if not flow:
        return FLOW_FEE_ONLY
    if pos and neg:
        return FLOW_SWAP
    if neg and not pos and set(v.programs) <= TRANSFER_ONLY_PROGRAMS:
        return FLOW_TRANSFER_OUT
    if pos and not neg:
        return FLOW_TRANSFER_IN_SIGNED
    return FLOW_OTHER


# ── DB record classification ─────────────────────────────────────────────────


@dataclass(frozen=True)
class RecordVerdict:
    category: str
    mismatch: Optional[str] = None   # reason when DB and chain disagree


#: Placeholders written by mock/demo/staging code: NOT a reference to any chain.
MOCK_REF_PREFIXES = ("mock_", "demo_", "0x_pending", "devnet_sim", "q_tx_", "sim_")


def is_mock_reference(ref: Any) -> bool:
    return isinstance(ref, str) and ref.startswith(MOCK_REF_PREFIXES)


def classify_record(db_status: str, signature: Optional[str], chain: Mapping[str, TxView],
                    ) -> RecordVerdict:
    """Exactly one category per DB record. The DB status is only used to say
    what the DB CLAIMS; the category comes from the chain.

    `signature` may be any stored reference: a real signature is checked on
    chain; a mock/demo placeholder counts as NO reference; any other partial
    reference (e.g. a Jito bundle id) cannot be resolved => UNKNOWN."""
    st = (db_status or "").upper()
    if signature and not is_signature(signature) and not is_mock_reference(signature) and (
            st in CLAIMS_EXECUTION or st in IN_FLIGHT):
        return RecordVerdict(UNKNOWN_ONCHAIN, f"partial reference {str(signature)[:24]!r} cannot be verified")
    if signature and is_signature(signature):
        v = chain.get(signature)
        if v is None:
            return RecordVerdict(UNKNOWN_ONCHAIN, "signature not found on-chain" if st in CLAIMS_EXECUTION else None)
        if v.ok:
            mm = None
            if st in CANCELLED_STATUSES or st == "FAILED":
                mm = f"DB says {st} but the transaction CONFIRMED on-chain"
            return RecordVerdict(CONFIRMED_ONCHAIN, mm)
        mm = f"DB says {st} but the transaction FAILED on-chain" if st in CLAIMS_EXECUTION else None
        return RecordVerdict(FAILED_ONCHAIN, mm)
    if st in IN_FLIGHT:
        return RecordVerdict(UNKNOWN_ONCHAIN, "in-flight record without a usable signature")
    if st in CLAIMS_EXECUTION:
        return RecordVerdict(DB_ONLY, f"DB says {st} but there is no on-chain signature")
    if st in CANCELLED_STATUSES:
        return RecordVerdict(CANCELLED)
    return RecordVerdict(NON_FINANCIAL)


# ── Canonical money lifecycle (one vocabulary for every financial record) ────

INTENT, PREPARED, SIGNED, BROADCAST = "INTENT", "PREPARED", "SIGNED", "BROADCAST"
CONFIRMED, FAILED, UNKNOWN, REPLAY_PREVENTED = "CONFIRMED", "FAILED", "UNKNOWN", "REPLAY_PREVENTED"
LIFECYCLE = (INTENT, PREPARED, SIGNED, BROADCAST, CONFIRMED, FAILED, UNKNOWN, REPLAY_PREVENTED)


def lifecycle_state(db_status: str, status_onchain: Optional[str] = None,
                    category: Optional[str] = None) -> str:
    """Map any record to the canonical lifecycle. The on-chain category, when
    known, always wins over the DB status; without it the DB status can only
    express INTENT/PREPARED/SIGNED/BROADCAST/UNKNOWN — never CONFIRMED."""
    if category == CONFIRMED_ONCHAIN:
        return CONFIRMED
    if category == FAILED_ONCHAIN:
        return FAILED
    if category == UNKNOWN_ONCHAIN:
        return UNKNOWN
    if category == DB_ONLY:
        return FAILED            # proven: no on-chain effect for an execution claim
    if category in (CANCELLED, NON_FINANCIAL):
        return INTENT if (db_status or "").upper() in ("PENDING_APPROVAL", "READY") else FAILED
    st, oc = (db_status or "").upper(), (status_onchain or "").upper()
    if st == "REPLAY_PREVENTED":
        return REPLAY_PREVENTED
    if st in ("PENDING_APPROVAL", "READY", "PENDING", "PROPOSED"):
        return INTENT
    if st == "SUBMITTED" and oc in ("", "PREPARED"):
        return PREPARED
    if st == "SIGNED" or oc == "SIGNED":
        return SIGNED
    if st in ("EXECUTED", "BROADCAST") or oc in ("SUBMITTED", "BROADCAST"):
        return BROADCAST         # accepted by an RPC: NOT proof of confirmation
    if st in ("FAILED", "REJECTED", "CANCELLED", "QUARANTINED", "DEAD_TOKEN_WRITEOFF"):
        return FAILED
    return UNKNOWN               # COMPLETED/CONFIRMED/LAUNCHED/... without chain evidence


def find_duplicate_references(records: Iterable[Tuple[str, str, Optional[str]]]) -> Dict[str, List[str]]:
    """records: (table, record_id, signature). A signature claimed by more
    than one execution record is a duplicate (double counting risk)."""
    by_sig: Dict[str, List[str]] = {}
    for table, rid, sig in records:
        if sig and is_signature(sig):
            by_sig.setdefault(sig, []).append(f"{table}:{rid}")
    return {s: refs for s, refs in by_sig.items() if len(refs) > 1}


def amount_mismatch(db_amount: Optional[float], onchain_raw: Optional[int], decimals: Optional[int],
                    tolerance_raw: int = 0) -> Optional[str]:
    """Compare a DB human amount with the on-chain raw amount (absolute)."""
    if db_amount is None or onchain_raw is None or decimals is None:
        return None
    if isinstance(db_amount, bool) or isinstance(decimals, bool) or int(decimals) < 0:
        return f"DB amount {db_amount!r} or decimals {decimals!r} is invalid"
    try:
        db_val = float(db_amount)
    except (TypeError, ValueError):
        return f"DB amount {db_amount!r} is not numeric"
    if not math.isfinite(db_val):
        return f"DB amount {db_amount!r} is non-finite"
    db_raw = int(round(abs(db_val) * (10 ** int(decimals))))
    if abs(db_raw - abs(int(onchain_raw))) > tolerance_raw:
        return f"DB amount {db_amount} != on-chain {abs(int(onchain_raw)) / 10 ** int(decimals)}"
    return None


# ── Trading P&L (average cost per mint, per quote asset) ─────────────────────


@dataclass
class _Position:
    qty: int = 0
    cost: Dict[str, int] = field(default_factory=dict)   # quote asset -> raw units spent (cost basis)
    basis_unknown: bool = False


@dataclass
class TradeResult:
    signature: str
    mint: str
    side: str                                   # BUY | SELL
    qty_raw: int
    quote_asset: Optional[str]                  # SOL | USDC mint | None (mixed / unknown)
    quote_raw: Optional[int]                    # entry cost (BUY) or exit proceeds (SELL)
    realized_raw: Optional[int] = None          # SELL only; None = UNKNOWN
    fee_lamports: int = 0
    reason: str = ""


def _single_quote(flow: Mapping[str, int]) -> Tuple[List[str], Dict[str, int]]:
    quotes = {a: x for a, x in flow.items() if a in QUOTES}
    bases = [a for a in flow if a not in QUOTES]
    return bases, quotes


def compute_trading_pnl(trades: Sequence[TxView]) -> Dict[str, Any]:
    """Realized P&L per quote asset from swaps that exchange ONE token mint
    against ONE quote asset (SOL or USDC). Anything else is UNKNOWN.

    Unrealized P&L is never valued here (needs an external price): open
    positions are reported with quantity and cost basis only.
    """
    pos: Dict[str, _Position] = {}
    results: List[TradeResult] = []
    for v in sorted(trades, key=lambda t: (t.block_time or 0, t.slot or 0)):
        fee = v.network_fee_paid()
        if not v.ok:
            results.append(TradeResult(v.signature, "", "FAILED", 0, None, None, None, fee, "failed on-chain (fee only)"))
            continue
        flow = v.economic_flow()
        bases, quotes = _single_quote(flow)
        if len(bases) != 1 or len(quotes) != 1:
            results.append(TradeResult(v.signature, ",".join(bases), "UNKNOWN", 0, None, None, None, fee,
                                       "not a single token/single quote swap"))
            continue
        mint, q = bases[0], next(iter(quotes))
        dq, dt = quotes[q], flow[mint]
        p = pos.setdefault(mint, _Position())
        if dt > 0 and dq < 0:      # BUY
            p.qty += dt
            p.cost[q] = p.cost.get(q, 0) + (-dq)
            results.append(TradeResult(v.signature, mint, "BUY", dt, q, -dq, None, fee))
        elif dt < 0 and dq > 0:    # SELL
            sold = -dt
            if p.qty <= 0 or sold > p.qty or p.basis_unknown:
                p.basis_unknown = True
                p.qty = max(0, p.qty - sold)
                results.append(TradeResult(v.signature, mint, "SELL", sold, q, dq, None, fee,
                                           "cost basis unknown (sold more than tracked buys)"))
                continue
            alloc = {a: c * sold // p.qty for a, c in p.cost.items()}
            other = {a: c for a, c in alloc.items() if a != q and c}
            realized = None if other else dq - alloc.get(q, 0)
            for a, c in alloc.items():
                p.cost[a] -= c
            p.qty -= sold
            results.append(TradeResult(v.signature, mint, "SELL", sold, q, dq, realized, fee,
                                       "mixed quote assets: needs historical price" if other else ""))
        else:
            results.append(TradeResult(v.signature, mint, "UNKNOWN", 0, None, None, None, fee, "unexpected flow direction"))
    realized: Dict[str, int] = {}
    unknown_sells = 0
    for r in results:
        if r.side == "SELL":
            if r.realized_raw is None:
                unknown_sells += 1
            else:
                realized[r.quote_asset] = realized.get(r.quote_asset, 0) + r.realized_raw
    open_positions = {m: {"qty_raw": p.qty, "cost_basis_raw": {a: c for a, c in p.cost.items() if c},
                          "basis_unknown": p.basis_unknown}
                      for m, p in pos.items() if p.qty > 0}
    return {
        "trades": results,
        "realized_raw_by_quote": realized,           # proven realized P&L only
        "unknown_realized_sells": unknown_sells,     # sells whose P&L cannot be proven
        "open_positions": open_positions,            # unrealized: value UNKNOWN (price needed)
        "fees_lamports": sum(r.fee_lamports for r in results),
    }


# ── Withdrawals: profit only up to PROVEN profit ─────────────────────────────

PROFIT_WITHDRAWAL = "PROFIT_WITHDRAWAL"
CAPITAL_WITHDRAWAL = "CAPITAL_WITHDRAWAL"
UNKNOWN_WITHDRAWAL = "UNKNOWN_WITHDRAWAL"


def classify_withdrawals(withdrawals: Sequence[Tuple[str, int, int]],
                         proven_profit_events: Sequence[Tuple[int, int]],
                         unknown_profit_before: Sequence[int] = ()) -> List[Dict[str, Any]]:
    """withdrawals: (signature, block_time, raw_amount) in ONE asset.
    proven_profit_events: (block_time, raw_profit) in the SAME asset (confirmed
    revenue + proven realized trading P&L; losses negative).
    unknown_profit_before: block_times of events whose P&L is UNKNOWN.

    Each withdrawal is split into a PROFIT part (covered by cumulative proven
    profit not yet withdrawn) and the rest, which is CAPITAL when every earlier
    P&L is known, otherwise UNKNOWN (cannot prove either way)."""
    out = []
    withdrawn_profit = 0
    for sig, t, amt in sorted(withdrawals, key=lambda w: w[1]):
        proven = sum(p for ts, p in proven_profit_events if ts <= t)
        available = max(0, proven - withdrawn_profit)
        profit_part = min(amt, available)
        rest = amt - profit_part
        withdrawn_profit += profit_part
        rest_kind = UNKNOWN_WITHDRAWAL if any(u <= t for u in unknown_profit_before) else CAPITAL_WITHDRAWAL
        out.append({"signature": sig, "block_time": t, "amount_raw": amt,
                    PROFIT_WITHDRAWAL: profit_part, rest_kind: rest,
                    "classification": PROFIT_WITHDRAWAL if rest == 0 else (rest_kind if profit_part == 0 else "MIXED")})
    return out


# ── Balance check ────────────────────────────────────────────────────────────

BALANCE_MATCH = "BALANCE_MATCH"
BALANCE_MISMATCH = "BALANCE_MISMATCH"
BALANCE_UNKNOWN = "UNKNOWN"


def compare_balance(db_value: Optional[float], onchain_raw: Optional[int], decimals: int,
                    tolerance_raw: int = 1) -> str:
    """The on-chain value is authoritative; the DB value never replaces it."""
    if onchain_raw is None or db_value is None:
        return BALANCE_UNKNOWN
    if isinstance(decimals, bool) or int(decimals) < 0:
        return BALANCE_UNKNOWN
    if isinstance(db_value, bool):
        return BALANCE_MISMATCH
    try:
        db_num = float(db_value)
    except (TypeError, ValueError):
        return BALANCE_MISMATCH
    if not math.isfinite(db_num):
        return BALANCE_MISMATCH
    db_raw = int(round(db_num * (10 ** int(decimals))))
    return BALANCE_MATCH if abs(db_raw - int(onchain_raw)) <= tolerance_raw else BALANCE_MISMATCH


__all__ = [
    "TxView", "view_from_rpc", "classify_flow", "classify_record", "RecordVerdict", "is_signature",
    "find_duplicate_references", "amount_mismatch", "compute_trading_pnl", "classify_withdrawals",
    "compare_balance", "RECORD_CATEGORIES",
]
