import os
from dotenv import load_dotenv
import config

load_dotenv()
print('--- CURRENT LOADED CONFIG ---')
print(f"TRADING_MAX_PROPOSE_USDC: {getattr(config, 'TRADING_MAX_PROPOSE_USDC', 'Not set in config, defaults to code (0.25)')}")
print(f"TRADING_MIN_PROPOSE_USDC: {getattr(config, 'TRADING_MIN_PROPOSE_USDC', 'Not set in config, defaults to code (0.05)')}")
print(f"TRADING_DAY_TO_EARN_MAX_USDC: {getattr(config, 'TRADING_DAY_TO_EARN_MAX_USDC', 'Not set')}")
print(f"TREASURY_OWNER_WALLET: {os.environ.get('TREASURY_OWNER_WALLET')}")
print(f"CREATOR_PAYOUT_WALLET: {os.environ.get('CREATOR_PAYOUT_WALLET')}")
