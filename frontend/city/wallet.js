/**
 * frontend/city/wallet.js
 * Read-only wallet module: zero-signing address inspection for Phantom, Solflare,
 * Backpack and Web3 browsers. Cross-references plots and Machine Passports.
 * Sprint G: uses ETag/If-None-Match for /api/city/state to avoid redundant payloads.
 */
export function createReadOnlyWalletController({ onStateChange } = {}) {
  let connectedPubkey = null;
  let walletName = "Solana";
  let ownedPlots = [];
  let passportInfo = null;
  let _cityStateETag = null;   // cached ETag for bandwidth delta
  let _cityStateLast = null;   // last parsed state (reused on 304)

  function _shorten(pk) {
    if (!pk || pk.length < 10) return pk || "";
    return `${pk.slice(0, 4)}...${pk.slice(-4)}`;
  }

  const _B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
  function _encodeBase58(bytes) {
    if (!bytes || !bytes.length) return "";
    const digits = [0];
    for (let i = 0; i < bytes.length; i++) {
      let carry = bytes[i];
      for (let j = 0; j < digits.length; j++) {
        carry += digits[j] << 8;
        digits[j] = carry % 58;
        carry = (carry / 58) | 0;
      }
      while (carry > 0) {
        digits.push(carry % 58);
        carry = (carry / 58) | 0;
      }
    }
    let out = "";
    for (let i = 0; i < bytes.length && bytes[i] === 0; i++) out += "1";
    for (let i = digits.length - 1; i >= 0; i--) out += _B58[digits[i]];
    return out;
  }

  function _getSolanaProvider() {
    if (window.backpack && window.backpack.isBackpack) return window.backpack;
    if (window.solflare && window.solflare.isSolflare) return window.solflare;
    if (window.solana) return window.solana;
    return null;
  }

  async function _lookupCitizenAssets(pubkey) {
    ownedPlots = [];
    passportInfo = null;
    if (!pubkey) return;

    try {
      // Sprint G: ETag/304 delta cache — avoids resending full payload when nothing changed
      const headers = {};
      if (_cityStateETag) headers["If-None-Match"] = _cityStateETag;
      const res = await fetch("/api/city/state", { headers });
      if (res.status === 304 && _cityStateLast) {
        // Nothing changed — reuse last cached state silently
      } else if (res.ok) {
        _cityStateETag = res.headers.get("ETag") || null;
        _cityStateLast = await res.json();
      }
      const state = _cityStateLast;
      if (state) {
        const plots = state.plots || [];
        ownedPlots = plots.filter(
          (p) =>
            p.occupied &&
            (p.owner_passport_id === pubkey ||
              (p.payout_wallet && p.payout_wallet.toLowerCase() === pubkey.toLowerCase()))
        );
      }
    } catch (e) {
      console.warn("[conway-wallet] Asset lookup failed:", e);
    }
  }

  function _notify() {
    if (typeof onStateChange === "function") {
      onStateChange({
        connected: Boolean(connectedPubkey),
        publicKey: connectedPubkey,
        shortAddress: _shorten(connectedPubkey),
        walletName,
        ownedPlots,
        hasPlots: ownedPlots.length > 0,
        passportInfo,
      });
    }
  }

  return {
    getPublicKey: () => connectedPubkey,
    getShortAddress: () => _shorten(connectedPubkey),
    getOwnedPlots: () => ownedPlots,
    isConnected: () => Boolean(connectedPubkey),

    async connectReadOnly() {
      // 1. Detect Solana provider
      let provider = null;
      if (window.backpack && window.backpack.isBackpack) {
        provider = window.backpack;
        walletName = "Backpack";
      } else if (window.solflare && window.solflare.isSolflare) {
        provider = window.solflare;
        walletName = "Solflare";
      } else if (window.solana && window.solana.isPhantom) {
        provider = window.solana;
        walletName = "Phantom";
      } else if (window.solana) {
        provider = window.solana;
        walletName = "Solana";
      }

      if (!provider || typeof provider.connect !== "function") {
        // Fallback: check EVM window.ethereum read-only
        if (window.ethereum && typeof window.ethereum.request === "function") {
          try {
            const accounts = await window.ethereum.request({ method: "eth_accounts" });
            if (accounts && accounts.length > 0) {
              connectedPubkey = accounts[0];
              walletName = "Ethereum";
              await _lookupCitizenAssets(connectedPubkey);
              _notify();
              return { connected: true, publicKey: connectedPubkey, walletName };
            }
            const reqAccounts = await window.ethereum.request({ method: "eth_requestAccounts" });
            if (reqAccounts && reqAccounts.length > 0) {
              connectedPubkey = reqAccounts[0];
              walletName = "Ethereum";
              await _lookupCitizenAssets(connectedPubkey);
              _notify();
              return { connected: true, publicKey: connectedPubkey, walletName };
            }
          } catch (_e) {
            // User rejected or unavailable
          }
        }
        return { connected: false, reason: "No Web3 wallet detected (Phantom, Solflare, Backpack)" };
      }

      try {
        const resp = await provider.connect({ onlyIfTrusted: false });
        connectedPubkey = resp?.publicKey?.toString?.() || null;
        if (connectedPubkey) {
          await _lookupCitizenAssets(connectedPubkey);
        }
        _notify();
        return { connected: Boolean(connectedPubkey), publicKey: connectedPubkey, walletName };
      } catch (err) {
        return { connected: false, reason: err?.message || "Connection rejected by user" };
      }
    },

    disconnect() {
      connectedPubkey = null;
      ownedPlots = [];
      passportInfo = null;
      _notify();
    },

    async signPassportAction(action, passportId) {
      const pid = String(passportId || "").trim();
      if (!pid) return {};
      const provider = _getSolanaProvider();
      if (!provider || typeof provider.signMessage !== "function") {
        throw new Error("Connect your Solana wallet (Phantom/Solflare/Backpack) to sign this passport action.");
      }
      if (!connectedPubkey && typeof provider.connect === "function") {
        const resp = await provider.connect({ onlyIfTrusted: false });
        connectedPubkey = resp?.publicKey?.toString?.() || null;
      }
      const ts = Math.floor(Date.now() / 1000);
      const msg = new TextEncoder().encode(`conway-city|${action}|${pid}|${ts}`);
      const signed = await provider.signMessage(msg, "utf8");
      const sigBytes = signed?.signature ? new Uint8Array(signed.signature) : new Uint8Array(signed);
      return {
        "X-Passport-Timestamp": String(ts),
        "X-Passport-Signature": _encodeBase58(sigBytes),
      };
    },
  };
}
