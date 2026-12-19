"""Stage 4: Non-destructive line-insertion documenter with Python AST invariance verification."""

from __future__ import annotations

import ast
import copy
import difflib
from pathlib import Path

from autodoc.models import DocSuggestion, FileRecord, RepoGraph, SymbolInfo, WritePreview


class ASTInvarianceError(RuntimeError):
    """Raised when a proposed Python edit alters AST semantics beyond docstrings."""


def _strip_docstrings(tree: ast.AST) -> ast.AST:
    """Return a deep copy of a Python AST with all module/class/function docstrings removed."""
    cloned = copy.deepcopy(tree)
    for node in ast.walk(cloned):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                node.body = node.body[1:]
    return cloned


def verify_python_ast_invariance(original_src: str, updated_src: str) -> bool:
    """Verify that original and updated Python sources have identical docstring-stripped ASTs."""
    orig_tree = _strip_docstrings(ast.parse(original_src))
    new_tree = _strip_docstrings(ast.parse(updated_src))
    return ast.dump(orig_tree) == ast.dump(new_tree)


def _format_python_docstring(symbol: SymbolInfo, sug: DocSuggestion, indent: str) -> list[str]:
    body_lines: list[str] = [sug.summary or f"{symbol.kind.capitalize()} `{symbol.name}`."]
    if sug.description:
        body_lines.extend(["", sug.description])

    non_self_params = [p for p in symbol.parameters if p.name not in ("self", "cls")]
    if non_self_params:
        body_lines.extend(["", "Args:"])
        for p in non_self_params:
            p_desc = sug.param_descriptions.get(p.name, f"{p.type_annotation or 'Any'} parameter.")
            body_lines.append(f"    {p.name}: {p_desc}")

    if symbol.has_return_value or symbol.has_yield or (symbol.return_type and symbol.return_type != "None"):
        body_lines.extend(["", "Returns:"])
        ret_text = sug.return_description or (symbol.return_type or "Value")
        body_lines.append(f"    {ret_text}")

    if symbol.raises:
        body_lines.extend(["", "Raises:"])
        for exc in symbol.raises:
            body_lines.append(f"    {exc}: Raised during execution.")

    safe_lines = [line.replace('"""', '\\"\\"\\"') for line in body_lines]
    if len(safe_lines) == 1:
        return [f'{indent}"""{safe_lines[0]}"""']

    out = [f'{indent}"""{safe_lines[0]}']
    for line in safe_lines[1:]:
        out.append(f"{indent}{line}" if line else "")
    out.append(f'{indent}"""')
    return out


def _format_c_style_comment(symbol: SymbolInfo, sug: DocSuggestion, indent: str) -> list[str]:
    lang = symbol.language
    summary = sug.summary or f"{symbol.kind} {symbol.name}"
    if lang == "sql":
        return [f"{indent}-- {summary}"]
    if lang == "go":
        return [f"{indent}// {symbol.name} {summary}"]
    if lang in ("rust", "csharp"):
        lines = [f"{indent}/// {summary}"]
        for p in symbol.parameters:
            desc = sug.param_descriptions.get(p.name, p.type_annotation or "parameter")
            lines.append(f"{indent}/// * `{p.name}` - {desc}")
        return lines

    # JS/TS/Java/C/C++ JSDoc / Doxygen style
    lines = [f"{indent}/**", f"{indent} * {summary}"]
    for p in symbol.parameters:
        desc = sug.param_descriptions.get(p.name, p.type_annotation or "parameter")
        lines.append(f"{indent} * @param {p.name} {desc}")
    if sug.return_description:
        lines.append(f"{indent} * @returns {sug.return_description}")
    lines.append(f"{indent} */")
    return lines


def _leading_ws(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]


