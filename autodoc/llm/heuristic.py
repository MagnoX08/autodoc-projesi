"""Deterministic zero-cost heuristic baseline provider."""

from __future__ import annotations

import re

from autodoc.llm.base import LLMProvider
from autodoc.models import DocSuggestion, SymbolInfo


def _humanize_identifier(name: str) -> str:
    """Convert snake_case or camelCase identifier to readable words."""
    step1 = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name.strip("_"))
    words = [w.lower() for w in step1.replace("_", " ").split() if w]
    return " ".join(words) if words else name


class HeuristicProvider(LLMProvider):
    """Offline deterministic baseline that derives summaries from AST/symbol structure."""

    name = "heuristic"
    model = "deterministic-v1"

    def generate_doc(
        self,
        symbol: SymbolInfo,
        snippet: str,
        target_lang: str = "en",
    ) -> DocSuggestion:
        readable = _humanize_identifier(symbol.name)
        is_tr = target_lang == "tr"

        if symbol.kind == "module":
            summary = (
                f"`{symbol.file_path}` modülü için otomatik yapı özeti."
                if is_tr
                else f"Module `{symbol.file_path}` ({symbol.language})."
            )
        elif symbol.kind == "class":
            summary = (
                f"`{symbol.name}` sınıfı ({readable})."
                if is_tr
                else f"Class `{symbol.name}` representing {readable}."
            )
        elif symbol.kind in ("interface", "struct", "enum", "table", "config"):
            summary = (
                f"`{symbol.name}` ({symbol.kind}) tanımı."
                if is_tr
                else f"{symbol.kind.capitalize()} `{symbol.name}` definition."
            )
        else:
            async_prefix = ("Asenkron " if is_tr else "Async ") if symbol.is_async else ""
            if is_tr:
                summary = f"{async_prefix}`{symbol.name}` işlevi ({readable})."
            else:
                summary = f"{async_prefix}Execute {readable}."

        param_desc: dict[str, str] = {}
        for p in symbol.parameters:
            if p.name in ("self", "cls"):
                continue
            p_words = _humanize_identifier(p.name.lstrip("*"))
            if is_tr:
                param_desc[p.name] = f"`{p.type_annotation}` tipinde {p_words} değeri." if p.type_annotation else f"{p_words} parametresi."
            else:
                param_desc[p.name] = f"The {p_words} ({p.type_annotation})." if p.type_annotation else f"The {p_words} parameter."

        ret_desc = ""
        if symbol.has_yield:
            ret_desc = "Üretilen öğe akışı." if is_tr else "Yielded items."
        elif symbol.has_return_value or (symbol.return_type and symbol.return_type not in ("None", "void", "()")):
            ret_type = symbol.return_type or "value"
            ret_desc = f"`{ret_type}` dönüş değeri." if is_tr else f"Returns `{ret_type}`."

        return DocSuggestion(
            symbol_qualname=symbol.qualname,
            file_path=symbol.file_path,
            summary=summary,
            description="",
            param_descriptions=param_desc,
            return_description=ret_desc,
            provider=self.name,
        )
