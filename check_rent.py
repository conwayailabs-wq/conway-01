import os
from dotenv import load_dotenv

load_dotenv('.secrets/.env')

keys = ['RENTAL_ENFORCE', 'RENTAL_DAILY_USDC', 'RENTAL_GRACE_DAYS', 'RENTAL_START_TS']
print('=== .ENV RENTAL SETTINGS ===')
for k in keys:
    print(f'{k}: {os.getenv(k, "Not Set")}')

try:
    from agent_core.rental import get_rental_status
    from config import config

    print('\n=== LIVE RENTAL STATUS ===')
    print(f'Config RENTAL_ENFORCE: {config.RENTAL_ENFORCE}')
    print(f'Config RENTAL_DAILY_USDC: {config.RENTAL_DAILY_USDC}')

    status = get_rental_status()
    print('\nRental Verdict:')
    for k, v in status.items():
        print(f'  {k}: {v}')
except Exception as e:
    print(f'Error getting status: {e}')
