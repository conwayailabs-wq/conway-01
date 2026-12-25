import json
import time
import urllib.request
import urllib.error
from typing import Optional, Type
from pydantic import BaseModel

from .provider import BaseLLMProvider
from .models import LLMResponse
from .pricing import calculate_cost

class OpenAIProvider(BaseLLMProvider):
    """Real OpenAI provider using stdlib urllib to remain lightweight."""
    
    def __init__(self, api_key: str, model_name: str = "gpt-4o-mini", base_url: str = "", timeout: Optional[float] = None):
        if not api_key:
            raise ValueError("CONFIGURATION_ERROR: OPENAI_API_KEY is required for OpenAIProvider.")
        self.api_key = api_key
        self.model_name = model_name
        # Project LLM policy (llm/local_llm_gate.py): this class is only the
        # OpenAI-compatible PROTOCOL client for the LOCAL Ollama server. It
        # never targets api.openai.com or any hosted endpoint: the base URL
        # must be passed explicitly and must be loopback.
        from urllib.parse import urlparse

        base = (base_url or "").strip()
        host = (urlparse(base).hostname or "") if base else ""
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(
                "CONFIGURATION_ERROR: OpenAI-compatible client requires an explicit "
                "loopback base_url (local Ollama only; hosted LLM providers are not supported)."
            )
        self.endpoint = (
            base
            if base.endswith("/chat/completions")
            else f"{base.rstrip('/')}/chat/completions"
        )
        # Hosted providers answer well under 15s, so that stays the default.
        # Local inference (Ollama) needs a far larger budget: the first call
        # must also load the weights into RAM. Callers that know their backend
        # pass the codebase's OLLAMA_TIMEOUT_SEC / LLM_TIMEOUT_SEC convention.
        self.timeout = float(timeout) if timeout else 15.0

    def generate_completion(
        self, 
        system_prompt: str, 
        user_prompt: str, 
        response_format: Optional[Type[BaseModel]] = None
    ) -> LLMResponse:
        
        url = self.endpoint
        
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.1
        }
        
        if response_format:
            # Prefer json_schema (Ollama ≥0.3, OpenAI strict mode) so the model
            # returns an *instance* of the schema rather than the schema itself.
            # Fall back to json_object for older servers that don't support it.
            try:
                schema = response_format.model_json_schema()
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {
                        "name": response_format.__name__,
                        "strict": True,
                        "schema": schema,
                    },
                }
            except Exception:  # pylint: disable=broad-exception-caught
                payload["response_format"] = {"type": "json_object"}

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}"
        }

        req = urllib.request.Request(
            url, 
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST"
        )

        start_time = time.time()
        
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as response:
                response_data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            error_body = e.read().decode("utf-8")
            raise RuntimeError(f"OpenAI API Error {e.code}: {error_body}")
        except urllib.error.URLError as e:
            raise RuntimeError(f"OpenAI Connection Error: {e.reason}")
        except Exception as e:
            raise RuntimeError(f"OpenAI Unexpected Error: {e}")

        latency = time.time() - start_time
        
        if "choices" not in response_data or len(response_data["choices"]) == 0:
            raise RuntimeError("Malformed response from OpenAI: missing 'choices'.")
            
        content = response_data["choices"][0]["message"].get("content", "")
        
        usage = response_data.get("usage")
        if usage is None:
            usage = {}
            
        input_tokens = int(usage.get("prompt_tokens", 0) or 0)
        output_tokens = int(usage.get("completion_tokens", 0) or 0)
        total_tokens = int(usage.get("total_tokens", input_tokens + output_tokens) or 0)
        
        cost = calculate_cost(self.model_name, input_tokens, output_tokens)

        return LLMResponse(
            content=content,
            provider="openai",
            model=self.model_name,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            latency=latency,
            calculated_cost_usd=cost
        )
