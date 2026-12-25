// Conway Automaton AI Agent — Premium Dashboard Controller
// ==========================================================

const API_BASE = "";
const OPERATOR_STORAGE_KEY = "conway_operator_token";
const RESET_STORAGE_KEY = "conway_reset_token";
// ── Output sanitization (defense against stored XSS in dashboard) ────────────
function esc(value) {
    return String(value == null ? "" : value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function _safeCssColor(value, fallback = "var(--text-primary)") {
    const s = String(value == null ? "" : value).trim();
    return /^(var\(--[a-zA-Z0-9-]+\)|#[0-9a-fA-F]{3,8}|[a-zA-Z]{2,24})$/.test(s) ? s : fallback;
}

// ── Phase 15C: Connection health state ──────────────────────────────
let _lastSuccessfulFetch = null;
let _isFetching = false;
let _networkCluster = null;
let _capability = null;
let _consecutiveFailures = 0;
let _currentPollingInterval = 15000;
let _globalAbortController = null;
let _pollingTimer = null;
let _connectionState = "INIT"; // INIT | CONNECTED | DEGRADED | STALE | DISCONNECTED

// ── Phase 16C: Devnet RPC health state ──────────────────────────────
let _rpcLastSuccessfulFetch = null;
let _rpcConsecutiveFailures = 0;
let _rpcConnectionState = "INIT"; // INIT | CONNECTED | DEGRADED | STALE | DISCONNECTED

function _markFetched() {
    _lastSuccessfulFetch = Date.now();
    _consecutiveFailures = 0;
    _currentPollingInterval = 15000;
    _connectionState = "CONNECTED";
    _updateFreshnessBar();
}

function _markRpcFetched() {
    _rpcLastSuccessfulFetch = Date.now();
    _rpcConsecutiveFailures = 0;
    _rpcConnectionState = "CONNECTED";
    _updateRpcStatus();
}

function _markFetchError() {
    _consecutiveFailures++;
    if (_consecutiveFailures > 3) {
        _currentPollingInterval = Math.min(_currentPollingInterval * 1.5, 60000);
    }
    // Only mark DISCONNECTED after 8 consecutive failures or 2 minutes without data
    if (_consecutiveFailures > 8 || (_lastSuccessfulFetch && Date.now() - _lastSuccessfulFetch > 120000)) {
        _connectionState = "DISCONNECTED";
    } else if (_consecutiveFailures > 3) {
        // Need 3+ failures before showing DEGRADED (tolerates single restart)
        _connectionState = "DEGRADED";
    }
    // If we had a recent success, don't change state on first few failures
    _updateFreshnessBar();
    _applyConnectionStateToDot();
}

function _markRpcFetchError() {
    _rpcConsecutiveFailures++;
    if (_rpcConsecutiveFailures > 5 || (_rpcLastSuccessfulFetch && Date.now() - _rpcLastSuccessfulFetch > 60000)) {
        _rpcConnectionState = "DISCONNECTED";
    } else if (_rpcConsecutiveFailures > 0) {
        _rpcConnectionState = "DEGRADED";
    }
    _updateRpcStatus();
}

function _updateRpcStatus() {
    const _setRpcBadge = (id, text, color) => {
        const badge = document.getElementById(id);
        if (!badge) return;
        badge.innerText = text;
        badge.style.color = color;
        badge.style.borderColor = color;
        badge.style.background = color === 'var(--accent-green)'
            ? 'rgba(0,255,100,0.08)' : 'rgba(255,50,50,0.08)';
    };

    if (!_rpcLastSuccessfulFetch) {
        _setRpcBadge('rpcStatusBadge', 'DEVNET RPC: CONNECTING...', 'var(--accent-cyan)');
        _setRpcBadge('capRpcStatusBadge', 'DEVNET RPC: CONNECTING...', 'var(--accent-cyan)');
        return;
    }

    const ageMs = Date.now() - _rpcLastSuccessfulFetch;
    const isMainnetCluster = !_networkCluster || _networkCluster === "mainnet" || _networkCluster.includes("mainnet") || _networkCluster === "unknown";
    // Literal state labels (committed contract, see test_phase16c) use the
    // DEVNET prefix; on a mainnet cluster the prefix is swapped at runtime.
    const LABELS = {
        DISCONNECTED: 'DEVNET RPC: DISCONNECTED',
        DEGRADED:     'DEVNET RPC: DEGRADED',
        STALE:        'DEVNET RPC: STALE',
        CONNECTED:    'DEVNET RPC: CONNECTED',
    };
    const labelFor = (state) => isMainnetCluster ? LABELS[state].replace('DEVNET', 'MAINNET') : LABELS[state];

    if (_rpcConnectionState === "DISCONNECTED") {
        _setRpcBadge('rpcStatusBadge', labelFor('DISCONNECTED'), 'var(--accent-red)');
        _setRpcBadge('capRpcStatusBadge', labelFor('DISCONNECTED'), 'var(--accent-red)');
    } else if (_rpcConnectionState === "DEGRADED") {
        _setRpcBadge('rpcStatusBadge', labelFor('DEGRADED'), 'var(--accent-red)');
        _setRpcBadge('capRpcStatusBadge', labelFor('DEGRADED'), 'var(--accent-red)');
    } else if (ageMs > 20000) {
        _rpcConnectionState = "STALE";
        _setRpcBadge('rpcStatusBadge', labelFor('STALE'), 'var(--accent-amber)');
        _setRpcBadge('capRpcStatusBadge', labelFor('STALE'), 'var(--accent-amber)');
    } else {
        _rpcConnectionState = "CONNECTED";
        _setRpcBadge('rpcStatusBadge', labelFor('CONNECTED'), 'var(--accent-green)');
        _setRpcBadge('capRpcStatusBadge', labelFor('CONNECTED'), 'var(--accent-green)');
    }
}

function _updateFreshnessBar() {
    const bar  = document.getElementById("dataFreshnessBar");
    const text = document.getElementById("dataFreshnessText");
    if (!bar || !text) return;

    if (!_lastSuccessfulFetch) {
        bar.className = "data-freshness-bar disconnected";
        text.textContent = "\u26a0 CONNECTION: DISCONNECTED \u2014 Backend unreachable";
        return;
    }

    const ageMs = Date.now() - _lastSuccessfulFetch;
    const ageSec = Math.floor(ageMs / 1000);
    const ageStr = ageSec < 60 ? `${ageSec}s ago` : `${Math.floor(ageSec/60)}m ${ageSec%60}s ago`;
    const isMainnetCluster = !_networkCluster || _networkCluster === "mainnet" || _networkCluster.includes("mainnet") || _networkCluster === "unknown";
    const clusterLabel = isMainnetCluster ? "SOLANA MAINNET" : "SOLANA DEVNET";


    if (_connectionState === "DISCONNECTED") {
        bar.className = "data-freshness-bar disconnected";
        text.textContent = `\u26a0 CONNECTION: DISCONNECTED \u2014 Last update: ${ageStr} \u2014 Data may be stale`;
    } else if (_connectionState === "DEGRADED") {
        bar.className = "data-freshness-bar degraded";
        text.textContent = `\u26a0 CONNECTION: DEGRADED \u2014 Last update: ${ageStr}`;
    } else if (ageMs > 45000) {
        bar.className = "data-freshness-bar stale";
        text.textContent = `CONNECTION: STALE \u2014 Last update: ${ageStr}`;
        _connectionState = "STALE";
    } else {
        bar.className = "data-freshness-bar connected";
        text.textContent = `\u2713 CONNECTION: CONNECTED (${clusterLabel}) \u2014 Last update: ${ageStr}`;
    }
}

// Apply connection state to the agent status dot when backend is unreachable
function _applyConnectionStateToDot() {
    if (_connectionState !== "DISCONNECTED" && _connectionState !== "DEGRADED") return;
    const statusText = document.getElementById("agentStatusText");
    const statusDot  = document.getElementById("statusDot");
    if (!statusText || !statusDot) return;
    if (_connectionState === "DISCONNECTED") {
        statusText.innerText = "OFFLINE";
        statusText.style.color = "var(--text-muted)";
        statusDot.style.background = "var(--text-muted)";
        statusDot.style.boxShadow = "none";
    } else {
        statusText.innerText = "DEGRADED";
        statusText.style.color = "var(--accent-amber)";
        statusDot.style.background = "var(--accent-amber)";
        statusDot.style.boxShadow = "var(--glow-amber)";
    }
}

function getOperatorToken() {
    return sessionStorage.getItem(OPERATOR_STORAGE_KEY) || "";
}

function getResetToken() {
    return sessionStorage.getItem(RESET_STORAGE_KEY) || "";
}

function clearOperatorSession() {
    sessionStorage.removeItem(OPERATOR_STORAGE_KEY);
    sessionStorage.removeItem(RESET_STORAGE_KEY);
}

function syncAuthInputsFromSession() {
    const op = document.getElementById("operatorTokenInput");
    const rs = document.getElementById("resetTokenInput");
    if (op && getOperatorToken()) op.value = getOperatorToken();
    if (rs && getResetToken()) rs.value = getResetToken();
}

function refreshAuthStatus() {
    const el = document.getElementById("authStatusText");
    if (!el) return;
    if (getOperatorToken() && getResetToken()) {
        el.textContent = "Session ready — run demo / approve";
        el.classList.add("ready");
    } else {
        el.textContent = "Click Save session before running the demo";
        el.classList.remove("ready");
    }
}

function saveOperatorSession() {
    const op = (document.getElementById("operatorTokenInput")?.value || "").trim();
    const rs = (document.getElementById("resetTokenInput")?.value || "").trim();
    if (!op || !rs) {
        showToast("Fill in OPERATOR_TOKEN and DEV_RESET_TOKEN.", "warn");
        refreshAuthStatus();
        return false;
    }
    sessionStorage.setItem(OPERATOR_STORAGE_KEY, op);
    sessionStorage.setItem(RESET_STORAGE_KEY, rs);
    refreshAuthStatus();
    showToast("Operator session saved.", "success");
    return true;
}

function ensureOperatorToken(force = false) {
    if (!force && getOperatorToken() && getResetToken()) return true;

    // Prefer the visible form — no more browser prompts that cancel the demo.
    const opInput = document.getElementById("operatorTokenInput");
    const rsInput = document.getElementById("resetTokenInput");
    const op = (opInput?.value || "").trim();
    const rs = (rsInput?.value || "").trim();

    if (op && rs) {
        sessionStorage.setItem(OPERATOR_STORAGE_KEY, op);
        sessionStorage.setItem(RESET_STORAGE_KEY, rs);
        refreshAuthStatus();
        return true;
    }

    document.getElementById("operatorAuthBox")?.scrollIntoView({ behavior: "smooth", block: "center" });
    showToast("Save the operator session (fields on the right) and try again.", "warn");
    refreshAuthStatus();
    return false;
}

function formatApiDetail(detail) {
    if (!detail) return "failed";
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
    return JSON.stringify(detail);
}

async function apiFetch(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const headers = Object.assign({}, options.headers || {});
    if (method !== "GET") {
        if (!ensureOperatorToken()) {
            throw new Error("Operator not authenticated");
        }
        headers["X-Operator-Token"] = getOperatorToken();
        headers["X-Reset-Token"] = getResetToken();
    }
    const res = await safeFetch(`${API_BASE}${path}`, Object.assign({}, options, { headers }));
    if (method !== "GET" && (res.status === 401 || res.status === 403)) {
        clearOperatorSession();
        refreshAuthStatus();
    }
    return res;
}

// ===== CONWAY GAME OF LIFE MINI GRID (Header Icon) =====
class ConwayMiniGrid {
    constructor(canvas) {
        this.canvas = canvas;
        this.ctx = canvas.getContext("2d");
        this.cols = 9;
        this.rows = 9;
        this.cellSize = 4;
        this.grid = this.randomGrid();
        this.interval = null;
    }

    randomGrid() {
        return Array.from({ length: this.rows }, () =>
            Array.from({ length: this.cols }, () => Math.random() > 0.55 ? 1 : 0)
        );
    }

    countNeighbors(r, c) {
        let count = 0;
        for (let dr = -1; dr <= 1; dr++) {
            for (let dc = -1; dc <= 1; dc++) {
                if (dr === 0 && dc === 0) continue;
                const nr = (r + dr + this.rows) % this.rows;
                const nc = (c + dc + this.cols) % this.cols;
                count += this.grid[nr][nc];
            }
        }
        return count;
    }

    step() {
        const next = this.grid.map((row, r) =>
            row.map((cell, c) => {
                const n = this.countNeighbors(r, c);
                if (cell === 1) return (n === 2 || n === 3) ? 1 : 0;
                return n === 3 ? 1 : 0;
            })
        );
        // If all dead, regenerate
        if (next.every(row => row.every(c => c === 0))) {
            this.grid = this.randomGrid();
        } else {
            this.grid = next;
        }
    }

    draw() {
        this.ctx.fillStyle = "rgba(0, 0, 0, 0.4)";
        this.ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
        for (let r = 0; r < this.rows; r++) {
            for (let c = 0; c < this.cols; c++) {
                if (this.grid[r][c]) {
                    this.ctx.fillStyle = "#00e68a";
                    this.ctx.shadowColor = "#00e68a";
                    this.ctx.shadowBlur = 3;
                } else {
                    this.ctx.fillStyle = "rgba(255,255,255,0.04)";
                    this.ctx.shadowBlur = 0;
                }
                this.ctx.fillRect(c * this.cellSize, r * this.cellSize, this.cellSize - 1, this.cellSize - 1);
            }
        }
        this.ctx.shadowBlur = 0;
    }

    start() {
        this.draw();
        this.interval = setInterval(() => {
            this.step();
            this.draw();
        }, 400);
    }
}

// ===== BACKGROUND PARTICLE FIELD =====
class ParticleField {
    constructor(canvas) {
        this.canvas = canvas;
        this.ctx = canvas.getContext("2d");
        this.particles = [];
        this.resize();
        window.addEventListener("resize", () => this.resize());
    }

    resize() {
        this.canvas.width = window.innerWidth;
        this.canvas.height = window.innerHeight;
        this.initParticles();
    }

    initParticles() {
        this.particles = [];
        const count = Math.min(60, Math.floor(this.canvas.width * this.canvas.height / 20000));
        for (let i = 0; i < count; i++) {
            this.particles.push({
                x: Math.random() * this.canvas.width,
                y: Math.random() * this.canvas.height,
                vx: (Math.random() - 0.5) * 0.3,
                vy: (Math.random() - 0.5) * 0.3,
                r: Math.random() * 1.5 + 0.5,
                opacity: Math.random() * 0.4 + 0.1
            });
        }
    }

    draw() {
        this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);

        // Draw connections
        for (let i = 0; i < this.particles.length; i++) {
            for (let j = i + 1; j < this.particles.length; j++) {
                const dx = this.particles[i].x - this.particles[j].x;
                const dy = this.particles[i].y - this.particles[j].y;
                const dist = Math.sqrt(dx * dx + dy * dy);
                if (dist < 150) {
                    this.ctx.beginPath();
                    this.ctx.strokeStyle = `rgba(0, 212, 255, ${0.06 * (1 - dist / 150)})`;
                    this.ctx.lineWidth = 0.5;
                    this.ctx.moveTo(this.particles[i].x, this.particles[i].y);
                    this.ctx.lineTo(this.particles[j].x, this.particles[j].y);
                    this.ctx.stroke();
                }
            }
        }

        // Draw particles
        for (const p of this.particles) {
            p.x += p.vx;
            p.y += p.vy;
            if (p.x < 0) p.x = this.canvas.width;
            if (p.x > this.canvas.width) p.x = 0;
            if (p.y < 0) p.y = this.canvas.height;
            if (p.y > this.canvas.height) p.y = 0;

            this.ctx.beginPath();
            this.ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
            this.ctx.fillStyle = `rgba(0, 212, 255, ${p.opacity})`;
            this.ctx.fill();
        }

        requestAnimationFrame(() => this.draw());
    }

    start() {
        this.draw();
    }
}

// ===== SAFE POLLING & TIMESTAMPS =====
function formatTimestamp(ts_seconds) {
    if (!ts_seconds) return "—";
    return new Date(ts_seconds * 1000).toLocaleString("en-US");
}

async function safeFetch(url, options = {}) {
    const timeout = options.timeout || 10000;
    const controller = new AbortController();
    const id = setTimeout(() => controller.abort(), timeout);
    if (options.signal) {
        options.signal.addEventListener('abort', () => controller.abort());
        if (options.signal.aborted) controller.abort();
    }
    try {
        const res = await fetch(url, { ...options, signal: controller.signal });
        return res;
    } finally {
        clearTimeout(id);
    }
}

// Catalog client credentials are scoped to this browser session. Only the
// SHA-256 digest is persisted by the server; the bearer token is never shown
// in the UI or logged by this script.
const CATALOG_SESSION_SLOT = "conway.catalog.session.v1";
let _catalogClientPromise = null;

async function getCatalogClientCredentials() {
    try {
        const saved = JSON.parse(sessionStorage.getItem(CATALOG_SESSION_SLOT) || "null");
        if (saved && saved.client_id && saved.client_token) {
            return { client_id: saved.client_id, client_token: saved.client_token };
        }
    } catch (_err) {
        sessionStorage.removeItem(CATALOG_SESSION_SLOT);
    }
    if (!_catalogClientPromise) {
        _catalogClientPromise = (async () => {
            const response = await safeFetch(`${API_BASE}/api/catalog/clients/register`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: "{}"
            });
            if (!response.ok) {
                throw new Error("Could not register catalog client");
            }
            const credentials = await response.json();
            if (!credentials.client_id || !credentials.client_token) {
                throw new Error("Catalog client registration response is invalid");
            }
            sessionStorage.setItem(CATALOG_SESSION_SLOT, JSON.stringify({
                client_id: credentials.client_id,
                client_token: credentials.client_token
            }));
            return credentials;
        })();
    }
    try {
        return await _catalogClientPromise;
    } finally {
        _catalogClientPromise = null;
    }
}

// ===== INITIALIZATION =====
document.addEventListener("DOMContentLoaded", () => {
    // Start Conway mini grid animation
    const conwayCanvas = document.getElementById("conwayMiniGrid");
    if (conwayCanvas) {
        const conway = new ConwayMiniGrid(conwayCanvas);
        conway.start();
    }

    // Start background particles
    const bgCanvas = document.getElementById("bgCanvas");
    if (bgCanvas) {
        const particles = new ParticleField(bgCanvas);
        particles.start();
    }

    // Initial data fetch — Phase 12B.5 hardened polling
    fetchNetworkStatus();
    fetchWalletCapability();
    fetchAgentStatus();
    fetchEconomySummary();
    fetchTransactions();
    fetchLogs();
    fetchCatalog();
    fetchWhitelist();
    fetchAutonomyStatus();
    fetchLivestreamStatus();
    fetchBalanceHistory();
    fetchRadarSummary();
    fetchSecurityPosture();

    // ── PHASE 15C: Assynchronous polling with AbortController & Backoff ──
    async function pollingLoop() {
        if (_globalAbortController) {
            _globalAbortController.abort();
        }
        _globalAbortController = new AbortController();
        const signal = _globalAbortController.signal;
        _isFetching = true;

        // Fixed start-to-start cadence: slow optional panels must not add their
        // latency to the 15s wait and make otherwise fresh wallet data stale.
        const pollStartedAt = Date.now();
        try {
            await Promise.all([
                fetchNetworkStatus(signal),
                fetchWalletCapability(signal),
                fetchAgentStatus(signal),
                fetchEconomySummary(signal),
                fetchTransactions(signal),
                fetchLogs(signal),
                fetchCatalog(signal),
                fetchWhitelist(signal),
                fetchAutonomyStatus(signal),
                fetchLivestreamStatus(signal),
                fetchBalanceHistory(false, signal),
                fetchRadarSummary(false, signal),
                fetchSecurityPosture(false, signal)
            ]);
        } catch (err) {
            if (err.name !== 'AbortError') {
                console.error("Polling error:", err);
            }
        } finally {
            _isFetching = false;
            _pollingTimer = setTimeout(pollingLoop,
                Math.max(1000, _currentPollingInterval - (Date.now() - pollStartedAt)));
        }
    }
    _pollingTimer = setTimeout(pollingLoop, _currentPollingInterval);

    // Freshness bar clock — ticks every 5s to age the bar naturally
    setInterval(() => {
        if (_lastSuccessfulFetch) _updateFreshnessBar(true);
        if (_rpcLastSuccessfulFetch) _updateRpcStatus();
    }, 5000);
});

// ===== 0.5. NETWORK STATUS (Phase 12B.5) =====
async function fetchNetworkStatus(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/network/status`, { signal });
        if (!res.ok) return;
        const data = await res.json();
        _networkCluster = data.cluster || "unknown";

        const badge = document.getElementById("networkBadge");
        if (!badge) return;
        if (_networkCluster === "mainnet" || (data.network || "").includes("mainnet") || (data.rpc || "").includes("mainnet")) {
            badge.innerHTML = '<i class="fa-solid fa-bolt"></i> LIVE MAINNET ⚡';
            badge.classList.remove("offline", "devnet");
            badge.classList.add("live", "mainnet");
        } else if (_networkCluster === "devnet" || (data.network || "").includes("devnet") || (data.rpc || "").includes("devnet")) {
            badge.innerHTML = '<i class="fa-solid fa-satellite-dish"></i> LIVE DEVNET OBSERVER';
            badge.classList.remove("offline", "mainnet");
            badge.classList.add("live");
        } else {
            badge.innerHTML = '<i class="fa-solid fa-bolt"></i> LIVE MAINNET ⚡';
            badge.classList.remove("offline", "devnet");
            badge.classList.add("live", "mainnet");
        }
        _markFetched();
    } catch (err) {
        console.error("fetchNetworkStatus error", err);
        _markFetchError();
        const badge = document.getElementById("networkBadge");
        if (badge) {
            badge.innerHTML = '<i class="fa-solid fa-circle-nodes"></i> NETWORK OFFLINE';
            badge.classList.remove("live", "mainnet");
            badge.classList.add("offline");
        }
    }
}

// ===== 0.6. DEVNET WALLET CAPABILITY (Phase 16B/C) =====
async function fetchWalletCapability(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/wallet/capability`, { signal });
        if (!res.ok) {
            throw new Error(`HTTP error! status: ${res.status}`);
        }
        const data = await res.json();
        _capability = data;
        // Re-render logs terminal header with newly acquired capability flags
        try { fetchLogs(signal); } catch (_) {}

        // --- Update Real Wallet (SOURCE: SOLANA RPC only) ---
        if (document.getElementById("capNetwork")) document.getElementById("capNetwork").innerText = data.network;

        if (document.getElementById("capAddress")) {
            const addr = data.address || "";
            const el = document.getElementById("capAddress");
            if (addr && addr !== "UNKNOWN" && addr.length > 20) {
                const short = addr.substring(0,6) + "..." + addr.substring(addr.length-4);
                el.innerHTML = `<a href="https://solscan.io/account/${encodeURIComponent(addr)}" target="_blank" rel="noopener noreferrer" style="color:var(--solana-cyan); text-decoration:none; font-weight:700; border-bottom:1px dashed var(--solana-cyan);">${esc(short)} <i class="fa-solid fa-arrow-up-right-from-square" style="font-size:0.75em; margin-left:2px;"></i></a>`;
            } else {
                el.innerText = addr || "—";
            }
            el.title = addr;
        }

        if (document.getElementById("capSol")) {
            document.getElementById("capSol").innerHTML = `<span style="color:var(--solana-green); text-shadow:0 0 10px rgba(20,241,149,0.4);">${data.sol_balance_real.toFixed(4)} SOL</span>`;
        }
        if (document.getElementById("capUsdc")) {
            document.getElementById("capUsdc").innerHTML = `<span style="color:var(--solana-cyan);">${data.usdc_balance_real.toFixed(2)} USDC</span>`;
        }
        if (document.getElementById("capLastUpdate")) document.getElementById("capLastUpdate").innerText = new Date().toLocaleString("en-US");

        // --- Economic / Mock State (SOURCE: SQLite) ---
        if (document.getElementById("capMockLedger")) document.getElementById("capMockLedger").innerText = data.mock_ledger;
        if (document.getElementById("capSimulationMode")) document.getElementById("capSimulationMode").innerText = data.simulation_mode ? "ACTIVE" : "DISABLED";

        // --- Security flags ---
        if (document.getElementById("capBroadcast")) {
            const bEl = document.getElementById("capBroadcast");
            bEl.innerText = data.broadcast;
            const bColor = (data.broadcast === "ACTIVE") ? "var(--accent-green)" : "var(--accent-red)";
            bEl.style.color = bColor;
            bEl.style.fontWeight = "700";
        }
        if (document.getElementById("hdrBroadcast")) {
            const hEl = document.getElementById("hdrBroadcast");
            const netLabel = data.network && data.network.includes("mainnet") ? " (Mainnet)" : " (Devnet)";
            hEl.innerText = "Broadcast: " + data.broadcast + (data.broadcast === "ACTIVE" ? netLabel : "");
            hEl.style.color = (data.broadcast === "ACTIVE") ? "var(--accent-green)" : "var(--accent-red)";
            hEl.style.borderColor = (data.broadcast === "ACTIVE") ? "var(--accent-green)" : "var(--accent-red)";
        }
        if (document.getElementById("capMainnet")) document.getElementById("capMainnet").innerText = data.mainnet;
        if (document.getElementById("capAutonomous")) {
            const aEl = document.getElementById("capAutonomous");
            aEl.innerText = data.autonomous_spending;
            aEl.style.color = (data.autonomous_spending === "ACTIVE") ? "var(--accent-green)" : "var(--accent-amber)";
        }
        if (document.getElementById("capHumanApproval")) {
            const haEl = document.getElementById("capHumanApproval");
            const isRequired = data.human_approval_required ?? false;
            haEl.innerText = isRequired ? "PARTIAL" : "DISABLED (FULL AUTO)";
            haEl.style.color = isRequired ? "var(--accent-amber)" : "var(--accent-green)";
        }
        const signingMode = data.signing_mode || "Unknown";
        const isRemoteSigner = signingMode.toLowerCase().includes("remote");
        if (document.getElementById("capSigning")) {
            const sEl = document.getElementById("capSigning");
            sEl.innerText = signingMode;
            sEl.style.color = isRemoteSigner ? "var(--accent-green)" : "var(--accent-amber)";
        }
        if (document.getElementById("hdrSigning")) {
            const hsEl = document.getElementById("hdrSigning");
            hsEl.innerText = "Signing: " + signingMode;
            hsEl.style.color = isRemoteSigner ? "var(--accent-green)" : "var(--accent-amber)";
            hsEl.style.borderColor = isRemoteSigner ? "var(--accent-green)" : "var(--accent-amber)";
        }
        if (document.getElementById("capSigningDetail")) {
            document.getElementById("capSigningDetail").innerText = "Signing: " + signingMode;
        }

        _markFetched();
        _markRpcFetched();
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error("fetchWalletCapability error", err);

        // --- RPC DEGRADED: update badges, preserve last known balances ---
        if (document.getElementById("capNetwork")) {
            document.getElementById("capNetwork").textContent = 'RPC UNAVAILABLE — showing last known balances';
        }


        // Only overwrite if no valid value was ever loaded
        const solEl = document.getElementById("capSol");
        if (solEl && (solEl.innerText === "..." || solEl.innerText === "LOADING...")) {
            solEl.innerText = "UNAVAILABLE";
        }
        const usdcEl = document.getElementById("capUsdc");
        if (usdcEl && (usdcEl.innerText === "..." || usdcEl.innerText === "LOADING...")) {
            usdcEl.innerText = "UNAVAILABLE";
        }

        _markFetchError();
        _markRpcFetchError();
    }
}

