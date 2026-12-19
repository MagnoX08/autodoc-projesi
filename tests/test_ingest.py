import tempfile
import unittest
import zipfile
from pathlib import Path

from autodoc.ingest import IngestSecurityError, ingest_source, safe_extract_zip, validate_https_git_url


class TestIngest(unittest.TestCase):
    def test_validate_https_git_url_rejects_unsafe_schemes(self) -> None:
        self.assertEqual(validate_https_git_url("https://github.com/org/repo.git"), "https://github.com/org/repo.git")
        for bad in (
            "http://github.com/org/repo.git",
            "file:///tmp/repo",
            "ssh://git@github.com/org/repo.git",
            "git://github.com/org/repo.git",
            "ext::sh -c id",
            "https://user:pass@github.com/org/repo.git",
        ):
            with self.assertRaises(IngestSecurityError):
                validate_https_git_url(bad)

    def test_zip_bomb_and_traversal_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "bomb.zip"
            with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("big.txt", "A" * 50000)

            with self.assertRaises(IngestSecurityError):
                safe_extract_zip(str(zpath), tmp, max_compression_ratio=10.0)

            tpath = Path(tmp) / "traversal.zip"
            with zipfile.ZipFile(tpath, "w") as zf:
                zf.writestr("../escape.txt", "owned")

            with self.assertRaises(IngestSecurityError):
                safe_extract_zip(str(tpath), tmp)

    def test_ingest_skips_binary_and_preserves_crlf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "crlf.py").write_bytes(b"def f():\r\n    return 1\r\n")
            (root / "bin.dat").write_bytes(b"\x00\x01\x02\x03")
            (root / "large.txt").write_text("x" * 200, encoding="utf-8")

            res = ingest_source(str(root), max_file_bytes=100)
            rel_paths = [f.rel_path for f in res.files]
            self.assertEqual(rel_paths, ["crlf.py"])
            self.assertEqual(res.files[0].line_ending, "\r\n")
            reasons = dict(res.skipped_files)
            self.assertEqual(reasons["bin.dat"], "binary_content")
            self.assertTrue(reasons["large.txt"].startswith("exceeds_max_file_bytes"))


if __name__ == "__main__":
    unittest.main()
