"""AI gateway. One small interface, so business logic never imports a vendor SDK."""
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings

log = logging.getLogger("llm")
T = TypeVar("T", bound=BaseModel)
PROMPTS = Path(__file__).resolve().parents[1] / "prompts"


class LLMError(Exception):
    """The model gave no usable output. Callers fall back to rules."""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0


class LLM(Protocol):
    async def structured(self, task: str, user: str, schema: type[T], usage: Usage) -> T: ...


@lru_cache
def load_prompt(task: str) -> str:
    """Prompts are versioned files: app/prompts/<task>.v1.md"""
    return (PROMPTS / f"{task}.v1.md").read_text(encoding="utf-8")


# These older models reject the "reasoning" setting.
NO_REASONING = ("gpt-3", "gpt-4", "chatgpt-4")


@dataclass
class OpenAILLM:
    api_key: str
    timeout_s: float
    models: dict[str, str] = field(default_factory=dict)
    http_client: Any = None

    def __post_init__(self):
        import openai
        self._sdk = openai
        self._client = openai.AsyncOpenAI(api_key=self.api_key, timeout=self.timeout_s, max_retries=1, http_client=self.http_client)

    async def structured(self, task: str, user: str, schema: type[T], usage: Usage) -> T:
        o, model = self._sdk, self.models[task]
        extra = {} if model.startswith(NO_REASONING) else {"reasoning": {"effort": "low"}}
        for attempt in (1, 2):
            try:
                r = await self._client.responses.parse(
                    model=model, instructions=load_prompt(task), input=user, text_format=schema,
                    max_output_tokens=8000, store=False, **extra)  # store=False: OpenAI does not keep the shopper's text as a saved response
            except o.RateLimitError as e:
                if e.code == "insufficient_quota":
                    log.error("llm %s failed: the OpenAI account has no credit left", task)
                    raise LLMError("no credit") from e
                raise LLMError("rate limited") from e
            except o.APIStatusError as e:
                log.error("llm %s failed: status %s, code %s, model %s", task, e.status_code, e.code, model)
                raise LLMError(f"status {e.status_code}") from e
            except o.APIConnectionError as e:
                raise LLMError("connection failed") from e
            except (ValidationError, ValueError) as e:
                log.warning("llm %s returned invalid JSON (attempt %d)", task, attempt)
                if attempt == 2:
                    raise LLMError("invalid JSON") from e
                continue
            usage.calls += 1
            if r.usage:
                usage.input_tokens += r.usage.input_tokens
                usage.output_tokens += r.usage.output_tokens
            if r.status == "completed" and r.output_parsed is not None:
                return r.output_parsed
            refused = any(c.type == "refusal" for m in r.output if m.type == "message" for c in m.content)
            log.warning("llm %s gave no answer: %s (attempt %d)", task, "refused" if refused else r.status, attempt)
            if refused:
                break
        raise LLMError("no usable output")


@lru_cache
def get_llm() -> LLM | None:
    s = get_settings()
    if not s.openai_api_key:
        return None
    return OpenAILLM(s.openai_api_key, s.llm_timeout_s,
                     {"intent": s.model_intent, "extract": s.model_extract, "explain": s.model_explain})
