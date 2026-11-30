"""One request shape per provider. The SDKs are imported only when a live call is made.

Every provider gets the same instructions, the same note body, the same JSON schema and the
same output limit. The only per-model differences are the reasoning settings written in
config/ai_reader.yaml, which are the lowest each provider documents for that model.
"""

from __future__ import annotations


class AIReaderError(RuntimeError):
    """A live run stopped before it wrote an answer."""


USAGE_KEYS = ("input", "output", "cache_read", "cache_write", "thinking")


def split_model(model_id: str) -> tuple[str, str]:
    provider, _, name = model_id.partition(":")
    if not provider or not name:
        raise AIReaderError(f"A model id must look like provider:model. Got {model_id!r}.")
    return provider, name


def findings_schema(signal_types: list[str]) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["findings"],
        "properties": {
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["signal_type", "quote", "certain"],
                    "properties": {
                        "signal_type": {"type": "string", "enum": signal_types},
                        "quote": {"type": "string"},
                        "certain": {"type": "boolean"},
                    },
                },
            }
        },
    }


def request_for(
    model_id: str,
    instructions: str,
    body: str,
    schema: dict,
    max_output_tokens: int,
    reasoning: dict | None = None,
) -> dict:
    """The payload that would be sent. It holds the instructions and the note body only.

    reasoning comes from the model's row in config/ai_reader.yaml:
      anthropic: {"effort": "low", "thinking": "disabled"}
      openai:    {"effort": "none" | "low", "temperature": 0 (only with effort none)}
      google:    {"thinking_level": "minimal"}
    """
    provider, name = split_model(model_id)
    reasoning = dict(reasoning or {})
    if provider == "anthropic":
        payload = {
            "model": name,
            "max_tokens": int(max_output_tokens),
            "system": [
                {
                    "type": "text",
                    "text": instructions,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [{"role": "user", "content": body}],
            "output_config": {
                "effort": reasoning.get("effort", "low"),
                "format": {"type": "json_schema", "schema": schema},
            },
        }
        if reasoning.get("thinking") == "disabled":
            payload["thinking"] = {"type": "disabled"}
        return payload
    if provider == "openai":
        payload = {
            "model": name,
            "instructions": instructions,
            "input": body,
            "max_output_tokens": int(max_output_tokens),
            "reasoning": {"effort": reasoning.get("effort", "none")},
            "prompt_cache_key": "calder-notes-reader",
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "note_findings",
                    "strict": True,
                    "schema": schema,
                }
            },
        }
        if "temperature" in reasoning and payload["reasoning"]["effort"] == "none":
            payload["temperature"] = reasoning["temperature"]
        return payload
    if provider == "google":
        return {
            "model": name,
            "contents": body,
            "config": {
                "system_instruction": instructions,
                "temperature": 0,
                "max_output_tokens": int(max_output_tokens),
                "response_mime_type": "application/json",
                "response_json_schema": schema,
                "thinking_config": {"thinking_level": reasoning.get("thinking_level", "minimal")},
            },
        }
    raise AIReaderError(f"No adapter for provider {provider}.")


def send(model_id: str, payload: dict, client) -> object:
    provider, _name = split_model(model_id)
    if provider == "anthropic":
        return client.messages.create(**payload)
    if provider == "openai":
        return client.responses.create(**payload)
    if provider == "google":
        return client.models.generate_content(**payload)
    raise AIReaderError(f"No adapter for provider {provider}.")


def empty_usage() -> dict:
    return {key: 0 for key in USAGE_KEYS}


def _int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def parse_response(model_id: str, response) -> tuple[str, dict, str]:
    """Return (text, usage, finish_reason). usage keeps every bucket the provider reports.

    input       prompt tokens the provider billed as ordinary input
    cache_read  prompt tokens served from a cache
    cache_write prompt tokens written to a cache
    output      answer tokens (for OpenAI this already includes reasoning tokens)
    thinking    reasoning tokens reported separately (Google) or inside output (OpenAI)
    """
    provider, _name = split_model(model_id)
    usage = empty_usage()
    if provider == "anthropic":
        text = "".join(getattr(block, "text", "") for block in response.content)
        raw = response.usage
        usage["input"] = _int(getattr(raw, "input_tokens", 0))
        usage["output"] = _int(getattr(raw, "output_tokens", 0))
        usage["cache_read"] = _int(getattr(raw, "cache_read_input_tokens", 0))
        usage["cache_write"] = _int(getattr(raw, "cache_creation_input_tokens", 0))
        return text, usage, str(getattr(response, "stop_reason", "") or "")
    if provider == "openai":
        raw = response.usage
        usage["input"] = _int(getattr(raw, "input_tokens", 0))
        usage["output"] = _int(getattr(raw, "output_tokens", 0))
        details_in = getattr(raw, "input_tokens_details", None)
        details_out = getattr(raw, "output_tokens_details", None)
        usage["cache_read"] = _int(getattr(details_in, "cached_tokens", 0))
        usage["thinking"] = _int(getattr(details_out, "reasoning_tokens", 0))
        # OpenAI counts cached tokens inside input_tokens. Keep input as the uncached part.
        usage["input"] = max(0, usage["input"] - usage["cache_read"])
        status = str(getattr(response, "status", "") or "")
        incomplete = getattr(response, "incomplete_details", None)
        reason = str(getattr(incomplete, "reason", "") or "")
        return response.output_text, usage, reason or status
    if provider == "google":
        raw = response.usage_metadata
        usage["input"] = _int(getattr(raw, "prompt_token_count", 0))
        usage["output"] = _int(getattr(raw, "candidates_token_count", 0))
        usage["cache_read"] = _int(getattr(raw, "cached_content_token_count", 0))
        usage["thinking"] = _int(getattr(raw, "thoughts_token_count", 0))
        usage["input"] = max(0, usage["input"] - usage["cache_read"])
        finish = ""
        candidates = getattr(response, "candidates", None) or []
        if candidates:
            finish = str(getattr(candidates[0], "finish_reason", "") or "")
        return response.text or "", usage, finish
    raise AIReaderError(f"No adapter for provider {provider}.")


def live_client(model_id: str, api_key: str):
    """Import a provider SDK. Call this only from live mode."""
    provider, _name = split_model(model_id)
    if provider == "anthropic":
        import anthropic

        return anthropic.Anthropic(api_key=api_key)
    if provider == "openai":
        import openai

        return openai.OpenAI(api_key=api_key)
    if provider == "google":
        from google import genai

        return genai.Client(api_key=api_key)
    raise AIReaderError(f"No adapter for provider {provider}.")
