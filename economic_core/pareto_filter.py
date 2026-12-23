"""
economic_core/pareto_filter.py — Filtro 80/20 de Memecoins (MICRO-TRADE MODE)

Filosofia:
  O agente NÃO compete com baleias em tokens de alta liquidez ($5M+).
  Ele compete onde tem vantagem: memecoins recém-lançadas, micro-cap,
  com momentum real e sem concentração de supply.

  SWEET SPOT para micro-trades:
    - Liquidez: $5k – $200k  (micro-cap genuíno)
    - Volume 24h: $500 – $50k (momentum real sem manipulação óbvia)
    - Idade: 1h – 72h         (fresh launch = oportunidade)
    - Holders: 30 – 2000      (distribuição inicial real)
    - Concentração top holder: < 25%

  LIXO (80% descartado):
    - Liquidez < $500 → sem pool real (honeypot ou morto)
    - Liquidez > $500k → muito caro pra mover com micro-capital
    - Risk score >= 70 → honeypot confirmado
    - Top holder > 40% → rug pull clássico
    - Volume < $200 → morto no mercado

SCORE MÍNIMO PARA TOP 20%: >= 60 pontos (escala 0-100).
"""
from __future__ import annotations

import math
import logging
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("conway.pareto")

# ─── Parâmetros do Sweet Spot ──────────────────────────────────────────────────
PARETO_CUTOFF_SCORE  = 45      # Mínimo reduzido para permitir mais trades (Scalping/Giro Rápido)
TRASH_SCORE_CEILING  = 25      # Abaixo = TRASH_80 automático

# Filtros HARD — rejeição imediata
MIN_LIQUIDITY_USD    = 150     # Pool real mínima (Micro-cap scalping)
MAX_LIQUIDITY_USD    = 800_000 # Teto: acima disso não é micro-cap
MIN_VOLUME_24H_USD   = 50      # Volume mínimo para não ser moeda 100% morta
MAX_RISK_SCORE       = 75      # Tolerância a risco um pouco maior para giro rápido
MAX_TOP_HOLDER_PCT   = 50      # > 50% = rug pull clássico
MIN_HOLDERS          = 15      # Permitir entrar mais cedo em novos lançamentos

# Sweet spot de liquidez para pontuação máxima ($2k-$200k)
SWEET_LIQ_LOW        = 2_000
SWEET_LIQ_HIGH       = 200_000

# Pesos do score composto (somam 100)
WEIGHT_LIQUIDITY     = 25   # Liquidez no sweet spot
WEIGHT_VOLUME        = 20   # Volume real = interesse do mercado
WEIGHT_FRESHNESS     = 20   # Token fresco = oportunidade de entrada cedo
WEIGHT_DISTRIBUTION  = 20   # Supply bem distribuído
WEIGHT_RISK          = 15   # Risk score invertido


