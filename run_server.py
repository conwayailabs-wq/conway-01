import os
import sys
from pathlib import Path
import uvicorn

BASE_DIR = Path(__file__).resolve().parent
os.chdir(str(BASE_DIR))
sys.path.insert(0, str(BASE_DIR))

# Ensure required environment variables for conwayagent.net and x402
os.environ["STOREFRONT_ALLOW_MAINNET_UI"] = "true"
os.environ["STOREFRONT_PUBLIC_URL"] = "https://conwayagent.net"
os.environ["X402_PUBLIC_URL"] = "https://conwayagent.net"
os.environ["X402_FACILITATOR_URL"] = "https://facilitator.payai.network"
# SECURITY (2026-11-26): "*.cfargotunnel.com" removed. Public traffic must enter via the
# public gateway (:8788, allowlisted routes) — never directly into this admin app.
os.environ["API_ALLOWED_HOSTS"] = "127.0.0.1,localhost,conwayagent.net,*.conwayagent.net,conwayai.net,*.conwayai.net"

if __name__ == "__main__":
    print(f"[*] Starting Conway Sovereign Agent Daemon on 127.0.0.1:8000 from {BASE_DIR}")
    uvicorn.run("main:app", host="127.0.0.1", port=8000, log_level="info")
