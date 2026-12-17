"""Free LLM model factory for Strands.

ANDAAZ_LLM_PROVIDER=ollama (default)  -> local Ollama, no key, no cost
ANDAAZ_LLM_PROVIDER=openai            -> any OpenAI-compatible free tier (Groq, Gemini, ...)

Env vars:
  ANDAAZ_LLM_MODEL     model id (default qwen2.5-coder:7b for Ollama)
  ANDAAZ_LLM_BASE_URL  Ollama host or OpenAI-compatible base URL
  ANDAAZ_LLM_API_KEY   API key for the OpenAI-compatible provider
"""

from __future__ import annotations

import os
from dataclasses import dataclass

FREE_PRESETS = {
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/", "gemini-2.0-flash"),
}


@dataclass
class LLMConfig:
    provider: str = "ollama"
    model: str = "qwen2.5-coder:7b"
    base_url: str = "http://localhost:11434"
    api_key: str = ""
    temperature: float = 0.2

    @classmethod
    def from_env(cls) -> "LLMConfig":
        # Empty values count as unset (CloudFormation passes "" for blank parameters).
        env = lambda name, default="": os.getenv(name) or default  # noqa: E731
        provider = env("ANDAAZ_LLM_PROVIDER", "ollama").lower()
        if provider in FREE_PRESETS:
            base, model = FREE_PRESETS[provider]
            return cls(
                provider="openai",
                model=env("ANDAAZ_LLM_MODEL", model),
                base_url=env("ANDAAZ_LLM_BASE_URL", base),
                api_key=env("ANDAAZ_LLM_API_KEY"),
            )
        if provider == "openai":
            if not env("ANDAAZ_LLM_MODEL") or not env("ANDAAZ_LLM_BASE_URL"):
                raise ValueError("ANDAAZ_LLM_PROVIDER=openai needs ANDAAZ_LLM_MODEL and ANDAAZ_LLM_BASE_URL")
            return cls(
                provider="openai",
                model=env("ANDAAZ_LLM_MODEL"),
                base_url=env("ANDAAZ_LLM_BASE_URL"),
                api_key=env("ANDAAZ_LLM_API_KEY"),
            )
        return cls(
            model=env("ANDAAZ_LLM_MODEL", cls.model),
            base_url=env("ANDAAZ_LLM_BASE_URL", cls.base_url),
        )


def build_model(cfg: LLMConfig | None = None):
    cfg = cfg or LLMConfig.from_env()
    if cfg.provider == "openai":
        from strands.models.openai import OpenAIModel

        return OpenAIModel(
            client_args={"api_key": cfg.api_key, "base_url": cfg.base_url},
            model_id=cfg.model,
            params={"temperature": cfg.temperature, "max_tokens": 4000},
        )
    from strands.models.ollama import OllamaModel

    return OllamaModel(host=cfg.base_url, model_id=cfg.model, temperature=cfg.temperature)
