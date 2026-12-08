"""Kaynak alımı: dizin veya git URL -> filtrelenmiş dosya listesi, ağaç ve digest."""
from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

IGNORE_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "env", "build",
               "dist", ".mypy_cache", ".pytest_cache", ".tox", ".idea", ".vscode"}
SKIP_EXT = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip", ".gz", ".pyc",
            ".so", ".woff", ".woff2", ".lock"}
MAX_BYTES = 200_000


@dataclass
class Repo:
    root: Path
    name: str
    files: list = field(default_factory=list)  # root'a göre göreli Path'ler

    def read(self, rel, strict=False):
        # newline="" : CRLF/LF aynen korunur; satır numaraları AST ile uyumlu kalır.
        with open(self.root / rel, encoding="utf-8", newline="",
                  errors="strict" if strict else "replace") as f:
            return f.read()

    @property
    def py_files(self):
        return [f for f in self.files if f.suffix == ".py"]


def is_url(s):
    return s.startswith("https://")


def load(source):
    if is_url(source):
        tmp = tempfile.mkdtemp(prefix="autodoc_")
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
        try:
            subprocess.run(["git", "-c", "protocol.ext.allow=never", "clone", "--depth", "1",
                            "--", source, tmp], check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            raise SystemExit(f"git clone başarısız: {e.stderr.decode(errors='replace').strip()}")
        root = Path(tmp)
        name = source.rstrip("/").removesuffix(".git").rsplit("/", 1)[-1]
    else:
        root = Path(source).resolve()
        if not root.is_dir():
            raise SystemExit(f"Dizin bulunamadı: {source}")
        name = root.name
    files = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d not in IGNORE_DIRS and not d.endswith(".egg-info"))
        for fn in sorted(fns):
            p = Path(dp) / fn
            # Symlink: güvenilmeyen depoda /etc/passwd gibi hedeflere sızmayı engeller.
            if p.is_symlink() or p.suffix.lower() in SKIP_EXT or fn == "package-lock.json":
                continue
            if p.stat().st_size <= MAX_BYTES:
                files.append(p.relative_to(root))
    return Repo(root, name, files)


def tree(repo):
    node = {}
    for f in repo.files:
        d = node
        for part in f.parts:
            d = d.setdefault(part, {})
    out = [repo.name + "/"]

    def rec(d, pre):
        items = sorted(d.items(), key=lambda kv: (not kv[1], kv[0]))
        for i, (k, v) in enumerate(items):
            last = i == len(items) - 1
            out.append(f"{pre}{'└── ' if last else '├── '}{k}{'/' if v else ''}")
            if v:
                rec(v, pre + ("    " if last else "│   "))

    rec(node, "")
    return "\n".join(out)


def digest(repo):
    """gitingest benzeri: tek metinde ağaç + tüm metin dosyaları (LLM'e yapıştırmalık)."""
    parts = [f"Repository: {repo.name}", f"Files: {len(repo.files)}", "",
             "Directory structure:", tree(repo), ""]
    for f in repo.files:
        raw = (repo.root / f).read_bytes()
        if b"\0" in raw[:1024]:
            continue
        parts += ["=" * 48, f"FILE: {f.as_posix()}", "=" * 48, raw.decode("utf-8", "replace"), ""]
    body = "\n".join(parts)
    return f"Estimated tokens: ~{len(body) // 4} (chars/4)\n{body}"
