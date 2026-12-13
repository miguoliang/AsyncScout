#!/usr/bin/env python3
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import seen_items


def post(source: str, object_id: str, url: str, title: str) -> SimpleNamespace:
    return SimpleNamespace(source=source, object_id=object_id, url=url, title=title)


class SeenItemsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("ASYNCSCOUT_SEEN_DIR")
        os.environ["ASYNCSCOUT_SEEN_DIR"] = self.tmp.name

    def tearDown(self) -> None:
        if self.old is None:
            os.environ.pop("ASYNCSCOUT_SEEN_DIR", None)
        else:
            os.environ["ASYNCSCOUT_SEEN_DIR"] = self.old
        self.tmp.cleanup()

    def test_earlier_day_is_not_shown_again(self) -> None:
        today = date(2026, 12, 13)
        data = {"items": []}
        seen_items.remember(
            data,
            today=date(2026, 12, 12),
            source="hn",
            object_id="111",
            url="https://news.ycombinator.com/item?id=111",
            title="Acme is hiring a contract engineer for async work",
            score=8,
            block="## Score 8/10 — [hn] Acme",
        )
        posts = [
            post("hn", "111", "https://news.ycombinator.com/item?id=111", "Acme is hiring a contract engineer for async work"),
            post("wwr", "https://weworkremotely.com/jobs/1", "https://weworkremotely.com/jobs/1", "A different contract role about payments"),
        ]
        fresh = seen_items.drop_repeats(posts, data, today)
        self.assertEqual([item.object_id for item in fresh], ["https://weworkremotely.com/jobs/1"])

    def test_same_day_keeps_one_copy(self) -> None:
        today = date(2026, 12, 13)
        data = {"items": []}
        seen_items.remember(
            data,
            today=today,
            source="remoteok",
            object_id="9",
            url="https://remoteok.com/jobs/9",
            title="Northwind contract backend role for async teams",
            score=9,
            block="## Score 9/10 — [remoteok] Northwind",
        )
        posts = [
            post("remoteok", "9", "https://remoteok.com/jobs/9", "Northwind contract backend role for async teams"),
            post("hn", "222", "https://news.ycombinator.com/item?id=222", "Brand new listing for a fractional engineer"),
            post("hn", "222", "https://news.ycombinator.com/item?id=222", "Brand new listing for a fractional engineer"),
            post("wwr", "dup", "https://remoteok.com/jobs/9/", "Northwind contract backend role for async teams"),
        ]
        fresh = seen_items.drop_repeats(posts, data, today)
        self.assertEqual([item.object_id for item in fresh], ["222"])
        self.assertEqual(seen_items.today_blocks(data, today), [(9, "## Score 9/10 — [remoteok] Northwind")])

    def test_seed_reads_links_from_older_digests(self) -> None:
        folder = Path(self.tmp.name)
        (folder / "digest_2026-12-10.md").write_text(
            "# AsyncScout Digest\n\n"
            "## 1. Score 8/10 — [hn] Older role that should stay hidden later\n\n"
            "- **Link:** https://news.ycombinator.com/item?id=555\n"
            "- **Contact:** a@example.com\n",
            encoding="utf-8",
        )
        data = seen_items.load_seen("jobs")
        fresh = seen_items.drop_repeats(
            [post("hn", "555", "https://news.ycombinator.com/item?id=555", "Older role that should stay hidden later")],
            data,
            date(2026, 12, 13),
        )
        self.assertEqual(fresh, [])


if __name__ == "__main__":
    unittest.main()
