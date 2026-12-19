"""Stage 4 output package."""

from autodoc.output.checker import format_check_report, run_check
from autodoc.output.readme_gen import build_mermaid_diagram, generate_readme
from autodoc.output.writer import apply_write_previews, build_write_previews, verify_python_ast_invariance

__all__ = [
    "apply_write_previews",
    "build_mermaid_diagram",
    "build_write_previews",
    "format_check_report",
    "generate_readme",
    "run_check",
    "verify_python_ast_invariance",
]
