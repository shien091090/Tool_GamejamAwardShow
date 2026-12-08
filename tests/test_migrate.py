import json
import shutil
import struct
import tempfile
import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from app import events
from tools import migrate_v2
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


class _FakeRenderer:
    """不開 Chrome: 直接寫一張示範卡, 或依 fail 拋錯。"""
    fail = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def render(self, path, size=(512, 512), **params):
        if self.fail:
            raise RuntimeError("render boom")
        shutil.copy(REPO / "kit" / "demo" / "ach-1.png", path)


class _FailRenderer(_FakeRenderer):
    fail = True


class MigrateSafetyTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.src = self.tmp / "src"
        self.src.mkdir()
        self.settings = {"title": "T", "vol": 0.5, "groups": [{"name": "甲", "img": "", "ach": [0]}]}
        self._write()
        self.root = self.tmp / "repo" / "events"
        self.root.mkdir(parents=True)

    def _write(self):
        (self.src / "settings.json").write_text(json.dumps(self.settings, ensure_ascii=False), encoding="utf-8")

    def snapshot(self, path):
        return sorted((str(p.relative_to(path)), p.read_bytes() if p.is_file() else None) for p in path.rglob("*"))

    def test_invalid_name_with_force_touches_nothing(self):
        (self.tmp / "repo" / "keep.txt").write_text("x")
        before = self.snapshot(self.tmp)
        for bad in ("..", ".", "a/b", " x"):
            with self.assertRaises(ValueError):
                migrate(self.src, self.root, bad, force=True)
        self.assertEqual(self.snapshot(self.tmp), before)

    def test_failed_force_keeps_old_event(self):
        with mock.patch.object(migrate_v2, "Renderer", _FakeRenderer):
            migrate(self.src, self.root, "第二屆")
        before = self.snapshot(self.root)
        self.settings["title"] = "新的"
        self._write()
        with mock.patch.object(migrate_v2, "Renderer", _FailRenderer), self.assertRaises(RuntimeError):
            migrate(self.src, self.root, "第二屆", force=True)
        self.assertEqual(self.snapshot(self.root), before)
        self.assertEqual(events.load_event(self.root, "第二屆")["title"], "T")

    def test_force_replaces_and_cleans_staging(self):
        with mock.patch.object(migrate_v2, "Renderer", _FakeRenderer):
            migrate(self.src, self.root, "第二屆")
            self.settings["title"] = "新的"
            self._write()
            migrate(self.src, self.root, "第二屆", force=True)
        self.assertEqual(events.load_event(self.root, "第二屆")["title"], "新的")
        self.assertEqual([p.name for p in self.root.iterdir()], ["第二屆"])
        self.assertEqual(events.list_events(self.root), ["第二屆"])

    def test_missing_team_image_warns_and_leaves_img_empty(self):
        self.settings["groups"][0]["img"] = str(self.tmp / "nope.png")
        self._write()
        err = io.StringIO()
        with mock.patch.object(migrate_v2, "Renderer", _FakeRenderer), contextlib.redirect_stderr(err):
            data = migrate(self.src, self.root, "第二屆")
        self.assertEqual(data["groups"][0]["img"], "")
        self.assertIn("nope.png", err.getvalue())


class RendererCleanupTest(unittest.TestCase):
    def test_server_stopped_when_chrome_fails_to_start(self):
        with mock.patch.object(migrate_v2.Headless, "__enter__", side_effect=RuntimeError("no chrome")):
            r = migrate_v2.Renderer()
            with self.assertRaises(RuntimeError):
                r.__enter__()
        self.assertEqual(r.srv.socket.fileno(), -1)  # server_close 已呼叫

    def test_server_stopped_when_chrome_exit_raises(self):
        fake = mock.Mock()
        fake.__exit__ = mock.Mock(side_effect=OSError("kill failed"))
        with mock.patch.object(migrate_v2, "Headless", return_value=mock.Mock(__enter__=mock.Mock(return_value=fake))):
            r = migrate_v2.Renderer().__enter__()
        with self.assertRaises(OSError):
            r.__exit__(None, None, None)
        self.assertEqual(r.srv.socket.fileno(), -1)


if __name__ == "__main__":
    unittest.main()
