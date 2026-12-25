"""Shared hermetic harness for fix-2 tests (no network, temp DB)."""
import sys

sys.path.insert(0, ".")

CONWAY = "5wyVHQcToNiSZsDVzDViZWQ8gRQng6TGTJ2U3NKSpump"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
JUNK_EMPTY = "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN"
DEAD_MINT = "6VZvVr5reQXXHLyUcz7gu8m3LMHRYVfKkgz7X1BcWP1Z"
LIVE_MINT = "BSZR7tCG2KefQNVzcJbcmdiLoqmsf5hdhwoL6W8tuEbZ"
UNWRITTEN = "9fje9ssawCNhXbNEnrG54khNk64xhigTB1LtYrZumEdh"


def _acct(pubkey, mint, amount, decimals=6):
    return {
        "pubkey": pubkey,
        "account": {"data": {"parsed": {"info": {
            "mint": mint,
            "tokenAmount": {"amount": str(amount), "decimals": decimals,
                            "uiAmountString": str(amount)},
        }}}},
    }


def _b58(nbytes: int) -> str:
    """Deterministic valid base58 string (no network, no keypair)."""
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    return "".join(alphabet[i % len(alphabet)] for i in range(nbytes))


def _wallet_accounts():
    # Junk/position accounts need REAL 32-byte pubkeys (solders checks
    # decoded size, not char length). Keypair() is deterministic enough
    # for fixtures and always valid.
    from solders.keypair import Keypair as _K

    def _ok() -> str:
        return str(_K().pubkey())

    return [
        _acct("acc_conway", CONWAY, 0),
        _acct("acc_usdc", USDC, 111679),
        _acct("acc_usdt", USDT, 120677),
        # Junk/position accounts need REAL 32-byte pubkeys (solders checks
        # decoded size, not char length). Deterministic per seed.
        _acct(_ok(), JUNK_EMPTY, 0),
        _acct(_ok(), DEAD_MINT, 45362344),
        _acct(_ok(), LIVE_MINT, 204),
        _acct(_ok(), UNWRITTEN, 2201),
    ]


class _FakeKM:
    def __init__(self):
        self.sign_calls = 0

    def get_public_key(self):
        # Real 32-byte pubkey so _execute_sweep_plan can build instructions.
        from solders.pubkey import Pubkey as _P

        return str(_P.from_bytes(bytes(range(32))))

    def sign_transaction(self, tx_bytes):
        self.sign_calls += 1
        return tx_bytes


class _FakeAdapter:
    def __init__(self, real=True):
        from finance.base import FinanceBackendKind

        self.kind = (FinanceBackendKind.SOLANA_ADAPTER if real
                     else FinanceBackendKind.MOCK_LEDGER)
        self.is_real_money = real
        self.key_manager = _FakeKM()


def hermetic(monkeypatch, tmp_path, real=True):
    import database as dbmod
    import skills.memecoins.incinerator as inc
    from config import config

    monkeypatch.setenv("CONWAY_DB_PATH", str(tmp_path / "fix2.db"))
    dbmod.init_db()
    import economic_core.trading_engine as eng
    eng._ensure_table()
    monkeypatch.setattr(config, "INCINERATOR_ENABLED", True)
    monkeypatch.setattr(config, "INCINERATOR_INTERVAL_SECONDS", 60.0)
    monkeypatch.setattr(config, "INCINERATOR_MAX_ACCOUNTS_PER_SWEEP", 5)
    monkeypatch.setattr(config, "INCINERATOR_MAX_SOL_FEE_PER_SWEEP", 0.001)
    fake = _FakeAdapter(real=real)
    monkeypatch.setattr(inc, "get_token_accounts",
                        lambda w: _wallet_accounts())
    import finance as fin
    monkeypatch.setattr(fin, "get_finance_adapter", lambda: fake)
    monkeypatch.setattr(inc, "_latest_blockhash", lambda: "B" * 44)
    return inc, dbmod, eng, fake
