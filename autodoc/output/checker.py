"""Stage 4: Documentation coverage and stale-doc CI checker (`--check`)."""

from __future__ import annotations

from collections import defaultdict

from autodoc.audit import audit_graph
from autodoc.models import CheckReport, RepoGraph

CHECKABLE_KINDS = frozenset({"class", "function", "method", "interface", "struct", "enum", "table"})


def run_check(
    graph: RepoGraph,
    min_coverage: float = 70.0,
    fail_on_stale: bool = True,
) -> CheckReport:
    """Compute documentation coverage and audit findings for CI gating."""
    total = 0
    documented = 0
    by_lang: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "documented": 0})

    for sym in graph.symbols:
        if sym.kind not in CHECKABLE_KINDS:
            continue
        total += 1
        by_lang[sym.language]["total"] += 1
        if sym.existing_doc:
            documented += 1
            by_lang[sym.language]["documented"] += 1

    coverage = (documented / total * 100.0) if total > 0 else 100.0
    stale = audit_graph(graph)
    passed = coverage >= min_coverage and (not fail_on_stale or len(stale) == 0)

    return CheckReport(
        total_symbols=total,
        documented_symbols=documented,
        coverage_percent=round(coverage, 2),
        min_coverage=min_coverage,
        stale_findings=stale,
        by_language=dict(by_lang),
        passed=passed,
    )


def format_check_report(report: CheckReport) -> str:
    """Render CheckReport as a concise terminal summary."""
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"Autodoc Check: {status}",
        f"Coverage: {report.documented_symbols}/{report.total_symbols} ({report.coverage_percent:.1f}% | min: {report.min_coverage:.1f}%)",
        "By language:",
    ]
    for lang, stats in sorted(report.by_language.items()):
        t = stats["total"]
        d = stats["documented"]
        pct = (d / t * 100.0) if t > 0 else 100.0
        lines.append(f"  - {lang}: {d}/{t} ({pct:.1f}%)")

    lines.append(f"Stale findings: {len(report.stale_findings)}")
    for f in report.stale_findings:
        lines.append(f"  * [{f.issue_type}] {f.file_path}:{f.line} ({f.symbol_qualname}): {f.details}")
    return "\n".join(lines)
