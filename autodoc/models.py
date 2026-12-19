"""Core data models shared across the 4-stage autodoc pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class ParameterInfo:
    """Ground-truth parameter extracted from source code."""

    name: str
    type_annotation: str | None = None
    default: str | None = None
    kind: str = "positional"


@dataclass
class SymbolInfo:
    """A documentable code symbol (module, class, function, method, struct, etc.)."""

    name: str
    qualname: str
    kind: Literal["module", "class", "function", "method", "interface", "struct", "enum", "table", "config"]
    file_path: str
    language: str
    start_line: int
    end_line: int
    signature: str
    parameters: list[ParameterInfo] = field(default_factory=list)
    return_type: str | None = None
    has_return_value: bool = False
    has_yield: bool = False
    raises: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)
    is_async: bool = False
    is_single_line_body: bool = False
    body_start_line: int | None = None
    body_start_col: int | None = None
    existing_doc: str | None = None
    doc_start_line: int | None = None
    doc_end_line: int | None = None
    source_hash: str = ""


@dataclass(frozen=True)
class ImportEdge:
    """Directed dependency edge between two files or modules."""

    source_file: str
    target: str
    resolved_file: str | None = None
    kind: str = "import"


@dataclass
class FileRecord:
    """Ingested file metadata and text content."""

    rel_path: str
    abs_path: str
    language: str
    size_bytes: int
    line_ending: Literal["\n", "\r\n"]
    content: str
    sha256: str


@dataclass
class IngestResult:
    """Output of Stage 1 (Ingest)."""

    root_dir: str
    source: str
    files: list[FileRecord] = field(default_factory=list)
    skipped_files: list[tuple[str, str]] = field(default_factory=list)
    total_bytes: int = 0


@dataclass
class RepoGraph:
    """Output of Stage 2 (Analyze)."""

    root_dir: str
    files: list[FileRecord] = field(default_factory=list)
    symbols: list[SymbolInfo] = field(default_factory=list)
    edges: list[ImportEdge] = field(default_factory=list)
    languages: dict[str, int] = field(default_factory=dict)


@dataclass
class DocSuggestion:
    """Output of Stage 3 (LLM / Heuristic semantic generation)."""

    symbol_qualname: str
    file_path: str
    summary: str
    description: str = ""
    param_descriptions: dict[str, str] = field(default_factory=dict)
    return_description: str = ""
    provider: str = "heuristic"
    cached: bool = False
    blocked_reason: str | None = None


@dataclass
class StaleFinding:
    """Mismatch between existing documentation and ground-truth code structure."""

    file_path: str
    symbol_qualname: str
    line: int
    issue_type: str
    details: str


@dataclass
class CheckReport:
    """Coverage and audit summary for CI (`--check`)."""

    total_symbols: int
    documented_symbols: int
    coverage_percent: float
    min_coverage: float
    stale_findings: list[StaleFinding] = field(default_factory=list)
    by_language: dict[str, dict[str, int]] = field(default_factory=dict)
    passed: bool = True


@dataclass
class WritePreview:
    """Pending file modification with unified diff."""

    file_path: str
    unified_diff: str
    original_content: str
    updated_content: str
    symbols_updated: int
    ast_verified: bool = True
