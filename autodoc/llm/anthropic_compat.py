"""Anthropic Messages API provider using Python stdlib urllib."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from autodoc.llm.base import (
    LLMProvider,
    RateLimitError,
    build_system_prompt,
    build_user_prompt,
    extract_json_object,
)
from autodoc.models import DocSuggestion, SymbolInfo


class AnthropicProvider(LLMProvider):
    """Anthropic Messages API adapter."""

    name = "anthropic"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = "https://api.anthropic.com/v1/messages",
        model: str = "claude-3-5-haiku-latest",
        timeout: int = 45,
    ) -> None:
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY") or ""
        self.base_url = base_url
        self.model = model
        self.timeout = timeout

    def generate_doc(
        self,
        symbol: SymbolInfo,
        snippet: str,
        target_lang: str = "en",
    ) -> DocSuggestion:
        if not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY is not set.")

        payload = {
            "model": self.model,
            "max_tokens": 512,
            "temperature": 0.2,
            "system": build_system_prompt(target_lang),
            "messages": [{"role": "user", "content": build_user_prompt(symbol, snippet)}],
        }
        req = urllib.request.Request(
            self.base_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 529, 502, 503):
                raise RateLimitError(f"Anthropic HTTP {exc.code}") from exc
            raise RuntimeError(f"Anthropic API error {exc.code}") from exc

        except urllib.error.URLError as exc:
            raise RateLimitError(f"Network error contacting {self.base_url}: {exc.reason}") from exc

        text = raw["content"][0]["text"].strip()
        parsed = extract_json_object(text)
        return DocSuggestion(
            symbol_qualname=symbol.qualname,
            file_path=symbol.file_path,
            summary=str(parsed.get("summary", "")).strip(),
            description=str(parsed.get("description", "")).strip(),
            param_descriptions={
                str(k): str(v) for k, v in (parsed.get("param_descriptions") or {}).items()
            },
            return_description=str(parsed.get("return_description", "")).strip(),
            provider=f"{self.name}:{self.model}",
        )
