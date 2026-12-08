"""Docstring üretimi: AST gerçekleri + backend'in anlam katmanı, kaynağa yalnızca
satır ekleyerek (yeniden biçimlendirmeden) işlenir ve semantik değişmezlik doğrulanır."""
from __future__ import annotations

import ast
import io


def flatten(sym):
    yield sym
    for c in sym.children:
        yield from flatten(c)


def coverage(mods):
    syms = [s for m in mods for s in flatten(m.symbol)]
    return sum(s.doc is not None for s in syms), len(syms)


def _s(x):
    return " ".join(str(x).split())


def compose(sym, d):
    """Google stili docstring satırları."""
    P = d.get("params") if isinstance(d.get("params"), dict) else {}
    R = d.get("raises") if isinstance(d.get("raises"), dict) else {}
    lines = [_s(d["summary"])]
    if d.get("details"):
        lines += ["", *[l.rstrip() for l in str(d["details"]).strip().splitlines()]]
    if sym.kind in ("function", "method"):
        if sym.args:
            lines += ["", "Args:"]
            for n, ann in sym.args:
                lines.append(f"    {n}{f' ({ann})' if ann else ''}: {_s(P.get(n.lstrip('*'), ''))}".rstrip())
        if sym.returns_value or sym.yields:
            lines += ["", "Yields:" if sym.yields else "Returns:"]
            t = f"{sym.returns}: " if sym.returns and not sym.yields else ""
            lines.append(f"    {t}{_s(d.get('returns', ''))}".rstrip())
        if sym.raises:
            lines += ["", "Raises:"] + [f"    {e}: {_s(R.get(e, ''))}".rstrip() for e in sym.raises]
    return [l.replace("\\", "\\\\").replace('"""', '\\"\\"\\"') for l in lines]


def render(lines, indent, nl):
    if len(lines) == 1 and not lines[0].endswith('"'):
        out = [f'{indent}"""{lines[0]}"""']
    else:
        out = [f'{indent}"""{lines[0]}'] + [(indent + l) if l else "" for l in lines[1:]] + [f'{indent}"""']
    return [x + nl for x in out]


def _dump_without_docs(src):
    tree = ast.parse(src)
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            b = n.body[0]
            if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) \
                    and isinstance(b.value.value, str):
                n.body = n.body[1:] or [ast.Pass()]
    return ast.dump(tree)


def apply(text, root_sym, backend):
    """Eksik docstring'leri ekler; (yeni_metin, eklenen_sayısı) döner. Var olanlara dokunmaz."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = io.StringIO(text, newline="").readlines()
    edits = []
    for s in flatten(root_sym):
        if s.doc is None and s.insert_at is not None:
            block = render(compose(s, backend.doc(s)), s.indent, nl)
            if s.kind in ("class", "module") and lines[s.insert_at].strip():
                block.append(nl)   # black/PEP 257: sınıf/modül docstring'inden sonra boş satır
            edits.append((s.insert_at, block))
    for at, block in sorted(edits, key=lambda e: e[0], reverse=True):
        lines[at:at] = block       # sondan başa: önceki indeksler kaymaz
    new = "".join(lines)
    if edits and _dump_without_docs(text) != _dump_without_docs(new):
        raise ValueError("semantik değişmezlik doğrulaması başarısız; dosya yazılmadı")
    return new, len(edits)
