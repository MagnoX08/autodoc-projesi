"""Unified CLI for autodoc multilingual documentation pipeline."""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

from autodoc.analyze.graph import analyze_repository
from autodoc.audit import audit_graph
from autodoc.eval.benchmark import compare_baseline_vs_provider
from autodoc.ingest import IngestSecurityError, ingest_source
from autodoc.llm.base import RateLimitError
from autodoc.llm.cache import DocCache
from autodoc.llm.runner import create_provider, generate_docs_for_graph
from autodoc.output.checker import format_check_report, run_check
from autodoc.output.readme_gen import generate_readme
from autodoc.output.writer import ASTInvarianceError, apply_write_previews, build_write_previews


def _load_env_file(env_path: str | None) -> None:
    """Safely load KEY=VALUE pairs from an explicitly provided .env file into os.environ."""
    if not env_path:
        return
    p = Path(env_path)
    if not p.is_file():
        raise FileNotFoundError(f".env file not found: {env_path}")
    for raw_line in p.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, val)


def _warn_if_external_provider(provider_name: str, base_url: str | None) -> None:
    """Inform user when source code snippets will be sent to an external third-party API."""
    if provider_name == "heuristic":
        return
    effective_url = base_url or os.environ.get("AUTODOC_BASE_URL", "")
    if "localhost" in effective_url or "127.0.0.1" in effective_url:
        return
    print(
        f"[autodoc] Notice: Using external BYOK provider '{provider_name}'. "
        "Source code snippets will be transmitted to the configured API endpoint.",
        file=sys.stderr,
    )


