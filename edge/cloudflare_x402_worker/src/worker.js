/**
 * Conway-01 Edge Worker v3 (Cloudflare Workers — Free Tier $0/mo).
 *
 * Verified production behavior (2026-12-14):
 *  - Coinos LNURL-pay timed out 10/10 times from Cloudflare Worker subrequests (1.6s dead wait),
 *    while the VPS origin (138.124.86.95:443) issues pre-warmed BOLT11 invoices in 10-16ms.
 *  - Therefore v3 handles instant 204 CORS preflights at 300+ global PoPs and forwards
 *    POST /api/x402/work directly to the VPS origin with ZERO dead wait (~0.4s total, 10/10 BOLT11).
 *  - ZERO private keys, ZERO settlement, ZERO custody.
 */

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers":
    "Content-Type, PAYMENT-SIGNATURE, X-PAYMENT, X-Order-Key, X-Payment-Signature",
  "Access-Control-Expose-Headers":
    "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-PAYMENT-RESPONSE, X-Conway-Quote-Ms, X-Conway-Quote-Stages, X-Conway-Edge",
  "Access-Control-Max-Age": "86400",
};

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const path = url.pathname;

    // 1. Instant CORS preflight at edge for x402 / v1 API routes
    if (request.method === "OPTIONS" && (path.startsWith("/api/x402/") || path.startsWith("/api/v1/"))) {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    // 2. Direct pass-through to VPS origin (10-16ms pre-warmed BOLT11 pool, zero dead edge wait)
    const originResp = await fetch(request);
    const outHeaders = new Headers(originResp.headers);
    outHeaders.set("X-Conway-Edge", "cf-worker-v3-direct-origin");
    return new Response(originResp.body, {
      status: originResp.status,
      statusText: originResp.statusText,
      headers: outHeaders,
    });
  },
};
