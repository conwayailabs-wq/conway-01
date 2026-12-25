"""
scripts/setup_permanent_domain.py
=================================
Automated Permanent Domain Configuration for Conway-01 (conwayagent.net).

This script assists the operator in transitioning Conway-01 from an ephemeral
Quick Tunnel (*.trycloudflare.com) to the permanent institutional domain:
  - Canonical Domain: https://conwayagent.net
  - Purchase Reference: Invoice IN84620831 ($20.00 USDC)
  - Upstream Service: http://127.0.0.1:8788 (Conway Public Gateway)

Usage:
  # To test DNS and connectivity:
  python scripts/setup_permanent_domain.py --check

  # To run with a Cloudflare Tunnel Token:
  python scripts/setup_permanent_domain.py --token <CLOUDFLARE_TUNNEL_TOKEN>
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
import urllib.request
from pathlib import Path

CANONICAL_DOMAIN = "conwayagent.net"
GATEWAY_URL = "http://127.0.0.1:8788"
CLOUDFLARED_PATH = r"C:\Program Files (x86)\cloudflared\cloudflared.exe"


def check_domain_status() -> dict:
    """Check DNS resolution and HTTP availability of conwayagent.net."""
    status = {
        "domain": CANONICAL_DOMAIN,
        "dns_resolved": False,
        "ip_addresses": [],
        "http_reachable": False,
        "local_gateway_online": False,
    }

    # 1. Local gateway check (probe an allowlisted public route; /api/health is private-only)
    try:
        req = urllib.request.Request(f"{GATEWAY_URL}/.well-known/security.txt", headers={"User-Agent": "DomainSetup/1.0"})
        with urllib.request.urlopen(req, timeout=3) as resp:
            if resp.status == 200:
                status["local_gateway_online"] = True
    except Exception as exc:
        status["local_gateway_error"] = str(exc)

    # 2. DNS check
    try:
        ips = socket.gethostbyname_ex(CANONICAL_DOMAIN)[2]
        if ips:
            status["dns_resolved"] = True
            status["ip_addresses"] = ips
    except Exception as exc:
        status["dns_error"] = str(exc)

    # 3. Public HTTP check
    if status["dns_resolved"]:
        try:
            req = urllib.request.Request(f"https://{CANONICAL_DOMAIN}/.well-known/security.txt", headers={"User-Agent": "DomainSetup/1.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    status["http_reachable"] = True
        except Exception as exc:
            status["http_error"] = str(exc)

    return status


def generate_cloudflared_command(token: str) -> str:
    """Generate command to run Cloudflare Tunnel with permanent token."""
    return f"& '{CLOUDFLARED_PATH}' tunnel run --token {token}"


def main():
    parser = argparse.ArgumentParser(description="Permanent Domain Setup for conwayagent.net")
    parser.add_argument("--check", action="store_true", help="Check DNS and connectivity status")
    parser.add_argument("--token", type=str, help="Cloudflare Tunnel Token for conwayagent.net")
    args = parser.parse_args()

    print("=============================================================")
    print(f"   CONWAY-01 PERMANENT DOMAIN SETUP: {CANONICAL_DOMAIN}")
    print("=============================================================\n")

    res = check_domain_status()
    print(f"[*] Local Gateway (Port 8788): {'ONLINE (OK)' if res['local_gateway_online'] else 'OFFLINE'}")
    print(f"[*] DNS Resolution: {'RESOLVED ' + str(res['ip_addresses']) if res['dns_resolved'] else 'PENDING / PROPAGATING'}")
    print(f"[*] HTTPS Status: {'LIVE' if res['http_reachable'] else 'WAITING FOR TUNNEL/DNS CONFIG'}")

    if args.token:
        print("\n[+] Cloudflare Tunnel Token detected!")
        cmd = generate_cloudflared_command(args.token)
        print(f"Command to activate permanent tunnel:\n  {cmd}\n")
    else:
        print(f"\n[i] Operator Instructions to connect {CANONICAL_DOMAIN} to Cloudflare:")
        print("  1. In Cloudflare Dashboard -> Zero Trust -> Networks -> Tunnels:")
        print(f"  2. Create a tunnel named 'conway-agent'.")
        print(f"  3. Set Public Hostname: '{CANONICAL_DOMAIN}' -> Service: 'HTTP' -> 'localhost:8788'.")
        print("  4. Copy the Tunnel Token and execute:")
        print(f"     python scripts/setup_permanent_domain.py --token <YOUR_TOKEN>\n")

    print("[*] Domain verification complete.")


if __name__ == "__main__":
    main()
