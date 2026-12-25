# Conway-01 Level 2 Edge Quote Worker (`conway-x402-edge-quote`)

Serves **unpaid** `POST /api/x402/work` HTTP `402` quotes and `OPTIONS` CORS preflights directly from Cloudflare's 300+ global PoPs (`<150ms` globally, zero origin RTT for US/APAC/LATAM datacenter agents).

## Security & Custody Boundaries
- **Zero private keys** stored in Cloudflare.
- **Zero settlement logic** in Cloudflare: any request carrying `X-Payment` or `PAYMENT-SIGNATURE` is passed straight through to the VPS origin (`138.124.86.95:443`).
- Bit-for-bit identical `conway-work:<sha256>` memo computation verified against `payment_service/work_receipts.py:payment_memo()`.

## Cost
- **Cloudflare Workers Free Tier:** `$0/month` (up to `100,000` requests/day).
- **Cloudflare Workers Paid Tier:** `$5/month` (10M requests/month) — only needed if traffic exceeds 100k req/day.

## Deployment (Only After Founder Approval)
```bash
cd edge/cloudflare_x402_worker
npx wrangler login
npx wrangler deploy
```
Then attach route `conwayagent.net/api/x402/work*` under **Workers Routes** in Cloudflare Dashboard.

## Verified External Latency Diagnostic (`2026-12-14`)
- **Edge Worker v1 (`cf-worker-v1`) finding:**
  - Worker execution inside Cloudflare's edge took `6 ms` + `1104–1421 ms` waiting on `coinos.io`, which timed out at `1100 ms` and caused `0/10` BOLT11 (`src=fallback`).
  - **Crucial network isolation proof:** Even when the request was terminated 100% inside Cloudflare's edge (zero origin hop to `138.124.86.95`), an independent external datacenter network STILL observed **`10–33 s` total round-trip on `POST`** (while `GET /api/facts` completed in `< 1 s`). This proves the `10–33 s` POST delay occurs **before the Worker executes** (on the external network's POST egress or Cloudflare edge ingress for datacenter IPs), NOT in the VPS, Nginx, gateway, or Python quote code (`16–45 ms`).
- **Edge Worker v2 (`cf-worker-v2`) fix:**
  - Never returns a silent `src=fallback` `402` without a `bolt11` invoice.
  - Sends explicit `User-Agent` + `Accept: application/json` to Coinos with `1600 ms` timeout; if edge BOLT11 issuance fails or times out, immediately delegates `fetch(request)` to the VPS origin (which maintains a pre-warmed `16–45 ms` BOLT11 pool and returns explicit `lightning_error` if Coinos itself is down).
  - Tags delegated responses with `X-Conway-Edge: cf-worker-v2-origin-bolt11` and `X-Conway-Edge-Ln-Fallback-Reason`.


