from typing import Optional, Type, Dict, Any
from .models import LLMResponse

class BaseLLMProvider:
    """Provider-agnostic LLM interface."""
    def generate_completion(
        self, 
        system_prompt: str, 
        user_prompt: str, 
        response_format: Optional[Type] = None
    ) -> LLMResponse:
        raise NotImplementedError