// ===== 1. AGENT STATUS =====
async function fetchAgentStatus(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/status`, { signal });
        if (!res.ok) return;
        const data = await res.json();

        const statusText = document.getElementById("agentStatusText");
        const statusDot = document.getElementById("statusDot");
        if (!statusText || !statusDot) return;

        statusText.innerText = data.status;

        if (data.is_killed || data.status === "KILLED") {
            statusText.innerText = "DESATIVADO";
            statusText.style.color = "var(--accent-red)";
            statusDot.style.background = "var(--accent-red)";
            statusDot.style.boxShadow = "var(--glow-red)";
        } else if (data.is_paused || data.status === "PAUSED") {
            statusText.innerText = "PAUSADO";
            statusText.style.color = "var(--accent-amber)";
            statusDot.style.background = "var(--accent-amber)";
            statusDot.style.boxShadow = "var(--glow-amber)";
        } else {
            statusText.innerText = "ATIVO";
            statusText.style.color = "var(--accent-green)";
            statusDot.style.background = "var(--accent-green)";
            statusDot.style.boxShadow = "var(--glow-green)";
        }
        _markFetched();
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error("Error fetching status:", err);
        _markFetchError();
        _applyConnectionStateToDot();
    }
}

// ===== 2. SUBMIT TASK =====
async function submitNewTask() {
    const promptInput = document.getElementById("taskPromptInput");
    const btn = document.getElementById("btnExecuteTask");
    if (!promptInput || !btn) return;
    const prompt = (promptInput.value || "").trim();
    if (!prompt) return;

    btn.disabled = true;
    btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Processando...';

    try {
        const res = await apiFetch(`/api/tasks`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: prompt })
        });

        if (!res.ok) {
            const err = await res.json();
            showToast(`Error: ${err.detail || 'Request failed'}`, "error");
        } else {
            promptInput.value = "";
            fetchAllSafe();
            showToast("Tarefa submetida com sucesso!", "success");
        }
    } catch (err) {
        showToast("Agent connection error.", "error");
    } finally {
        btn.disabled = false;
        btn.innerHTML = '<i class="fa-solid fa-rocket"></i> DECOMPOSE & EXECUTE TASK';
    }
}

// ===== 3. TASKS PIPELINE (not used in Phase 7C UI - elements removed) =====
async function fetchTasks() {
    // No-op: task pipeline UI removed in Phase 7C restructure
}


// ===== 4. TRANSACTIONS — Phase 7C: shows real economic events =====
async function fetchTransactions(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/transactions`, { signal });
        if (!res.ok) return;
        const data = await res.json();

        const tbody = document.getElementById("txTableBody");
        if (!tbody) return;

        // API shape: { transactions: [...], pending_approvals: [...], count_pending: N }
        const txs = data.transactions || [];

        if (txs.length === 0) {
            tbody.innerHTML = `<tr><td colspan="6" class="text-center" style="color:var(--text-muted);padding:20px;font-weight:600;">NO ECONOMIC EVENTS RECORDED</td></tr>`;
            return;
        }

        let html = "";
        txs.forEach(tx => {
            const ts = formatTimestamp(tx.timestamp);
            const shortId = tx.id ? tx.id.substring(0, 10) : "—";
            let statusColor = "var(--text-muted)";
            if (tx.status === "COMPLETED") statusColor = "var(--accent-green)";
            else if (tx.status === "FAILED") statusColor = "var(--accent-red)";
            else if (tx.status === "FAILED_BUDGET_OVERRUN") statusColor = "var(--accent-red)";
            else if (tx.status === "PENDING" || tx.status === "IN_PROGRESS") statusColor = "var(--accent-cyan)";
            else if (tx.status === "PENDING_APPROVAL" || tx.status === "AWAITING_APPROVAL") statusColor = "var(--accent-amber)";

            // ON-CHAIN vs CONTABIL: status_onchain + solana_signature sao a verdade.
            // status=COMPLETED sozinho NAO prova blockchain (remit_*, MOCK, quarantine).
            const onchainRaw = String(tx.status_onchain || "").trim().toUpperCase();
            const sig = (tx.solana_signature && String(tx.solana_signature).length >= 32) ? String(tx.solana_signature) : "";
            let chainHtml = `<span style="color:var(--text-muted);font-weight:600">CONTABIL (local)</span>`;
            if ((onchainRaw === "CONFIRMED" || onchainRaw === "FINALIZED") && sig) {
                chainHtml = `<a href="https://solscan.io/tx/${esc(sig)}" target="_blank" rel="noopener" style="color:var(--accent-green);font-weight:700;text-decoration:none" title="${esc(sig)}">ON-CHAIN &#128279;</a>`;
            } else if (onchainRaw === "CONFIRMED" || onchainRaw === "FINALIZED") {
                chainHtml = `<span style="color:var(--accent-green);font-weight:700">ON-CHAIN</span>`;
            } else if (onchainRaw === "SUBMITTED" || onchainRaw === "SENT" || onchainRaw === "PENDING") {
                chainHtml = `<span style="color:var(--accent-amber);font-weight:600">ON-CHAIN PENDING</span>`;
            }

            const amount = tx.amount != null ? tx.amount : "—";
            html += `<tr>
                <td><small style="color:var(--text-muted)">${esc(ts)}</small></td>
                <td><code style="font-size:0.65rem">${esc(shortId)}</code></td>
                <td style="font-size:0.8rem">${esc(tx.tx_type || "—")}</td>
                <td><strong>${esc(amount)} ${esc(tx.token || "")}</strong></td>
                <td><span style="color:${esc(statusColor)};font-weight:600">${esc(tx.status || "—")}</span></td>
                <td style="font-size:0.75rem">${chainHtml}</td>
            </tr>`;
        });
        tbody.innerHTML = html;
    } catch (err) {
        console.error("Error loading transactions:", err);
        const tbody = document.getElementById("txTableBody");
        if (tbody) tbody.innerHTML = `<tr><td colspan="6" class="text-center" style="color:var(--accent-red)">CONNECTION ERROR</td></tr>`;
    }
}


