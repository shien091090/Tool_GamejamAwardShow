import json
import shutil
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from app.web import make_server
from tests.chrome import Headless

REPO = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"


class StageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        anims = tmp / "anims"
        shutil.copytree(FIX / "anims" / "probe", anims / "probe")
        cls.srv = make_server(REPO, 0, events_dir=tmp / "events", anims_dir=anims, settings_path=tmp / "settings.json")
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        cls.post("/api/event/new", {"name": "演示"})
        cls.post("/api/event/save", {
            "title": "測試頒獎典禮", "vol": 0.5,
            "achievements": [{"id": "a1", "name": "成就一", "card": ""}, {"id": "a2", "name": "成就二", "card": ""}],
            "groups": [{"id": "g1", "name": "第一組", "img": "", "anim": "probe", "ach": ["a1"]},
                       {"id": "g2", "name": "第二組", "img": "", "anim": "probe", "ach": ["a1", "a2"]}]})
        cls.h = Headless().__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.h.__exit__(None, None, None)
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    @classmethod
    def post(cls, path, body):
        r = urllib.request.Request(cls.base + path, data=json.dumps(body).encode("utf-8"), method="POST")
        with urllib.request.urlopen(r) as resp:
            return json.loads(resp.read())

    def cmd(self, body):
        """等舞台頁的 SSE 連上(clients>0)再送指令。"""
        for _ in range(100):
            if self.post("/api/cmd", body)["clients"] > 0:
                return
            time.sleep(0.1)
        self.fail("舞台頁沒有連上 SSE")

    def open_stage(self):
        self.h.open(f"{self.base}/stage/")
        self.assertTrue(self.h.wait("document.querySelectorAll('.ach-card').length === 2", 10))

    def test_standby_shows_title(self):
        self.open_stage()
        self.assertIn("測試頒獎典禮", self.h.eval("document.body.innerText"))
        self.assertIn("成就頒獎即將開始", self.h.eval("document.body.innerText"))
        self.assertEqual(self.h.eval("document.querySelectorAll('.ach-card').length"), 2)
        self.assertEqual(self.h.console_errors(), [])

    def test_open_other_event_refreshes_standby(self):
        self.open_stage()
        self.assertIn("測試頒獎典禮", self.h.eval("document.body.innerText"))
        self.post("/api/event/new", {"name": "另一場"})
        self.post("/api/event/save", {"title": "另一場的標題", "vol": 0.5, "achievements": [], "groups": []})
        try:
            self.post("/api/event/open", {"name": "演示"})
            self.assertTrue(self.h.wait("document.body.innerText.includes('測試頒獎典禮')", 10))
            self.post("/api/event/open", {"name": "另一場"})
            self.assertTrue(self.h.wait("document.body.innerText.includes('另一場的標題')", 10))
        finally:
            self.post("/api/event/open", {"name": "演示"})

    def test_play_and_count(self):
        h = self.h
        self.open_stage()
        self.cmd({"cmd": "play", "g": "g1"})
        self.assertTrue(h.wait("!!document.querySelector('iframe#anim')", 10))
        self.assertTrue(h.wait("(document.querySelector('.cnt')||{}).textContent === '解鎖 1 / 2'", 10))
        self.assertEqual(h.eval("document.querySelector('iframe#anim').getAttribute('src')"), "/anims/probe/index.html")
        self.assertEqual(h.console_errors(), [])

    def test_switch_removes_iframe(self):
        h = self.h
        self.open_stage()
        self.cmd({"cmd": "play", "g": "g2"})
        self.assertTrue(h.wait("!!document.querySelector('iframe#anim')", 10))
        self.cmd({"cmd": "standby"})
        self.assertTrue(h.wait("!document.querySelector('iframe#anim') && document.querySelectorAll('.ach-card').length === 2", 10))

    def test_keyboard(self):
        h = self.h
        self.open_stage()
        key = "dispatchEvent(new KeyboardEvent('keydown',{key:%s}))"
        h.eval(key % "'2'")
        self.assertTrue(h.wait("(document.querySelector('.cnt')||{}).textContent === '解鎖 2 / 2'", 10))
        h.eval(key % "'Escape'")
        self.assertTrue(h.wait("!document.querySelector('iframe#anim')", 10))

    def test_setvol_survives_standby(self):
        h = self.h
        self.open_stage()
        self.assertEqual(h.eval("window.__stageVol"), 0.5)
        self.cmd({"cmd": "setvol", "v": 0.3})
        self.assertTrue(h.wait("window.__stageVol === 0.3", 5))
        self.cmd({"cmd": "standby"})
        time.sleep(0.5)
        self.assertEqual(h.eval("window.__stageVol"), 0.3)
        h.eval("dispatchEvent(new KeyboardEvent('keydown',{key:'1'}))")
        self.assertTrue(h.wait("!!document.querySelector('iframe#anim')", 10))
        self.assertEqual(h.eval("window.__stageVol"), 0.3)

    def test_next_after_groups_changed(self):
        h = self.h
        self.open_stage()
        self.cmd({"cmd": "play", "g": "g2"})
        self.assertTrue(h.wait("(document.querySelector('.cnt')||{}).textContent === '解鎖 2 / 2'", 10))
        ev = self.post("/api/event/save", {
            "title": "測試頒獎典禮", "vol": 0.5,
            "achievements": [{"id": "a1", "name": "成就一", "card": ""}, {"id": "a2", "name": "成就二", "card": ""}],
            "groups": [{"id": "g0", "name": "新的一組", "img": "", "anim": "probe", "ach": []},
                       {"id": "g1", "name": "第一組", "img": "", "anim": "probe", "ach": ["a1"]},
                       {"id": "g2", "name": "第二組", "img": "", "anim": "probe", "ach": ["a1", "a2"]}]})
        self.assertEqual(len(ev["groups"]), 3)
        try:
            self.cmd({"cmd": "play", "g": "g1"})
            self.assertTrue(h.wait("(document.querySelector('.cnt')||{}).textContent === '解鎖 1 / 2'", 10))
            h.eval("dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}))")
            self.assertTrue(h.wait("(document.querySelector('.cnt')||{}).textContent === '解鎖 2 / 2'", 10))
        finally:
            self.post("/api/event/save", {
                "title": "測試頒獎典禮", "vol": 0.5,
                "achievements": [{"id": "a1", "name": "成就一", "card": ""}, {"id": "a2", "name": "成就二", "card": ""}],
                "groups": [{"id": "g1", "name": "第一組", "img": "", "anim": "probe", "ach": ["a1"]},
                           {"id": "g2", "name": "第二組", "img": "", "anim": "probe", "ach": ["a1", "a2"]}]})

    def real_key(self, key):
        for typ in ("keyDown", "keyUp"):
            self.h.conn.call("Input.dispatchKeyEvent", {"type": typ, "key": key, "text": key if typ == "keyDown" else ""})

    def test_keyboard_after_iframe_loaded(self):
        h = self.h
        self.open_stage()
        self.cmd({"cmd": "play", "g": "g1"})
        self.assertTrue(h.wait("(document.querySelector('.cnt')||{}).textContent === '解鎖 1 / 2'", 10))
        h.eval("document.querySelector('iframe#anim').contentWindow.focus()")  # 模擬焦點跑進 iframe
        time.sleep(0.3)
        self.real_key("2")
        self.assertTrue(h.wait("(document.querySelector('.cnt')||{}).textContent === '解鎖 2 / 2'", 10))

    def test_keydown_ignores_repeat_and_modifiers(self):
        h = self.h
        self.open_stage()
        h.eval("dispatchEvent(new KeyboardEvent('keydown',{key:'1',repeat:true}))")
        h.eval("dispatchEvent(new KeyboardEvent('keydown',{key:'1',ctrlKey:true}))")
        time.sleep(0.7)
        self.assertFalse(h.eval("!!document.querySelector('iframe#anim')"))


if __name__ == "__main__":
    unittest.main()
