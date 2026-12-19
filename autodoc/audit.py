"""Stale documentation detector comparing existing docs against ground-truth AST/parser facts."""

from __future__ import annotations

import re

from autodoc.models import RepoGraph, StaleFinding, SymbolInfo

_ARG_LINE_RE = re.compile(r"^\s*(?:@param\s+|:\s*param\s+)?(?P<name>[A-Za-z_]\w*)\s*(?:\([^)]*\))?\s*:")
_RAISE_LINE_RE = re.compile(r"^\s*(?:@throws\s+|:\s*raises?\s+)?(?P<exc>[A-Za-z_][\w.]*)\s*:")


def _extract_documented_sections(doc: str) -> tuple[set[str], set[str], bool]:
    """Parse parameter names, raised exceptions, and Returns presence from an existing docstring/comment."""
    doc_params: set[str] = set()
    doc_raises: set[str] = set()
    has_returns_section = False

    section: str | None = None
    for raw_line in doc.splitlines():
        line = raw_line.strip().lstrip("/*#- ").strip()
        lower = line.lower()
        if lower in ("args:", "parameters:", "params:"):
            section = "args"
            continue
        if lower in ("raises:", "throws:", "exceptions:"):
            section = "raises"
            continue
        if lower in ("returns:", "return:", "yields:") or "@return" in lower or ":return:" in lower:
            has_returns_section = True
            section = "returns"
            continue

        if "@param" in line:
            m = re.search(r"@param\s+(?:\{[^}]+\}\s+)?([A-Za-z_]\w*)", line)
            if m:
                doc_params.add(m.group(1))
            continue
        if "@throws" in line:
            m = re.search(r"@throws\s+([A-Za-z_][\w.]*)", line)
            if m:
                doc_raises.add(m.group(1))
            continue

        if section == "args":
            if not line:
                section = None
                continue
            m = _ARG_LINE_RE.match(line)
            if m:
                doc_params.add(m.group("name"))
        elif section == "raises":
            if not line:
                section = None
                continue
            m = _RAISE_LINE_RE.match(line)
            if m:
                doc_raises.add(m.group("exc"))

    return doc_params, doc_raises, has_returns_section


def audit_symbol(symbol: SymbolInfo) -> list[StaleFinding]:
    """Audit a single symbol's existing documentation against ground-truth AST/parser facts."""
    if not symbol.existing_doc or symbol.kind not in ("function", "method"):
        return []

    findings: list[StaleFinding] = []
    doc_params, doc_raises, has_returns_doc = _extract_documented_sections(symbol.existing_doc)
    actual_params = {p.name.lstrip("*") for p in symbol.parameters if p.name not in ("self", "cls")}

    if doc_params:
        for extra in sorted(doc_params - actual_params):
            findings.append(
                StaleFinding(
                    file_path=symbol.file_path,
                    symbol_qualname=symbol.qualname,
                    line=symbol.start_line,
                    issue_type="stale_param_doc",
                    details=f"Documented parameter '{extra}' does not exist in signature.",
                )
            )
        for missing in sorted(actual_params - doc_params):
            findings.append(
                StaleFinding(
                    file_path=symbol.file_path,
                    symbol_qualname=symbol.qualname,
                    line=symbol.start_line,
                    issue_type="missing_param_doc",
                    details=f"Signature parameter '{missing}' is missing from documented Args/Parameters.",
                )
            )

    if symbol.language == "python":
        actual_raises = {r.split(".")[-1] for r in symbol.raises}
        for extra_exc in sorted(doc_raises - actual_raises):
            if extra_exc not in symbol.raises:
                findings.append(
                    StaleFinding(
                        file_path=symbol.file_path,
                        symbol_qualname=symbol.qualname,
                        line=symbol.start_line,
                        issue_type="stale_raises_doc",
                        details=f"Documented exception '{extra_exc}' is not raised in function body.",
                    )
                )
        if doc_raises:
            for missing_exc in sorted(actual_raises - {r.split(".")[-1] for r in doc_raises}):
                findings.append(
                    StaleFinding(
                        file_path=symbol.file_path,
                        symbol_qualname=symbol.qualname,
                        line=symbol.start_line,
                        issue_type="missing_raises_doc",
                        details=f"Raised exception '{missing_exc}' is missing from Raises section.",
                    )
                )

        if has_returns_doc and not symbol.has_return_value and not symbol.has_yield:
            if symbol.return_type in (None, "None"):
                findings.append(
                    StaleFinding(
                        file_path=symbol.file_path,
                        symbol_qualname=symbol.qualname,
                        line=symbol.start_line,
                        issue_type="stale_return_doc",
                        details="Docstring documents a return value, but function returns None.",
                    )
                )

    return findings


def audit_graph(graph: RepoGraph) -> list[StaleFinding]:
    """Run stale documentation audit across all symbols in RepoGraph."""
    findings: list[StaleFinding] = []
    for sym in graph.symbols:
        findings.extend(audit_symbol(sym))
    return findings
