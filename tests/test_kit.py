import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from app.web import make_server
from tests.chrome import Headless

REPO = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"


class KitTest(unittest.TestCase):
    """專案根 = repo 本身(提供 /kit/), 動畫目錄 = 暫存資料夾(放 probe 與 host.html)。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        anims = tmp / "anims"
        shutil.copytree(FIX / "anims" / "probe", anims / "probe")
        shutil.copy(FIX / "host.html", anims / "host.html")
        cls.srv = make_server(REPO, 0, events_dir=tmp / "events", anims_dir=anims,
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

    def test_demo_mode(self):
        h = self.h
        h.open(f"{self.base}/anims/probe/index.html")
        self.assertTrue(h.wait("window.__n === 4", 10))
        self.assertEqual(h.eval("document.querySelectorAll('.ach-card').length"), 4)
        self.assertTrue(h.wait("window.AwardKit.done === true", 5))
        self.assertEqual(h.console_errors(), [])

    def test_demo_params(self):
        h = self.h
        h.open(f"{self.base}/anims/probe/index.html?n=13&speed=4")
        self.assertTrue(h.wait("window.AwardKit.done === true", 10))
        self.assertEqual(h.eval("document.querySelectorAll('.ach-card img').length"), 13)
        self.assertEqual(h.eval("AwardKit._kit.speed"), 4)
        self.assertEqual(h.console_errors(), [])

    def test_iframe_protocol(self):
        h = self.h
        h.open(f"{self.base}/anims/host.html")
        self.assertTrue(h.wait("window.__ended === true", 10))
        f = "document.getElementById('f').contentWindow"
        self.assertEqual(h.eval(f"{f}.__n"), 0)
        self.assertEqual(h.eval(f"{f}.document.querySelectorAll('.ach-card').length"), 0)
        self.assertEqual(h.console_errors(), [])

    def test_iframe_mode_does_not_decode_standby_music(self):
        h = self.h
        h.open(f"{self.base}/anims/host.html")
        self.assertTrue(h.wait("window.__ended === true", 10))
        keys = h.eval("JSON.stringify(document.getElementById('f').contentWindow.AwardKit._decodedKeys())")
        keys = json.loads(keys)
        self.assertNotIn("music.standby", keys)
        self.assertTrue(any(k.startswith("sfx.") for k in keys), keys)
        # 示範模式仍解碼全部(含待機音樂)
        h.open(f"{self.base}/anims/probe/index.html")
        self.assertTrue(h.wait("window.AwardKit.done === true", 10))
        self.assertTrue(h.wait("AwardKit._decodedKeys().includes('music.standby')", 10))

    def test_layout_many(self):
        h = self.h
        h.open(f"{self.base}/anims/probe/index.html")
        self.assertTrue(h.wait("!!(window.AwardKit && AwardKit._kit)", 10))
        self.assertEqual(h.eval("AwardKit._kit.layout(15,[0,0,100,100],10,10).p.length"), 15)
        self.assertEqual(h.eval("JSON.stringify(AwardKit._kit.layout(0,[0,0,100,100],10,10))"), '{"sc":1,"p":[]}')

    def test_card_without_image(self):
        h = self.h
        h.open(f"{self.base}/anims/probe/index.html?n=0")
        self.assertTrue(h.wait("window.AwardKit.done === true", 10))
        js = "(()=>{const c=AwardKit._kit.card(document.body,{name:'無圖成就',card:null});" \
             "return [c.className.includes('ach-card'), c.querySelector('img'), c.textContent]})()"
        self.assertEqual(h.eval(js), [True, None, "無圖成就"])


if __name__ == "__main__":
    unittest.main()
