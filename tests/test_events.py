import tempfile
import time
import unittest
from pathlib import Path

from app import events


class EventsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_valid_name(self):
        self.assertTrue(events.valid_name("第二屆 Yile"))
        for bad in ["..", ".", "a/b", "a\\b", "", " x", "x ", "a:b", "a*b", "a?b", 'a"b', "a<b", "a>b", "a|b", "x" * 61]:
            self.assertFalse(events.valid_name(bad), bad)

    def test_new_and_load_roundtrip(self):
        events.new_event(self.root, "第三屆")
        data = events.load_event(self.root, "第三屆")
        self.assertEqual(data["title"], "第三屆")
        self.assertEqual(data["groups"], [])
        with self.assertRaises(FileExistsError):
            events.new_event(self.root, "第三屆")

    def test_copy_from_copies_assets(self):
        events.new_event(self.root, "A")
        rel = events.save_asset(self.root, "A", "card", "a1", "x.png", b"data")
        events.new_event(self.root, "B", copy_from="A")
        self.assertTrue((self.root / "B" / rel).exists())
        a = events.load_event(self.root, "A")
        b = events.load_event(self.root, "B")
        self.assertEqual({k: v for k, v in a.items() if k != "title"}, {k: v for k, v in b.items() if k != "title"})

    def test_normalize_removes_dangling_ach(self):
        d = events.normalize({"groups": [{"id": "g1", "ach": ["a1", "zz", "a1"]}], "achievements": [{"id": "a1"}]})
        self.assertEqual(d["groups"][0]["ach"], ["a1"])

    def test_normalize_assigns_ids(self):
        d = events.normalize({"achievements": [{"name": "x"}, {"name": "y"}]})
        ids = [a["id"] for a in d["achievements"]]
        self.assertEqual(len(set(ids)), 2)
        self.assertTrue(all(i.startswith("a") for i in ids))

    def test_save_asset_rejects_ext(self):
        events.new_event(self.root, "A")
        with self.assertRaises(ValueError):
            events.save_asset(self.root, "A", "card", "a1", "x.exe", b"d")
        rel = events.save_asset(self.root, "A", "card", "a1", "x.PNG", b"d")
        self.assertTrue(rel.startswith("assets/card-a1-"))

    def test_list_events_sorted(self):
        events.new_event(self.root, "A")
        time.sleep(0.05)
        events.new_event(self.root, "B")
        self.assertEqual(events.list_events(self.root), ["B", "A"])
        time.sleep(0.05)
        events.save_event(self.root, "A", events.load_event(self.root, "A"))
        self.assertEqual(events.list_events(self.root), ["A", "B"])


if __name__ == "__main__":
    unittest.main()
