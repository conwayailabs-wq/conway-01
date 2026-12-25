import os
import requests

def get_accounts():
    RPC_URL = 'https://api.mainnet-beta.solana.com'
    payload = {
        'jsonrpc': '2.0',
        'id': 1,
        'method': 'getTokenAccountsByOwner',
        'params': [
            'AwYdAgUomGjhTMLqBWbjePuAbMcMgj4adZYaP6xHNaUc',
            {'programId': 'TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA'},
            {'encoding': 'jsonParsed'}
        ]
    }
    try:
        resp = requests.post(RPC_URL, json=payload, timeout=5)
        data = resp.json()
        accounts = data.get('value', [])
        print(f'Token accounts found: {len(accounts)}')
        rent = len(accounts) * 0.00203928
        print(f'Potencial de rent retido: ~{rent:.4f} SOL')
        for acc in accounts:
            info = acc['account']['data']['parsed']['info']
            print(f"- {info['mint']}: {info['tokenAmount']['uiAmount']}")
    except Exception as e:
        print('Error:', e)

get_accounts()
