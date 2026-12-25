"""
cognitive_index
===============
Procedural Cognitive Reasoning Index (CRI) engine with 7 domains,
IRT 2PL Computerized Adaptive Testing (CAT), anonymous calibration,
and server-side anti-fraud session management.

Non-clinical estimation only.
"""
from __future__ import annotations

MATURITY = "BETA"
BETA_NOTE_PT = "BETA: mais preciso na faixa intermediária; extremos têm menos precisão."
BETA_NOTE_EN = "BETA: most accurate in the mid-range; extreme scores have lower precision."

DISCLAIMER_PT = (
    "Estimativa não clínica. Pontuação em escala 100/15 só vira percentil "
    "quando houver dados de calibração suficientes."
)
DISCLAIMER_EN = (
    "Non-clinical estimate. Scores on the 100/15 scale only map to percentiles "
    "once sufficient empirical calibration data is collected."
)
PRIVACY_NOTICE_PT = (
    "Privacidade: armazenamos apenas ID de sessão aleatório, hash SHA-256 do token, "
    "idioma, modo (human/agent — declarado), respostas e tempos por item. A calibração anônima não "
    "grava IP, nome, e-mail ou carteira. Retenção e expurgo: sessões (>30 dias) e registros "
    "de rate limit (>60s) são apagados automaticamente na inicialização do servidor e a cada "
    "nova sessão criada (sem cron externo); dados anônimos de calibração permanecem até limpeza administrativa."
)
PRIVACY_NOTICE_EN = (
    "Privacy: we store only a random session ID, SHA-256 token hash, language, mode "
    "(human/agent — self-declared), item responses, and response times. Anonymous calibration stores no IP, "
    "name, email, or wallet. Retention & purge: sessions (>30 days) and rate-limit hits (>60s) are "
    "automatically purged on server startup and on each new session creation (no external cron); "
    "anonymous calibration data is kept until administrative purge."
)

FEATURE_STATUSES = {
    "procedural_item_bank_7_domains": "LIVE",
    "adaptive_cat_2pl_irt": "LIVE",
    "server_side_antifraud_sessions": "LIVE",
    "agent_openapi_json_api": "LIVE",
    "free_cri_in_agent_card": "LIVE",
    "web_ui_pt_en_share_card": "LIVE",
    "anonymous_item_calibration_store": "PRE-LAUNCH",
    "synthetic_1000_respondent_benchmark": "LIVE",
    "x402_paid_cri_receipt": "PLANNED",
    "empirical_population_norms_percentiles": "PLANNED",
    "clinical_validation_study": "PLANNED",
}

__all__ = [
    "MATURITY",
    "BETA_NOTE_PT",
    "BETA_NOTE_EN",
    "DISCLAIMER_PT",
    "DISCLAIMER_EN",
    "PRIVACY_NOTICE_PT",
    "PRIVACY_NOTICE_EN",
    "FEATURE_STATUSES",
]