function normalizeConfirmText(value) {
    return String(value || "").trim().toUpperCase();
}

// ===== 5. APPROVE & REJECT =====
let _isApproveTx = false;
async function approveTx(txId) {
    if (_isApproveTx) return;
    const first = confirm("HUMAN CONFIRMATION: approve this simulated transfer? No real transaction is made in MOCK mode.");
    if (!first) return;
    const typed = prompt("Type APPROVE to confirm (case insensitive):");
    if (typed === null) {
        showToast("Approval cancelled.", "warn");
        return;
    }
    if (normalizeConfirmText(typed) !== "APPROVE") {
        showToast("Approval cancelled: type exactly APPROVE (no extra spaces).", "warn");
        return;
    }
    _isApproveTx = true;
    try {
        const res = await apiFetch(`/api/approve-tx`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ transaction_id: txId })
        });
        if (!res.ok) {
            const err = await res.json();
            showToast(`Error in approval: ${formatApiDetail(err.detail)}`, "error");
        } else {
            showToast("Transaction approved successfully!", "success");
            await autoResumeTask();
            fetchAllSafe();
        }
    } catch (err) {
        if (String(err && err.message || "").includes("not authenticated")) return;
        showToast("Communication error. Save the operator session and try again.", "error");
    } finally {
        _isApproveTx = false;
    }
}

async function rejectTx(txId) {
    const first = confirm("Reject this pending transfer? The financial task will be marked as FAILED.");
    if (!first) return;
    const typed = prompt("Type REJECT to confirm (case insensitive):");
    if (typed === null) {
        showToast("Rejection cancelled.", "warn");
        return;
    }
    if (normalizeConfirmText(typed) !== "REJECT") {
        showToast("Rejection cancelled: type exactly REJECT.", "warn");
        return;
    }
    try {
        const res = await apiFetch(`/api/reject-tx`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ transaction_id: txId })
        });
        if (!res.ok) {
            const err = await res.json();
            showToast(`Error rejecting: ${err.detail}`, "error");
            return;
        }
        showToast("Transaction rejeitada.", "warn");
        fetchAllSafe();
    } catch (err) {
        console.error("Error rejecting:", err);
        showToast("Communication error.", "error");
    }
}

// ===== 6. AUTO-RESUME TASK AFTER APPROVAL =====
async function autoResumeTask() {
    try {
        const res = await apiFetch(`/api/resume-task`, { method: "POST" });
        if (res.ok) {
            const data = await res.json();
            if (data.resumed) {
                showToast(`Task resumed: ${data.results?.length || 0} step(s) completed.`, "success");
            }
        }
    } catch (err) {
        console.log("Auto-resume not available:", err);
    }
}

// ===== 7. CONTROL ACTIONS =====
async function togglePauseAgent() {
    await apiFetch(`/api/pause`, { method: "POST" });
    showToast("Agent paused.", "warn");
    fetchAllSafe();
}

async function toggleResumeAgent() {
    await apiFetch(`/api/resume`, { method: "POST" });
    showToast("Agent resumed!", "success");
    fetchAllSafe();
}

async function triggerKillSwitch() {
    const first = confirm("WARNING: the Kill Switch deactivates the agent. Continue?");
    if (!first) return;
    const typed = prompt("Type KILL to confirm Kill Switch activation:");
    if (typed === null) {
        showToast("Kill Switch cancelled.", "warn");
        return;
    }
    if (normalizeConfirmText(typed) !== "KILL") {
        showToast("Kill Switch cancelled: type exactly KILL.", "warn");
        return;
    }
    await apiFetch(`/api/kill`, { method: "POST" });
    showToast("KILL SWITCH ACTIVATED!", "error");
    fetchAllSafe();
}

