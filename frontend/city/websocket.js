/**
 * frontend/city/websocket.js
 * Real-time /ws/city client with presence tracking, heartbeat pings,
 * and live event notifications for 3D Metropolis spectators.
 */
export function createCityWebSocketClient({ onEvent } = {}) {
  let ws = null;
  let heartbeatTimer = null;
  let reconnectTimer = null;
  let httpFallbackTimer = null;
  let reconnectAttempts = 0;
  let isIntentionallyClosed = false;
  let currentSpectators = 1;
  let lastStateHash = "";
  let presenceInFlight = false;

  // On public tunnel domains (conwayagent.net), the Public Gateway is a strict HTTP reverse proxy
  // without WebSocket stream upgrade. We route presence through /api/city/presence polling directly
  // to avoid native browser console connection warnings.
  const isPublicTunnel = typeof window !== "undefined" && window.location.hostname.includes("conwayagent.net");

  function nextBackoffDelayMs(attempt) {
    const exp = Math.min(1000 * Math.pow(2, Math.max(0, attempt - 1)), 30000);
    const jitter = Math.floor(Math.random() * Math.min(1500, Math.max(250, exp * 0.25)));
    return Math.min(30000, exp + jitter);
  }

  async function pollHttpPresence() {
    if (typeof document !== "undefined" && document.hidden) return;
    if (presenceInFlight) return;
    presenceInFlight = true;
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort("presence timeout"), 6000) : null;
    try {
      const res = await fetch("/api/city/presence", ctrl ? { signal: ctrl.signal } : {});
      if (res.ok) {
        const data = await res.json();
        currentSpectators = Number(data.spectators ?? data.spectator_count ?? 1);
        if (data.state_hash && data.state_hash !== lastStateHash) {
          lastStateHash = String(data.state_hash);
          if (typeof onEvent === "function") {
            onEvent({ type: "state_delta", state_hash: lastStateHash, mode: "http_poll" });
          }
        }
        if (typeof onEvent === "function") {
          onEvent({ type: "presence", spectators: currentSpectators, mode: "http_poll" });
        }
      }
    } catch (_err) {
      // Ignore background network polling error
    } finally {
      if (timer) clearTimeout(timer);
      presenceInFlight = false;
    }
  }

  function connect() {
    isIntentionallyClosed = false;

    if (isPublicTunnel || typeof WebSocket === "undefined") {
      if (!httpFallbackTimer) {
        pollHttpPresence();
        httpFallbackTimer = setInterval(pollHttpPresence, 30000);
      }
      if (typeof onEvent === "function") {
        onEvent({ type: "ws_status", connected: true, mode: "http_presence" });
      }
      return;
    }

    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host;
    const url = `${proto}//${host}/ws/city`;

    try {
      ws = new WebSocket(url);

      ws.onopen = () => {
        reconnectAttempts = 0;
        if (httpFallbackTimer) {
          clearInterval(httpFallbackTimer);
          httpFallbackTimer = null;
        }
        if (typeof onEvent === "function") {
          onEvent({ type: "ws_status", connected: true });
        }
        clearInterval(heartbeatTimer);
        heartbeatTimer = setInterval(() => {
          if (ws && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping", time: Date.now() }));
          }
        }, 25000);
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === "presence" || data.type === "init") {
            currentSpectators = Number(data.spectators ?? data.spectator_count ?? 1);
          }
          if (data.state_hash) {
            if (data.state_hash === lastStateHash && data.type === "state_delta") {
              return;
            }
            lastStateHash = String(data.state_hash);
          }
          if (typeof onEvent === "function") {
            onEvent(data);
          }
        } catch (_e) {
          if (event.data === "pong" && typeof onEvent === "function") {
            onEvent({ type: "pong" });
          }
        }
      };

      ws.onerror = (_err) => {
        // Suppress uncaught console noise
      };

      ws.onclose = () => {
        clearInterval(heartbeatTimer);
        if (typeof onEvent === "function") {
          onEvent({ type: "ws_status", connected: false });
        }
        if (!isIntentionallyClosed) {
          reconnectAttempts++;
          if (!httpFallbackTimer) {
            pollHttpPresence();
            httpFallbackTimer = setInterval(pollHttpPresence, 30000);
          }
          const delay = nextBackoffDelayMs(reconnectAttempts);
          clearTimeout(reconnectTimer);
          reconnectTimer = setTimeout(() => {
            if (typeof document !== "undefined" && document.hidden) {
              reconnectTimer = setTimeout(connect, 5000);
              return;
            }
            connect();
          }, delay);
        }
      };
    } catch (err) {
      if (!isIntentionallyClosed) {
        if (!httpFallbackTimer) {
          pollHttpPresence();
          httpFallbackTimer = setInterval(pollHttpPresence, 30000);
        }
      }
    }
  }

  connect();

  return {
    get connected() {
      return Boolean(ws && ws.readyState === WebSocket.OPEN);
    },
    get spectators() {
      return currentSpectators;
    },
    get lastStateHash() {
      return lastStateHash;
    },
    connect,
    send(payload) {
      if (ws && ws.readyState === WebSocket.OPEN) {
        const msg = typeof payload === "string" ? payload : JSON.stringify(payload);
        ws.send(msg);
        return true;
      }
      return false;
    },
    disconnect() {
      isIntentionallyClosed = true;
      clearInterval(heartbeatTimer);
      clearTimeout(reconnectTimer);
      if (httpFallbackTimer) {
        clearInterval(httpFallbackTimer);
        httpFallbackTimer = null;
      }
      if (ws) {
        ws.close();
        ws = null;
      }
    },
  };
}
