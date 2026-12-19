"""Python ground-truth analyzer using stdlib `ast`."""

from __future__ import annotations

import ast
import hashlib

from autodoc.analyze.base import LanguageAdapter
from autodoc.models import FileRecord, ImportEdge, ParameterInfo, SymbolInfo


class _ScopeBodyVisitor(ast.NodeVisitor):
    """Collect return, yield, and raise facts strictly within the current function scope."""

    def __init__(self) -> None:
        self.has_return_value = False
        self.has_yield = False
        self.raises: list[str] = []
        self._except_stack: list[str] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        # Do not descend into nested functions
        return

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return

    def visit_Return(self, node: ast.Return) -> None:
        if node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                self.has_return_value = True
        self.generic_visit(node)

    def visit_Yield(self, node: ast.Yield) -> None:
        self.has_yield = True
        self.generic_visit(node)

    def visit_YieldFrom(self, node: ast.YieldFrom) -> None:
        self.has_yield = True
        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        exc_name = ast.unparse(node.type) if node.type is not None else "Exception"
        self._except_stack.append(exc_name)
        for stmt in node.body:
            self.visit(stmt)
        self._except_stack.pop()

    def visit_Raise(self, node: ast.Raise) -> None:
        if node.exc is not None:
            if isinstance(node.exc, ast.Call):
                name = ast.unparse(node.exc.func)
            else:
                name = ast.unparse(node.exc)
            if name not in self.raises:
                self.raises.append(name)
        elif self._except_stack:
            caught = self._except_stack[-1]
            if caught not in self.raises:
                self.raises.append(caught)
        self.generic_visit(node)


def _extract_parameters(args: ast.arguments) -> list[ParameterInfo]:
    params: list[ParameterInfo] = []
    pos_all = list(args.posonlyargs) + list(args.args)
    num_pos_defaults = len(args.defaults)
    first_default_idx = len(pos_all) - num_pos_defaults

    for idx, arg in enumerate(pos_all):
        kind = "positional_only" if idx < len(args.posonlyargs) else "positional"
        default = None
        if idx >= first_default_idx:
            default = ast.unparse(args.defaults[idx - first_default_idx])
        ann = ast.unparse(arg.annotation) if arg.annotation is not None else None
        params.append(ParameterInfo(name=arg.arg, type_annotation=ann, default=default, kind=kind))

    if args.vararg is not None:
        ann = ast.unparse(args.vararg.annotation) if args.vararg.annotation is not None else None
        params.append(ParameterInfo(name=f"*{args.vararg.arg}", type_annotation=ann, kind="vararg"))

    for arg, kw_def in zip(args.kwonlyargs, args.kw_defaults):
        ann = ast.unparse(arg.annotation) if arg.annotation is not None else None
        default = ast.unparse(kw_def) if kw_def is not None else None
        params.append(ParameterInfo(name=arg.arg, type_annotation=ann, default=default, kind="keyword_only"))

    if args.kwarg is not None:
        ann = ast.unparse(args.kwarg.annotation) if args.kwarg.annotation is not None else None
        params.append(ParameterInfo(name=f"**{args.kwarg.arg}", type_annotation=ann, kind="kwarg"))

    return params


def _docstring_span(body: list[ast.stmt]) -> tuple[str | None, int | None, int | None]:
    if not body:
        return None, None, None
    first = body[0]
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return first.value.value, first.lineno, first.end_lineno
    return None, None, None


def _hash_span(lines: list[str], start: int, end: int) -> str:
    snippet = "\n".join(lines[max(0, start - 1) : end])
    return hashlib.sha256(snippet.encode("utf-8")).hexdigest()[:16]


def _format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef, params: list[ParameterInfo]) -> str:
    prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
    parts: list[str] = []
    for p in params:
        s = p.name
        if p.type_annotation:
            s += f": {p.type_annotation}"
        if p.default is not None:
            s += f" = {p.default}"
        parts.append(s)
    ret = f" -> {ast.unparse(node.returns)}" if node.returns is not None else ""
    return f"{prefix}{node.name}({', '.join(parts)}){ret}"


