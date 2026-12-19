"""Deterministic fallback parsers for non-Python languages and config/data files."""

from __future__ import annotations

import hashlib
import json
import re

from autodoc.analyze.base import LanguageAdapter
from autodoc.models import FileRecord, ImportEdge, ParameterInfo, SymbolInfo


def _split_params(param_str: str) -> list[ParameterInfo]:
    params: list[ParameterInfo] = []
    cleaned = param_str.strip()
    if not cleaned or cleaned == "void":
        return params
    for raw in cleaned.split(","):
        token = raw.strip()
        if not token:
            continue
        default = None
        if "=" in token:
            token, default = [p.strip() for p in token.split("=", 1)]
        # Handle `name: type` (TS/Rust) or `type name` (C/C++/Java/C#/Go)
        if ":" in token:
            name, ann = [p.strip() for p in token.split(":", 1)]
            params.append(ParameterInfo(name=name, type_annotation=ann, default=default))
        else:
            parts = token.split()
            if len(parts) >= 2:
                name = parts[-1].lstrip("*&")
                ann = " ".join(parts[:-1])
                params.append(ParameterInfo(name=name, type_annotation=ann, default=default))
            else:
                params.append(ParameterInfo(name=token, default=default))
    return params


def _preceding_doc(lines: list[str], start_line_1idx: int) -> tuple[str | None, int | None, int | None]:
    """Extract contiguous preceding doc comment (///, /** ... */, #, --)."""
    idx = start_line_1idx - 2
    if idx < 0:
        return None, None, None

    # Block comment ending right above symbol: */
    if lines[idx].strip().endswith("*/"):
        end_l = idx + 1
        collected: list[str] = []
        while idx >= 0:
            line = lines[idx].strip()
            collected.append(line)
            if "/*" in line:
                start_l = idx + 1
                doc = "\n".join(reversed(collected))
                return doc, start_l, end_l
            idx -= 1
        return None, None, None

    # Line comments (///, //, #, --)
    collected_lines: list[str] = []
    end_l = idx + 1
    while idx >= 0:
        stripped = lines[idx].strip()
        if stripped.startswith(("///", "//", "#", "--")):
            collected_lines.append(stripped.lstrip("/#- ").strip())
            idx -= 1
        else:
            break
    if collected_lines:
        start_l = idx + 2
        return "\n".join(reversed(collected_lines)), start_l, end_l
    return None, None, None


