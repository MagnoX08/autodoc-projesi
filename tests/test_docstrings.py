import ast
import unittest
from pathlib import Path

from autodoc.analyze import analyze
from autodoc.docstrings import apply
from autodoc.llm import HeuristicBackend

SRC = '''#!/usr/bin/env python
import functools

def one_liner(): return 1

def multi(
    a: int,
    b: str = "x",
) -> int:
    # yorum
    if a: raise ValueError("bad")
    return a

@functools.lru_cache
def cached(x):
    return x

class Foo(Base):
    @property
    def val(self):
        return 1
    def gen(self):
        yield 1

async def co(x):
    return x
'''


def run(src):
    return apply(src, analyze(Path("m.py"), src).symbol, HeuristicBackend())


class T(unittest.TestCase):
    def test_adds_and_parses(self):
        new, n = run(SRC)
        ast.parse(new)
        self.assertEqual(n, 7)          # modül, multi, cached, Foo, val, gen, co (one_liner güvenle eklenemez)
        self.assertIn("Raises:\n        ValueError", new)
        self.assertIn("Yields:", new)

    def test_idempotent(self):
        new, _ = run(SRC)
        self.assertEqual(run(new)[1], 0)

    def test_crlf_preserved(self):
        new, _ = run(SRC.replace("\n", "\r\n"))
        self.assertNotIn("\n", new.replace("\r\n", ""))

    def test_existing_docs_untouched(self):
        src = '"""Mod."""\n\ndef f():\n    """Benim."""\n    return 1\n'
        self.assertEqual(run(src), (src, 0))


if __name__ == "__main__":
    unittest.main()
