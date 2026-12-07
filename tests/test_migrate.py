import json
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

from app import events
from tools.migrate_v2 import migrate

REPO = Path(__file__).resolve().parent.parent


def png_size(path):
    b = Path(path).read_bytes()[:24]
    assert b[:8] == b"\x89PNG\r\n\x1a\n" and b[12:16] == b"IHDR", path
    return struct.unpack(">II", b[16:24])


class MigrateTest(unittest.TestCase):
    def test_migrate(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            src = tmp / "GameJamAward"
            src.mkdir()
            imgs = []
            for i in range(4):
                p = tmp / f"team{i}.png"
                shutil.copy(REPO / "kit" / "demo" / "team.png", p)
                imgs.append(p)
            settings = {"title": "第二屆 測試典禮", "vol": 0.6, "groups": [
                {"name": "甲隊", "img": str(imgs[0]), "ach": [0, 2, 4, 9]},
                {"name": "乙隊", "img": str(imgs[1]), "ach": [1, 2, 3, 4, 9]},
                {"name": "丙隊", "img": str(imgs[2]), "ach": [5, 7]},
                {"name": "丁隊", "img": str(imgs[3]), "ach": [0, 6]},
            ]}
            (src / "settings.json").write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
            root = tmp / "events"

            migrate(src, root, "第二屆")

            data = events.load_event(root, "第二屆")
            self.assertEqual(data["title"], "第二屆 測試典禮")
            self.assertEqual(data["vol"], 0.6)
            achs = data["achievements"]
            self.assertEqual([a["id"] for a in achs], [f"a{i}" for i in range(1, 11)])
            self.assertEqual(achs[0]["name"], "天籟之聲")
            for a in achs:
                card = root / "第二屆" / a["card"]
                self.assertTrue(card.is_file(), a)
                self.assertEqual(png_size(card), (512, 512), a)
            too_many = next(a["id"] for a in achs if a["name"] == "這也太多了吧")
            g = data["groups"]
            self.assertEqual([x["id"] for x in g], ["g1", "g2", "g3", "g4"])
            self.assertEqual([x["anim"] for x in g], ["slot", "cards", "fireworks", "gacha"])
            self.assertEqual([x["name"] for x in g], ["甲隊", "乙隊", "丙隊", "丁隊"])
            self.assertEqual(g[0]["ach"], ["a1", "a3", "a5", "a10"])
            self.assertEqual(len(g[1]["ach"]), 6)
            self.assertEqual(g[1]["ach"][-1], too_many)
            self.assertEqual(g[2]["ach"], ["a6"])  # 勾了「這也太多了吧」但不足 5 項 → 拿掉
            self.assertEqual(g[3]["ach"], ["a1", "a7"])
            for x, p in zip(g, imgs):
                self.assertEqual((root / "第二屆" / x["img"]).read_bytes(), p.read_bytes())

            with self.assertRaises(FileExistsError):
                migrate(src, root, "第二屆")


if __name__ == "__main__":
    unittest.main()