def _add_common_llm_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--lang", choices=("en", "tr"), default="en", help="Documentation output language")
    parser.add_argument(
        "--provider",
        choices=("heuristic", "gemini", "openai", "openai-compat", "anthropic"),
        default="heuristic",
        help="Semantic generation provider (default: heuristic, zero-cost/offline)",
    )
    parser.add_argument("--model", default=None, help="Override provider model name")
    parser.add_argument("--base-url", default=None, help="Override OpenAI-compatible base URL")
    parser.add_argument("--concurrency", type=int, default=1, help="Concurrent LLM requests (default: 1)")
    parser.add_argument("--no-cache", action="store_true", help="Disable .autodoc_cache")
    parser.add_argument("--max-retries", type=int, default=4, help="Max 429/transient retries (default: 4)")
    parser.add_argument("--base-delay", type=float, default=1.0, help="Initial backoff delay in seconds")
    parser.add_argument(
        "--fallback-heuristic",
        action="store_true",
        help="Fall back to heuristic provider if external API fails or hits quota",
    )
    parser.add_argument("--env-file", default=None, help="Optional .env file for BYOK API keys")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autodoc",
        description="Multilingual README, docstring/comment, and architecture diagram generator.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # readme
    p_readme = sub.add_parser("readme", help="Generate README.md with Mermaid dependency diagram.")
    p_readme.add_argument("source", help="Local directory, .zip archive, or https:// Git URL")
    p_readme.add_argument("--out", default=None, help="Output README path (default: stdout)")
    p_readme.add_argument("--project-name", default=None, help="Project title in README")
    _add_common_llm_args(p_readme)

    # document
    p_doc = sub.add_parser("document", help="Preview (dry-run) or write missing docstrings/comments.")
    p_doc.add_argument("source", help="Local directory")
    p_doc.add_argument("--write", action="store_true", help="Apply verified diffs to disk")
    p_doc.add_argument("--yes", action="store_true", help="Skip interactive confirmation when --write is set")
    _add_common_llm_args(p_doc)

    # check
    p_check = sub.add_parser("check", help="Run CI coverage and stale documentation check.")
    p_check.add_argument("source", help="Local directory, .zip archive, or https:// Git URL")
    p_check.add_argument("--min-coverage", type=float, default=70.0, help="Minimum coverage percentage")
    p_check.add_argument("--allow-stale", action="store_true", help="Do not fail CI on stale docs")

    # audit
    p_audit = sub.add_parser("audit", help="Detect stale docstrings/comments vs AST/parser.")
    p_audit.add_argument("source", help="Local directory, .zip archive, or https:// Git URL")

    # eval
    p_eval = sub.add_parser("eval", help="Benchmark heuristic baseline vs LLM provider.")
    p_eval.add_argument("source", help="Local directory, .zip archive, or https:// Git URL")
    p_eval.add_argument("--json", action="store_true", dest="as_json", help="Print JSON output")
    _add_common_llm_args(p_eval)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if getattr(args, "env_file", None):
            _load_env_file(args.env_file)

        ingest = ingest_source(args.source)
        graph = analyze_repository(ingest)

        if args.command == "check":
            report = run_check(
                graph,
                min_coverage=args.min_coverage,
                fail_on_stale=not args.allow_stale,
            )
            print(format_check_report(report))
            return 0 if report.passed else 1

        if args.command == "audit":
            findings = audit_graph(graph)
            if not findings:
                print("No stale documentation findings.")
                return 0
            for f in findings:
                print(f"[{f.issue_type}] {f.file_path}:{f.line} ({f.symbol_qualname}): {f.details}")
            return 1

        if args.command == "eval":
            _warn_if_external_provider(args.provider, args.base_url)
            candidate = create_provider(args.provider, model=args.model, base_url=args.base_url)
            metrics = compare_baseline_vs_provider(graph, candidate=candidate, target_lang=args.lang)
            if args.as_json:
                print(json.dumps([asdict(m) for m in metrics], indent=2, ensure_ascii=False))
            else:
                for m in metrics:
                    print(
                        f"Provider: {m.provider_name} | Coverage: {m.coverage_before_percent}% -> {m.coverage_after_percent}% | "
                        f"Param Hallucination: {m.param_hallucination_rate:.2%} | "
                        f"Exc Hallucination: {m.exception_hallucination_rate:.2%} | "
                        f"Blocked: {m.blocked_outputs} | Time: {m.elapsed_ms:.1f}ms"
                    )
                print(f"\n{metrics[0].notes}")
            return 0

        _warn_if_external_provider(args.provider, args.base_url)
        provider = create_provider(args.provider, model=args.model, base_url=args.base_url)
        cache = None if args.no_cache else DocCache(Path(ingest.root_dir) / ".autodoc_cache")
        suggestions = generate_docs_for_graph(
            graph,
            provider=provider,
            target_lang=args.lang,
            cache=cache,
            concurrency=max(1, args.concurrency),
            max_retries=max(0, args.max_retries),
            base_delay=max(0.0, args.base_delay),
            fallback_heuristic=args.fallback_heuristic,
        )

        if args.command == "readme":
            proj_name = args.project_name or Path(ingest.root_dir).name
            readme_text = generate_readme(graph, suggestions, project_name=proj_name, target_lang=args.lang)
            if args.out:
                Path(args.out).write_text(readme_text, encoding="utf-8")
                print(f"Wrote README to {args.out}")
            else:
                print(readme_text)
            return 0

        if args.command == "document":
            previews = build_write_previews(graph, suggestions)
            if not previews:
                print("All target symbols are already documented.")
                return 0
            for p in previews:
                print(p.unified_diff)

            if not args.write:
                print(f"Dry-run complete ({len(previews)} file(s) with pending edits). Pass --write to apply.")
                return 0

            if not args.yes:
                ans = input(f"Apply changes to {len(previews)} file(s)? [y/N]: ").strip().lower()
                if ans not in ("y", "yes"):
                    print("Aborted by user.")
                    return 1

            written = apply_write_previews(ingest.root_dir, previews)
            print(f"Updated {len(written)} file(s): {', '.join(written)}")
            return 0

    except (IngestSecurityError, ASTInvarianceError, RateLimitError, FileNotFoundError, RuntimeError, ValueError) as exc:
        print(f"[autodoc error] {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
