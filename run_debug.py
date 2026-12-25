from config import config
from economic_core.trading_engine import propose_trade
# set config
config.TRADING_ENGINE_ENABLED = True
config.TRADING_MAX_PROPOSE_USDC = 0.5
config.TRADING_MIN_PROPOSE_USDC = 0.05
config.TRADING_BALANCE_CLAMP_FRACTION = 0.8
# fake finance adapter
class FakeAdapter:
    def __init__(self, usdc, raise_on_read=False):
        self._usdc = usdc
        self._raise = raise_on_read
        self.is_real_money = True
    def get_usdc_balance(self):
        if self._raise:
            raise RuntimeError('rpc down')
        return self._usdc
import finance
finance.get_finance_adapter = lambda: FakeAdapter(0.2909)
# fake memecoins tools
import skills.memecoins.tools as mct

def fake_price(m):
    return {"mint": m, "price_usd": 0.0012, "source": "jupiter"}

def fake_risk(m):
    return {"mint": m, "risk_score": 10, "verdict": "SAFE", "factors": {"holder_count":150}}

def fake_liq(m):
    return {"mint": m, "total_liquidity_usd":5000.0, "volume_24h":5000.0}

mct.fetch_token_price = fake_price
mct.analyze_token_risk = fake_risk
mct.analyze_liquidity = fake_liq

res2 = propose_trade('"INVALID_MINT"', 0.5, agent_id='conway-01')
print('result invalid mint:', res2)
# Use a valid mint from solders
from solders.keypair import Keypair
mint = str(Keypair().pubkey())
res3 = propose_trade(mint, 0.5, agent_id='conway-01')
print('result valid mint:', res3)
