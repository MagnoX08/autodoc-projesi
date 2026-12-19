"""Stage 1: Secure repository and file ingestion (gitingest-style).

Supports local directories, HTTPS-only Git repositories, and ZIP archives
with symlink rejection, binary filtering, size/count caps, and zip-bomb defense.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from autodoc.models import FileRecord, IngestResult

DEFAULT_IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "env",
        "dist",
        "build",
        "target",
        ".next",
        ".nuxt",
        ".cache",
        ".autodoc_cache",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "coverage",
        "vendor",
        "bin",
        "obj",
    }
)

BINARY_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".svgz",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".a",
        ".lib",
        ".o",
        ".obj",
        ".class",
        ".jar",
        ".war",
        ".pyc",
        ".pyo",
        ".pyd",
        ".wasm",
        ".ttf",
        ".otf",
        ".woff",
        ".woff2",
        ".eot",
        ".mp3",
        ".mp4",
        ".wav",
        ".avi",
        ".mov",
        ".sqlite",
        ".db",
        ".lockb",
    }
)

EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".mts": "typescript",
    ".tsx": "typescript",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".cs": "csharp",
    ".java": "java",
    ".go": "go",
    ".rs": "rust",
    ".sql": "sql",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".toml": "toml",
    ".md": "markdown",
    ".markdown": "markdown",
    ".ini": "config",
    ".cfg": "config",
    ".conf": "config",
    ".env": "config",
    ".sh": "shell",
    ".ps1": "powershell",
}

FILENAME_TO_LANGUAGE: dict[str, str] = {
    "Dockerfile": "docker",
    "Makefile": "makefile",
    ".gitignore": "config",
    ".env.example": "config",
}


class IngestSecurityError(ValueError):
    """Raised when an input source violates security or resource limits."""


def detect_language(rel_path: str) -> str:
    """Detect programming or config language from filename/extension."""
    name = os.path.basename(rel_path)
    if name in FILENAME_TO_LANGUAGE:
        return FILENAME_TO_LANGUAGE[name]
    ext = os.path.splitext(name)[1].lower()
    return EXTENSION_TO_LANGUAGE.get(ext, "text")


def is_binary_bytes(raw: bytes) -> bool:
    """Return True if raw bytes appear to be binary."""
    if b"\x00" in raw[:8192]:
        return True
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def validate_https_git_url(url: str) -> str:
    """Ensure Git URL strictly uses https:// and has no unsafe schemes."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise IngestSecurityError(
            f"Only https:// Git URLs are permitted (got scheme={parsed.scheme!r})."
        )
    if parsed.username or parsed.password:
        raise IngestSecurityError("Embedded credentials in Git URLs are not allowed.")
    if "::" in url:
        raise IngestSecurityError("Remote helper syntax '::' is not allowed in Git URLs.")
    return url.strip()


