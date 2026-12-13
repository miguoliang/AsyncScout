#!/usr/bin/env python3
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("render_digest", ROOT / "render-digest.py")
render_digest = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(render_digest)


class RenderDigestTest(unittest.TestCase):
    def test_page_shows_digest_text_and_links(self):
        with tempfile.TemporaryDirectory() as folder:
            digests = Path(folder)
            (digests / "digest_2026-12-11.md").write_text(
                "# AsyncScout Digest\n\n"
                "**Pipeline:** 12 passed · 0 kept after score ≥7\n\n"
                "- [Example role](https://example.com/job)\n"
                "<script>alert(1)</script>\n",
                encoding="utf-8",
            )
            page = render_digest.build_page(digests, "2026-12-11")
            self.assertIn("机会摘要", page)
            self.assertIn("AsyncScout Digest", page)
            self.assertIn('href="https://example.com/job"', page)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
            self.assertNotIn("<script>alert(1)</script>", page)
            self.assertIn("今天还没有这份摘要。", page)
            italic = render_digest.render_markdown("_No bounties scored ≥7 this run._")
            self.assertIn("<em>No bounties scored ≥7 this run.</em>", italic)
            self.assertIn("赏金摘要", page)

    def test_missing_day_still_makes_a_page(self):
        with tempfile.TemporaryDirectory() as folder:
            page = render_digest.build_page(Path(folder), "2026-12-12")
            self.assertEqual(page.count("今天还没有这份摘要。"), 2)


if __name__ == "__main__":
    unittest.main()
