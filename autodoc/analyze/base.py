"""Base protocol and registry for language/file-type analyzers."""

from __future__ import annotations

from abc import ABC, abstractmethod

from autodoc.models import FileRecord, ImportEdge, SymbolInfo


class LanguageAdapter(ABC):
    """Abstract base class for language-specific symbol and dependency extractors."""

    languages: tuple[str, ...] = ()

    @abstractmethod
    def extract_symbols(self, file_record: FileRecord) -> list[SymbolInfo]:
        """Extract documentable symbols from a file."""

    @abstractmethod
    def extract_imports(self, file_record: FileRecord) -> list[ImportEdge]:
        """Extract outgoing import/dependency edges from a file."""


class AdapterRegistry:
    """Maps detected languages to their primary or fallback LanguageAdapter."""

    def __init__(self) -> None:
        self._adapters: dict[str, LanguageAdapter] = {}
        self._fallback: LanguageAdapter | None = None

    def register(self, adapter: LanguageAdapter, override: bool = False) -> None:
        for lang in adapter.languages:
            if override or lang not in self._adapters:
                self._adapters[lang] = adapter

    def set_fallback(self, adapter: LanguageAdapter) -> None:
        self._fallback = adapter

    def get(self, language: str) -> LanguageAdapter | None:
        return self._adapters.get(language, self._fallback)