def clone_https_repo(
    url: str,
    dest_dir: str,
    timeout_seconds: int = 120,
) -> str:
    """Clone an HTTPS Git repository with strict safety flags."""
    safe_url = validate_https_git_url(url)
    cmd = [
        "git",
        "-c",
        "protocol.ext.allow=never",
        "-c",
        "core.symlinks=false",
        "clone",
        "--depth",
        "1",
        "--no-recurse-submodules",
        "--",
        safe_url,
        dest_dir,
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git clone failed ({proc.returncode}): {proc.stderr.strip()}")
    return dest_dir


def safe_extract_zip(
    zip_path: str,
    dest_dir: str,
    max_files: int = 2000,
    max_total_bytes: int = 50 * 1024 * 1024,
    max_compression_ratio: float = 100.0,
) -> str:
    """Safely extract a ZIP archive with zip-bomb and path-traversal protection."""
    dest_root = Path(dest_dir).resolve()
    total_uncompressed = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise IngestSecurityError(
                f"Archive exceeds max_files limit ({len(infos)} > {max_files})."
            )

        for info in infos:
            # Reject symlinks inside ZIP (Unix external_attr S_IFLNK = 0o120000)
            unix_mode = (info.external_attr >> 16) & 0o170000
            if unix_mode == 0o120000:
                raise IngestSecurityError(f"Symlink entry rejected in archive: {info.filename}")

            # Reject path traversal
            member_path = (dest_root / info.filename).resolve()
            if not member_path.is_relative_to(dest_root):
                raise IngestSecurityError(f"Path traversal detected in archive: {info.filename}")

            total_uncompressed += info.file_size
            if total_uncompressed > max_total_bytes:
                raise IngestSecurityError(
                    f"Archive uncompressed size exceeds limit ({total_uncompressed} > {max_total_bytes})."
                )
            if info.compress_size > 0 and (info.file_size / info.compress_size) > max_compression_ratio:
                raise IngestSecurityError(
                    f"Suspicious compression ratio in archive entry: {info.filename}"
                )

        zf.extractall(dest_root)
    return str(dest_root)


def ingest_source(
    source: str,
    max_file_bytes: int = 512 * 1024,
    max_files: int = 2000,
    max_total_bytes: int = 50 * 1024 * 1024,
    ignored_dirs: frozenset[str] = DEFAULT_IGNORED_DIRS,
) -> IngestResult:
    """Ingest a local directory, ZIP archive, or https:// Git repository."""
    temp_dir: str | None = None
    source_str = source.strip()

    if source_str.startswith(("http://", "https://", "ssh://", "git://", "file://", "ext::")):
        temp_dir = tempfile.mkdtemp(prefix="autodoc_clone_")
        root_dir = clone_https_repo(source_str, temp_dir)
    else:
        src_path = Path(source_str)
        if not src_path.exists():
            raise FileNotFoundError(f"Source path does not exist: {source_str}")
        if src_path.is_file() and src_path.suffix.lower() == ".zip":
            temp_dir = tempfile.mkdtemp(prefix="autodoc_zip_")
            root_dir = safe_extract_zip(
                str(src_path),
                temp_dir,
                max_files=max_files,
                max_total_bytes=max_total_bytes,
            )
        elif src_path.is_dir():
            root_dir = str(src_path.resolve())
        else:
            raise IngestSecurityError(f"Unsupported source type: {source_str}")

    result = IngestResult(root_dir=root_dir, source=source_str)
    root_path = Path(root_dir)

    for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=False):
        # Prune ignored directories and symlinked directories in-place
        pruned: list[str] = []
        for d in sorted(dirnames):
            full_d = os.path.join(dirpath, d)
            if d in ignored_dirs:
                result.skipped_files.append((os.path.relpath(full_d, root_dir), "ignored_dir"))
                continue
            if os.path.islink(full_d):
                result.skipped_files.append((os.path.relpath(full_d, root_dir), "symlink_dir"))
                continue
            pruned.append(d)
        dirnames[:] = pruned

        for fname in sorted(filenames):
            full_path = os.path.join(dirpath, fname)
            rel_path = Path(full_path).relative_to(root_path).as_posix()

            if os.path.islink(full_path):
                result.skipped_files.append((rel_path, "symlink"))
                continue

            ext = os.path.splitext(fname)[1].lower()
            if ext in BINARY_EXTENSIONS:
                result.skipped_files.append((rel_path, "binary_extension"))
                continue

            try:
                size = os.path.getsize(full_path)
            except OSError as exc:
                result.skipped_files.append((rel_path, f"stat_error:{exc}"))
                continue

            if size > max_file_bytes:
                result.skipped_files.append((rel_path, f"exceeds_max_file_bytes:{size}"))
                continue

            if result.total_bytes + size > max_total_bytes:
                result.skipped_files.append((rel_path, "exceeds_max_total_bytes"))
                continue

            if len(result.files) >= max_files:
                result.skipped_files.append((rel_path, "exceeds_max_files"))
                continue

            try:
                raw = Path(full_path).read_bytes()
            except OSError as exc:
                result.skipped_files.append((rel_path, f"read_error:{exc}"))
                continue

            if is_binary_bytes(raw):
                result.skipped_files.append((rel_path, "binary_content"))
                continue

            text = raw.decode("utf-8")
            line_ending = "\r\n" if "\r\n" in text else "\n"
            language = detect_language(rel_path)
            sha256 = hashlib.sha256(raw).hexdigest()

            result.files.append(
                FileRecord(
                    rel_path=rel_path,
                    abs_path=full_path,
                    language=language,
                    size_bytes=size,
                    line_ending=line_ending,
                    content=text,
                    sha256=sha256,
                )
            )
            result.total_bytes += size

    return result