async function runSafeDemo() {
    const ok = confirm("Running the safe demo will reset the demo history and create a mock 2 USDC transaction awaiting approval. Continue?");
    if (!ok) return;
    try {
        if (!ensureOperatorToken()) return;
        const res = await apiFetch(`/api/demo/run`, { method: "POST" });
        let data = {};
        try { data = await res.json(); } catch (_) {}
        if (!res.ok) {
            const detail = formatApiDetail(data.detail);
            if (res.status === 401) {
                showToast("Invalid OPERATOR_TOKEN. Click Save session with local-dev-operator.", "error");
            } else if (res.status === 403) {
                showToast("Invalid DEV_RESET_TOKEN. Use local-dev-reset (not OPERATOR_TOKEN).", "error");
            } else {
                showToast(`Error running demo: ${detail}`, "error");
            }
            return;
        }
        showToast("Safe demo created. Approve manually to continue.", "success");
        fetchAllSafe();
    } catch (err) {
        if (String(err && err.message || "").includes("not authenticated")) return;
        showToast("Error running safe demo.", "error");
    }
}

// ===== 8. LOGS TERMINAL — Phase 7C: audit trail with semantic state =====
async function fetchLogs(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/logs`, { signal });
        if (!res.ok) return;
        const logs = await res.json();

        const terminal = document.getElementById("logsTerminal");
        if (!terminal) return;

        // Audit boot header (always shown) — dynamic values, never hardcoded.
        const cap = _capability || {};
        const bText = cap.broadcast === "ACTIVE" ? "ACTIVE" : "BLOCKED";
        const signText = cap.broadcast === "ACTIVE" ? "REMOTE SIGNER" : "BLOCKED";
        const autoText = cap.autonomous_spending || (cap.mainnet === "ACTIVE" ? "ACTIVE" : "BLOCKED");
        const netText = cap.mainnet === "ACTIVE" ? "MAINNET LIVE" : "MAINNET BLOCKED";
        const bootLines = [
            `<div class="log-line info">▸ [SYSTEM] CONWAY-01 ONLINE — MAINNET AUTONOMOUS MODE</div>`,
            `<div class="log-line info">▸ [SECURITY] BROADCAST: ${esc(bText)} | SIGNING: ${esc(signText)}</div>`,
            `<div class="log-line info">▸ [SECURITY] AUTONOMOUS SPENDING: ${esc(autoText)} | MAINNET: ${esc(netText)}</div>`,
        ].join("");

        if (logs.length === 0) {
            terminal.innerHTML = bootLines + `<div class="log-line" style="color:var(--text-muted);margin-top:12px;">— NO AUDIT EVENTS RECORDED —</div>`;
            return;
        }

        let eventLines = "";
        logs.forEach(log => {
            const timeStr = new Date(log.timestamp * 1000).toLocaleTimeString("en-US");
            const levelClass = log.level === "ERROR" ? "error" : (log.level === "WARN" ? "warn" : "info");
            const prefix = log.level === "ERROR" ? "✗" : (log.level === "WARN" ? "⚠" : "▸");
            const hash = log.log_hash ? ` <span class="log-hash">#${esc(String(log.log_hash).substring(0, 8))}</span>` : "";
            eventLines += `<div class="log-line ${esc(levelClass)}">${prefix} [${esc(timeStr)}] [${esc(log.log_type)}] ${esc(log.message)}${hash}</div>`;
        });

        terminal.innerHTML = bootLines + eventLines;
        terminal.scrollTop = terminal.scrollHeight;
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error("Error fetching logs:", err);
        const terminal = document.getElementById("logsTerminal");
        if (terminal) {
            // Preserve boot header; append error notice below it
            const bootLines = [
                `<div class="log-line info">\u25b8 [SYSTEM] CONWAY-01 \u2014 mainnet autonomous mode</div>`,
            ].join("");
            terminal.innerHTML = bootLines + `<div class="log-line error">\u26a0 [SYSTEM] Backend unavailable \u2014 logs not loaded</div>`;
        }
    }
}



// ===== 9. TOAST NOTIFICATIONS =====
function showToast(message, type = "info") {
    const existing = document.querySelector(".toast-notification");
    if (existing) existing.remove();

    const toast = document.createElement("div");
    toast.className = `toast-notification toast-${type}`;
    const icon = type === "success" ? "fa-circle-check" :
                 type === "error" ? "fa-circle-xmark" :
                 type === "warn" ? "fa-triangle-exclamation" : "fa-circle-info";
    toast.innerHTML = `<i class="fa-solid ${icon}"></i> ${esc(message)}`;
    
    // Style
    Object.assign(toast.style, {
        position: "fixed",
        bottom: "24px",
        right: "24px",
        padding: "12px 20px",
        borderRadius: "10px",
        fontSize: "0.82rem",
        fontWeight: "600",
        fontFamily: "'Inter', sans-serif",
        display: "flex",
        alignItems: "center",
        gap: "8px",
        zIndex: "9999",
        animation: "slideIn 0.3s ease-out",
        backdropFilter: "blur(12px)",
        boxShadow: "0 8px 32px rgba(0,0,0,0.4)",
        border: "1px solid rgba(255,255,255,0.1)"
    });

    const colors = {
        success: { bg: "rgba(0, 230, 138, 0.15)", color: "#00e68a" },
        error: { bg: "rgba(255, 77, 106, 0.15)", color: "#ff4d6a" },
        warn: { bg: "rgba(255, 176, 32, 0.15)", color: "#ffb020" },
        info: { bg: "rgba(0, 212, 255, 0.15)", color: "#00d4ff" }
    };
    const c = colors[type] || colors.info;
    toast.style.background = c.bg;
    toast.style.color = c.color;

    document.body.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = "0";
        toast.style.transform = "translateX(20px)";
        toast.style.transition = "all 0.3s ease";
        setTimeout(() => toast.remove(), 300);
    }, 3500);
}


async function fetchWhitelist(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/whitelist`, { signal });
        if (!res.ok) return;
        const rows = await res.json();
        const list = document.getElementById("whitelistList");
        if (!list) return;
        if (!rows.length) {
            list.innerHTML = "<li>no authorized address.</li>";
            return;
        }
        list.innerHTML = rows.map((row) =>
            `<li><strong>${esc(row.label || "VIP")}</strong>${esc(row.address)}</li>`
        ).join("");
    } catch (err) {
        console.error("Error loading whitelist:", err);
    }
}

async function fetchDevnetReadiness(showToastResult = false) {
    try {
        const res = await safeFetch(`${API_BASE}/api/devnet/readiness`);
        if (!res.ok) return;
        const data = await res.json();
        const summary = document.getElementById("devnetReadinessSummary");
        const list = document.getElementById("devnetChecksList");
        if (summary) {
            const rpcOk = data.rpc && data.rpc.reachable;
            summary.textContent = data.ready_for_local_mock
                ? `Mock local OK · Broadcast=${data.broadcast_enabled} · RPC ${rpcOk ? "online" : "offline/read"} · Mainnet blocked`
                : `Blocks: ${(data.blocking_failures || []).join(", ") || "unknown"}`;
            summary.classList.toggle("ready", Boolean(data.ready_for_local_mock));
        }
        if (list) {
            list.innerHTML = (data.checks || []).map((c) =>
                `<li><strong style="color:${c.ok ? "var(--accent-green)" : "var(--accent-red)"}">${c.ok ? "OK" : "NO"}</strong> ${esc(c.id)}: ${esc(c.detail)}</li>`
            ).join("");
        }
        if (showToastResult) {
            showToast(data.next_step || "Checklist updated.", data.ready_for_local_mock ? "success" : "warn");
        }
    } catch (err) {
        console.error("Error in Devnet readiness:", err);
    }
}

async function fetchProductPlans() {
    try {
        const res = await safeFetch(`${API_BASE}/api/product/plans`);
        if (!res.ok) return;
        const data = await res.json();
        const headline = document.getElementById("productHeadline");
        if (headline) headline.textContent = data.value_proposition || "";

        const grid = document.getElementById("plansGrid");
        if (grid) {
            grid.innerHTML = (data.plans || []).map((plan) => {
                const price = plan.price_usd_month === null || plan.price_usd_month === undefined
                    ? (plan.price_label || "Custom")
                    : (plan.price_usd_month === 0 ? "$0/month" : `$${esc(plan.price_usd_month)}/month`);
                const includes = (plan.includes || []).slice(0, 4).map((i) => `<li>• ${esc(i)}</li>`).join("");
                return `<div class="plan-card"><h4>${esc(plan.name)}</h4><div class="plan-price">${esc(price)}</div><ul>${includes}</ul></div>`;
            }).join("");
        }

        const forbidden = document.getElementById("forbiddenPathsList");
        if (forbidden) {
            forbidden.innerHTML = (data.forbidden_paths || []).map((f) =>
                `<li><strong style="color:var(--accent-red)">NO</strong> ${esc(f.title)} — ${esc(f.reason)}</li>`
            ).join("");
        }
    } catch (err) {
        console.error("Error loading plans:", err);
    }
}

async function exportAuditLogs() {
    try {
        if (!ensureOperatorToken()) return;
        const res = await safeFetch(`${API_BASE}/api/audit/export`, {
            headers: { "X-Operator-Token": getOperatorToken() },
        });
        if (!res.ok) {
            showToast("Failed to export audit.", "error");
            return;
        }
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "conway-audit-export.json";
        document.body.appendChild(link);
        link.click();
        link.remove();
        URL.revokeObjectURL(url);
        showToast("Audit exported.", "success");
    } catch (err) {
        showToast("Error exporting audit.", "error");
    }
}

async function verifyAuditChain(showResult = true) {
    try {
        const res = await safeFetch(`${API_BASE}/api/audit/verify`);
        if (!res.ok) return;
        const data = await res.json();
        const auditEl = document.getElementById("auditStatus");
        if (auditEl) {
            auditEl.innerText = data.ok ? `Intact (${data.count})` : `failed #${data.broken_at}`;
            auditEl.style.color = data.ok ? "var(--accent-green)" : "var(--accent-red)";
        }
        if (showResult) {
            showToast(data.ok ? "Hash-chain intact." : `failed audit: ${data.message}`, data.ok ? "success" : "error");
        }
    } catch (err) {
        const auditEl = document.getElementById("auditStatus");
        if (auditEl) auditEl.innerText = "Unavailable";
    }
}

// ===== HELPERS =====
async function fetchAllSafe() {
    if(_globalAbortController) _globalAbortController.abort();
    _globalAbortController = new AbortController();
    const signal = _globalAbortController.signal;
    try {
        await Promise.all([
            fetchAgentStatus(signal),
            fetchTasks(signal),
            fetchTransactions(signal),
            fetchLogs(signal),
            verifyAuditChain(false),
            fetchWhitelist(signal),
            fetchEconomySummary(signal),
            fetchCatalog(signal),
            fetchBalanceHistory(false, signal),
            fetchRadarSummary(false, signal),
            fetchSecurityPosture(false, signal)
        ]);
    } catch(err){}
}
function fetchAll_unused() {
    fetchAgentStatus();
    fetchTasks();
    fetchTransactions();
    fetchLogs();
    verifyAuditChain(false);
    fetchWhitelist();
    fetchEconomySummary();
    fetchCatalog();
}

