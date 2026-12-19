import unittest
from pathlib import Path

from autodoc.analyze.graph import analyze_repository
from autodoc.ingest import ingest_source
from autodoc.output.readme_gen import build_mermaid_diagram


class TestAnalyze(unittest.TestCase):
    def test_polyglot_sample_analysis(self) -> None:
        sample_dir = Path(__file__).resolve().parent.parent / "examples" / "polyglot_sample"
        ingest = ingest_source(str(sample_dir))
        graph = analyze_repository(ingest)

        self.assertIn("python", graph.languages)
        self.assertIn("typescript", graph.languages)
        self.assertIn("go", graph.languages)
        self.assertIn("rust", graph.languages)
        self.assertIn("sql", graph.languages)

        by_name = {s.name: s for s in graph.symbols}
        calc = by_name["calculate_invoice_total"]
        self.assertEqual(calc.language, "python")
        self.assertEqual([p.name for p in calc.parameters], ["subtotal", "tax_rate", "discount"])
        self.assertEqual(calc.return_type, "float")
        self.assertTrue(calc.has_return_value)
        self.assertIn("ValueError", calc.raises)
        self.assertEqual(calc.decorators, ["deprecated_decorator"])

        dbl = by_name["double_amount"]
        self.assertTrue(dbl.is_single_line_body)

        stream = by_name["stream_items"]
        self.assertTrue(stream.has_yield)

        self.assertIn("summarizeCart", by_name)
        self.assertIn("FormatHealth", by_name)
        self.assertIn("apply_fee", by_name)
        self.assertIn("invoices", by_name)

        mermaid = build_mermaid_diagram(graph)
        self.assertIn("```mermaid", mermaid)
        self.assertIn("flowchart LR", mermaid)


if __name__ == "__main__":
    unittest.main()
