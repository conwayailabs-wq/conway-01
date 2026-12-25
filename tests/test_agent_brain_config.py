from pathlib import Path


def test_agent_brain_knowledge_and_sol_strategy_are_active_by_default():
    code = (Path(__file__).resolve().parents[1] / "config.py").read_text(encoding="utf-8")
    for flag in [
        "AGENT_OPS_BRIEFING",
        "SELF_KNOWLEDGE_ENABLED",
        "INCOME_LEARNER_ENABLED",
        "SOLANA_SIGHT_ENABLED",
        "SOL_FIRST_STRATEGY_ENABLED",
    ]:
        assert f'os.getenv("{flag}", "true")' in code, f"{flag} must default to 'true' in config.py"
