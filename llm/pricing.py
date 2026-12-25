# Cost per 1 million tokens
PRICING_TABLE = {
    "gpt-4o": {
        "input": 5.00,
        "output": 15.00
    },
    "gpt-4o-mini": {
        "input": 0.15,
        "output": 0.60
    },
    "mock-model-1": {
        "input": 0.10,
        "output": 0.20
    },
    # NVIDIA NIM catalog (estimates — order-of-magnitude per 1M tokens).
    # Real NIM pricing varies by deployment; these are conservative figures
    # so the cognitive budget is never under-estimated.
    "meta/llama-3.1-8b-instruct": {
        "input": 0.25,
        "output": 0.25
    },
    "mistralai/mistral-large-2-instruct": {
        "input": 2.00,
        "output": 6.00
    },
    "nvidia/llama-3.1-nemotron-70b-instruct": {
        "input": 0.50,
        "output": 0.50
    },
    "deepseek-ai/deepseek-v4-flash-0731": {
        "input": 0.25,
        "output": 0.70
    },
    # Verified working on this operator's NVIDIA key (openai/gpt-oss-20b):
    "openai/gpt-oss-20b": {
        "input": 0.30,
        "output": 0.90
    },
    # --- Local Ollama models (LLM_PROVIDER=ollama): inference runs on this
    # machine and costs exactly $0.00. This mirrors
    # agent_core.llm_adapter.OllamaProviderAdapter, which hardcodes cost = 0.0
    # for local inference ("Ollama entries have costPer1kInput=0,
    # costPer1kOutput=0"). These entries MUST exist: without them
    # calculate_cost() fails CLOSED on the live LLM_MODEL_NAME=llama3.2:3b,
    # because the hosted-model "/" fallback never matches a flat Ollama tag.
    # Every agent.py planning call therefore raised
    # "CONFIGURATION_ERROR: Unknown model 'llama3.2:3b'".
    "llama3.2:1b": {"input": 0.0, "output": 0.0},
    "llama3.2:3b": {"input": 0.0, "output": 0.0},
    "qwen2.5:3b": {"input": 0.0, "output": 0.0},
    "qwen3:1.7b": {"input": 0.0, "output": 0.0},
    "qwen3:4b": {"input": 0.0, "output": 0.0},
    "qwen3:8b": {"input": 0.0, "output": 0.0},
    "gemma3:1b": {"input": 0.0, "output": 0.0},
    "gemma4:12b": {"input": 0.0, "output": 0.0},
}

# Conservative fallback (per 1M tokens) for any other OpenAI-compatible hosted
# model (NVIDIA NIM / together / fireworks style "provider/model" ids). Only
# used when the model id contains "/", so genuinely unknown flat ids still
# fail closed.
FALLBACK_PRICE_PER_1M = {
    "input": 1.00,
    "output": 2.00,
}

def calculate_cost(model_name: str, input_tokens: int, output_tokens: int) -> float:
    """Calculate exact cost deterministically based on tokens used."""
    pricing = PRICING_TABLE.get(model_name)
    if pricing is None and "/" in model_name:
        pricing = FALLBACK_PRICE_PER_1M
    if not pricing:
        raise ValueError(f"CONFIGURATION_ERROR: Unknown model '{model_name}'. Cost cannot be determined.")
    
    input_cost = (input_tokens / 1_000_000.0) * pricing["input"]
    output_cost = (output_tokens / 1_000_000.0) * pricing["output"]
    return input_cost + output_cost