async function fetchEconomySummary(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/economy/dashboard/v2`, { signal });
        if (!res.ok) return;
        const d = await res.json();

        // Helper: set element text, never convert UNKNOWN/UNMEASURED/null to $0
        const setText = (id, text) => {
            const el = document.getElementById(id);
            if (el) el.innerText = text != null ? String(text) : "N/A";
        };
        const setMoney = (id, val, prefix="$") => {
            const el = document.getElementById(id);
            if (!el) return;
            if (val === null || val === undefined) { el.innerText = "N/A"; return; }
            const n = Number(val);
            el.innerText = prefix + n.toFixed(4);
            el.style.color = n < 0 ? "var(--accent-red)" : (n > 0 ? "var(--accent-green)" : "var(--text-color)");
        };
        const setHealth = (id, state) => {
            const el = document.getElementById(id);
            if (!el) return;
            const colorMap = {
                "HEALTHY":  "var(--accent-green)",
                "MODERATE": "var(--accent-cyan)",
                "STRESSED": "var(--accent-amber)",
                "CRITICAL": "var(--accent-red)",
                "UNKNOWN":  "var(--text-muted)"
            };
            el.innerText = state || "UNKNOWN";
            el.style.color = colorMap[state] || "var(--text-muted)";
        };

        // ── REAL API field names (verified against /api/economy/dashboard/v2 response) ──
        // available_real_liquidity_usdc, virtual_seed_usdc, measured_costs_usdc,
        // measured_profit_usdc, realized_revenue_usdc, accounts_receivable_usdc,
        // runway_days_measured, runway_status, financial_health, unmeasured_cost_categories, security

        // Level 1: Core Metrics
        setMoney("dashAvailableLiquidity", d.available_real_liquidity_usdc);
        setMoney("dashVirtualSeed",        d.virtual_seed_usdc);
        setMoney("dashMeasuredProfit",     d.measured_profit_usdc);

        const cats = d.unmeasured_cost_categories || [];
        setText("dashUnmeasuredCosts", cats.length > 0 ? cats.join(", ") : "None");

        // Runway — never fake INSUFFICIENT_DATA as a number
        const rs = d.runway_status || "UNKNOWN";
        const rdEl = document.getElementById("dashRunwayDays");
        if (rdEl) {
            if (rs === "MEASURED" && d.runway_days_measured != null) {
                rdEl.innerText = d.runway_days_measured.toFixed(1) + " days";
                rdEl.style.color = d.runway_days_measured < 14 ? "var(--accent-red)" : "var(--accent-green)";
            } else {
                rdEl.innerText = "N/A";
                rdEl.style.color = "var(--text-muted)";
            }
        }
        setText("dashRunwayStatus", rs);

        setHealth("dashFinancialHealth", d.financial_health);

        // data_confidence derived from unmeasured categories
        const confidence = cats.length === 0 ? "HIGH" : (cats.length <= 2 ? "PARTIAL" : "LOW");
        setText("dashDataConfidence", confidence);

        // Level 2: Revenue Pipeline — each value from real backend
        setMoney("pipeAR",      d.accounts_receivable_usdc);
        setMoney("pipeRevenue", d.realized_revenue_usdc);
        setMoney("pipeCosts",   d.measured_costs_usdc);
        setMoney("pipeProfit",  d.measured_profit_usdc);

        _markFetched();
    } catch (err) {
        if (err.name !== 'AbortError') {
            console.error("economy dashboard v2 error", err);
            _markFetchError();
        }
        // GATE 4: Do NOT erase existing DOM values — retain last known data.
        // The freshness bar will indicate stale/offline state instead.
    }
}

// ===== MARKETPLACE CATALOG =====
async function fetchCatalog(signal) {
    try {
        const res = await safeFetch(`${API_BASE}/api/catalog`, { signal });
        if (!res.ok) return;
        const data = await res.json();
        
        const container = document.getElementById("catalogList");
        if (!container) return;
        
        if (!data.capabilities || data.capabilities.length === 0) {
            container.innerHTML = '<div class="log-line info">No capability available.</div>';
            return;
        }

        container.innerHTML = data.capabilities.map(cap => `
            <div class="card" style="min-width: 300px; padding: 15px; border-left: 4px solid var(--accent-cyan);">
                <h4 style="margin-top:0; color:var(--accent-cyan);"><i class="fa-solid fa-bolt"></i> ${esc(cap.name)}</h4>
                <p style="font-size:0.9rem; margin-bottom:1rem; color:var(--text-muted);">${esc(cap.description)}</p>
                <div style="font-size:0.8rem; margin-bottom:1rem;">
                    <div><strong>Work Type:</strong> ${esc(cap.work_type)}</div>
                    <div><strong>Output:</strong> ${esc(cap.delivery_type)}</div>
                    <div><strong>Assets:</strong> ${esc(cap.supported_assets.join(", "))}</div>
                    <div><strong>Pricing:</strong> ${esc(cap.pricing_status)}</div>
                </div>
                <button class="btn-primary btn-request-cap" data-capability-id="${esc(cap.capability_id)}" style="width:100%; padding:8px;">Request Work</button>
            </div>
        `).join("");
        container.querySelectorAll(".btn-request-cap").forEach((el) => {
            el.addEventListener("click", () => openRequestModal(el.dataset.capabilityId || ""));
        });
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error("Error loading catalog", err);
        const container = document.getElementById("catalogList");
        if (container && container.innerHTML.includes("Loading")) {
            container.innerHTML = '<div class="log-line error">\u26a0 Catalog unavailable \u2014 backend offline. Reconnecting automatically\u2026</div>';
        }
    }
}

async function openRequestModal(capabilityId) {
    const modal = document.getElementById("requestWorkModal");
    if (!modal) return;
    try {
        const credentials = await getCatalogClientCredentials();
        const clientField = document.getElementById("reqClientId");
        if (clientField) {
            clientField.value = credentials.client_id;
            clientField.readOnly = true;
        }
        document.getElementById("reqCapabilityId").value = capabilityId;
        modal.style.display = "flex";
    } catch (_err) {
        showToast("Could not establish a secure client identity. Try again.", "error");
    }
}

function closeRequestModal() {
    const modal = document.getElementById("requestWorkModal");
    if (modal) modal.style.display = "none";
}

async function submitRequest(event) {
    event.preventDefault();
    const submitBtn = event.target.querySelector('button[type="submit"]');
    if (submitBtn.disabled) return;
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<i class="fa-solid fa-spinner fa-spin"></i> Submitting...';

    const objective = document.getElementById("reqObjective").value;
    const requestedOutput = document.getElementById("reqOutput").value;
    const agreedPrice = parseFloat(document.getElementById("reqPrice").value);
    const agreedAsset = document.getElementById("reqAsset").value;

    try {
        const credentials = await getCatalogClientCredentials();
        const clientId = credentials.client_id;
        const clientField = document.getElementById("reqClientId");
        if (clientField) clientField.value = clientId;
        const res = await safeFetch(`${API_BASE}/api/catalog/research/request`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-Client-ID": credentials.client_id,
                "X-Client-Token": credentials.client_token
            },
            body: JSON.stringify({
                client_id: clientId,
                objective: objective,
                requested_output: requestedOutput,
                agreed_price: agreedPrice,
                agreed_asset: agreedAsset
            })
        });

        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            showToast(`Error: ${err.detail || "failed request"}`, "error");
            return;
        }
        
        const data = await res.json();
        showToast("Work request created! (PENDING). Task ID: " + data.task_id, "success");
        closeRequestModal();
        fetchAllSafe();
    } catch (err) {
        showToast("Connection error.", "error");
    } finally {
        submitBtn.disabled = false;
        submitBtn.innerHTML = 'Submit Read-Only Request';
    }
}



let _isRunEconomyDemo = false;
async function runEconomyDemo() {
    if (_isRunEconomyDemo) return;
    const ok = confirm("Create mock charged mission ($100 revenue, costs/reserve/profit)? No on-chain transfer.");
    if (!ok) return;
    _isRunEconomyDemo = true;
    try {
        const res = await apiFetch(`/api/tasks`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                title: "Generate market report for the client ($100 service)",
                client_fee_usd: 100,
                is_simulated: true
            })
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            showToast(`Error: ${err.detail || "Economic mission failed"}`, "error");
            return;
        }
        showToast("Charged mission completed. See buckets and chart.", "success");
        fetchAllSafe();
    } catch (err) {
        showToast("Agent connection error.", "error");
    } finally {
        _isRunEconomyDemo = false;
    }
}

// PHASE_15C3 → Phase 16: withdrawOwnerProfit() — active staged withdrawal.
// CONTRACT_STATUS: OK — POST /api/economy/withdraw is registered in
// api/routes_economy.py (operator-auth required) and stages the tx into the
// human approval queue (guardrails quarantine; the auto-executor refuses
// OWNER_PROFIT_WITHDRAWAL). economy.apply_owner_withdrawal() books the ledger
// entry only after human approval (the old dead-code path no longer exists).
async function withdrawOwnerProfit() {
    const raw = prompt("Agent profit amount to withdraw (USDC):");
    if (raw === null) return;
    const amount = parseFloat(raw);
    if (!Number.isFinite(amount) || amount <= 0) {
        showToast("Invalid withdrawal amount.", "error");
        return;
    }
    try {
        const res = await apiFetch(`/api/economy/withdraw`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ amount }),
        });
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            showToast(`Withdrawal failed: ${formatApiDetail(err.detail)}`, "error");
            return;
        }
        showToast("Withdrawal staged \u2014 awaiting human approval.", "success");
        fetchAllSafe();
    } catch (err) {
        showToast(err.message || "Agent connection error.", "error");
    }
}

// ── PHASE 35: Continuous Autonomy Loop (Solana-devnet-only) ─────────────────
let _autonomyLastData = null;

function _fmtAutonomyAgo(epochSec) {
    if (!epochSec) return "—";
    const diff = Math.max(0, Date.now() / 1000 - epochSec);
    if (diff < 60) return `${Math.floor(diff)}s ago`;
    if (diff < 3600) return `${Math.floor(diff / 60)}m ${Math.floor(diff % 60)}s ago`;
    return `${Math.floor(diff / 3600)}h ${Math.floor((diff % 3600) / 60)}m ago`;
}

function _autonomyMonoRows(rows) {
    return `<div style="font-family:'JetBrains Mono',monospace; font-size:0.8em; line-height:1.9;">${
        rows.map(([k, v, color]) =>
            `<div style="display:flex; justify-content:space-between; gap:1rem; border-bottom:1px dotted #222;">
                <span style="color:var(--text-muted);">${esc(k)}</span>
                <span style="color:${_safeCssColor(color)}; text-align:right;">${esc(v)}</span>
            </div>`).join("")
    }</div>`;
}

function renderAutonomyStatus(data) {
    _autonomyLastData = data;
    const body = document.getElementById("autonomyBody");
    const enabledBadge = document.getElementById("autonomyEnabledBadge");
    const runtimeBadge = document.getElementById("autonomyRuntimeBadge");
    const balanceBadge = document.getElementById("autonomyBalanceBadge");
    if (!body) return;

    const hdrBanner = document.getElementById("hdrAutonomyBanner");
    if (hdrBanner) {
        if (data.enabled) {
            const running = !!(data.runtime && data.runtime.running);
            hdrBanner.textContent = running ? "(AUTONOMY ON · LIVE)" : "(AUTONOMY ON · IDLE)";
            hdrBanner.style.color = running ? "var(--accent-green)" : "var(--accent-amber)";
        } else {
            hdrBanner.textContent = "(AUTONOMY OFF)";
            hdrBanner.style.color = "var(--accent-red)";
        }
    }

    if (enabledBadge) {
        if (data.enabled) {
            enabledBadge.textContent = "AUTONOMY: ON";
            enabledBadge.style.color = "var(--accent-green)";
            enabledBadge.style.borderColor = "var(--accent-green)";
        } else {
            enabledBadge.textContent = "AUTONOMY: OFF";
            enabledBadge.style.color = "var(--accent-red)";
            enabledBadge.style.borderColor = "var(--accent-red)";
        }
    }
    if (runtimeBadge) {
        const rt = data.runtime || {};
        const running = !!rt.running;
        runtimeBadge.textContent = `LOOP: ${running ? "RUNNING" : "STOPPED"}`;
        runtimeBadge.style.color = running ? "var(--accent-green)" : "var(--accent-amber)";
        runtimeBadge.style.borderColor = running ? "var(--accent-green)" : "var(--accent-amber)";
    }
    if (balanceBadge) {
        const lb = data.live_balance;
        balanceBadge.textContent = lb
            ? `USDC: ${Number(lb.usdc_balance ?? 0).toFixed(4)}${lb.onchain_read ? " (on-chain)" : " (db)"}`
            : "USDC: —";
    }

    if (!data.enabled) {
        body.innerHTML = `
            <p style="color:var(--text-muted); font-style:italic;">
                Autonomous loop disabled by policy. To enable (devnet-only):
                <code style="color:var(--accent-cyan);">AUTONOMY_ENABLED=true</code> +
                <code style="color:var(--accent-cyan);">DEVNET_AUTONOMY_ENABLED=true</code> and restart.
            </p>
            ${_autonomyMonoRows([
                ["NETWORK", data.network || "—"],
                ["KILL SWITCH (DEVNET_AUTONOMY_ENABLED)", String(data.kill_switch), data.kill_switch ? "var(--accent-green)" : "var(--accent-red)"],
                ["SIMULATION_MODE", String(data.simulation_mode)],
                ["BROADCAST", data.broadcast_enabled ? "ENABLED" : "BLOCKED", data.broadcast_enabled ? "var(--accent-amber)" : "var(--accent-red)"],
                ["HUMAN APPROVAL", String(data.human_approval_required)],
                ["WAKE PENDING", String(data.wake?.pending ?? 0)],
            ])}`;
        return;
    }

    const rt = data.runtime || {};
    const lc = rt.last_cycle || {};
    const lb = data.live_balance;
    const rows = [
        ["RUNNING", String(rt.running), rt.running ? "var(--accent-green)" : "var(--accent-amber)"],
        ["UPTIME", rt.uptime_seconds != null ? `${Math.floor(rt.uptime_seconds)}s` : "—"],
        ["CYCLES", String(rt.cycle_count ?? 0)],
        ["CONSECUTIVE ERRORS", String(rt.consecutive_errors ?? 0), (rt.consecutive_errors ?? 0) > 0 ? "var(--accent-amber)" : "var(--accent-green)"],
        ["BACKOFF", rt.backoff_remaining_seconds ? `${rt.backoff_remaining_seconds}s remaining` : "none"],
        ["LAST CYCLE", lc.at ? _fmtAutonomyAgo(lc.at) : (rt.last_cycle_at ? _fmtAutonomyAgo(rt.last_cycle_at) : "—")],
        ["└ Trigger", String(lc.triggered_by ?? "—")],
        ["└ Task", String(lc.task_id ?? "—")],
        ["└ Tier / Status", `${lc.tier ?? "—"} / ${lc.final_status ?? (lc.skipped ? "SKIPPED" : "—")}`],
        ["└ Cognitive cost", lc.cost_usd != null ? `$${Number(lc.cost_usd).toFixed(6)}` : "—"],
        ["└ Errorr", lc.error ? String(lc.error).slice(0, 120) : "none", lc.error ? "var(--accent-red)" : "var(--accent-green)"],
        ["LIVE BALANCE (USDC)", lb ? Number(lb.usdc_balance ?? 0).toFixed(6) : "—", "var(--accent-green)"],
        ["LIVE BALANCE (SOL)", lb ? Number(lb.sol_balance ?? 0).toFixed(6) : "—"],
        ["└ Source", lb ? (lb.onchain_read ? `ON-CHAIN (${_capability?.network || 'network unknown'} RPC)` : "Persisted DB (RPC unavailable)") : "—",
            lb?.onchain_read ? "var(--accent-green)" : "var(--accent-amber)"],
        ["WAKE PENDING", String(data.wake?.pending ?? 0)],
        ["└ Last event", data.wake?.last_event ? `#${data.wake.last_event.id} ${data.wake.last_event.source}: ${String(data.wake.last_event.reason).slice(0, 60)}` : "—"],
    ];
    body.innerHTML = _autonomyMonoRows(rows);
}

