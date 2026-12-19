"""Optional tree-sitter adapter with graceful fallback when not installed."""

from __future__ import annotations

import hashlib

from autodoc.analyze.base import LanguageAdapter
from autodoc.models import FileRecord, ImportEdge, SymbolInfo


def is_treesitter_available() -> bool:
    """Return True if tree_sitter and a language pack are importable."""
    try:
        import tree_sitter  # type: ignore  # noqa: F401
        import tree_sitter_language_pack  # type: ignore  # noqa: F401
        return True
    except ImportError:
        return False


class TreeSitterAdapter(LanguageAdapter):
    """Tree-sitter CST adapter for non-Python languages when optional deps exist."""

    languages = (
        "javascript",
        "typescript",
        "go",
        "rust",
        "java",
        "csharp",
        "c",
        "cpp",
    )

    _NODE_KINDS = {
        "function_declaration": "function",
        "function_definition": "function",
        "function_item": "function",
        "method_declaration": "method",
        "method_definition": "method",
        "class_declaration": "class",
        "class_definition": "class",
        "class_specifier": "class",
        "interface_declaration": "interface",
        "struct_item": "struct",
        "struct_specifier": "struct",
        "type_declaration": "struct",
        "enum_item": "enum",
        "enum_declaration": "enum",
    }

    def __init__(self) -> None:
        from tree_sitter_language_pack import get_parser  # type: ignore

        self._get_parser = get_parser

    def _ts_lang_name(self, language: str) -> str:
        return "c_sharp" if language == "csharp" else language

    def extract_symbols(self, file_record: FileRecord) -> list[SymbolInfo]:
        try:
            parser = self._get_parser(self._ts_lang_name(file_record.language))
        except Exception:
            return []

        raw = file_record.content.encode("utf-8")
        tree = parser.parse(raw)
        lines = file_record.content.splitlines()
        symbols: list[SymbolInfo] = []

        def walk(node: object) -> None:
            ntype = getattr(node, "type", "")
            if ntype in self._NODE_KINDS:
                start_line = node.start_point[0] + 1  # type: ignore[attr-defined]
                end_line = node.end_point[0] + 1  # type: ignore[attr-defined]
                name_node = node.child_by_field_name("name")  # type: ignore[attr-defined]
                name = (
                    raw[name_node.start_byte : name_node.end_byte].decode("utf-8", errors="replace")
                    if name_node is not None
                    else f"anon_{start_line}"
                )
                sig_line = lines[start_line - 1].strip() if start_line - 1 < len(lines) else name
                snippet = "\n".join(lines[start_line - 1 : end_line])
                symbols.append(
                    SymbolInfo(
                        name=name,
                        qualname=name,
                        kind=self._NODE_KINDS[ntype],  # type: ignore[arg-type]
                        file_path=file_record.rel_path,
                        language=file_record.language,
                        start_line=start_line,
                        end_line=end_line,
                        signature=sig_line,
                        source_hash=hashlib.sha256(snippet.encode("utf-8")).hexdigest()[:16],
                    )
                )
            for child in getattr(node, "children", []):
                walk(child)

        walk(tree.root_node)
        return symbols

    def extract_imports(self, file_record: FileRecord) -> list[ImportEdge]:
        # Delegate import extraction to deterministic regex adapter for uniformity
        from autodoc.analyze.regex_adapters import RegexPolyglotAdapter

        return RegexPolyglotAdapter().extract_imports(file_record)