def _safe_float(val: Any, default: float = 0.0) -> float:
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def compute_pareto_score(mint: str, dex_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calcula score 0-100 para memecoins micro-cap.

    Retorna:
        {
          "score": 0-100,
          "tier": "TOP_20" | "TRASH_80" | "BORDERLINE",
          "pass": bool,
          "reasons": [...],
          "metrics": {...}
        }
    """
    reasons: List[str] = []

    # ── Coleta métricas ───────────────────────────────────────────────────────
    liq            = _safe_float(dex_data.get("liquidity_usd")
                                 or dex_data.get("total_liquidity_usd"))
    vol            = _safe_float(dex_data.get("volume_24h")
                                 or dex_data.get("volume_usd_24h"))
    top_holder_pct = _safe_float(dex_data.get("top_holder_concentration")
                                 or dex_data.get("top_holder_pct"))
    holder_count   = int(_safe_float(dex_data.get("holder_count")))
    age_hours      = _safe_float(dex_data.get("age_hours")
                                 or dex_data.get("pair_age_hours"))
    risk_score     = _safe_float(dex_data.get("risk_score"))  # 0-100, maior=pior

    metrics = {
        "liquidity_usd":  liq,
        "volume_24h":     vol,
        "top_holder_pct": top_holder_pct,
        "holder_count":   holder_count,
        "age_hours":      age_hours,
        "risk_score_raw": risk_score,
    }

    # ── Filtros HARD (rejeição imediata → TRASH_80) ───────────────────────────
    if risk_score >= MAX_RISK_SCORE:
        return {"score": 0, "tier": "TRASH_80", "pass": False,
                "reasons": [f"HONEYPOT_RISK:{risk_score:.0f}"], "metrics": metrics}

    if liq < MIN_LIQUIDITY_USD:
        return {"score": 0, "tier": "TRASH_80", "pass": False,
                "reasons": [f"DEAD_POOL:{liq:.0f}USD<{MIN_LIQUIDITY_USD}"], "metrics": metrics}

    if liq > MAX_LIQUIDITY_USD:
        return {"score": 0, "tier": "TRASH_80", "pass": False,
                "reasons": [f"WHALE_TERRITORY:{liq:.0f}USD>{MAX_LIQUIDITY_USD}"], "metrics": metrics}

    if vol < MIN_VOLUME_24H_USD:
        return {"score": 0, "tier": "TRASH_80", "pass": False,
                "reasons": [f"DEAD_VOLUME:{vol:.0f}USD<{MIN_VOLUME_24H_USD}"], "metrics": metrics}

    if top_holder_pct > MAX_TOP_HOLDER_PCT and top_holder_pct > 0:
        return {"score": 0, "tier": "TRASH_80", "pass": False,
                "reasons": [f"RUG_RISK:{top_holder_pct:.1f}%>{MAX_TOP_HOLDER_PCT}%"], "metrics": metrics}

    if holder_count > 0 and holder_count < MIN_HOLDERS:
        return {"score": 0, "tier": "TRASH_80", "pass": False,
                "reasons": [f"FEW_HOLDERS:{holder_count}<{MIN_HOLDERS}"], "metrics": metrics}

    # ── Score composto (chegam aqui só tokens que passaram nos hard filters) ──
    score = 0.0

    # 1. Liquidez no sweet spot (0-25):
    #    $5k-$200k é o sweet spot → score máximo
    #    Muito abaixo ($500-$5k) → penalidade parcial
    #    Muito acima (já filtrado acima, mas bordas: $200k-$500k) → penalidade
    if liq <= 0:
        liq_score = 0.0
    elif liq < SWEET_LIQ_LOW:
        # $500-$5k: crescente mas penalizado
        liq_score = WEIGHT_LIQUIDITY * 0.4 * math.log10(liq / MIN_LIQUIDITY_USD + 1) / math.log10(11)
    elif liq <= SWEET_LIQ_HIGH:
        # $5k-$200k: sweet spot — pontuação máxima normalizada
        normalized = (liq - SWEET_LIQ_LOW) / (SWEET_LIQ_HIGH - SWEET_LIQ_LOW)
        # Pico no meio ($50k-$100k)
        bell = 1.0 - abs(normalized - 0.5) * 0.4
        liq_score = WEIGHT_LIQUIDITY * bell
    else:
        # $200k-$500k: já na borda de whale territory
        excess = (liq - SWEET_LIQ_HIGH) / (MAX_LIQUIDITY_USD - SWEET_LIQ_HIGH)
        liq_score = WEIGHT_LIQUIDITY * max(0, 0.5 - excess * 0.5)
    score += liq_score

    # 2. Volume 24h (0-20): momentum real
    #    $200-$50k = range saudável para micro-cap
    if vol >= MIN_VOLUME_24H_USD:
        vol_cap = 50_000.0
        vol_norm = min(1.0, math.log10(vol / MIN_VOLUME_24H_USD + 1) / math.log10(vol_cap / MIN_VOLUME_24H_USD + 1))
        vol_score = WEIGHT_VOLUME * vol_norm
    else:
        vol_score = 0.0
    score += vol_score

    # 3. Freshness (0-20): token fresco = oportunidade de entrada cedo
    #    Ideal: 1h-24h de vida (pump ativo)
    #    > 72h começa a perder urgência
    #    < 1h = muito cedo (snipers ainda dominam)
    if age_hours <= 0:
        fresh_score = WEIGHT_FRESHNESS * 0.3  # sem dado = neutro-baixo
    elif age_hours < 1:
        # < 1h: snipers ainda no topo, muito arriscado
        fresh_score = WEIGHT_FRESHNESS * 0.1
    elif age_hours <= 6:
        # 1h-6h: sweet spot de freshness (pump em andamento)
        fresh_score = WEIGHT_FRESHNESS * 1.0
    elif age_hours <= 24:
        # 6h-24h: ainda fresco, bom
        decay = 1.0 - (age_hours - 6) / 18 * 0.3
        fresh_score = WEIGHT_FRESHNESS * decay
    elif age_hours <= 72:
        # 24h-72h: aceitável, momentum pode persistir
        decay = 0.7 - (age_hours - 24) / 48 * 0.4
        fresh_score = WEIGHT_FRESHNESS * max(0.3, decay)
    else:
        # > 72h: "velho" para micro-cap
        fresh_score = WEIGHT_FRESHNESS * 0.2
    score += fresh_score

    # 4. Distribuição de supply (0-20): menor concentração = melhor
    if top_holder_pct > 0:
        # 0-10% = excelente, 10-25% = ok, 25-40% = limite (já filtrado acima)
        dist_score = WEIGHT_DISTRIBUTION * max(0, 1 - top_holder_pct / 40)
    else:
        dist_score = WEIGHT_DISTRIBUTION * 0.5  # sem dado = neutro
    score += dist_score

    # 5. Risk invertido (0-15)
    risk_inv_score = WEIGHT_RISK * max(0, 1 - risk_score / 100)
    score += risk_inv_score

    score = round(min(100, max(0, score)), 1)

    if score >= PARETO_CUTOFF_SCORE:
        tier = "TOP_20"
        pass_filter = True
        reasons.append(f"MICRO_CAP_QUALITY:{score} liq={liq:.0f} vol={vol:.0f} age={age_hours:.1f}h")
    elif score >= TRASH_SCORE_CEILING:
        tier = "BORDERLINE"
        pass_filter = False
        reasons.append(f"BORDERLINE:{score}")
    else:
        tier = "TRASH_80"
        pass_filter = False
        reasons.append(f"LOW_SCORE:{score}")

    return {
        "score": score,
        "tier": tier,
        "pass": pass_filter,
        "reasons": reasons,
        "metrics": metrics,
    }


def rank_candidates(
    candidates: List[Dict[str, Any]],  # [{"mint": ..., "dex_data": {...}}]
    max_results: int = 5,
) -> Dict[str, Any]:
    """
    Aplica filtro 80/20 micro-cap e retorna TOP 20% por score.
    Ordena por freshness × volume (momentum) e não só por score bruto.
    """
    scored: List[Tuple[float, Dict]] = []
    trash_count = 0

    for item in candidates:
        mint     = item.get("mint", "")
        dex_data = item.get("dex_data", {})
        result   = compute_pareto_score(mint, dex_data)
        result["mint"] = mint

        if result["pass"]:
            # Boost de momentum: tokens com volume/liquidez ratio alto sobem
            vol  = result["metrics"].get("volume_24h", 0)
            liq  = result["metrics"].get("liquidity_usd", 1)
            momentum = min(2.0, vol / max(liq, 1))  # vol/liq ratio, capped em 2x
            adjusted = result["score"] * (1 + momentum * 0.15)
            scored.append((adjusted, result))
        else:
            trash_count += 1
            log.debug("[PARETO] TRASH_80 %s | %s", mint[:16], result["reasons"])

    scored.sort(key=lambda x: x[0], reverse=True)
    top = [r for _, r in scored[:max_results]]

    log.info(
        "[PARETO] %d candidatos → %d micro-cap TOP-20%% | %d lixo descartado (%.1f%%)",
        len(candidates), len(top), trash_count,
        trash_count / max(1, len(candidates)) * 100,
    )

    return {
        "top_candidates": top,
        "total_scanned":  len(candidates),
        "trash_filtered": trash_count,
        "passed_filter":  len(top),
        "filter_rate":    f"{(trash_count / max(1, len(candidates)) * 100):.1f}%",
    }


__all__ = [
    "compute_pareto_score",
    "rank_candidates",
    "PARETO_CUTOFF_SCORE",
    "TRASH_SCORE_CEILING",
    "MIN_LIQUIDITY_USD",
    "MAX_LIQUIDITY_USD",
]
