"""AST analizi: koddan çıkarılabilen gerçekler (imza, raise, return, import)."""
from __future__ import annotations

import ast
import io
import sys
from dataclasses import dataclass, field
from pathlib import Path

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)
_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass
class Symbol:
    kind: str                      # module | class | function | method
    name: str
    qualname: str
    lineno: int
    doc: str | None = None
    args: list = field(default_factory=list)    # [(ad, anotasyon|None)]
    returns: str | None = None
    raises: list = field(default_factory=list)
    returns_value: bool = False
    yields: bool = False
    signature: str = ""
    source: str = ""
    insert_at: int | None = None   # docstring'in gireceği 0-tabanlı satır indeksi
    indent: str = ""
    children: list = field(default_factory=list)


@dataclass
class Module:
    path: Path
    name: str
    symbol: Symbol
    imports: set = field(default_factory=set)
    has_main: bool = False


def module_name(path):
    parts = list(path.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _shallow(node):
    """İç içe fonksiyon/sınıfa girmeden alt düğümleri gezer."""
    stack = list(ast.iter_child_nodes(node))
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, _SCOPES):
            stack.extend(ast.iter_child_nodes(n))


def _docstring(node):
    b = node.body
    if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
            and isinstance(b[0].value.value, str):
        return b[0].value.value
    return None


def _insert_point(node, lines):
    """Docstring girişi için (satır indeksi, girinti); güvenli değilse None."""
    first = node.body[0]
    line = min([first.lineno] + [d.lineno for d in getattr(first, "decorator_list", [])])
    prefix = lines[line - 1][:first.col_offset] if line == first.lineno else \
        lines[line - 1][:len(lines[line - 1]) - len(lines[line - 1].lstrip())]
    if prefix.strip():             # `def f(): return 1` gibi tek satırlık gövde
        return None
    return line - 1, prefix


def _ann(x):
    return ast.unparse(x.annotation) if x is not None and x.annotation else None


def _func(node, lines, src, scope, method):
    a = node.args
    args = [(x.arg, _ann(x)) for x in a.posonlyargs + a.args + a.kwonlyargs]
    if a.vararg:
        args.append(("*" + a.vararg.arg, _ann(a.vararg)))
    if a.kwarg:
        args.append(("**" + a.kwarg.arg, _ann(a.kwarg)))
    if method and args and args[0][0] in ("self", "cls"):
        args = args[1:]
    raises, rv, yl = [], False, False
    for n in _shallow(node):
        if isinstance(n, ast.Raise) and n.exc is not None:
            nm = ast.unparse(n.exc.func if isinstance(n.exc, ast.Call) else n.exc)
            if nm.split(".")[-1][:1].isupper() and nm not in raises:
                raises.append(nm)
        elif isinstance(n, ast.Return) and n.value is not None and not (
                isinstance(n.value, ast.Constant) and n.value.value is None):
            rv = True
        elif isinstance(n, (ast.Yield, ast.YieldFrom)):
            yl = True
    ret = ast.unparse(node.returns) if node.returns else None
    s = Symbol(kind="method" if method else "function", name=node.name,
               qualname=f"{scope}.{node.name}" if scope else node.name, lineno=node.lineno,
               doc=_docstring(node), args=args, returns=ret, raises=raises, returns_value=rv,
               yields=yl, signature=f"{node.name}({ast.unparse(a)})" + (f" -> {ret}" if ret else ""),
               source=(ast.get_source_segment(src, node) or "")[:3000])
    if s.doc is None:
        ip = _insert_point(node, lines)
        if ip:
            s.insert_at, s.indent = ip
    return s


def _class(node, lines, src, scope):
    qual = f"{scope}.{node.name}" if scope else node.name
    bases = ", ".join(ast.unparse(b) for b in node.bases)
    s = Symbol(kind="class", name=node.name, qualname=qual, lineno=node.lineno,
               doc=_docstring(node), signature=f"class {node.name}" + (f"({bases})" if bases else ""),
               source=(ast.get_source_segment(src, node) or "")[:3000])
    if s.doc is None:
        ip = _insert_point(node, lines)
        if ip:
            s.insert_at, s.indent = ip
    for ch in node.body:
        if isinstance(ch, _FUNCS):
            s.children.append(_func(ch, lines, src, qual, True))
        elif isinstance(ch, ast.ClassDef):
            s.children.append(_class(ch, lines, src, qual))
    return s


def _resolve(n, parts, is_init):
    if n.level == 0:
        return n.module
    pkg = parts if is_init else parts[:-1]
    cut = len(pkg) - (n.level - 1)
    if cut < 0:
        return None
    return ".".join(pkg[:cut] + (n.module.split(".") if n.module else [])) or None


def analyze(rel, text):
    tree = ast.parse(text)
    lines = io.StringIO(text, newline="").readlines()
    name = module_name(rel)
    msym = Symbol(kind="module", name=name or rel.stem, qualname=name or rel.stem, lineno=1,
                  doc=_docstring(tree), source=text[:3000])
    if msym.doc is None and tree.body:
        for i, l in enumerate(lines):
            if l.strip() and not l.lstrip().startswith("#"):
                msym.insert_at = i
                break
    for n in tree.body:
        if isinstance(n, _FUNCS):
            msym.children.append(_func(n, lines, text, "", False))
        elif isinstance(n, ast.ClassDef):
            msym.children.append(_class(n, lines, text, ""))
    mod = Module(rel, name, msym)
    parts, is_init = (name.split(".") if name else []), rel.name == "__init__.py"
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mod.imports.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            base = _resolve(n, parts, is_init)
            if base:
                mod.imports.add(base)
                mod.imports.update(f"{base}.{a.name}" for a in n.names)
    mod.has_main = any(isinstance(n, ast.If) and "__name__" in ast.unparse(n.test)
                       and "__main__" in ast.unparse(n.test) for n in tree.body)
    return mod


def analyze_repo(repo):
    mods = []
    for f in repo.py_files:
        try:
            mods.append(analyze(f, repo.read(f)))
        except SyntaxError as e:
            print(f"[atlandı] {f}: SyntaxError {e.msg} (satır {e.lineno})", file=sys.stderr)
    return mods


def import_graph(mods):
    """Depo-içi import bağımlılık kenarları: [(kaynak, hedef)]."""
    names = {m.name for m in mods if m.name}
    edges = set()
    for m in mods:
        for imp in m.imports:
            parts = imp.split(".")
            for k in range(len(parts), 0, -1):
                t = ".".join(parts[:k])
                if t in names:
                    if t != m.name:
                        edges.add((m.name, t))
                    break
    return sorted(edges)
