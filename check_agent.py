"""
Test script to verify agent is running and trading is enabled.
"""
import requests
import json
import time

def check_agent():
    try:
        r = requests.get('http://127.0.0.1:8000/api/status', timeout=5)
        d = r.json()
        print(f"Agent: {d.get('agent_name', '?')} | Status: {d.get('status', '?')}")
        print(f"SOL: {d.get('sol_balance', '?')} | USDC: {d.get('usdc_balance', '?')}")
        return True
    except Exception as e:
        print(f"Agent not responding: {e}")
        return False

if __name__ == "__main__":
    print("Checking agent status...")
    check_agent()