async function fetchAutonomyStatus(signal) {
    try {
        const resp = await safeFetch(`${API_BASE}/api/autonomy/status`, { signal });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        renderAutonomyStatus(data);
    } catch (err) {
        if (err && err.name === "AbortError") return;
        const body = document.getElementById("autonomyBody");
        if (body && !_autonomyLastData) {
            body.innerHTML = `<p style="color:var(--accent-amber); font-style:italic;">
                ⚠️ Autonomy telemetry unavailable (${esc(err && err.message ? err.message : err)}).</p>`;
        }
    }
}

async function loadAutonomyStatus() {
    await fetchAutonomyStatus();
}

async function forceAutonomyWake() {
    const token = getOperatorToken();
    if (!token) {
        showToast("⚠️ Authenticate the operator before forcing a wake.", "warn");
        return;
    }
    try {
        const resp = await safeFetch(`${API_BASE}/api/autonomy/wake`, {
            method: "POST",
            headers: { "X-Operator-Token": token },
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok) {
            showToast(`⚡ Wake #${data.event_id} scheduled — the loop will run shortly.`, "success");
            await fetchAutonomyStatus();
        } else {
            showToast(`⛔ Failed to schedule wake (${resp.status}): ${data.detail || "—"}`, "error");
        }
    } catch (err) {
        showToast(`⛔ Network error forcing wake: ${err.message}`, "error");
    }
}

// ── PHASE_18F: Human Approval Queue ──────────────────────────────────────────
let _pendingApprovalTxId = null;
let _pendingApprovalMeta = null;
let _approvalTxById = Object.create(null);

async function loadApprovalQueue() {
    const token = getOperatorToken();
    const body = document.getElementById("approvalQueueBody");
    const countBadge = document.getElementById("approvalQueueCount");
    if (!body) return;

    if (!token) {
        body.innerHTML = `<p style="color:var(--accent-amber); font-style:italic;">
            ⚠️ Operator not authenticated. Save the session in the authentication box above.</p>`;
        return;
    }

    body.innerHTML = `<p style="color:var(--text-muted);">Loading...</p>`;
    try {
        const resp = await fetch(`${API_BASE}/api/transactions/pending-approval`, {
            headers: { "X-Operator-Token": token }
        });
        if (resp.status === 401 || resp.status === 503) {
            body.innerHTML = `<p style="color:var(--accent-red);">⛔ ${esc(resp.status)}: Invalid or unconfigured operator token.</p>`;
            if (countBadge) countBadge.textContent = "— pending";
            return;
        }
        const data = await resp.json();
        const txs = data.transactions || [];
        if (countBadge) countBadge.textContent = `${txs.length} pending`;

        _approvalTxById = Object.create(null);
        if (txs.length === 0) {
            body.innerHTML = `<p style="color:var(--accent-green); font-style:italic;">✓ No transaction pending approval.</p>`;
            return;
        }

        body.innerHTML = txs.map(tx => {
            const txKey = String(tx.id || "");
            _approvalTxById[txKey] = tx;
            const created = new Date(tx.timestamp * 1000).toLocaleString("en-US");
            const rawDest = tx.recipient || "—";
            const shortDest = rawDest.length > 20 ? rawDest.slice(0, 8) + "..." + rawDest.slice(-8) : rawDest;
            return `
            <div id="txcard-${esc(tx.id)}" style="background:#111; border:1px solid var(--accent-amber); border-radius:8px; padding:1rem; margin-bottom:1rem; font-family:'JetBrains Mono',monospace; font-size:0.82em;">
                <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.5rem;">
                    <span style="color:var(--accent-amber); font-weight:700;">${esc(tx.id)}</span>
                    <span class="badge mode-badge" style="color:var(--accent-amber); border-color:var(--accent-amber);">${esc(tx.status)}</span>
                </div>
                <div style="display:grid; grid-template-columns:1fr 1fr; gap:0.3rem 1rem; color:var(--text-secondary); margin-bottom:0.8rem;">
                    <span>Type: <strong style="color:var(--text-primary);">${esc(tx.tx_type || tx.token || "—")}</strong></span>
                    <span>Amount: <strong style="color:var(--accent-cyan);">${esc(tx.amount)} ${esc(tx.token || "SOL")}</strong></span>
                    <span>Agent: <strong style="color:var(--text-primary);">${esc(tx.agent_id || "—")}</strong></span>
                    <span>Created: <strong style="color:var(--text-primary);">${esc(created)}</strong></span>
                    <span style="grid-column:span 2;">Destination: <strong style="color:var(--text-primary);" title="${esc(rawDest)}">${esc(shortDest)}</strong></span>
                </div>
                <div style="display:flex; gap:0.75rem;">
                    <button class="btn-approve-tx" data-tx-id="${esc(tx.id)}"
                            style="padding:6px 18px; background:var(--accent-amber); color:#000; border:none; border-radius:6px; font-weight:700; cursor:pointer; font-size:0.9em;">
                        <i class="fa-solid fa-check"></i> APPROVE
                    </button>
                    <button class="btn-review-tx" data-tx-id="${esc(tx.id)}"
                            style="padding:6px 18px; background:transparent; color:var(--accent-cyan); border:1px solid var(--accent-cyan); border-radius:6px; cursor:pointer; font-size:0.9em;">
                        <i class="fa-solid fa-eye"></i> REVIEW
                    </button>
                </div>
            </div>`;
        }).join("");
        body.querySelectorAll(".btn-approve-tx").forEach((el) => {
            el.addEventListener("click", () => {
                const tx = _approvalTxById[el.dataset.txId || ""];
                if (tx) openApprovalModal(tx);
            });
        });
        body.querySelectorAll(".btn-review-tx").forEach((el) => {
            el.addEventListener("click", () => reviewTx(el.dataset.txId || ""));
        });
    } catch (err) {
        body.innerHTML = `<p style="color:var(--accent-red);">Error loading queue: ${esc(err && err.message ? err.message : err)}</p>`;
        if (countBadge) countBadge.textContent = "— pending";
    }
}

function reviewTx(txId) {
    showToast(`TX ${txId}: awaiting manual approval. Check the details above before approving.`, "info");
}

function openApprovalModal(tx) {
    _pendingApprovalTxId = tx.id;
    _pendingApprovalMeta = tx;
    const modal = document.getElementById("approvalModal");
    const modalBody = document.getElementById("approvalModalBody");
    if (!modal || !modalBody) return;
    const dest = esc(tx.recipient || "—");
    modalBody.innerHTML = `
        <div>Transaction ID: <strong>${esc(tx.id)}</strong></div>
        <div>Type: <strong>${esc(tx.tx_type || tx.token)}</strong></div>
        <div>Amount: <strong style="color:var(--accent-cyan);">${esc(tx.amount)} ${esc(tx.token || "SOL")}</strong></div>
        <div>Destination: <strong style="word-break:break-all;">${dest}</strong></div>
        <div>Status before: <strong>${esc(tx.status)}</strong></div>
    `;
    modal.style.display = "flex";
}

function closeApprovalModal() {
    _pendingApprovalTxId = null;
    _pendingApprovalMeta = null;
    const modal = document.getElementById("approvalModal");
    if (modal) modal.style.display = "none";
}

async function confirmApprove() {
    const txId = _pendingApprovalTxId;
    if (!txId) return;

    const token = getOperatorToken();
    if (!token) {
        showToast("Operator not authenticated.", "warn");
        closeApprovalModal();
        return;
    }

    const btn = document.getElementById("confirmApproveBtn");
    if (btn) { btn.disabled = true; btn.textContent = "Aprovando..."; }

    try {
        const resp = await fetch(`${API_BASE}/api/approve-tx`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
                "X-Operator-Token": token
            },
            body: JSON.stringify({ transaction_id: txId })
        });
        const data = await resp.json();
        if (!resp.ok) {
            showToast(`Error ${resp.status}: ${data.detail || "failed"}`, "error");
        } else {
            showToast(`✓ Transaction ${txId} approved. Status: ${data.transaction?.status || "COMPLETED"}`, "success");
            closeApprovalModal();
            await loadApprovalQueue();
        }
    } catch (err) {
        showToast(`Network error: ${err.message}`, "error");
    } finally {
        if (btn) { btn.disabled = false; btn.textContent = "APPROVE"; }
    }
}

// ===== LIVESTREAM ENGINE (Phase M3) =====
let _activeStreamSessionId = null;
// Mensaje que está siendo generado por el LLM. El polling NO debe
// pisarlo (no está aún en recent_chat_interactions del servidor).
let _pendingChat = null;

async function fetchLivestreamStatus(signal) {
    try {
        // Chat roda em loop proprio rapido (5s): resposta aparece sem
        // esperar o polling global de 15s. Sem signal: nao e abortado.
        const res = await safeFetch(`${API_BASE}/api/livestream/status`, signal ? { signal } : { timeout: 8000 });
        if (!res.ok) return;
        const data = await res.json();
        renderLivestreamPanel(data);
    } catch (err) {
        if (err.name !== 'AbortError') console.error('Livestream fetch error:', err);
    }
}

// Loop dedicado do chat: atualiza so o painel livestream a cada 5s,
// independente do polling global (15s). Corrige a sensacao de "chat parado".
setInterval(() => { fetchLivestreamStatus(); }, 5000);

function renderLivestreamPanel(data) {
    const statusBadge = document.getElementById('liveStatusBadge');
    const viewersEl = document.getElementById('liveViewers');
    const sessionEl = document.getElementById('liveSessionId');
    const tokenEl = document.getElementById('liveTokenSymbol');
    const titleEl = document.getElementById('liveTitle');
    const bondingEl = document.getElementById('liveBonding');
    const chatFeed = document.getElementById('liveChatFeed');

    if (!statusBadge) return;

    if (data.active) {
        _activeStreamSessionId = data.session_id;
        statusBadge.textContent = '🟢 LIVE';
        statusBadge.style.color = '#4ade80';
        statusBadge.style.borderColor = '#4ade80';
        if (viewersEl) viewersEl.textContent = `👀 ${data.viewers_count || 0} viewers`;
        if (sessionEl) sessionEl.textContent = data.session_id || '—';
        if (tokenEl) tokenEl.textContent = `$${data.token_symbol || 'CONWAY'}`;
        if (titleEl) titleEl.textContent = data.title || '—';
        if (bondingEl) bondingEl.textContent = `${((data.bonding_pct || 0) * 100).toFixed(1)}%`;

        // Render chat messages
        if (chatFeed && data.recent_chat_interactions && data.recent_chat_interactions.length > 0) {
            let html = '';
            [...data.recent_chat_interactions].reverse().forEach(chat => {
                const time = new Date(chat.timestamp * 1000).toLocaleTimeString();
                html += `<div style="margin-bottom:8px; padding:6px; border-left:2px solid #c084fc; background:rgba(192,132,252,0.04);">`;
                html += `<div style="color:#c084fc; font-weight:600;">@${esc(chat.username)} <span style="color:#666; font-weight:400; font-size:0.8em;">${esc(time)}</span></div>`;
                html += `<div style="color:#aaa; margin:2px 0;">${esc(chat.message)}</div>`;
                html += `<div style="color:#4ade80;">🤖 ${esc(chat.response)}</div>`;
                html += `</div>`;
            });
            // El mensaje en proceso NO está aún en el servidor: el polling
            // lo reinserta para que el chat no parezca "congelado".
            if (_pendingChat && !data.recent_chat_interactions.some(c => c.message === _pendingChat.msg && c.username === _pendingChat.username)) {
                html += `<div style="margin-bottom:8px; padding:6px; border-left:2px solid #f59e0b; background:rgba(245,158,11,0.05);">`
                    + `<div style="color:#c084fc; font-weight:600;">@${esc(_pendingChat.username)} <span style="color:#666; font-weight:400; font-size:0.8em;">ahora</span></div>`
                    + `<div style="color:#aaa; margin:2px 0;">${esc(_pendingChat.msg)}</div>`
                    + `<div style="color:#4ade80;">🤖 analizando... <span style="color:#666; font-size:0.75em;">(el modelo local puede tardar ~15s en frío)</span></div>`
                    + `</div>`;
            }
            chatFeed.innerHTML = html;
            chatFeed.scrollTop = chatFeed.scrollHeight;
        }
    } else {
        statusBadge.textContent = '⚫ OFFLINE';
        statusBadge.style.color = '#888';
        statusBadge.style.borderColor = '#444';
        if (viewersEl) viewersEl.textContent = '👀 0 viewers';
        if (sessionEl) sessionEl.textContent = '—';
        if (titleEl) titleEl.textContent = 'No active stream';
        if (bondingEl) bondingEl.textContent = '0%';
        if (chatFeed) chatFeed.innerHTML = '<div style="color:#666; padding:8px;">No active stream. Start a stream to begin broadcasting.</div>';
    }
}