class PythonASTAdapter(LanguageAdapter):
    """Ground-truth Python analyzer backed by stdlib `ast`."""

    languages = ("python",)

    def extract_symbols(self, file_record: FileRecord) -> list[SymbolInfo]:
        try:
            tree = ast.parse(file_record.content.lstrip("\ufeff") if isinstance(file_record.content, str) else file_record.content)
        except SyntaxError:
            return []

        lines = file_record.content.splitlines()
        symbols: list[SymbolInfo] = []

        # Module-level symbol
        mod_doc, mod_doc_start, mod_doc_end = _docstring_span(tree.body)
        symbols.append(
            SymbolInfo(
                name=file_record.rel_path,
                qualname=file_record.rel_path,
                kind="module",
                file_path=file_record.rel_path,
                language="python",
                start_line=1,
                end_line=max(1, len(lines)),
                signature=f"module {file_record.rel_path}",
                body_start_line=1,
                existing_doc=mod_doc,
                doc_start_line=mod_doc_start,
                doc_end_line=mod_doc_end,
                source_hash=file_record.sha256[:16],
            )
        )

        def visit_body(stmts: list[ast.stmt], prefix: str, in_class: bool) -> None:
            for node in stmts:
                if isinstance(node, ast.ClassDef):
                    qual = f"{prefix}.{node.name}" if prefix else node.name
                    doc, d_start, d_end = _docstring_span(node.body)
                    bases = ", ".join(ast.unparse(b) for b in node.bases)
                    sig = f"class {node.name}({bases})" if bases else f"class {node.name}"
                    first_stmt = node.body[0] if node.body else None
                    is_single = first_stmt is not None and first_stmt.lineno == node.lineno
                    symbols.append(
                        SymbolInfo(
                            name=node.name,
                            qualname=qual,
                            kind="class",
                            file_path=file_record.rel_path,
                            language="python",
                            start_line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            signature=sig,
                            decorators=[ast.unparse(d) for d in node.decorator_list],
                            is_single_line_body=is_single,
                            body_start_line=first_stmt.lineno if first_stmt else node.lineno + 1,
                            body_start_col=first_stmt.col_offset if first_stmt else None,
                            existing_doc=doc,
                            doc_start_line=d_start,
                            doc_end_line=d_end,
                            source_hash=_hash_span(lines, node.lineno, node.end_lineno or node.lineno),
                        )
                    )
                    visit_body(node.body, qual, in_class=True)

                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    qual = f"{prefix}.{node.name}" if prefix else node.name
                    params = _extract_parameters(node.args)
                    visitor = _ScopeBodyVisitor()
                    for stmt in node.body:
                        visitor.visit(stmt)
                    doc, d_start, d_end = _docstring_span(node.body)
                    first_stmt = node.body[0] if node.body else None
                    # Check if single-line body: def foo(): return 1
                    is_single = first_stmt is not None and first_stmt.lineno == node.lineno
                    symbols.append(
                        SymbolInfo(
                            name=node.name,
                            qualname=qual,
                            kind="method" if in_class else "function",
                            file_path=file_record.rel_path,
                            language="python",
                            start_line=node.lineno,
                            end_line=node.end_lineno or node.lineno,
                            signature=_format_signature(node, params),
                            parameters=params,
                            return_type=ast.unparse(node.returns) if node.returns is not None else None,
                            has_return_value=visitor.has_return_value,
                            has_yield=visitor.has_yield,
                            raises=visitor.raises,
                            decorators=[ast.unparse(d) for d in node.decorator_list],
                            is_async=isinstance(node, ast.AsyncFunctionDef),
                            is_single_line_body=is_single,
                            body_start_line=first_stmt.lineno if first_stmt else node.lineno + 1,
                            body_start_col=first_stmt.col_offset if first_stmt else None,
                            existing_doc=doc,
                            doc_start_line=d_start,
                            doc_end_line=d_end,
                            source_hash=_hash_span(lines, node.lineno, node.end_lineno or node.lineno),
                        )
                    )

        visit_body(tree.body, "", in_class=False)
        return symbols

    def extract_imports(self, file_record: FileRecord) -> list[ImportEdge]:
        try:
            tree = ast.parse(file_record.content.lstrip("\ufeff") if isinstance(file_record.content, str) else file_record.content)
        except SyntaxError:
            return []

        edges: list[ImportEdge] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    edges.append(ImportEdge(source_file=file_record.rel_path, target=alias.name, kind="import"))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                prefix = "." * node.level
                target = f"{prefix}{mod}" if mod else prefix
                edges.append(ImportEdge(source_file=file_record.rel_path, target=target, kind="from_import"))
        return edges
