import json
import queue
import shutil
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

from app.web import make_server
from tests.chrome import Headless

REPO = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"

Q = "document.querySelector"
QA = "document.querySelectorAll"


class ConsoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        anims = tmp / "anims"
        shutil.copytree(FIX / "anims" / "probe", anims / "probe")
        (anims / "tiny").mkdir()
        (anims / "tiny" / "index.html").write_text("<html></html>", encoding="utf-8")
        (anims / "tiny" / "anim.json").write_text(json.dumps({"name": "小動畫", "maxAch": 2}), encoding="utf-8")
        cls.srv = make_server(REPO, 0, events_dir=tmp / "events", anims_dir=anims, settings_path=tmp / "settings.json")
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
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

    @classmethod
    def state(cls):
        with urllib.request.urlopen(cls.base + "/api/state") as resp:
            return json.loads(resp.read())

    def wait_state(self, pred, timeout=5):
        end = time.time() + timeout
        st = None
        while time.time() < end:
            st = self.state()
            try:
                if pred(st):
                    return st
            except (KeyError, IndexError, TypeError):
                pass
            time.sleep(0.1)
        self.fail(f"state 沒有達到預期: {json.dumps(st, ensure_ascii=False)[:500]}")

    def make_event(self, name, event):
        self.post("/api/event/new", {"name": name})
        self.post("/api/event/save", event)

    def open_console(self):
        self.h.open(f"{self.base}/console/")
        self.assertTrue(self.h.wait("window.__consoleReady === true", 10))

    def click(self, sel):
        self.h.eval(f"{Q}({json.dumps(sel)}).click()")

    def set_value(self, sel, value):
        self.h.eval(f"(() => {{ const e = {Q}({json.dumps(sel)}); e.value = {json.dumps(value)};"
                    f" e.dispatchEvent(new Event('input', {{bubbles: true}}));"
                    f" e.dispatchEvent(new Event('change', {{bubbles: true}})); }})()")

    # ---- 測試 ----
    def test_create_event_and_group(self):
        self.open_console()
        self.click("[data-test=new-event]")
        self.assertTrue(self.h.wait(f"!!{Q}('[data-test=new-name]')", 5))
        self.set_value("[data-test=new-name]", "第三屆")
        self.click("[data-test=new-ok]")
        self.wait_state(lambda s: s["current"] == "第三屆")
        self.assertTrue(self.h.wait(f"{Q}('[data-test=event-select]').value === '第三屆'", 5))
        self.click("[data-test=add-group]")
        self.click("[data-test=add-group]")
        time.sleep(1)
        st = self.wait_state(lambda s: len(s["event"]["groups"]) == 2)
        self.assertEqual([g["name"] for g in st["event"]["groups"]], ["第1組", "第2組"])
        self.assertEqual(st["event"]["groups"][0]["anim"], "probe")
        self.assertEqual(self.h.console_errors(), [])

    def test_add_ach_and_check(self):
        self.make_event("成就測試", {"title": "T", "vol": 0.8, "achievements": [],
                                     "groups": [{"id": "g1", "name": "甲", "img": "", "anim": "probe", "ach": []}]})
        self.open_console()
        self.click("[data-test=tab-ach]")
        self.click("[data-test=add-ach]")
        self.assertTrue(self.h.wait(f"{QA}('[data-test=ach-row]').length === 1", 5))
        self.set_value("[data-test=ach-row] [data-test=ach-name]", "天籟之聲")
        st = self.wait_state(lambda s: s["event"]["achievements"][0]["name"] == "天籟之聲")
        aid = st["event"]["achievements"][0]["id"]
        self.click("[data-test=tab-groups]")
        self.assertTrue(self.h.wait(f"{QA}('[data-test=group-card] [data-test=ach-check]').length === 1", 5))
        self.assertIn("天籟之聲", self.h.eval(f"{Q}('[data-test=group-card]').innerText"))
        self.click("[data-test=group-card] [data-test=ach-check]")
        self.wait_state(lambda s: s["event"]["groups"][0]["ach"] == [aid])

    def test_delete_ach_cascades(self):
        self.make_event("刪除測試", {"title": "T", "vol": 0.8,
                                     "achievements": [{"id": "a1", "name": "天籟之聲", "card": ""}],
                                     "groups": [{"id": "g1", "name": "甲", "img": "", "anim": "probe", "ach": ["a1"]}]})
        self.open_console()
        self.click("[data-test=tab-ach]")
        self.click("[data-test=ach-row] [data-test=ach-delete]")
        self.assertTrue(self.h.wait(f"!!{Q}('[data-test=confirm-yes]')", 5))
        time.sleep(0.6)
        self.assertEqual(len(self.state()["event"]["achievements"]), 1)  # 還沒確認不刪
        self.click("[data-test=confirm-yes]")
        st = self.wait_state(lambda s: s["event"]["achievements"] == [])
        self.assertEqual(st["event"]["groups"][0]["ach"], [])

    def test_delete_cancel_keeps_group(self):
        self.make_event("取消測試", {"title": "T", "vol": 0.8, "achievements": [],
                                     "groups": [{"id": "g1", "name": "甲", "img": "", "anim": "probe", "ach": []}]})
        self.open_console()
        self.click("[data-test=group-card] [data-test=group-delete]")
        self.assertTrue(self.h.wait(f"!!{Q}('[data-test=confirm-no]')", 5))
        self.click("[data-test=confirm-no]")
        self.assertTrue(self.h.wait(f"!{Q}('[data-test=confirm-yes]')", 5))
        time.sleep(0.6)
        self.assertEqual(len(self.state()["event"]["groups"]), 1)

    def test_missing_anim_flagged(self):
        self.make_event("缺動畫", {"title": "T", "vol": 0.8, "achievements": [],
                                   "groups": [{"id": "g1", "name": "甲", "img": "", "anim": "probe", "ach": []}]})
        self.open_console()
        self.assertFalse(self.h.eval(f"{Q}('[data-test=group-anim]').classList.contains('bad')"))
        self.post("/api/event/save", {"title": "T", "vol": 0.8, "achievements": [],
                                      "groups": [{"id": "g1", "name": "甲", "img": "", "anim": "nope", "ach": []}]})
        self.open_console()
        self.assertTrue(self.h.eval(f"{Q}('[data-test=group-anim]').classList.contains('bad')"))
        self.assertEqual(self.h.eval(f"{Q}('[data-test=group-anim]').value"), "nope")
        self.assertIn("找不到: nope", self.h.eval(f"{Q}('[data-test=group-anim]').selectedOptions[0].textContent"))
        time.sleep(0.6)
        self.assertEqual(self.state()["event"]["groups"][0]["anim"], "nope")  # 不偷改存檔

    def test_overflow_warning(self):
        achs = [{"id": f"a{i}", "name": f"成就{i}", "card": ""} for i in range(1, 4)]
        self.make_event("超量", {"title": "T", "vol": 0.8, "achievements": achs,
                                 "groups": [{"id": "g1", "name": "甲", "img": "", "anim": "tiny", "ach": ["a1", "a2"]}]})
        self.open_console()
        card = "[data-test=group-card]"
        self.assertFalse(self.h.eval(f"{Q}('{card}').classList.contains('warn')"))
        self.h.eval(f"{QA}('{card} [data-test=ach-check]')[2].click()")
        self.assertTrue(self.h.wait(f"{Q}('{card}').classList.contains('warn')", 5))
        self.wait_state(lambda s: s["event"]["groups"][0]["ach"] == ["a1", "a2", "a3"])

    def test_play_sends_cmd(self):
        self.make_event("播放", {"title": "T", "vol": 0.8, "achievements": [],
                                 "groups": [{"id": "g7", "name": "甲", "img": "", "anim": "probe", "ach": []}]})
        msgs = queue.Queue()
        resp = urllib.request.urlopen(self.base + "/api/sse?role=stage")

        def listen():
            try:
                for line in resp:
                    line = line.decode("utf-8").strip()
                    if line.startswith("data: "):
                        msgs.put(json.loads(line[6:]))
            except (OSError, ValueError):
                pass

        threading.Thread(target=listen, daemon=True).start()
        try:
            self.open_console()
            self.click("[data-test=group-card] [data-test=play]")
            end = time.time() + 5
            got = None
            while time.time() < end:
                try:
                    m = msgs.get(timeout=end - time.time())
                except queue.Empty:
                    break
                if m.get("cmd") == "play":
                    got = m
                    break
            self.assertEqual(got, {"cmd": "play", "g": "g7"})
            self.assertTrue(self.h.wait(f"/投影連線: ?1/.test({Q}('[data-test=status]').textContent)", 5))
        finally:
            resp.close()

    def test_volume_saved_and_sent(self):
        self.make_event("音量", {"title": "T", "vol": 0.8, "achievements": [], "groups": []})
        self.open_console()
        self.assertEqual(self.h.eval(f"+{Q}('[data-test=vol]').value"), 0.8)
        self.set_value("[data-test=vol]", "1.2")
        self.wait_state(lambda s: abs(s["event"]["vol"] - 1.2) < 1e-9)

    def test_switch_event(self):
        self.make_event("活動甲", {"title": "甲的標題", "vol": 0.8, "achievements": [], "groups": []})
        self.make_event("活動乙", {"title": "乙的標題", "vol": 0.8, "achievements": [], "groups": []})
        self.open_console()
        self.assertEqual(self.h.eval(f"{Q}('[data-test=title]').value"), "乙的標題")
        self.set_value("[data-test=event-select]", "活動甲")
        self.wait_state(lambda s: s["current"] == "活動甲")
        self.assertTrue(self.h.wait(f"{Q}('[data-test=title]').value === '甲的標題'", 5))
        self.set_value("[data-test=title]", "甲改名")
        self.wait_state(lambda s: s["event"]["title"] == "甲改名")

    def pick_file(self, sel, png, filename):
        """用 DataTransfer 模擬檔案選擇器選了一張圖。"""
        import base64
        self.h.eval("(() => { const inp = %s(%s);"
                    " const bin = atob(%s); const u8 = new Uint8Array(bin.length);"
                    " for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);"
                    " const dt = new DataTransfer(); dt.items.add(new File([u8], %s, {type: 'image/png'}));"
                    " inp.files = dt.files; inp.dispatchEvent(new Event('change', {bubbles: true})); })()"
                    % (Q, json.dumps(sel), json.dumps(base64.b64encode(png).decode()), json.dumps(filename)))

    def test_save_failure_blocks_switch_and_play(self):
        self.make_event("存檔甲", {"title": "甲", "vol": 0.8, "achievements": [], "groups": []})
        self.make_event("存檔乙", {"title": "乙", "vol": 0.8, "achievements": [],
                                   "groups": [{"id": "g1", "name": "甲", "img": "", "anim": "probe", "ach": []}]})
        self.open_console()
        self.h.eval("window.__failSave = true; const of = window.fetch;"
                    " window.fetch = (u, o) => (window.__failSave && String(u).includes('/api/event/save'))"
                    " ? Promise.resolve(new Response('{\"error\":\"磁碟錯誤\"}', {status: 500})) : of(u, o);")
        self.set_value("[data-test=title]", "未存的修改")
        self.assertTrue(self.h.wait(f"{Q}('#saveState').textContent.includes('儲存失敗')", 5))
        self.set_value("[data-test=event-select]", "存檔甲")
        time.sleep(1)
        self.assertEqual(self.state()["current"], "存檔乙")  # 存檔失敗就不切換
        self.assertEqual(self.h.eval(f"{Q}('[data-test=event-select]').value"), "存檔乙")
        self.assertEqual(self.h.eval(f"{Q}('[data-test=title]').value"), "未存的修改")
        self.assertIn("沒有存成功", self.h.eval(f"{Q}('[data-test=status]').textContent"))
        self.click("[data-test=group-card] [data-test=play]")
        self.assertTrue(self.h.wait(f"{Q}('#msg').textContent.includes('沒有存成功') && /播放/.test({Q}('#msg').textContent)", 5))
        self.h.eval("window.__failSave = false")  # 恢復後自動重試存檔
        self.wait_state(lambda s: s["event"]["title"] == "未存的修改", 10)
        self.assertTrue(self.h.wait(f"{Q}('#saveState').textContent.includes('已自動儲存')", 5))

    def test_upload_keeps_focus(self):
        self.make_event("焦點", {"title": "T", "vol": 0.8, "achievements": [],
                                 "groups": [{"id": "g1", "name": "甲隊", "img": "", "anim": "probe", "ach": []},
                                            {"id": "g2", "name": "乙隊", "img": "", "anim": "probe", "ach": []}]})
        self.open_console()
        self.h.eval(f"(() => {{ const e = {Q}('[data-test=group-card] [data-test=group-name]'); e.focus(); e.setSelectionRange(1, 1); }})()")
        self.pick_file(".gcard[data-id=g2] input[type=file]", (REPO / "kit" / "demo" / "team.png").read_bytes(), "team.png")
        self.wait_state(lambda s: s["event"]["groups"][1]["img"].startswith("assets/team-g2-"))
        self.assertTrue(self.h.wait(f"!!{Q}('.gcard[data-id=g2] img')", 5))
        self.assertTrue(self.h.eval(f"document.activeElement === {Q}('[data-test=group-card] [data-test=group-name]')"))
        self.assertEqual(self.h.eval("document.activeElement.selectionStart"), 1)

    def test_poll_error_cleared(self):
        self.make_event("輪詢", {"title": "T", "vol": 0.8, "achievements": [], "groups": []})
        self.open_console()
        self.h.eval("window.__failState = true; const of = window.fetch;"
                    " window.fetch = (u, o) => (window.__failState && String(u).includes('/api/state'))"
                    " ? Promise.reject(new TypeError('Failed to fetch')) : of(u, o);")
        self.assertTrue(self.h.wait(f"{Q}('#msg').textContent === '連不到伺服器'", 8))
        self.h.eval("window.__failState = false")
        self.assertTrue(self.h.wait(f"{Q}('#msg').textContent === ''", 8))

    def test_upload_card(self):
        self.make_event("上傳", {"title": "T", "vol": 0.8,
                                 "achievements": [{"id": "a1", "name": "甲", "card": ""}], "groups": []})
        self.open_console()
        self.click("[data-test=tab-ach]")
        png = (REPO / "kit" / "demo" / "ach-1.png").read_bytes()
        self.pick_file("[data-test=ach-row] input[type=file]", png, "卡 片.png")
        st = self.wait_state(lambda s: s["event"]["achievements"][0]["card"].startswith("assets/card-a1-"))
        rel = st["event"]["achievements"][0]["card"]
        src = f"/events/{urllib.parse.quote('上傳')}/{rel}"
        self.assertTrue(self.h.wait(f"{Q}('[data-test=ach-row] img') && {Q}('[data-test=ach-row] img').complete"
                                    f" && {Q}('[data-test=ach-row] img').naturalWidth > 0", 5))
        self.assertTrue(self.h.eval(f"{Q}('[data-test=ach-row] img').src.endsWith({json.dumps(src)})"))


if __name__ == "__main__":
    unittest.main()
