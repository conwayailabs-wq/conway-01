"""Macro Oracle — Global Financial Context for Memecoin Trading

Provides a real-time pulse of the global macroeconomic environment.
Reads S&P 500, DXY (US Dollar Index), and Bitcoin.
Calculates a 'macro_climate' (Risk-On, Neutral, Risk-Off).
"""
from __future__ import annotations

import logging
import math
import time
from typing import Any, Dict

try:
    import yfinance as yf
except ImportError:
    yf = None

from database import log_audit

log = logging.getLogger(__name__)

# Cache to avoid hammering Yahoo Finance
_CACHE: Dict[str, Any] = {}
_CACHE_TTL = 3600  # 1 hour

def _get_ticker_change(ticker: str) -> float:
    """Get the 24h/recent percentage change of a ticker using yfinance."""
    if yf is None:
        return 0.0
    try:
        tk = yf.Ticker(ticker)
        hist = tk.history(period="5d")
        if hist.empty or len(hist) < 2:
            return 0.0
        # Calculate % change from previous close to current/latest close
        prev_close = float(hist['Close'].iloc[-2])
        latest_close = float(hist['Close'].iloc[-1])
        if not (math.isfinite(prev_close) and math.isfinite(latest_close)) or prev_close <= 0.0:
            return 0.0
        pct_change = ((latest_close - prev_close) / prev_close) * 100.0
        return pct_change if math.isfinite(pct_change) else 0.0
    except Exception as exc:
        log.warning("Failed to fetch yfinance data for %s: %s", ticker, exc)
        return 0.0

def get_macro_climate() -> Dict[str, Any]:
    """Return the current macro climate.
    
    Risk-On: SP500 up, DXY down/stable, BTC up.
    Risk-Off: SP500 down, DXY up, BTC down.
    """
    now = time.time()
    if _CACHE and (now - _CACHE.get("timestamp", 0)) < _CACHE_TTL:
        return _CACHE["data"]

    # If yfinance isn't installed, fail-closed to NEUTRAL so we don't break the agent
    if yf is None:
        return {
            "climate": "NEUTRAL", 
            "reason": "yfinance not installed", 
            "sp500_pct": 0, 
            "dxy_pct": 0, 
            "btc_pct": 0
        }

    sp500_pct = _get_ticker_change("^GSPC")
    dxy_pct = _get_ticker_change("DX-Y.NYB")
    btc_pct = _get_ticker_change("BTC-USD")

    # Simple heuristic
    score = 0
    # SP500 is risk proxy
    if sp500_pct > 0.5:
        score += 1
    elif sp500_pct < -0.5:
        score -= 1
        
    # BTC is crypto proxy
    if btc_pct > 1.0:
        score += 1
    elif btc_pct < -1.0:
        score -= 1

    # DXY is inverse risk proxy (Dollar strong = Risk off)
    if dxy_pct > 0.3:
        score -= 1
    elif dxy_pct < -0.3:
        score += 1

    if score >= 1:
        climate = "RISK_ON"
    elif score <= -1:
        climate = "RISK_OFF"
    else:
        climate = "NEUTRAL"

    data = {
        "climate": climate,
        "score": score,
        "sp500_pct": round(sp500_pct, 2),
        "dxy_pct": round(dxy_pct, 2),
        "btc_pct": round(btc_pct, 2),
        "reason": f"SP500={sp500_pct:.2f}%, DXY={dxy_pct:.2f}%, BTC={btc_pct:.2f}%",
        "timestamp": now
    }
    
    _CACHE["data"] = data
    _CACHE["timestamp"] = now
    
    log_audit("MACRO_ORACLE", "INFO", f"Global Climate updated: {climate} ({data['reason']})")
    
    return data
