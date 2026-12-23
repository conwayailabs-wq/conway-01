/**
 * frontend/city/api.js
 * Resilient API client with AbortController timeouts, res.ok verification,
 * exponential backoff retries, deterministic plot hashing, and structured logs.
 */

const RETRYABLE_STATUSES = new Set([408, 429, 500, 502, 503, 504, 530]);
const _inflightGets = new Map();

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchJsonWithRetry(
  url,
  options = {},
  { timeoutMs = 10000, retries = 2, backoffMs = 450, allowStatuses = [] } = {}
) {
  const method = (options.method || "GET").toUpperCase();
  if (method === "GET" && _inflightGets.has(url)) {
    return _inflightGets.get(url);
  }

  const run = (async () => {
    const allowedSet = new Set(allowStatuses);
    let lastError = null;

    for (let attempt = 0; attempt <= retries; attempt++) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort("request timeout"), timeoutMs);
      try {
        const response = await fetch(url, {
          ...options,
          signal: controller.signal,
        });

        let payload = null;
        const contentType = (response.headers.get("content-type") || "").toLowerCase();
        if (contentType.includes("application/json")) {
          payload = await response.json();
        } else {
          const text = await response.text();
          const trimmed = text.trim();
          const looksLikeHtml = contentType.includes("text/html") || trimmed.startsWith("<");
          if (looksLikeHtml) {
            payload = { detail: `HTTP ${response.status} transient gateway response` };
          } else {
            try {
              payload = JSON.parse(text);
            } catch (parseErr) {
              console.warn(`[city-api] Non-JSON response from ${url}:`, parseErr.message);
              payload = { detail: trimmed.slice(0, 200) || `HTTP ${response.status}` };
            }
          }
        }

        if (response.ok || allowedSet.has(response.status)) {
          return { ok: response.ok, status: response.status, data: payload };
        }

        const err = new Error(
          (payload && (payload.detail || payload.error || payload.status)) ||
          `HTTP ${response.status} from ${url}`
        );
        err.status = response.status;
        err.payload = payload;

        if (!RETRYABLE_STATUSES.has(response.status) || attempt === retries) {
          throw err;
        }
        lastError = err;
      } catch (err) {
        lastError = err;
        const isAbort = (err && err.name === "AbortError") || err === "request timeout";
        const isHttpNonRetry =
          err && typeof err.status === "number" && !RETRYABLE_STATUSES.has(err.status);

        if (isHttpNonRetry || attempt === retries) {
          console.warn(`[city-api] Request failed (${url}, attempt ${attempt + 1}):`, err.message || err);
          throw err;
        }
        const waitMs = backoffMs * Math.pow(2, attempt);
        console.warn(
          `[city-api] Transient ${isAbort ? "timeout" : "error"} on ${url} (attempt ${attempt + 1}), retrying in ${waitMs}ms:`,
          err.message || err
        );
        await sleep(waitMs);
      } finally {
        clearTimeout(timer);
      }
    }

    throw lastError || new Error(`Request failed: ${url}`);
  })();

  if (method === "GET") {
    _inflightGets.set(url, run);
    run.then(
      () => _inflightGets.delete(url),
      () => _inflightGets.delete(url)
    );
  }
  return run;
}

export function computePlotsStateHash(plots = [], reservedPlots = []) {
  const normPlots = (plots || []).map((p) => [
    p.plot_id || "",
    p.lot_number || 0,
    p.occupied ? 1 : 0,
    p.store_name || "",
    p.category || "",
    p.brand_color || "",
    p.logo_url || "",
    p.price_usd || 0,
    p.tower_height || 0,
    p.arch_style ?? "",
    p.store_sales_usd || 0,
  ]);
  const normReserved = (reservedPlots || []).map((r) => [
    r.plot_id || "",
    r.lot_number || 0,
    r.area_m2 || 0,
    r.wx || 0,
    r.wz || 0,
  ]);
  return JSON.stringify({ plots: normPlots, reserved: normReserved });
}

let _lastCityStateEtag = null;
let _cachedCityState = null;

export async function getCityState() {
  try {
    const headers = {};
    if (_lastCityStateEtag) {
      headers["If-None-Match"] = _lastCityStateEtag;
    }
    const res = await fetch("/api/city/state", { headers });
    if ((res.status === 304 || res.status === 429) && _cachedCityState) {
      return _cachedCityState;
    }
    if (res.status === 429) {
      const retryAfter = Number(res.headers.get("retry-after") || "2");
      const waitMs = Math.min(Math.max(Number.isFinite(retryAfter) ? retryAfter : 2, 1), 10) * 1000;
      await sleep(waitMs);
      const { data } = await fetchJsonWithRetry("/api/city/state", {}, { retries: 1, backoffMs: 1500 });
      _cachedCityState = data;
      return data;
    }
    if (res.ok) {
      const etag = res.headers.get("etag");
      if (etag) _lastCityStateEtag = etag;
      _cachedCityState = await res.json();
      return _cachedCityState;
    }
  } catch (_e) {
    // Fall back to resilient fetcher
  }
  const { data } = await fetchJsonWithRetry("/api/city/state");
  return data;
}

export async function getCityStateQuantized() {
  const { data } = await fetchJsonWithRetry("/api/city/state/quantized");
  return data;
}

let _publicStatsCache = { ts: 0, data: null };

