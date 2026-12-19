"""Evaluation framework comparing heuristic vs LLM outputs on structural fidelity and coverage."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from autodoc.llm.base import LLMProvider
from autodoc.llm.heuristic import HeuristicProvider
from autodoc.models import RepoGraph, SymbolInfo
from autodoc.output.checker import CHECKABLE_KINDS, run_check
from autodoc.security import validate_llm_output

_EXC_MENTION_RE = re.compile(r"\b([A-Z][A-Za-z0-9]*(?:Error|Exception))\b")

ROUGE_LIMITATION_NOTE = (
    "Note on ROUGE: Surface n-gram metrics (ROUGE-1/2/L) alone are insufficient for code "
    "documentation because a fluent summary with a hallucinated parameter name, wrong return "
    "semantics, or fabricated exception can still achieve high lexical overlap. This benchmark "
    "therefore pairs coverage (--check) with AST-grounded parameter and exception hallucination rates."
)


@dataclass
class ProviderEvalMetrics:
    """Metrics collected for a single documentation provider."""

    provider_name: str
    total_symbols: int
    total_param_mentions: int
    hallucinated_params: int
    param_hallucination_rate: float
    total_exc_mentions: int
    hallucinated_exceptions: int
    exception_hallucination_rate: float
    blocked_outputs: int
    coverage_before_percent: float
    coverage_after_percent: float
    elapsed_ms: float
    notes: str = ROUGE_LIMITATION_NOTE
    details: list[str] = field(default_factory=list)


def evaluate_provider(
    graph: RepoGraph,
    provider: LLMProvider,
    target_lang: str = "en",
) -> ProviderEvalMetrics:
    """Evaluate a provider's raw structural fidelity and potential coverage gain."""
    file_map = {f.rel_path: f.content for f in graph.files}
    check_before = run_check(graph, min_coverage=0.0, fail_on_stale=False)

    total_param_mentions = 0
    hallucinated_params = 0
    total_exc_mentions = 0
    hallucinated_exceptions = 0
    blocked_outputs = 0
    newly_documented = 0
    details: list[str] = []

    t0 = time.perf_counter()
    for sym in graph.symbols:
        if sym.kind not in CHECKABLE_KINDS:
            continue
        lines = file_map.get(sym.file_path, "").splitlines()
        snippet = "\n".join(lines[max(0, sym.start_line - 1) : min(len(lines), sym.end_line)])
        raw_sug = provider.generate_doc(sym, snippet, target_lang=target_lang)

        # Measure parameter hallucination BEFORE security stripping
        valid_params = {p.name.lstrip("*") for p in sym.parameters} | {p.name for p in sym.parameters}
        for p_key in raw_sug.param_descriptions:
            total_param_mentions += 1
            if p_key not in valid_params:
                hallucinated_params += 1
                details.append(f"Hallucinated param '{p_key}' in {sym.qualname}")

        # Measure exception hallucination on Python AST symbols
        if sym.language == "python":
            known_exc = {r.split(".")[-1] for r in sym.raises}
            combined_text = f"{raw_sug.summary} {raw_sug.description}"
            for m in _EXC_MENTION_RE.finditer(combined_text):
                total_exc_mentions += 1
                if m.group(1) not in known_exc:
                    hallucinated_exceptions += 1
                    details.append(f"Hallucinated exception '{m.group(1)}' in {sym.qualname}")

        validated = validate_llm_output(raw_sug, sym, allowed_source_text=snippet)
        if validated.blocked_reason:
            blocked_outputs += 1
        elif sym.existing_doc is None and validated.summary:
            newly_documented += 1

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    total_checkable = check_before.total_symbols
    cov_after = (
        ((check_before.documented_symbols + newly_documented) / total_checkable * 100.0)
        if total_checkable > 0
        else 100.0
    )

    return ProviderEvalMetrics(
        provider_name=f"{provider.name}:{provider.model}",
        total_symbols=total_checkable,
        total_param_mentions=total_param_mentions,
        hallucinated_params=hallucinated_params,
        param_hallucination_rate=round(
            (hallucinated_params / total_param_mentions) if total_param_mentions else 0.0, 4
        ),
        total_exc_mentions=total_exc_mentions,
        hallucinated_exceptions=hallucinated_exceptions,
        exception_hallucination_rate=round(
            (hallucinated_exceptions / total_exc_mentions) if total_exc_mentions else 0.0, 4
        ),
        blocked_outputs=blocked_outputs,
        coverage_before_percent=check_before.coverage_percent,
        coverage_after_percent=round(cov_after, 2),
        elapsed_ms=round(elapsed_ms, 2),
        details=details,
    )


def compare_baseline_vs_provider(
    graph: RepoGraph,
    candidate: LLMProvider | None = None,
    target_lang: str = "en",
) -> list[ProviderEvalMetrics]:
    """Run evaluation for heuristic baseline and optional candidate LLM provider."""
    results = [evaluate_provider(graph, HeuristicProvider(), target_lang=target_lang)]
    if candidate is not None and candidate.name != "heuristic":
        results.append(evaluate_provider(graph, candidate, target_lang=target_lang))
    return results