async function sendLiveChat() {
    const input = document.getElementById('liveChatInput');
    const btn = document.getElementById('liveChatSendBtn');
    const msg = (input.value || '').trim();
    if (!msg) return;

    // La sesion puede no estar cargada aun (el primer fetch de status
    // es async). Nunca abortar el envio por eso: recuperala y reintenta.
    if (!_activeStreamSessionId) {
        try {
            const res = await safeFetch(`${API_BASE}/api/livestream/status`, { timeout: 10000 });
            if (res.ok) {
                const data = await res.json();
                if (data.active) _activeStreamSessionId = data.session_id;
            }
        } catch (err) { /* se reporta abajo */ }
        if (!_activeStreamSessionId) {
            showToast('No active stream session', 'error');
            return;
        }
    }

    btn.disabled = true;
    btn.textContent = '⏳ ...';
    const username = 'viewer_' + Math.random().toString(36).slice(2, 6);
    const nowStr = new Date().toLocaleTimeString();

    // Feedback INSTANTANEO: el mensaje aparece en el feed ya, sin esperar
    // al ciclo de polling (15s). El polling lo re-renderiza despues.
    _pendingChat = { username, msg };
    const chatFeed = document.getElementById('liveChatFeed');
    if (chatFeed) {
        chatFeed.innerHTML += `<div style="margin-bottom:8px; padding:6px; border-left:2px solid #f59e0b; background:rgba(245,158,11,0.05);">`
            + `<div style="color:#c084fc; font-weight:600;">@${esc(username)} <span style="color:#666; font-weight:400; font-size:0.8em;">${esc(nowStr)}</span></div>`
            + `<div style="color:#aaa; margin:2px 0;">${esc(msg)}</div>`
            + `<div style="color:#4ade80;">🤖 analizando... <span style="color:#666; font-size:0.75em;">(el modelo local puede tardar ~15s en frío)</span></div>`
            + `</div>`;
        chatFeed.scrollTop = chatFeed.scrollHeight;
    }

    try {
        const res = await safeFetch(`${API_BASE}/api/livestream/chat`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                session_id: _activeStreamSessionId,
                username,
                message: msg
            }),
            timeout: 90000 // el LLM local en frío tarda ~15-20s; no estallar a los 10s
        });
        const data = await res.json();
        if (res.ok && data.ok) {
            input.value = '';
        } else {
            showToast(`Chat error: ${data.detail || 'unknown'}`, 'error');
        }
    } catch (err) {
        showToast(`Network error: ${err.message}`, 'error');
        } finally {
        btn.disabled = false;
        btn.textContent = '🎙️ SEND';
        // Refresca desde el servidor: la interacción ya está guardada
        // (o el fallback template), así desaparece el placeholder.
        _pendingChat = null;
        fetchLivestreamStatus();
    }
}
// ===== 13. ON-CHAIN BALANCE HISTORY CHART =====
async function fetchBalanceHistory(showSpinner = false, signal = null) {
    const statusEl = document.getElementById("balanceHistoryStatus");
    const msgEl = document.getElementById("balanceChartMsg");
    if (statusEl && showSpinner) statusEl.innerText = "REFRESHING...";
    try {
        const res = await safeFetch(`${API_BASE}/api/balance/history?limit=60`, { signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (!data || !data.ok) throw new Error((data && data.error) || "bad payload");
        const rows = Array.isArray(data.rows) ? data.rows : [];
        renderBalanceChart("balanceChart", rows);
        if (statusEl) {
            statusEl.innerText = rows.length ? `${rows.length} pts` : "NO DATA";
            statusEl.style.color = rows.length ? "var(--accent-green)" : "var(--accent-amber)";
            statusEl.style.borderColor = rows.length ? "var(--accent-green)" : "var(--accent-amber)";
        }
        if (msgEl) {
            if (!rows.length) {
                msgEl.innerText = "No balance snapshots yet.";
                msgEl.style.color = "#888";
            } else {
                const last = rows[rows.length - 1];
                const when = new Date((last.snapshot_at || 0) * 1000).toLocaleString();
                msgEl.innerText = `Last: ${when} · src=${last.source || "?"} · SOL ${Number(last.sol_balance).toFixed(4)} · USDC ${Number(last.usdc_balance).toFixed(2)}`;
                msgEl.style.color = "var(--accent-cyan)";
            }
        }
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error("Error fetching balance history:", err);
        if (statusEl) { statusEl.innerText = "ERROR"; statusEl.style.color = "var(--accent-red)"; statusEl.style.borderColor = "var(--accent-red)"; }
        if (msgEl) { msgEl.innerText = "Failed: " + (err && err.message ? err.message : err); msgEl.style.color = "var(--accent-red)"; }
        _markFetchError();
    }
}

function renderBalanceChart(canvasId, rows) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const ctx = canvas.getContext && canvas.getContext("2d");
    if (!ctx) return;
    const W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "rgba(0,0,0,0.25)";
    ctx.fillRect(0, 0, W, H);
    if (!rows || rows.length < 2) {
        ctx.fillStyle = "#666";
        ctx.font = "13px 'JetBrains Mono', monospace";
        ctx.textAlign = "center";
        ctx.fillText(rows && rows.length === 1 ? "Need 2+ snapshots" : "Awaiting balance snapshots...", W / 2, H / 2);
        return;
    }
    const solVals = rows.map(r => Number(r.sol_balance) || 0);
    const usdcVals = rows.map(r => Number(r.usdc_balance) || 0);
    const n = rows.length;
    const solMin = Math.min(...solVals), solMax = Math.max(...solVals);
    const usdcMin = Math.min(...usdcVals), usdcMax = Math.max(...usdcVals);
    const solRange = (solMax - solMin) || 1;
    const usdcRange = (usdcMax - usdcMin) || 1;
    const padL = 50, padR = 50, padT = 18, padB = 26;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const xOf = i => padL + (n === 1 ? 0 : (i * plotW) / (n - 1));
    const ySol = v => padT + plotH - ((v - solMin) / solRange) * plotH;
    const yUsdc = v => padT + plotH - ((v - usdcMin) / usdcRange) * plotH;
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.lineWidth = 1;
    for (let g = 0; g <= 4; g++) {
        const y = padT + (plotH * g) / 4;
        ctx.beginPath(); ctx.moveTo(padL, y); ctx.lineTo(padL + plotW, y); ctx.stroke();
    }
    ctx.strokeStyle = "#00ff88"; ctx.lineWidth = 2; ctx.beginPath();
    for (let i = 0; i < n; i++) { const x = xOf(i), y = ySol(solVals[i]); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); }
    ctx.stroke();
    ctx.strokeStyle = "#c084fc"; ctx.lineWidth = 2; ctx.beginPath();
    for (let i = 0; i < n; i++) { const x = xOf(i), y = yUsdc(usdcVals[i]); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); }
    ctx.stroke();
    ctx.font = "10px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#00ff88"; ctx.textAlign = "right";
    ctx.fillText("SOL " + solMin.toFixed(3), padL - 4, padT + plotH + 4);
    ctx.fillText("SOL " + solMax.toFixed(3), padL - 4, padT + 4);
    ctx.fillStyle = "#c084fc";
    ctx.fillText("USDC " + usdcMin.toFixed(2), padL + plotW + padR - 4, padT + plotH + 4);
    ctx.fillText("USDC " + usdcMax.toFixed(2), padL + plotW + padR - 4, padT + 4);
    ctx.fillStyle = "#666"; ctx.textAlign = "left";
    ctx.fillText(new Date((rows[0].snapshot_at || 0) * 1000).toLocaleTimeString(), padL, H - 6);
    ctx.textAlign = "right";
    ctx.fillText(new Date((rows[n - 1].snapshot_at || 0) * 1000).toLocaleTimeString(), padL + plotW, H - 6);
}



// Enter key support for chat
document.addEventListener('DOMContentLoaded', () => {
    const chatInput = document.getElementById('liveChatInput');
    if (chatInput) {
        chatInput.addEventListener('keydown', (e) => {
            if (e.key === 'Enter' || e.keyCode === 13) {
                e.preventDefault();
                sendLiveChat();
            }
        });
    }
});

// ===== 14. SOLANA RADAR SUMMARY =====
// Normalizes the backend radar snapshot (Phase14: swept/candidates/sources/
// llm are scalars + top[]) into the shape renderRadarSummary consumes.
// Pure display adapter — no Python, no money touched.
function normalizeRadarPayload(radar) {
    const r = (radar && typeof radar === "object") ? radar : {};
    const sweptRaw = r.swept;
    const didSweep = sweptRaw === true || (Array.isArray(sweptRaw) && sweptRaw.length > 0);
    const sweptArr = Array.isArray(sweptRaw) ? sweptRaw : [];
    const sweptCount = sweptArr.length
        || (typeof r.candidates === "number" ? r.candidates : 0);
    const llmRaw = r.llm;
    const llm = (llmRaw && typeof llmRaw === "object")
        ? llmRaw
        : (llmRaw === true ? { model: "llm-assisted", note: "deterministic fallback ranking" } : {});
    // Enabled is not a backend field: a recorded sweep (or explicit flag) means active.
    const enabled = typeof r.enabled === "boolean" ? r.enabled : didSweep;
    return { ...r, swept: sweptArr, sweptCount, didSweep, enabled, llm };
}

