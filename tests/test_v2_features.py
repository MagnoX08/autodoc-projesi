import os
import tempfile
import unittest
from pathlib import Path

from autodoc.analyze.graph import analyze_repository
from autodoc.cli import build_parser, main
from autodoc.ingest import ingest_source
from autodoc.llm.base import LLMProvider, RateLimitError, extract_json_object
from autodoc.llm.cache import DocCache
from autodoc.llm.heuristic import HeuristicProvider
from autodoc.llm.runner import generate_docs_for_graph
from autodoc.models import DocSuggestion, FileRecord, ImportEdge, RepoGraph, SymbolInfo
from autodoc.output.readme_gen import build_mermaid_diagram
from autodoc.output.writer import build_write_previews, verify_python_ast_invariance
from autodoc.security import validate_llm_output


class _AlwaysFailProvider(LLMProvider):
    name = "always-fail"
    model = "broken"

    def generate_doc(self, symbol: SymbolInfo, snippet: str, target_lang: str = "en") -> DocSuggestion:
        raise RateLimitError("Quota exceeded", retry_after=0.0)


class TestV2Features(unittest.TestCase):
    def test_extract_json_object_handles_fences_and_prose(self) -> None:
        raw = 'Here is the result:\n```json\n{"summary": "Hello", "description": ""}\n```\nDone.'
        parsed = extract_json_object(raw)
        self.assertEqual(parsed["summary"], "Hello")

        prose = 'Output -> {"summary": "World", "param_descriptions": {}} <- end'
        self.assertEqual(extract_json_object(prose)["summary"], "World")

    def test_cache_does_not_store_blocked_entries_and_is_atomic(self) -> None:
        sym = SymbolInfo(
            name="fn",
            qualname="fn",
            kind="function",
            file_path="a.py",
            language="python",
            start_line=1,
            end_line=2,
            signature="def fn()",
            source_hash="hash1",
        )
        blocked = DocSuggestion(
            symbol_qualname="fn",
            file_path="a.py",
            summary="blocked",
            blocked_reason="unsafe",
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache = DocCache(tmp)
            cache.put(sym, "p", "m", "en", blocked)
            self.assertIsNone(cache.get(sym, "p", "m", "en"))
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_fallback_heuristic_on_rate_limit(self) -> None:
        sym = SymbolInfo(
            name="calc",
            qualname="calc",
            kind="function",
            file_path="a.py",
            language="python",
            start_line=1,
            end_line=2,
            signature="def calc()",
            source_hash="h1",
        )
        graph = RepoGraph(
            root_dir=".",
            files=[FileRecord("a.py", "a.py", "python", 15, "\n", "def calc():\n    pass\n", "h1")],
            symbols=[sym],
        )
        out = generate_docs_for_graph(
            graph,
            _AlwaysFailProvider(),
            max_retries=0,
            fallback_heuristic=True,
        )
        sug = out[("a.py", "calc")]
        self.assertIn("heuristic(fallback:RateLimitError)", sug.provider)

    def test_allowed_source_text_permits_known_urls_only(self) -> None:
        sym = SymbolInfo(
            name="fetch",
            qualname="fetch",
            kind="function",
            file_path="a.py",
            language="python",
            start_line=1,
            end_line=2,
            signature="def fetch()",
        )
        src = 'API = "https://docs.example.com/v1"'
        ok_sug = DocSuggestion("fetch", "a.py", "Calls https://docs.example.com/v1 endpoint.")
        res_ok = validate_llm_output(ok_sug, sym, allowed_source_text=src)
        self.assertIsNone(res_ok.blocked_reason)

        bad_sug = DocSuggestion("fetch", "a.py", "Calls https://evil.example.com/steal endpoint.")
        res_bad = validate_llm_output(bad_sug, sym, allowed_source_text=src)
        self.assertIsNotNone(res_bad.blocked_reason)

    def test_mermaid_escapes_quotes_and_brackets(self) -> None:
        graph = RepoGraph(
            root_dir=".",
            edges=[ImportEdge(source_file='a["1"].py', target='b"2".py', resolved_file='b"2".py')],
        )
        mermaid = build_mermaid_diagram(graph)
        self.assertIn("#quot;", mermaid)
        self.assertNotIn('["a["1"].py"]', mermaid)

    def test_single_line_body_with_colons_in_type_hints(self) -> None:
        src = 'def build(x: "a:b") -> dict[str, int]: return {"k": 1}\n'
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "typed.py"
            p.write_text(src, encoding="utf-8")
            ingest = ingest_source(tmp)
            graph = analyze_repository(ingest)
            sugs = generate_docs_for_graph(graph, HeuristicProvider())
            previews = build_write_previews(graph, sugs)
            self.assertEqual(len(previews), 1)
            self.assertTrue(verify_python_ast_invariance(src, previews[0].updated_content))

    def test_cli_flags_and_env_file_and_graceful_error(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "readme",
                ".",
                "--provider",
                "heuristic",
                "--max-retries",
                "2",
                "--base-delay",
                "0.5",
                "--fallback-heuristic",
                "--lang",
                "tr",
            ]
        )
        self.assertEqual(args.max_retries, 2)
        self.assertEqual(args.base_delay, 0.5)
        self.assertTrue(args.fallback_heuristic)

        # Graceful error (returns 1 instead of crashing) on nonexistent source
        rc = main(["check", "/nonexistent/path/xyz_123"])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
