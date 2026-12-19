"""LLM execution runner with caching, optional concurrency, and 429 backoff."""

from __future__ import annotations

import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from autodoc.llm.anthropic_compat import AnthropicProvider
from autodoc.llm.base import LLMProvider, RateLimitError
from autodoc.llm.cache import DocCache
from autodoc.llm.heuristic import HeuristicProvider
from autodoc.llm.openai_compat import OpenAICompatibleProvider
from autodoc.models import DocSuggestion, RepoGraph, SymbolInfo
from autodoc.security import validate_llm_output


def create_provider(
    provider_name: str = "heuristic",
    model: str | None = None,
    base_url: str | None = None,
) -> LLMProvider:
    """Factory for LLMProvider instances."""
    key = provider_name.lower().strip()
    if key == "heuristic":
        return HeuristicProvider()
    if key in ("gemini", "openai", "openai-compat"):
        return OpenAICompatibleProvider(model=model, base_url=base_url)
    if key == "anthropic":
        return AnthropicProvider(model=model or "claude-3-5-haiku-latest")
    raise ValueError(f"Unknown provider: {provider_name}")


def _extract_snippet(file_content: str, symbol: SymbolInfo, max_lines: int = 80) -> str:
    lines = file_content.splitlines()
    start = max(0, symbol.start_line - 1)
    end = min(len(lines), min(symbol.end_line, symbol.start_line - 1 + max_lines))
    return "\n".join(lines[start:end])


def _call_with_backoff(
    provider: LLMProvider,
    symbol: SymbolInfo,
    snippet: str,
    target_lang: str,
    max_retries: int = 4,
    base_delay: float = 1.0,
) -> DocSuggestion:
    for attempt in range(max_retries + 1):
        try:
            return provider.generate_doc(symbol, snippet, target_lang=target_lang)
        except RateLimitError as exc:
            if attempt >= max_retries:
                raise
            delay = exc.retry_after if exc.retry_after is not None else base_delay * (2**attempt)
            jitter = random.uniform(0.0, 0.35 * delay)
            time.sleep(delay + jitter)
    raise RuntimeError("Unreachable backoff exit")


def generate_docs_for_graph(
    graph: RepoGraph,
    provider: LLMProvider,
    target_lang: str = "en",
    cache: DocCache | None = None,
    concurrency: int = 1,
    max_retries: int = 4,
    base_delay: float = 1.0,
    fallback_heuristic: bool = False,
) -> dict[tuple[str, str], DocSuggestion]:
    """Generate validated DocSuggestions for all symbols in a RepoGraph."""
    file_map = {f.rel_path: f.content for f in graph.files}
    results: dict[tuple[str, str], DocSuggestion] = {}
    fallback_provider = HeuristicProvider() if fallback_heuristic else None

    def process_one(sym: SymbolInfo) -> tuple[tuple[str, str], DocSuggestion]:
        key = (sym.file_path, sym.qualname)
        if cache is not None:
            hit = cache.get(sym, provider.name, provider.model, target_lang)
            if hit is not None:
                return key, hit

        snippet = _extract_snippet(file_map.get(sym.file_path, ""), sym)
        try:
            raw_sug = _call_with_backoff(
                provider,
                sym,
                snippet,
                target_lang=target_lang,
                max_retries=max_retries,
                base_delay=base_delay,
            )
        except Exception as exc:
            if fallback_provider is not None:
                raw_sug = fallback_provider.generate_doc(sym, snippet, target_lang=target_lang)
                raw_sug.provider = f"{fallback_provider.name}(fallback:{type(exc).__name__})"
            else:
                raise

        validated = validate_llm_output(raw_sug, sym, allowed_source_text=snippet)
        if cache is not None and validated.blocked_reason is None:
            cache.put(sym, provider.name, provider.model, target_lang, validated)
        return key, validated

    if concurrency <= 1:
        for sym in graph.symbols:
            k, v = process_one(sym)
            results[k] = v
    else:
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = [pool.submit(process_one, sym) for sym in graph.symbols]
            for fut in as_completed(futures):
                k, v = fut.result()
                results[k] = v

    return results