async function fetchRadarSummary(showSpinner = false, signal = null) {
    const statusEl = document.getElementById("radarStatus");
    const bodyEl = document.getElementById("radarBody");
    if (statusEl && showSpinner) statusEl.innerText = "REFRESHING...";
    try {
        const res = await safeFetch(`${API_BASE}/api/radar/summary`, { signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (!data || !data.ok) throw new Error((data && data.error) || "bad payload");
        renderRadarSummary(bodyEl, normalizeRadarPayload(data.radar || {}));
        if (statusEl) {
            const r = normalizeRadarPayload(data.radar || {});
            const sweptCount = typeof r.sweptCount === "number" ? r.sweptCount : 0;
            statusEl.innerText = r.didSweep ? `${sweptCount} swept` : "IDLE";
            statusEl.style.color = r.didSweep ? "var(--accent-green)" : "var(--accent-cyan)";
            statusEl.style.borderColor = r.didSweep ? "var(--accent-green)" : "var(--accent-cyan)";
        }
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error("Error fetching radar summary:", err);
        if (statusEl) { statusEl.innerText = "ERROR"; statusEl.style.color = "var(--accent-red)"; statusEl.style.borderColor = "var(--accent-red)"; }
        if (bodyEl) bodyEl.innerHTML = `<span style="color:var(--accent-red)">Radar unavailable: ${esc(err && err.message ? err.message : err)}</span>`;
        _markFetchError();
    }
}

function renderRadarSummary(bodyEl, radar) {
    if (!bodyEl) return;
    if (!radar || typeof radar !== "object" || Object.keys(radar).length === 0) {
        bodyEl.innerHTML = `<span style="color:#888">Radar module idle — no summary available yet.</span>`;
        return;
    }
    const swept = Array.isArray(radar.swept) ? radar.swept : [];
    const watchlist = Array.isArray(radar.watchlist) ? radar.watchlist : [];
    const sources = Array.isArray(radar.sources) ? radar.sources : [];
    const top = Array.isArray(radar.top) ? radar.top : [];
    const llm = radar.llm || {};
    const at = radar.at ? new Date(Number(radar.at) * 1000).toLocaleString() : "—";
    let html = "";
    html += `<div style="display:flex; gap:18px; flex-wrap:wrap; margin-bottom:10px;">`;
    html += `<div><strong>Status:</strong> <span style="color:var(--accent-green)">${esc(radar.status || "READY")}</span></div>`;
    html += `<div><strong>Enabled:</strong> <span style="color:${radar.enabled ? "var(--accent-green)" : "var(--accent-red)"}">${radar.enabled ? "YES" : "NO"}</span></div>`;
    html += `<div><strong>Sources:</strong> <span style="color:var(--accent-cyan)">${sources.length}</span></div>`;
    html += `<div><strong>Last sweep:</strong> <span style="color:var(--accent-cyan)">${esc(at)}</span></div></div>`;
    if (swept.length) {
        html += `<div style="margin-bottom:6px;"><strong style="color:var(--accent-amber)">Last swept (${swept.length}):</strong></div>`;
        html += `<div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(180px,1fr)); gap:6px; margin-bottom:12px;">`;
        swept.slice(0, 12).forEach(s => {
            const sym = esc(s.symbol || s.mint || "?");
            const risk = Number(s.risk_score ?? s.risk ?? 0);
            const col = risk >= 7 ? "var(--accent-red)" : risk >= 4 ? "var(--accent-amber)" : "var(--accent-green)";
            html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:5px 8px;">`;
            html += `<strong style="color:${col}">${sym}</strong> <span style="color:#888">risk ${risk.toFixed ? risk.toFixed(1) : risk}</span> <span style="color:#777">${esc(s.verdict || "")}</span></div>`;
        });
        html += `</div>`;
    }
    if (top.length) {
        html += `<div style="margin-bottom:6px;"><strong style="color:var(--accent-green)">Top ranked:</strong></div>`;
        html += `<ul style="margin:0 0 10px 18px; padding:0;">`;
        top.slice(0, 8).forEach(t => { html += `<li><strong>${esc(t.symbol || t.mint || "?")}</strong> <span style="color:#888">rank ${esc(t.rank ?? t.llm_rank ?? "?")}</span> <span style="color:#777">${esc(t.note || t.llm_note || "")}</span></li>`; });
        html += `</ul>`;
    }
    if (watchlist.length) {
        html += `<div style="margin-bottom:4px;"><strong style="color:var(--accent-purple)">Watchlist (${watchlist.length}):</strong> <span style="color:#888">${watchlist.slice(0, 6).map(m => esc(typeof m === "string" ? m : (m.symbol || m.mint || "?"))).join(", ")}${watchlist.length > 6 ? ", …" : ""}</span></div>`;
    }
    if (llm && Object.keys(llm).length) {
        html += `<div style="margin-top:4px; color:#999;">LLM: model=${esc(llm.model || "?")} note=${esc(llm.note || llm.llm_note || "")}</div>`;
    }
    if (!swept.length && !top.length && !watchlist.length) {
        html += `<div style="color:#888">No radar activity recorded yet. Run a radar sweep to populate this panel.</div>`;
    }
    bodyEl.innerHTML = html;
}

// ===== 15. MAINNET SECURITY POSTURE (read-only) =====
async function fetchSecurityPosture(showSpinner = false, signal = null) {
    const statusEl = document.getElementById("securityPostureStatus");
    const bodyEl = document.getElementById("securityPostureBody");
    if (statusEl && showSpinner) statusEl.innerText = "REFRESHING...";
    try {
        const res = await safeFetch(`${API_BASE}/api/security/posture`, { signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (!data || !data.ok) throw new Error((data && data.error) || "bad payload");
        const p = data.posture || {};
        renderSecurityPosture(bodyEl, p);
        if (statusEl) {
            const ready = !!(p.readiness && p.readiness.ready);
            statusEl.innerText = ready ? "PROTECTED" : "GATE BLOCKED";
            statusEl.style.color = ready ? "var(--accent-green)" : "var(--accent-red)";
            statusEl.style.borderColor = ready ? "var(--accent-green)" : "var(--accent-red)";
        }
    } catch (err) {
        if (err && err.name === 'AbortError') return;
        console.error("Error fetching security posture:", err);
        if (statusEl) { statusEl.innerText = "ERROR"; statusEl.style.color = "var(--accent-red)"; statusEl.style.borderColor = "var(--accent-red)"; }
        if (bodyEl) bodyEl.innerHTML = `<span style="color:var(--accent-red)">Posture unavailable: ${esc(err && err.message ? err.message : err)}</span>`;
        _markFetchError();
    }
}

function renderSecurityPosture(bodyEl, p) {
    if (!bodyEl) return;
    if (!p || typeof p !== "object" || Object.keys(p).length === 0) {
        bodyEl.innerHTML = `<span style="color:#888">No posture data yet.</span>`;
        return;
    }
    const yesno = (v, good = true) => {
        const col = v ? (good ? "var(--accent-green)" : "var(--accent-amber)") : (good ? "var(--accent-red)" : "var(--accent-green)");
        return `<span style="color:${col}; font-weight:600;">${v ? "YES" : "NO"}</span>`;
    };
    const val = (v) => `<span style="color:var(--accent-cyan);">${esc(v)}</span>`;

    const g = p.readiness || {};
    const f = p.flags || {};
    const caps = p.spend_caps_usd || {};
    const remit = p.remit || {};
    const ms = p.multisig || {};
    const sg = p.signer || {};
    const wl = p.whitelist || {};
    const la = p.learning_anchor || {};

    let html = "";
    html += `<div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(230px,1fr)); gap:8px;">`;

    // Readiness
    const gReady = !!g.ready;
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">MAINNET GATE</div>
        <div>${gReady ? '<span style="color:var(--accent-green);font-weight:600;">READY</span>' : '<span style="color:var(--accent-red);font-weight:600;">BLOCKED</span>'}
        ${Array.isArray(g.blocking) && g.blocking.length ? `<span style="color:var(--accent-red);">· ${esc(g.blocking.length)} block${g.blocking.length > 1 ? "s" : ""}</span>` : ""}</div></div>`;

    // Flags
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">NETWORK / MODE</div>
        <div>${val(f.network || "?")} · ${f.automaton_mode ? '<span style="color:var(--accent-amber);">AUTOMATON</span>' : "manual"}
        · sim ${f.simulation_mode ? "ON" : "OFF"} · broadcast ${yesno(f.broadcast_enabled)}</div></div>`;

    // Spend caps
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">SPEND CAPS (USD)</div>
        <div>tx ${val("$" + Number(caps.per_tx).toFixed(2))} · hr ${val("$" + Number(caps.hourly).toFixed(2))} · day ${val("$" + Number(caps.daily).toFixed(2))} · mo ${val("$" + Number(caps.monthly).toFixed(2))}</div></div>`;

    // Remit
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">AUTONOMOUS REMIT</div>
        <div>${yesno(remit.autonomous)} · max ${val("$" + Number(remit.max_usd_autonomous).toFixed(2))} · thresh ${val("$" + Number(remit.threshold_usdc).toFixed(2))}</div></div>`;

    // Multisig
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">MULTISIG</div>
        <div>${yesno(ms.enabled)} · req ${val(ms.required)}/N · ops ${val(ms.operators)} · ≥ ${val("$" + Number(ms.threshold_usd).toFixed(2))}</div></div>`;

    // Signer
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">SIGNER (${val(sg.scheme || "?")}${sg.allow_http_loopback ? "·loopback-ok" : ""})</div>
        <div style="color:#777; font-size:0.9em;">${esc(sg.pubkey || "")}…</div></div>`;

    // Whitelist
    const payoutWl = !!wl.payout_whitelisted;
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">WHITELIST</div>
        <div>${val(wl.total || 0)} entries · payout whitelisted ${yesno(payoutWl, false)}</div></div>`;

    // Learning anchor
    html += `<div style="background:rgba(255,255,255,0.03); border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:6px 10px;">
        <div style="color:#999;">LEARNING ANCHOR</div>
        <div>${yesno(la.enabled)} · cap ${val(Number(la.max_sol_daily || 0) + " SOL/d")}</div></div>`;

    html += `</div>`;
    bodyEl.innerHTML = html;
}

// ============================================================================
// SOLANA DEV AESTHETICS: LIVE CONSTELLATION & CONWAY CELLULAR MATRIX
// ============================================================================

function initSolanaBackground() {
    const canvas = document.getElementById("bgCanvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);

    window.addEventListener("resize", () => {
        width = canvas.width = window.innerWidth;
        height = canvas.height = window.innerHeight;
    });

    const particles = [];
    const count = Math.min(Math.floor((width * height) / 22000), 75);
    const colors = ["#9945FF", "#14F195", "#00F0FF"];

    for (let i = 0; i < count; i++) {
        particles.push({
            x: Math.random() * width,
            y: Math.random() * height,
            vx: (Math.random() - 0.5) * 0.45,
            vy: (Math.random() - 0.5) * 0.45,
            radius: Math.random() * 2 + 1,
            color: colors[Math.floor(Math.random() * colors.length)],
            alpha: Math.random() * 0.6 + 0.2,
        });
    }

    function render() {
        ctx.clearRect(0, 0, width, height);

        for (let i = 0; i < particles.length; i++) {
            const p = particles[i];
            p.x += p.vx;
            p.y += p.vy;

            if (p.x < 0) p.x = width;
            if (p.x > width) p.x = 0;
            if (p.y < 0) p.y = height;
            if (p.y > height) p.y = 0;

            ctx.beginPath();
            ctx.arc(p.x, p.y, p.radius, 0, Math.PI * 2);
            ctx.fillStyle = p.color;
            ctx.globalAlpha = p.alpha;
            ctx.fill();

            // Connect nearby nodes with Solana glowing gradients
            for (let j = i + 1; j < particles.length; j++) {
                const p2 = particles[j];
                const dx = p.x - p2.x;
                const dy = p.y - p2.y;
                const dist = Math.sqrt(dx * dx + dy * dy);

                if (dist < 130) {
                    ctx.beginPath();
                    ctx.moveTo(p.x, p.y);
                    ctx.lineTo(p2.x, p2.y);
                    const grad = ctx.createLinearGradient(p.x, p.y, p2.x, p2.y);
                    grad.addColorStop(0, p.color);
                    grad.addColorStop(1, p2.color);
                    ctx.strokeStyle = grad;
                    ctx.globalAlpha = (1 - dist / 130) * 0.25;
                    ctx.lineWidth = 0.8;
                    ctx.stroke();
                }
            }
        }
        ctx.globalAlpha = 1.0;
        requestAnimationFrame(render);
    }
    render();
}

function initConwayMiniGrid() {
    const canvas = document.getElementById("conwayMiniGrid");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const cols = 12;
    const rows = 12;
    const cellSize = 3;
    let grid = Array.from({ length: rows }, () =>
        Array.from({ length: cols }, () => (Math.random() > 0.65 ? 1 : 0))
    );

    function nextGen() {
        const next = grid.map(arr => [...arr]);
        for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
                let neighbors = 0;
                for (let i = -1; i <= 1; i++) {
                    for (let j = -1; j <= 1; j++) {
                        if (i === 0 && j === 0) continue;
                        const nr = (r + i + rows) % rows;
                        const nc = (c + j + cols) % cols;
                        neighbors += grid[nr][nc];
                    }
                }
                if (grid[r][c] === 1 && (neighbors < 2 || neighbors > 3)) next[r][c] = 0;
                else if (grid[r][c] === 0 && neighbors === 3) next[r][c] = 1;
            }
        }
        grid = next;
    }

    function draw() {
        ctx.fillStyle = "rgba(6, 6, 12, 0.4)";
        ctx.fillRect(0, 0, 36, 36);

        for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
                if (grid[r][c] === 1) {
                    ctx.fillStyle = (r + c) % 2 === 0 ? "#14F195" : "#9945FF";
                    ctx.shadowColor = "#14F195";
                    ctx.shadowBlur = 4;
                    ctx.fillRect(c * cellSize, r * cellSize, cellSize - 1, cellSize - 1);
                }
            }
        }
        nextGen();
    }

    setInterval(draw, 140);
}

// Run canvas initializers on load
if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
        initSolanaBackground();
        initConwayMiniGrid();
    });
} else {
    initSolanaBackground();
    initConwayMiniGrid();
}



