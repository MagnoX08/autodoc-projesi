"""OpenAI-compatible & Gemini API provider using Python stdlib urllib."""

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

DEFAULT_GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"


class OpenAICompatibleProvider(LLMProvider):
    """Supports Gemini (OpenAI-compatible endpoint), OpenAI, and local vLLM/Ollama."""

    name = "openai-compat"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int = 45,
    ) -> None:
        self.api_key = (
            api_key
            or os.environ.get("AUTODOC_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or ""
        )
        self.base_url = (
            base_url
            or os.environ.get("AUTODOC_BASE_URL")
            or DEFAULT_GEMINI_OPENAI_BASE_URL
        ).rstrip("/")
        self.model = model or os.environ.get("AUTODOC_MODEL") or DEFAULT_GEMINI_MODEL
        self.timeout = timeout

    def generate_doc(
        self,
        symbol: SymbolInfo,
        snippet: str,
        target_lang: str = "en",
    ) -> DocSuggestion:
        if not self.api_key and "localhost" not in self.base_url and "127.0.0.1" not in self.base_url:
            raise RuntimeError(
                "No API key configured (set AUTODOC_API_KEY, GEMINI_API_KEY, or OPENAI_API_KEY)."
            )

        endpoint = f"{self.base_url}/chat/completions"
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": build_system_prompt(target_lang)},
                {"role": "user", "content": build_user_prompt(symbol, snippet)},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 502, 503, 504):
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                raise RateLimitError(
                    f"HTTP {exc.code} from {endpoint}",
                    retry_after=float(retry_after) if retry_after and retry_after.isdigit() else None,
                ) from exc
            raise RuntimeError(f"LLM API error {exc.code}: {exc.read().decode('utf-8', errors='replace')}") from exc

        except urllib.error.URLError as exc:
            raise RateLimitError(f"Network error contacting {endpoint}: {exc.reason}") from exc

        content = raw["choices"][0]["message"]["content"].strip()
        parsed = extract_json_object(content)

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