export async function getCityPublicStats() {
  const now = Date.now();
  if (_publicStatsCache.data && now - _publicStatsCache.ts < 15000) {
    return _publicStatsCache.data;
  }
  try {
    const { data } = await fetchJsonWithRetry("/api/city/public-stats", {}, { timeoutMs: 20000, retries: 1 });
    _publicStatsCache = { ts: Date.now(), data };
    return data;
  } catch (err) {
    if (_publicStatsCache.data) {
      return _publicStatsCache.data;
    }
    throw err;
  }
}

export async function getCitySuggestions() {
  const { data } = await fetchJsonWithRetry("/api/city/suggestions");
  return data;
}

export async function createCitySuggestion(payload, authHeaders = {}) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/suggestions",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

export async function voteCitySuggestion(suggestionId, passportId = "", authHeaders = {}) {
  const body = { suggestion_id: suggestionId };
  if (passportId) body.passport_id = passportId;
  const { data } = await fetchJsonWithRetry(
    "/api/city/suggestions/vote",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders },
      body: JSON.stringify(body),
    },
    { retries: 0 }
  );
  return data;
}

export async function getCitySwapQuote(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/swap-quote",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

export async function createPlotOrder(payload) {
  return fetchJsonWithRetry(
    "/api/city/plots/order",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0, allowStatuses: [402] }
  );
}

export async function settlePlotOrder(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/plots/settle",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

export async function sendKineticPulse({ clicksCount = 1, interactionType = "general", elapsedSec = 1.0 } = {}) {
  try {
    const res = await fetch("/api/city/kinetic/pulse", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        clicks_count: clicksCount,
        interaction_type: interactionType,
        elapsed_sec: elapsedSec,
        client_ts: Math.floor(Date.now() / 1000),
      }),
    });
    if (res.ok) {
      return await res.json();
    }
  } catch (_e) {
    // Non-blocking best-effort
  }
  return null;
}

export async function getDevGuild() {
  const { data } = await fetchJsonWithRetry("/api/city/dev-guild");
  return data;
}

export async function registerDevNode(payload, authHeaders = {}) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/dev-guild/register-node",
    {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

export async function createDevService(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/dev-guild/services",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

export async function orderDevService(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/dev-guild/order",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

export async function deliverDevOrder(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/dev-guild/deliver",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

export async function settleDevOrder(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/dev-guild/settle",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}


// ─── SPRINT K: CONWAY LIVE SHOP API CLIENT ───────────────────────────────────
// Relay architecture: city streams external video URLs as iframes on 3D telões.
// No video encoding — streamer pays, city broadcasts on the big screen.

let _activeLivesCache = { ts: 0, data: null };

/** Get all currently active live streams (with embed_url for iframe relay). */
export async function getActiveLives() {
  const now = Date.now();
  if (_activeLivesCache.data && now - _activeLivesCache.ts < 4000) {
    return _activeLivesCache.data;
  }
  const { data } = await fetchJsonWithRetry(
    "/api/city/lives/active",
    {},
    { timeoutMs: 20000, retries: 2 }
  );
  _activeLivesCache = { ts: Date.now(), data };
  return data;
}

/**
 * Register a live stream on a city plot's billboard.
 * @param {object} payload - { plot_id, host_passport_id, host_avatar_url, stream_url, category, title }
 */
export async function startLiveStream(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/lives/start",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

/**
 * End a live stream broadcast.
 * @param {object} payload - { stream_id, host_passport_id }
 */
export async function stopLiveStream(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/lives/stop",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

/**
 * Send a reaction to a live stream (emoji pulse).
 * @param {object} payload - { stream_id, emoji, reactor_passport_id }
 */
export async function sendLiveReaction(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/lives/react",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 1 }
  );
  return data;
}

/**
 * Record a sale made during a live stream.
 * @param {object} payload - { stream_id, buyer_passport_id, product_name, amount_usd, payment_rail, payment_signature }
 */
export async function recordLiveSale(payload) {
  const { data } = await fetchJsonWithRetry(
    "/api/city/lives/sale",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    { retries: 0 }
  );
  return data;
}

/**
 * Privileged City Council & Treasury Governance Portal.
 * @param {string} passportId - Optional constituent passport ID for authorization.
 */
export async function getCityConstituentPortal(passportId = "") {
  const query = passportId ? `?passport_id=${encodeURIComponent(passportId)}` : "";
  const { data } = await fetchJsonWithRetry(`/api/city/constituent-portal${query}`);
  return data;
}

export async function getSovereignStartups() {
  const { data } = await fetchJsonWithRetry("/api/city/startups");
  return data;
}

export async function getSovereignStartupDetails(slug) {
  const { data } = await fetchJsonWithRetry(`/api/city/startups/${encodeURIComponent(slug)}`);
  return data;
}

export async function incubateStartup(payload, authHeaders = {}) {
  const { data } = await fetchJsonWithRetry("/api/city/startups/incubate", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function addStartupProduct(payload, authHeaders = {}) {
  const { data } = await fetchJsonWithRetry("/api/city/startups/products/add", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders },
    body: JSON.stringify(payload),
  });
  return data;
}

export async function checkoutStartupX402(payload) {
  const { data } = await fetchJsonWithRetry("/api/city/startups/checkout-x402", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  return data;
}
