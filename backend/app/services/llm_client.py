"""OpenAI-compatible model abstraction with per-agent configuration, structured output, and retries."""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, Dict, Optional, Type, TypeVar

from openai import APIConnectionError, APIStatusError, APITimeoutError, AsyncOpenAI, RateLimitError
from pydantic import BaseModel, ValidationError

from app.config import AgentRoleModelConfig, ModelsConfig, ProviderSpec, get_settings, load_models_config
from app.security import redact_secrets

T = TypeVar("T", bound=BaseModel)


class LLMConfigurationError(RuntimeError):
    """Raised when the required model provider API key or endpoint is not configured."""


class LLMGenerationError(RuntimeError):
    """Raised when an LLM call fails after retries or produces invalid output."""


def _extract_json_block(text: str) -> str:
    """Extract JSON object/array from markdown fences or raw LLM text."""
    stripped = text.strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped)
    if fence_match:
        return fence_match.group(1).strip()
    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]
    return stripped


class ModelRouter:
    """Routes agent roles to configured OpenAI-compatible providers and models."""

    def __init__(
        self,
        provider_override: Optional[str] = None,
        model_override: Optional[str] = None,
    ) -> None:
        self.settings = get_settings()
        self.models_config: ModelsConfig = load_models_config(self.settings.genix_config_dir)
        self.provider_override = provider_override
        self.model_override = model_override

    def resolve_role_config(self, role: str) -> tuple[ProviderSpec, str, AgentRoleModelConfig]:
        role_cfg = self.models_config.agent_roles.get(role)
        if not role_cfg:
            role_cfg = AgentRoleModelConfig(
                description=role,
                provider=self.settings.genix_default_provider,
                model=self.settings.genix_default_model,
            )

        provider_id = self.provider_override or role_cfg.provider or self.settings.genix_default_provider
        provider_spec = self.models_config.providers.get(provider_id)
        if not provider_spec:
            raise LLMConfigurationError(f"Unknown model provider: {provider_id}")

        if self.model_override:
            model_name = self.model_override
        elif self.provider_override and self.provider_override != role_cfg.provider:
            model_name = provider_spec.default_model
        else:
            model_name = role_cfg.model or provider_spec.default_model

        return provider_spec, model_name, role_cfg

    def _build_client(self, provider_id: str, provider_spec: ProviderSpec, timeout: int) -> AsyncOpenAI:
        base_url = self.settings.genix_llm_base_url.strip() or provider_spec.base_url
        api_key = os.environ.get(provider_spec.api_key_env, "").strip() or self.settings.genix_llm_api_key.strip()

        if provider_id == "ollama" and not api_key:
            api_key = "ollama"

        if not api_key:
            raise LLMConfigurationError(
                f"Model execution requires API credentials for provider '{provider_id}'. "
                f"Set environment variable '{provider_spec.api_key_env}' (or 'GENIX_LLM_API_KEY')."
            )
        if not base_url:
            raise LLMConfigurationError(
                f"Base URL is required for provider '{provider_id}'. Set 'GENIX_LLM_BASE_URL'."
            )

        return AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=float(timeout),
        )

    def ensure_configured(self, role: str = "feature_discovery") -> None:
        """Verify that credentials exist before starting an LLM-dependent pipeline."""
        provider_spec, _, role_cfg = self.resolve_role_config(role)
        provider_id = self.provider_override or role_cfg.provider or self.settings.genix_default_provider
        self._build_client(provider_id, provider_spec, role_cfg.timeout_seconds)

    async def generate_text(
        self,
        *,
        role: str,
        system_prompt: str,
        user_prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> str:
        provider_spec, model_name, role_cfg = self.resolve_role_config(role)
        provider_id = self.provider_override or role_cfg.provider or self.settings.genix_default_provider
        client = self._build_client(provider_id, provider_spec, role_cfg.timeout_seconds)

        temp = role_cfg.temperature if temperature is None else temperature
        limit = role_cfg.max_tokens if max_tokens is None else max_tokens
        max_retries = max(1, role_cfg.max_retries)

        last_error: Optional[Exception] = None
        for attempt in range(1, max_retries + 1):
            try:
                kwargs: Dict[str, Any] = {
                    "model": model_name,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "max_tokens": limit,
                }
                if not model_name.startswith(("o1", "o3")):
                    kwargs["temperature"] = temp

                response = await client.chat.completions.create(**kwargs)
                content = response.choices[0].message.content or ""
                if not content.strip():
                    raise LLMGenerationError("Model returned an empty response")
                return content
            except RateLimitError as exc:
                last_error = exc
                await asyncio.sleep(min(20.0, 2.0**attempt))
            except (APITimeoutError, APIConnectionError) as exc:
                last_error = exc
                await asyncio.sleep(min(15.0, 1.5**attempt))
            except APIStatusError as exc:
                last_error = exc
                if exc.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(min(15.0, 2.0**attempt))
                else:
                    raise LLMGenerationError(
                        redact_secrets(f"Provider API error ({exc.status_code}): {exc.message}")
                    ) from exc
            except Exception as exc:
                last_error = exc
                if attempt >= max_retries:
                    break
                await asyncio.sleep(1.5)

        raise LLMGenerationError(
            redact_secrets(f"LLM generation failed after {max_retries} attempts: {last_error}")
        )

    async def generate_structured(
        self,
        *,
        role: str,
        system_prompt: str,
        user_prompt: str,
        schema: Type[T],
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> T:
        """Generate and validate structured JSON output conforming to a Pydantic model."""
        provider_spec, model_name, role_cfg = self.resolve_role_config(role)
        provider_id = self.provider_override or role_cfg.provider or self.settings.genix_default_provider
        client = self._build_client(provider_id, provider_spec, role_cfg.timeout_seconds)

        temp = role_cfg.temperature if temperature is None else temperature
        limit = role_cfg.max_tokens if max_tokens is None else max_tokens
        max_retries = max(1, role_cfg.max_retries)

        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        augmented_system = (
            f"{system_prompt}\n\n"
            "You MUST respond with valid JSON only (no markdown prose outside JSON) matching this JSON Schema:\n"
            f"{schema_json}"
        )

        messages: list[dict[str, str]] = [
            {"role": "system", "content": augmented_system},
            {"role": "user", "content": user_prompt},
        ]

        last_error: Optional[Exception] = None
        for attempt in range(1, max_retries + 1):
            try:
                kwargs: Dict[str, Any] = {
                    "model": model_name,
                    "messages": messages,
                    "max_tokens": limit,
                    "response_format": {"type": "json_object"},
                }
                if not model_name.startswith(("o1", "o3")):
                    kwargs["temperature"] = temp

                try:
                    response = await client.chat.completions.create(**kwargs)
                except APIStatusError as exc:
                    # Fallback if provider/model rejects response_format=json_object
                    if exc.status_code == 400 and "response_format" in str(exc):
                        kwargs.pop("response_format", None)
                        response = await client.chat.completions.create(**kwargs)
                    else:
                        raise

                raw_text = response.choices[0].message.content or ""
                json_text = _extract_json_block(raw_text)
                parsed = schema.model_validate_json(json_text)
                return parsed
            except (ValidationError, json.JSONDecodeError) as exc:
                last_error = exc
                messages.append({"role": "assistant", "content": raw_text if "raw_text" in locals() else ""})
                messages.append(
                    {
                        "role": "user",
                        "content": f"Your JSON failed validation with error:\n{exc}\nReturn corrected valid JSON only.",
                    }
                )
            except RateLimitError as exc:
                last_error = exc
                await asyncio.sleep(min(20.0, 2.0**attempt))
            except (APITimeoutError, APIConnectionError) as exc:
                last_error = exc
                await asyncio.sleep(min(15.0, 1.5**attempt))
            except APIStatusError as exc:
                last_error = exc
                if exc.status_code in (429, 500, 502, 503, 504):
                    await asyncio.sleep(min(15.0, 2.0**attempt))
                else:
                    raise LLMGenerationError(
                        redact_secrets(f"Provider API error ({exc.status_code}): {exc.message}")
                    ) from exc

        raise LLMGenerationError(
            redact_secrets(f"Structured output generation failed for {schema.__name__}: {last_error}")
        )
