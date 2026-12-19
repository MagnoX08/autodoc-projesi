"""Stage 2: Repository graph builder and dependency resolver."""

from __future__ import annotations

import os
from collections import Counter

from autodoc.analyze.base import AdapterRegistry
from autodoc.analyze.python_ast import PythonASTAdapter
from autodoc.analyze.regex_adapters import RegexPolyglotAdapter
from autodoc.analyze.treesitter_adapter import TreeSitterAdapter, is_treesitter_available
from autodoc.models import ImportEdge, IngestResult, RepoGraph


def build_default_registry(prefer_treesitter: bool = True) -> AdapterRegistry:
    """Create an AdapterRegistry with Python AST, optional tree-sitter, and safe fallback."""
    registry = AdapterRegistry()
    registry.register(PythonASTAdapter())
    if prefer_treesitter and is_treesitter_available():
        registry.register(TreeSitterAdapter())
    registry.set_fallback(RegexPolyglotAdapter())
    return registry


def _resolve_target(source_file: str, target: str, known_files: set[str]) -> str | None:
    """Best-effort resolution of import/include target to an ingested repo file."""
    clean = target.strip()
    if clean.startswith("."):
        base_dir = os.path.dirname(source_file)
        rel_dots = clean.lstrip(".")
        dot_count = len(clean) - len(rel_dots)
        for _ in range(max(0, dot_count - 1)):
            base_dir = os.path.dirname(base_dir)
        rel_path = rel_dots.replace(".", "/")
        for ext in ("", ".py", ".ts", ".tsx", ".js", ".jsx", "/index.ts", "/index.js", "/__init__.py"):
            candidate = os.path.normpath(os.path.join(base_dir, rel_path + ext)).replace("\\", "/")
            if candidate in known_files:
                return candidate

    mod_path = clean.replace(".", "/").replace("::", "/")
    src_dir = os.path.dirname(source_file)
    candidates: list[str] = []
    for ext in ("", ".py", ".ts", ".tsx", ".js", ".go", ".rs", ".java", ".cs", ".h", ".hpp", ".c", ".cpp"):
        target_rel = mod_path + ext
        if target_rel in known_files:
            return target_rel
        # Prefer sibling/local-package match before global suffix match (reduces monorepo collisions)
        if src_dir:
            local_candidate = os.path.normpath(os.path.join(src_dir, target_rel)).replace("\\", "/")
            if local_candidate in known_files:
                return local_candidate
        for kf in sorted(known_files):
            if kf.endswith("/" + target_rel) or kf == target_rel:
                candidates.append(kf)
    if candidates:
        # Pick the candidate sharing the longest common directory prefix with source_file
        candidates.sort(key=lambda c: (-len(os.path.commonprefix([source_file, c])), len(c), c))
        return candidates[0]
    return None


def analyze_repository(
    ingest: IngestResult,
    registry: AdapterRegistry | None = None,
) -> RepoGraph:
    """Run Stage 2 analysis across all ingested files and build RepoGraph."""
    reg = registry or build_default_registry()
    known_files = {f.rel_path for f in ingest.files}
    lang_counts: Counter[str] = Counter()

    graph = RepoGraph(root_dir=ingest.root_dir, files=list(ingest.files))

    for file_rec in ingest.files:
        lang_counts[file_rec.language] += 1
        adapter = reg.get(file_rec.language)
        if adapter is None:
            continue
        graph.symbols.extend(adapter.extract_symbols(file_rec))
        for edge in adapter.extract_imports(file_record=file_rec):
            resolved = _resolve_target(file_rec.rel_path, edge.target, known_files)
            graph.edges.append(
                ImportEdge(
                    source_file=edge.source_file,
                    target=edge.target,
                    resolved_file=resolved,
                    kind=edge.kind,
                )
            )

    graph.languages = dict(lang_counts)
    return graph
