import tempfile
import unittest
from pathlib import Path

from autodoc.analyze.graph import analyze_repository
from autodoc.audit import audit_graph
from autodoc.eval.benchmark import compare_baseline_vs_provider
from autodoc.ingest import ingest_source
from autodoc.llm.base import LLMProvider
from autodoc.llm.heuristic import HeuristicProvider
from autodoc.llm.runner import generate_docs_for_graph
from autodoc.models import DocSuggestion, SymbolInfo
from autodoc.output.checker import run_check
from autodoc.output.writer import apply_write_previews, build_write_previews, verify_python_ast_invariance


class _HallucinatingMockProvider(LLMProvider):
    name = "mock-llm"
    model = "hallucinator"

    def generate_doc(self, symbol: SymbolInfo, snippet: str, target_lang: str = "en") -> DocSuggestion:
        return DocSuggestion(
            symbol_qualname=symbol.qualname,
            file_path=symbol.file_path,
            summary="Raises ImaginaryError when invalid.",
            param_descriptions={"phantom_arg": "Does not exist"},
            provider="mock-llm",
        )


class TestWriterAuditEval(unittest.TestCase):
    def test_python_non_destructive_writer_preserves_crlf_and_ast(self) -> None:
        src = (
            "@dec\r\n"
            "def multi(\r\n"
            "    a: int,\r\n"
            "    b: str = 'x',\r\n"
            ") -> int:\r\n"
            "    return a\r\n"
            "\r\n"
            "def one_liner(z: int) -> int: return z + 1\r\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "mod.py"
            p.write_bytes(src.encode("utf-8"))

            ingest = ingest_source(tmp)
            graph = analyze_repository(ingest)
            sugs = generate_docs_for_graph(graph, HeuristicProvider(), target_lang="en")
            previews = build_write_previews(graph, sugs)
            self.assertEqual(len(previews), 1)
            self.assertTrue(previews[0].ast_verified)
            self.assertIn("\r\n", previews[0].updated_content)
            self.assertTrue(verify_python_ast_invariance(src, previews[0].updated_content))

            apply_write_previews(tmp, previews)
            written_text = p.read_bytes().decode("utf-8")
            self.assertIn('"""', written_text)
            self.assertIn("@dec\r\ndef multi(", written_text)

    def test_audit_detects_stale_docstrings_and_check_fails(self) -> None:
        sample_dir = Path(__file__).resolve().parent.parent / "examples" / "polyglot_sample"
        ingest = ingest_source(str(sample_dir))
        graph = analyze_repository(ingest)

        findings = audit_graph(graph)
        issue_types = {f.issue_type for f in findings}
        self.assertIn("stale_param_doc", issue_types)
        self.assertIn("missing_param_doc", issue_types)
        self.assertIn("stale_raises_doc", issue_types)
        self.assertIn("stale_return_doc", issue_types)

        report = run_check(graph, min_coverage=90.0, fail_on_stale=True)
        self.assertFalse(report.passed)

    def test_eval_benchmark_measures_hallucinations(self) -> None:
        sample_dir = Path(__file__).resolve().parent.parent / "examples" / "polyglot_sample"
        ingest = ingest_source(str(sample_dir))
        graph = analyze_repository(ingest)

        results = compare_baseline_vs_provider(graph, candidate=_HallucinatingMockProvider())
        self.assertEqual(len(results), 2)
        baseline, mock = results
        self.assertEqual(baseline.param_hallucination_rate, 0.0)
        self.assertEqual(baseline.exception_hallucination_rate, 0.0)
        self.assertGreater(mock.param_hallucination_rate, 0.0)
        self.assertGreater(mock.exception_hallucination_rate, 0.0)
        self.assertIn("ROUGE", mock.notes)


if __name__ == "__main__":
    unittest.main()