def _apply_python_inserts(
    lines: list[str],
    symbols: list[SymbolInfo],
    suggestions: dict[tuple[str, str], DocSuggestion],
) -> tuple[list[str], int]:
    """Insert Python docstrings bottom-up using line numbers only (never ast.unparse)."""
    updated = list(lines)
    count = 0
    targets = [
        s for s in symbols
        if s.existing_doc is None and s.kind in ("class", "function", "method")
    ]
    # Process bottom-up so earlier line numbers stay valid
    for sym in sorted(targets, key=lambda s: s.start_line, reverse=True):
        sug = suggestions.get((sym.file_path, sym.qualname))
        if sug is None or sug.blocked_reason:
            continue

        if sym.is_single_line_body:
            # Split cleanly right before AST's body_start_col (handles type hints, -> annotations, strings)
            header_idx = sym.start_line - 1
            raw_line = updated[header_idx]
            base_indent = _leading_ws(raw_line)
            body_indent = base_indent + "    "
            if sym.body_start_col is not None and sym.body_start_col > 0:
                header_part = raw_line[: sym.body_start_col].rstrip()
                body_part = raw_line[sym.body_start_col :].strip()
            else:
                colon_pos = raw_line.find(":", raw_line.find(")") if ")" in raw_line else 0)
                if colon_pos == -1:
                    continue
                header_part = raw_line[: colon_pos + 1]
                body_part = raw_line[colon_pos + 1 :].strip()
            doc_lines = _format_python_docstring(sym, sug, body_indent)
            replacement = [header_part, *doc_lines, f"{body_indent}{body_part}"]
            updated[header_idx : header_idx + 1] = replacement
            count += 1
        else:
            body_idx = (sym.body_start_line or (sym.start_line + 1)) - 1
            if body_idx < 0 or body_idx >= len(updated):
                continue
            body_indent = _leading_ws(updated[body_idx])
            if not body_indent:
                body_indent = _leading_ws(updated[sym.start_line - 1]) + "    "
            doc_lines = _format_python_docstring(sym, sug, body_indent)
            updated[body_idx:body_idx] = doc_lines
            count += 1

    return updated, count


def _apply_comment_inserts(
    lines: list[str],
    symbols: list[SymbolInfo],
    suggestions: dict[tuple[str, str], DocSuggestion],
) -> tuple[list[str], int]:
    """Insert preceding doc comments bottom-up for non-Python code files."""
    updated = list(lines)
    count = 0
    targets = [
        s for s in symbols
        if s.existing_doc is None
        and s.kind in ("class", "function", "method", "interface", "struct", "enum", "table")
        and s.language in ("javascript", "typescript", "go", "rust", "java", "csharp", "c", "cpp", "sql")
    ]
    for sym in sorted(targets, key=lambda s: s.start_line, reverse=True):
        sug = suggestions.get((sym.file_path, sym.qualname))
        if sug is None or sug.blocked_reason:
            continue
        idx = sym.start_line - 1
        if idx < 0 or idx >= len(updated):
            continue
        indent = _leading_ws(updated[idx])
        comment_lines = _format_c_style_comment(sym, sug, indent)
        updated[idx:idx] = comment_lines
        count += 1
    return updated, count


def build_write_previews(
    graph: RepoGraph,
    suggestions: dict[tuple[str, str], DocSuggestion],
) -> list[WritePreview]:
    """Generate unified diffs and verify Python AST invariance before writing."""
    by_file: dict[str, list[SymbolInfo]] = {}
    for sym in graph.symbols:
        by_file.setdefault(sym.file_path, []).append(sym)

    previews: list[WritePreview] = []
    for file_rec in graph.files:
        syms = by_file.get(file_rec.rel_path, [])
        if not syms:
            continue
        eol = file_rec.line_ending
        orig_lines = file_rec.content.splitlines()

        if file_rec.language == "python":
            new_lines, count = _apply_python_inserts(orig_lines, syms, suggestions)
        else:
            new_lines, count = _apply_comment_inserts(orig_lines, syms, suggestions)

        if count == 0:
            continue

        trailing_eol = eol if file_rec.content.endswith(("\n", "\r\n")) else ""
        updated_content = eol.join(new_lines) + trailing_eol

        ast_ok = True
        if file_rec.language == "python":
            ast_ok = verify_python_ast_invariance(file_rec.content, updated_content)
            if not ast_ok:
                raise ASTInvarianceError(
                    f"AST invariance check failed for {file_rec.rel_path}; aborting write."
                )

        diff = "".join(
            difflib.unified_diff(
                file_rec.content.splitlines(keepends=True),
                updated_content.splitlines(keepends=True),
                fromfile=f"a/{file_rec.rel_path}",
                tofile=f"b/{file_rec.rel_path}",
            )
        )
        previews.append(
            WritePreview(
                file_path=file_rec.rel_path,
                unified_diff=diff,
                original_content=file_rec.content,
                updated_content=updated_content,
                symbols_updated=count,
                ast_verified=ast_ok,
            )
        )
    return previews


def apply_write_previews(root_dir: str, previews: list[WritePreview]) -> list[str]:
    """Write verified previews to disk preserving exact line endings."""
    written: list[str] = []
    root = Path(root_dir)
    for prev in previews:
        target = root / prev.file_path
        target.write_bytes(prev.updated_content.encode("utf-8"))
        written.append(prev.file_path)
    return written
