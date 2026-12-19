"""Content-addressed atomic disk cache for generated documentation."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from autodoc.models import DocSuggestion, SymbolInfo


class DocCache:
    """Atomic JSON file cache keyed by symbol source_hash, qualname, provider, and language."""

    def __init__(self, cache_dir: str | Path = ".autodoc_cache") -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(symbol: SymbolInfo, provider_name: str, model: str, target_lang: str) -> str:
        raw = f"{symbol.file_path}|{symbol.qualname}|{symbol.source_hash}|{provider_name}|{model}|{target_lang}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(
        self,
        symbol: SymbolInfo,
        provider_name: str,
        model: str,
        target_lang: str,
    ) -> DocSuggestion | None:
        key = self.make_key(symbol, provider_name, model, target_lang)
        path = self.cache_dir / f"{key}.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            # Never serve poisoned/blocked entries from cache
            if data.get("blocked_reason"):
                return None
            return DocSuggestion(
                symbol_qualname=data["symbol_qualname"],
                file_path=data["file_path"],
                summary=data["summary"],
                description=data.get("description", ""),
                param_descriptions=data.get("param_descriptions", {}),
                return_description=data.get("return_description", ""),
                provider=data.get("provider", provider_name),
                cached=True,
                blocked_reason=None,
            )
        except Exception:
            return None

    def put(
        self,
        symbol: SymbolInfo,
        provider_name: str,
        model: str,
        target_lang: str,
        suggestion: DocSuggestion,
    ) -> None:
        # Avoid cache poisoning: do not persist security-blocked outputs
        if suggestion.blocked_reason:
            return

        key = self.make_key(symbol, provider_name, model, target_lang)
        path = self.cache_dir / f"{key}.json"
        payload = {
            "symbol_qualname": suggestion.symbol_qualname,
            "file_path": suggestion.file_path,
            "summary": suggestion.summary,
            "description": suggestion.description,
            "param_descriptions": suggestion.param_descriptions,
            "return_description": suggestion.return_description,
            "provider": suggestion.provider,
        }
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.cache_dir,
                prefix=f".{key[:8]}_",
                suffix=".tmp",
                delete=False,
            ) as tf:
                tmp_path = tf.name
                json.dump(payload, tf, ensure_ascii=False, indent=2)
            os.replace(tmp_path, path)
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            raise