def _hash_line(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()[:16]


class RegexPolyglotAdapter(LanguageAdapter):
    """Safe, linear-time fallback parser for JS/TS, Go, Rust, Java, C#, C/C++, SQL, Config."""

    languages = (
        "javascript",
        "typescript",
        "go",
        "rust",
        "java",
        "csharp",
        "c",
        "cpp",
        "sql",
        "yaml",
        "json",
        "toml",
        "markdown",
        "config",
        "docker",
        "makefile",
        "shell",
        "powershell",
        "text",
    )

    # Linear-time line-anchored patterns
    _JS_TS_FUNC = re.compile(
        r"^(?:export\s+)?(?:default\s+)?(?P<async>async\s+)?function\s+(?P<name>[A-Za-z_$][\w$]*)\s*\((?P<params>[^)]*)\)(?:\s*:\s*(?P<ret>[^{;]+))?"
    )
    _JS_TS_ARROW = re.compile(
        r"^(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)\s*=\s*(?P<async>async\s+)?\((?P<params>[^)]*)\)(?:\s*:\s*(?P<ret>[^=]+))?\s*=>"
    )
    _JS_TS_CLASS = re.compile(
        r"^(?:export\s+)?(?:abstract\s+)?(?P<kind>class|interface|enum)\s+(?P<name>[A-Za-z_$][\w$]*)"
    )

    _GO_FUNC = re.compile(
        r"^func\s+(?:\([^)]+\)\s*)?(?P<name>[A-Za-z_]\w*)\s*\((?P<params>[^)]*)\)\s*(?P<ret>[^{]*)\{"
    )
    _GO_TYPE = re.compile(r"^type\s+(?P<name>[A-Za-z_]\w*)\s+(?P<kind>struct|interface)\b")

    _RUST_FN = re.compile(
        r"^(?:pub(?:\([^)]*\))?\s+)?(?P<async>async\s+)?fn\s+(?P<name>[A-Za-z_]\w*)\s*(?:<[^>]*>)?\s*\((?P<params>[^)]*)\)(?:\s*->\s*(?P<ret>[^{;]+))?"
    )
    _RUST_TYPE = re.compile(
        r"^(?:pub(?:\([^)]*\))?\s+)?(?P<kind>struct|enum|trait)\s+(?P<name>[A-Za-z_]\w*)"
    )

    _JAVA_CS_CLASS = re.compile(
        r"^(?:public|private|protected|internal|abstract|final|sealed|static|\s)*\b(?P<kind>class|interface|enum|record)\s+(?P<name>[A-Za-z_]\w*)"
    )
    _C_LIKE_FUNC = re.compile(
        r"^(?:(?:public|private|protected|internal|static|virtual|override|async|inline|extern|const)\s+)*(?P<ret>[A-Za-z_][\w:<>\[\]*&\s]{0,60}?)\s+(?P<name>[A-Za-z_]\w*)\s*\((?P<params>[^)]*)\)\s*(?:\{|throws|where)"
    )

    _SQL_CREATE = re.compile(
        r"^CREATE\s+(?:OR\s+REPLACE\s+)?(?P<kind>TABLE|VIEW|FUNCTION|PROCEDURE)\s+(?:IF\s+NOT\s+EXISTS\s+)?(?P<name>[`\"\[]?[A-Za-z_][\w.]*[`\"\]]?)",
        re.IGNORECASE,
    )

    _MD_HEADING = re.compile(r"^#{1,2}\s+(?P<name>.+)$")
    _YAML_TOP_KEY = re.compile(r"^(?P<name>[A-Za-z_][\w.-]*):\s*(?:#.*)?$")
    _TOML_SECTION = re.compile(r"^\[(?P<name>[A-Za-z0-9_.-]+)\]\s*$")

    # Import patterns
    _JS_IMPORT = re.compile(r"""(?:import\s+.*?\s+from\s+|require\s*\(\s*)['"](?P<target>[^'"]+)['"]""")
    _GO_IMPORT = re.compile(r"""^\s*(?:import\s+)?['"](?P<target>[^'"]+)['"]""")
    _RUST_USE = re.compile(r"""^\s*(?:pub\s+)?use\s+(?P<target>[A-Za-z0-9_:]+)""")
    _JAVA_IMPORT = re.compile(r"""^\s*import\s+(?:static\s+)?(?P<target>[A-Za-z0-9_.*]+)\s*;""")
    _CS_USING = re.compile(r"""^\s*using\s+(?P<target>[A-Za-z0-9_.]+)\s*;""")
    _C_INCLUDE = re.compile(r"""^\s*#include\s+[<"](?P<target>[^>"]+)[>"]""")

    def extract_symbols(self, file_record: FileRecord) -> list[SymbolInfo]:
        lang = file_record.language
        lines = file_record.content.splitlines()
        symbols: list[SymbolInfo] = []

        # Module/file-level symbol for non-trivial files
        doc0, d0_s, d0_e = _preceding_doc(lines, 2) if lines and lines[0].startswith(("//", "#", "--", "/*")) else (None, None, None)
        symbols.append(
            SymbolInfo(
                name=file_record.rel_path,
                qualname=file_record.rel_path,
                kind="config" if lang in ("yaml", "json", "toml", "config", "docker", "makefile") else "module",
                file_path=file_record.rel_path,
                language=lang,
                start_line=1,
                end_line=max(1, len(lines)),
                signature=f"{lang} {file_record.rel_path}",
                existing_doc=doc0,
                doc_start_line=d0_s,
                doc_end_line=d0_e,
                source_hash=file_record.sha256[:16],
            )
        )

        if lang == "json":
            try:
                data = json.loads(file_record.content)
                if isinstance(data, dict):
                    for key in list(data.keys())[:30]:
                        symbols.append(
                            SymbolInfo(
                                name=str(key),
                                qualname=f"{file_record.rel_path}:{key}",
                                kind="config",
                                file_path=file_record.rel_path,
                                language="json",
                                start_line=1,
                                end_line=1,
                                signature=f'"{key}": ...',
                                source_hash=_hash_line(str(key)),
                            )
                        )
            except json.JSONDecodeError:
                pass
            return symbols

        for idx, raw_line in enumerate(lines, start=1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith(("//", "/*", "*", "#", "--")):
                continue

            matched = False
            if lang in ("javascript", "typescript"):
                for pat, kind in ((self._JS_TS_CLASS, None), (self._JS_TS_FUNC, "function"), (self._JS_TS_ARROW, "function")):
                    m = pat.match(stripped)
                    if m:
                        gd = m.groupdict()
                        doc, ds, de = _preceding_doc(lines, idx)
                        params = _split_params(gd.get("params") or "")
                        ret = (gd.get("ret") or "").strip() or None
                        symbols.append(
                            SymbolInfo(
                                name=gd["name"],
                                qualname=gd["name"],
                                kind=gd.get("kind") or kind,  # type: ignore[arg-type]
                                file_path=file_record.rel_path,
                                language=lang,
                                start_line=idx,
                                end_line=idx,
                                signature=stripped.rstrip("{").strip(),
                                parameters=params,
                                return_type=ret,
                                has_return_value=ret not in (None, "void"),
                                is_async=bool(gd.get("async")),
                                existing_doc=doc,
                                doc_start_line=ds,
                                doc_end_line=de,
                                source_hash=_hash_line(stripped),
                            )
                        )
                        matched = True
                        break

            elif lang == "go":
                for pat, kind in ((self._GO_TYPE, None), (self._GO_FUNC, "function")):
                    m = pat.match(stripped)
                    if m:
                        gd = m.groupdict()
                        doc, ds, de = _preceding_doc(lines, idx)
                        params = _split_params(gd.get("params") or "")
                        ret = (gd.get("ret") or "").strip() or None
                        symbols.append(
                            SymbolInfo(
                                name=gd["name"],
                                qualname=gd["name"],
                                kind=gd.get("kind") or kind,  # type: ignore[arg-type]
                                file_path=file_record.rel_path,
                                language=lang,
                                start_line=idx,
                                end_line=idx,
                                signature=stripped.rstrip("{").strip(),
                                parameters=params,
                                return_type=ret,
                                has_return_value=ret is not None,
                                existing_doc=doc,
                                doc_start_line=ds,
                                doc_end_line=de,
                                source_hash=_hash_line(stripped),
                            )
                        )
                        matched = True
                        break

            elif lang == "rust":
                for pat, kind in ((self._RUST_TYPE, None), (self._RUST_FN, "function")):
                    m = pat.match(stripped)
                    if m:
                        gd = m.groupdict()
                        doc, ds, de = _preceding_doc(lines, idx)
                        params = _split_params(gd.get("params") or "")
                        ret = (gd.get("ret") or "").strip() or None
                        symbols.append(
                            SymbolInfo(
                                name=gd["name"],
                                qualname=gd["name"],
                                kind=gd.get("kind") or kind,  # type: ignore[arg-type]
                                file_path=file_record.rel_path,
                                language=lang,
                                start_line=idx,
                                end_line=idx,
                                signature=stripped.rstrip("{").strip(),
                                parameters=params,
                                return_type=ret,
                                has_return_value=ret is not None,
                                is_async=bool(gd.get("async")),
                                existing_doc=doc,
                                doc_start_line=ds,
                                doc_end_line=de,
                                source_hash=_hash_line(stripped),
                            )
                        )
                        matched = True
                        break

            elif lang in ("java", "csharp", "c", "cpp"):
                m_cls = self._JAVA_CS_CLASS.match(stripped)
                if m_cls:
                    gd = m_cls.groupdict()
                    doc, ds, de = _preceding_doc(lines, idx)
                    symbols.append(
                        SymbolInfo(
                            name=gd["name"],
                            qualname=gd["name"],
                            kind="struct" if gd["kind"] == "record" else gd["kind"],  # type: ignore[arg-type]
                            file_path=file_record.rel_path,
                            language=lang,
                            start_line=idx,
                            end_line=idx,
                            signature=stripped.rstrip("{").strip(),
                            existing_doc=doc,
                            doc_start_line=ds,
                            doc_end_line=de,
                            source_hash=_hash_line(stripped),
                        )
                    )
                    matched = True
                else:
                    m_fn = self._C_LIKE_FUNC.match(stripped)
                    if m_fn and m_fn.group("name") not in ("if", "for", "while", "switch", "catch"):
                        gd = m_fn.groupdict()
                        doc, ds, de = _preceding_doc(lines, idx)
                        params = _split_params(gd.get("params") or "")
                        ret = (gd.get("ret") or "").strip() or None
                        symbols.append(
                            SymbolInfo(
                                name=gd["name"],
                                qualname=gd["name"],
                                kind="method" if lang in ("java", "csharp") else "function",
                                file_path=file_record.rel_path,
                                language=lang,
                                start_line=idx,
                                end_line=idx,
                                signature=stripped.rstrip("{").strip(),
                                parameters=params,
                                return_type=ret,
                                has_return_value=ret not in (None, "void"),
                                existing_doc=doc,
                                doc_start_line=ds,
                                doc_end_line=de,
                                source_hash=_hash_line(stripped),
                            )
                        )
                        matched = True

            elif lang == "sql":
                m_sql = self._SQL_CREATE.match(stripped)
                if m_sql:
                    gd = m_sql.groupdict()
                    doc, ds, de = _preceding_doc(lines, idx)
                    raw_kind = gd["kind"].lower()
                    kind = "table" if raw_kind in ("table", "view") else "function"
                    symbols.append(
                        SymbolInfo(
                            name=gd["name"],
                            qualname=gd["name"],
                            kind=kind,  # type: ignore[arg-type]
                            file_path=file_record.rel_path,
                            language="sql",
                            start_line=idx,
                            end_line=idx,
                            signature=stripped,
                            existing_doc=doc,
                            doc_start_line=ds,
                            doc_end_line=de,
                            source_hash=_hash_line(stripped),
                        )
                    )
                    matched = True

            elif lang == "yaml" and not raw_line.startswith(" "):
                m_y = self._YAML_TOP_KEY.match(stripped)
                if m_y:
                    symbols.append(
                        SymbolInfo(
                            name=m_y.group("name"),
                            qualname=f"{file_record.rel_path}:{m_y.group('name')}",
                            kind="config",
                            file_path=file_record.rel_path,
                            language="yaml",
                            start_line=idx,
                            end_line=idx,
                            signature=stripped,
                            source_hash=_hash_line(stripped),
                        )
                    )
                    matched = True

            elif lang == "toml":
                m_t = self._TOML_SECTION.match(stripped)
                if m_t:
                    symbols.append(
                        SymbolInfo(
                            name=m_t.group("name"),
                            qualname=f"{file_record.rel_path}:{m_t.group('name')}",
                            kind="config",
                            file_path=file_record.rel_path,
                            language="toml",
                            start_line=idx,
                            end_line=idx,
                            signature=stripped,
                            source_hash=_hash_line(stripped),
                        )
                    )
                    matched = True

            elif lang == "markdown":
                m_md = self._MD_HEADING.match(stripped)
                if m_md:
                    symbols.append(
                        SymbolInfo(
                            name=m_md.group("name").strip(),
                            qualname=f"{file_record.rel_path}#{m_md.group('name').strip()}",
                            kind="config",
                            file_path=file_record.rel_path,
                            language="markdown",
                            start_line=idx,
                            end_line=idx,
                            signature=stripped,
                            source_hash=_hash_line(stripped),
                        )
                    )
                    matched = True

            _ = matched

        return symbols

    def extract_imports(self, file_record: FileRecord) -> list[ImportEdge]:
        lang = file_record.language
        edges: list[ImportEdge] = []
        for line in file_record.content.splitlines():
            if lang in ("javascript", "typescript"):
                for m in self._JS_IMPORT.finditer(line):
                    edges.append(ImportEdge(source_file=file_record.rel_path, target=m.group("target")))
            elif lang == "go":
                m = self._GO_IMPORT.match(line)
                if m and ("/" in m.group("target") or "fmt" in m.group("target")):
                    edges.append(ImportEdge(source_file=file_record.rel_path, target=m.group("target")))
            elif lang == "rust":
                m = self._RUST_USE.match(line)
                if m:
                    edges.append(ImportEdge(source_file=file_record.rel_path, target=m.group("target")))
            elif lang == "java":
                m = self._JAVA_IMPORT.match(line)
                if m:
                    edges.append(ImportEdge(source_file=file_record.rel_path, target=m.group("target")))
            elif lang == "csharp":
                m = self._CS_USING.match(line)
                if m:
                    edges.append(ImportEdge(source_file=file_record.rel_path, target=m.group("target")))
            elif lang in ("c", "cpp"):
                m = self._C_INCLUDE.match(line)
                if m:
                    edges.append(ImportEdge(source_file=file_record.rel_path, target=m.group("target"), kind="include"))
        return edges
