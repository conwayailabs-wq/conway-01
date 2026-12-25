# WhiteRabbitNeo Provenance & Research References

## 1. Project Background & Model Architecture
- **Origins**: WhiteRabbitNeo was developed as a specialized cybersecurity Large Language Model series designed for offensive/defensive operations, red teaming, code auditing, and security DevOps.
- **Model Variants**:
  - `WhiteRabbitNeo-7B` / `13B` / `33B` (based on LLaMA architectures).
  - `WhiteRabbitNeo-2.5-Qwen-2.5-Coder-7B` (based on Qwen 2.5 Coder, specialized for vulnerability detection in source code).
  - Transition/Ecosystem: Continued development and community tooling hosted under the *Deep Hat* / WhiteRabbitNeo organizations.
- **Hosting & Primary Repositories**:
  - Hugging Face Hub: `https://huggingface.co/WhiteRabbitNeo`
  - GitHub Implementations & Integrations: Penetration testing agent wrappers (e.g., PentestGPT integrations), security prompt datasets, and deployment notebooks.

## 2. Hardware Alignment & Cloud Execution Guidelines
- **Host Hardware Realities**:
  - The Conway-01 host features an AMD Ryzen 5 processor with integrated AMD Radeon graphics and 16 GB RAM.
  - WhiteRabbitNeo 7B/13B models require substantial VRAM (12-24 GB) or dedicated CUDA/ROCm acceleration.
  - Attempting local execution would freeze or crash host processes (Ollama, Conway server, Monero mining).
- **Approved Cloud Execution (Google Colab)**:
  - When raw model inference is required for deep penetration analysis or large-scale code synthesis, execute in an isolated Google Colab notebook utilizing a cloud T4 or A100 GPU.
  - **Zero Credential Sharing**: NEVER upload `.env`, private keys, seed phrases, or production database snapshots to Colab or external LLM APIs.

## 3. Sample Google Colab Setup for WhiteRabbitNeo
```python
# Isolated Google Colab Setup (T4 GPU Runtime)
!pip install --upgrade transformers accelerate torch sentencepiece bitsandbytes

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

model_id = "WhiteRabbitNeo/WhiteRabbitNeo-2.5-Qwen-2.5-Coder-7B"

tokenizer = AutoTokenizer.from_pretrained(model_id, trust_remote_code=True)
model = AutoModelForCausalLM.from_pretrained(
    model_id,
    torch_dtype=torch.float16,
    device_map="auto",
    load_in_4bit=True,
    trust_remote_code=True
)

prompt = "Analyze this Python FastAPI route for broken object level authorization (BOLA): ..."
inputs = tokenizer(prompt, return_tensors="pt").to(model.device)
outputs = model.generate(**inputs, max_new_tokens=512)
print(tokenizer.decode(outputs[0], skip_special_tokens=True))
```

