import tempfile
import threading
import unittest
from pathlib import Path

from app.web import make_server
from tests.chrome import Headless

REPO = Path(__file__).resolve().parent.parent

ANIMS = ["slot"]
COUNTS = [0, 1, 3, 10, 15]


class AnimsTest(unittest.TestCase):
    """每套動畫 × 成就數: 示範模式快轉播完、沒有 console 錯誤、卡片數正確。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        cls.srv = make_server(REPO, 0, events_dir=tmp / "events", anims_dir=REPO / "anims",
                              settings_path=tmp / "settings.json")
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        cls.h = Headless().__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.h.__exit__(None, None, None)
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def test_anim_files(self):
        for anim in ANIMS:
            with self.subTest(anim=anim):
                d = REPO / "anims" / anim
                self.assertTrue((d / "index.html").is_file())
                self.assertTrue((d / "anim.json").is_file())

    def test_play_counts(self):
        h = self.h
        for anim in ANIMS:
            for k in COUNTS:
                with self.subTest(anim=anim, n=k):
                    h.open(f"{self.base}/anims/{anim}/index.html?n={k}&speed=8")
                    self.assertTrue(h.wait("window.AwardKit.done === true", 20))
                    self.assertEqual(h.console_errors(), [])
                    self.assertEqual(h.eval("document.querySelectorAll('.ach-card').length"), k)


if __name__ == "__main__":
    unittest.main()
