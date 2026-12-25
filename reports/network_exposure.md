# Network Exposure Report — J5

Generated: 2026-11-29 (read-only analysis)

> [!WARNING]
> **Port 3333 (Stratum) is exposed to all network interfaces and has an explicit
> Windows Firewall Allow rule**. If this machine has internet access, external
> miners can connect to the pool. This is either intentional or a security gap —
> OWNER must decide.

## Evidence Sources

- `scripts/conway_supervisor.ps1:208` — p2pool start command
- Windows Firewall rule output from `scripts/status_all.ps1` J1 run
- `netstat` output from J1 status run

---

## Port-by-Port Analysis

| Port | Bound to | Protocol | Service | Firewall | Risk |
|------|----------|----------|---------|----------|------|
| 8000 | 127.0.0.1 | TCP | FastAPI web server | No inbound allow rule (Cloudflare tunnels) | ✅ Safe |
| 8788 | 127.0.0.1 | TCP | Public gateway proxy | No inbound allow rule | ✅ Safe |
| 8443 | 127.0.0.1 | TCP | Remote signer (HTTPS) | No inbound allow rule | ✅ Safe |
| 3333 | **0.0.0.0** | TCP | **P2Pool Stratum** | **Allow inbound (LAN rule)** | ⚠️ REVIEW |
| 37888 | **0.0.0.0** | TCP | P2Pool P2P gossip | No explicit allow rule found | ℹ️ Check |
| 18081 | 127.0.0.1 | TCP | Monerod RPC | No inbound allow rule | ✅ Safe |
| 18083 | 127.0.0.1 | TCP | Monerod ZMQ | No inbound allow rule | ✅ Safe |

---

## Critical Finding: Port 3333

### Source evidence

**`scripts/conway_supervisor.ps1` line 208:**
```powershell
$p2poolArgs = "--host 127.0.0.1 --rpc-port 18081 --zmq-port 18083 --wallet $XmrWallet " +
              "--mini --stratum 0.0.0.0:3333 --p2p 0.0.0.0:37888 ..."
```

**Windows Firewall rule (from J1 run):**
```
Conway P2Pool Stratum LAN (3333-3334) | Allow | TCP | ports=3333,3334 | Inbound
```

### Interpretation

- `--stratum 0.0.0.0:3333` binds the Stratum listener on **all network interfaces**,
  including any internet-facing NIC.
- The Windows Firewall has an explicit **Allow** rule for ports 3333–3334 inbound.
- This means **external miners CAN connect** to the Stratum pool if this machine
  is reachable from the internet.

### Risk Assessment

| Scenario | Impact |
|----------|--------|
| Intentional (you want external miners) | ✅ No issue — document the exposed pool address |
| Unintentional (local mining only) | ⚠️ External miners consuming pool slots; possible DoS |
| Machine fully NAT'd (no port forwarding) | ℹ️ Effectively safe, but verify router config |

---

## Recommended Actions (OWNER decision required)

### Option A — Local-only mining (recommended if no external miners expected)

1. Change `--stratum 0.0.0.0:3333` → `--stratum 127.0.0.1:3333` in `conway_supervisor.ps1:208`
2. Remove or restrict the Windows Firewall rule:
   ```powershell
   # Remove rule entirely (local only):
   Remove-NetFirewallRule -DisplayName "Conway P2Pool Stratum LAN (3333-3334)"
   # OR restrict to LAN subnet only (e.g. 192.168.1.0/24):
   Set-NetFirewallRule -DisplayName "Conway P2Pool Stratum LAN (3333-3334)" `
     -RemoteAddress "192.168.1.0/24"
   ```
3. Restart p2pool via `conway_supervisor.ps1` (do not use `Stop-Process` directly).

### Option B — Keep external access (intentional pool)

1. Document the pool address publicly (e.g. `pool.conwayagent.net:3333`).
2. Add rate limiting and authentication at the Stratum level if supported.
3. Monitor for abuse via `netstat -b -n -p TCP | Select-String ":3333"`.

---

## Other Ports — No Action Required

All other service ports (8000, 8788, 8443, 18081, 18083) are bound to `127.0.0.1`
and exposed to the internet **only** via the Cloudflare tunnel (which enforces
HTTPS and authentication). These are safe.

---

## References

- [conway_supervisor.ps1:208](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/scripts/conway_supervisor.ps1#L208)
- [reports/status_20261129_005901.txt](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/reports/status_20261129_005901.txt) (J1 evidence)
- [reports/evidence/j1_status_all_v2_output.txt](file:///C:/Users/jefra/.gemini/antigravity-ide/scratch/conway-autonomous-agent/reports/evidence/j1_status_all_v2_output.txt)

