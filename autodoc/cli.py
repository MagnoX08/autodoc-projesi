"""Komut satırı arayüzü: ingest | readme | docstrings."""
from __future__ import annotations

import argparse
import difflib
import os
import sys
from pathlib import Path

from .analyze import analyze_repo
from .docstrings import apply, coverage
from .ingest import digest, is_url, load
from .llm import HeuristicBackend, LLMBackend
from .readme import build


def _backend(a):
    if a.backend == "heuristic":
        return HeuristicBackend()
    model = a.model or os.environ.get("AUTODOC_MODEL")
    if not model:
        raise SystemExit("LLM backend için --model veya AUTODOC_MODEL gerekli")
    return LLMBackend(a.backend, model, a.lang)


def _emit(text, out):
    if out:
        Path(out).write_text(text, encoding="utf-8")
        print(f"yazıldı: {out}", file=sys.stderr)
    else:
        print(text)


def cmd_ingest(a):
    _emit(digest(load(a.source)), a.output)


def cmd_readme(a):
    repo = load(a.source)
    _emit(build(repo, analyze_repo(repo), _backend(a), a.lang), a.output)


def cmd_docstrings(a):
    repo = load(a.source)
    mods = analyze_repo(repo)
    done, total = coverage(mods)
    print(f"docstring kapsamı: {done}/{total}", file=sys.stderr)
    if a.check:
        return 0 if done == total else 1
    if a.write and is_url(a.source):
        raise SystemExit("--write uzak depoda anlamsız (geçici klon).")
    backend, changed = _backend(a), 0
    for m in mods:
        try:
            text = repo.read(m.path, strict=True)
            new, n = apply(text, m.symbol, backend)
        except (UnicodeDecodeError, ValueError) as e:
            print(f"[atlandı] {m.path}: {e}", file=sys.stderr)
            continue
        if not n:
            continue
        changed += n
        if a.write:
            (repo.root / m.path).write_text(new, encoding="utf-8", newline="")
        else:
            sys.stdout.writelines(difflib.unified_diff(
                text.splitlines(True), new.splitlines(True), f"a/{m.path}", f"b/{m.path}"))
    print(f"{changed} docstring eklendi" + ("" if a.write else " (önizleme; yazmak için --write)"),
          file=sys.stderr)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="autodoc", description="README ve docstring üretici")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, llm=True):
        sp = sub.add_parser(name)
        sp.add_argument("source", help="yerel dizin veya https:// git URL")
        if llm:
            sp.add_argument("--backend", choices=["heuristic", "anthropic", "openai"], default="heuristic")
            sp.add_argument("--model")
            sp.add_argument("--lang", default="en", help="çıktı dili kodu (en, tr, ...)")
        sp.set_defaults(fn=fn)
        return sp

    add("ingest", cmd_ingest, llm=False).add_argument("-o", "--output")
    add("readme", cmd_readme).add_argument("-o", "--output")
    d = add("docstrings", cmd_docstrings)
    d.add_argument("--write", action="store_true", help="dosyaları yerinde güncelle (varsayılan: diff)")
    d.add_argument("--check", action="store_true", help="yalnızca kapsamı raporla; eksik varsa exit 1")
    a = p.parse_args(argv)
    sys.exit(a.fn(a) or 0)
