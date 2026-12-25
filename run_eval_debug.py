import os
os.environ.setdefault("NETWORK", "solana-devnet")
from config import config
from economic_core.trading_engine import evaluate_candidates
# configure
config.TRADING_ENGINE_ENABLED = True
config.TRADING_MAX_PROPOSE_USDC = 0.25
# patches
import skills.memecoins.tools as mct

def fake_price(m):
    price_map = {}
    return {"mint": m, "price_usd": 0.001, "source": "jupiter"}

def fake_risk(m):
    # for debugging, vary risk by last char
    return {"mint": m, "risk_score": 10, "verdict": "SAFE", "factors": {"holder_count":150}}

def fake_liq(m):
    return {"mint": m, "total_liquidity_usd":1000.0, "volume_24h":1000.0}

mct.fetch_token_price = fake_price
mct.analyze_token_risk = fake_risk
mct.analyze_liquidity = fake_liq

from solders.keypair import Keypair
m1 = str(Keypair().pubkey())
m2 = str(Keypair().pubkey())
print('m1,m2', m1, m2)
res = evaluate_candidates([m2, m1], top=2, include_watchlist=False)
print('evaluate result:', res)
