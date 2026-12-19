"""Evaluation and benchmarking package."""

from autodoc.eval.benchmark import (
    ROUGE_LIMITATION_NOTE,
    ProviderEvalMetrics,
    compare_baseline_vs_provider,
    evaluate_provider,
)

__all__ = [
    "ROUGE_LIMITATION_NOTE",
    "ProviderEvalMetrics",
    "compare_baseline_vs_provider",
    "evaluate_provider",
]
