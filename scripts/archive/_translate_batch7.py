import pathlib

REPL = {
    "product/pilot_kit.py": [
        ("Cockpit seguro para agentes com aprovação humana",
         "Safe cockpit for agents with human approval"),
        ("Pilot $149/mês · até 3 agentes mock · auditoria · onboarding 1 call",
         "Pilot $149/month - up to 3 mock agents - audit - 1-call onboarding"),
        ("Custódia de fundos", "Fund custody"),
        ("ROI / retorno garantido", "ROI / guaranteed returns"),
        ("Trading automático sem risco", "Risk-free automated trading"),
        ("Piloto 30 dias no ambiente local/VM do cliente. Invoice mensal. Sem Mainnet.",
         "30-day pilot in the client's local/VM environment. Monthly invoice. No Mainnet."),
        ("Oi {Nome},\\n\\n", "Hi {Name},\\n\\n"),
        ("Vi que vocês operam fluxos com USDC/ops cripto. Estamos abrindo 3 vagas de design partner ",
         "I saw you run USDC/crypto ops flows. We are opening 3 design-partner slots "),
        ("no Conway: painel de agente com fila de aprovação, whitelist e auditoria — em simulação ",
         "in Conway: an agent dashboard with approval queue, whitelist and audit - in safe "),
        ("segura (sem Mainnet).\\n\\n", "simulation (no Mainnet).\\n\\n"),
        ("Plano Pilot: $149/mês, até 3 agentes, onboarding em 1 call.\\n\\n",
         "Pilot plan: $149/month, up to 3 agents, onboarding in 1 call.\\n\\n"),
        ("Se fizer sentido, marco 20 min esta semana para uma demo de 5 minutos ",
         "If it makes sense, I can book 20 min this week for a 5-minute demo "),
        ("(tarefa → aprovação → log auditável).\\n\\n",
         "(task -> approval -> auditable log).\\n\\n"),
        ("Abs,\\n{Seu nome}", "Best,\\n{Your name}"),
        ("Time 2–15 com ops/finops?", "Team of 2-15 with ops/finops?"),
        ("Precisam de aprovação humana?", "Need human approval?"),
        ("Aceitam começar em mock (sem Mainnet)?", "OK to start in mock (no Mainnet)?"),
        ("Pedem ROI garantido / bot rico?", "Asking for guaranteed ROI / rich bot?"),
        ("não — desqualificar", "no - disqualify"),
        ("Dia 0: invoice Pilot + alinhamento de escopo", "Day 0: Pilot invoice + scope alignment"),
        ("Dia 1: call 30 min + tokens operador", "Day 1: 30-min call + operator tokens"),
        ("Dia 2: deploy local/VM", "Day 2: local/VM deploy"),
        ("Dia 3: demo 2 USDC + export auditoria", "Day 3: 2-USDC demo + audit export"),
        ("Dia 5: checklist Devnet Prep (read-only)", "Day 5: Devnet Prep checklist (read-only)"),
        ("Dia 7: feedback + renovação mês 2", "Day 7: feedback + month-2 renewal"),
        ("Conway Pilot — Agent Cockpit (software SaaS)", "Conway Pilot — Agent Cockpit (SaaS software)"),
        ("mock/devnet-prep · sem Mainnet · sem custódia · sem garantia de rendimento",
         "mock/devnet-prep - no Mainnet - no custody - no yield guarantee"),
    ],
    "agent_core/auto_executor.py": [
        ("Auto-exec parou: {len(quarantined)} transação(ões) acima do limite autônomo — aprovação humana necessária.",
         "Auto-exec paused: {len(quarantined)} transaction(s) above the autonomous limit - human approval required."),
    ],
    "agent_core/inference_router.py": [
        ("# OPENAI_API_KEY global do SO pode existir; se o endpoint é NVIDIA,",
         "# A global OPENAI_API_KEY may exist; when the endpoint is NVIDIA,"),
        ("# a chave de referência é a NVIDIA_API_KEY (mesma regra do adapter).",
         "# the reference key is NVIDIA_API_KEY (same rule as the adapter)."),
    ],
    "agent_core/llm_adapter.py": [
        ("# OPENAI_API_KEY global no SO (o load_dotenv NÃO sobrescreve vars já",
         "# Global OPENAI_API_KEY in the OS (load_dotenv does NOT override existing vars"),
        ("# existentes). Quando o endpoint é NVIDIA, a chave de referência é a",
         "# When the endpoint is NVIDIA, the reference key is the"),
    ],
    "llm/client.py": [
        ("# Uma OPENAI_API_KEY global do SO pode existir e ter precedência sobre",
         "# A global OPENAI_API_KEY may exist and take precedence over"),
        ("# o .env; quando o endpoint é NVIDIA, a chave certa é a NVIDIA_API_KEY.",
         "# the .env; when the endpoint is NVIDIA, the right key is NVIDIA_API_KEY."),
    ],
}
for rel, pairs in REPL.items():
    p = pathlib.Path(rel)
    if not p.exists():
        print(f"MISSING {rel}")
        continue
    text = p.read_text(encoding="utf-8")
    orig = text
    for old, new in pairs:
        if old in text:
            text = text.replace(old, new)
    if text != orig:
        p.write_text(text, encoding="utf-8")
        print(f"UPDATED {rel}")
    else:
        print(f"NO-CHANGE {rel}")
print("part7 done")