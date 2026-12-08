import json
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from app.web import make_server

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


class WebTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        a1 = self.root / "anims" / "a1"
        a1.mkdir(parents=True)
        (a1 / "anim.json").write_text(json.dumps({"name": "動畫一", "maxAch": 8}), encoding="utf-8")
        (a1 / "index.html").write_text("<html></html>", encoding="utf-8")
        (self.root / "anims" / "bad").mkdir()
        (self.root / "anims" / "bad" / "anim.json").write_text("{}", encoding="utf-8")
        for d in ("console", "stage", "kit"):
            (self.root / d).mkdir()
            (self.root / d / "index.html").write_text(d, encoding="utf-8")
        self.srv = make_server(self.root, 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(self._stop)

    def _stop(self):
        self.srv.shutdown()
        self.srv.server_close()

    def url(self, p):
        return f"http://127.0.0.1:{self.port}{p}"

    def req(self, method, path, body=None, headers=None, raw=False):
        data = body
        if body is not None and not isinstance(body, bytes):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        r = urllib.request.Request(self.url(path), data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(r) as resp:
                content = resp.read()
                return resp.status, (content if raw else json.loads(content))
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, None

    def test_anims_listing(self):
        st, state = self.req("GET", "/api/state")
        self.assertEqual(st, 200)
        self.assertEqual(state["anims"], [{"id": "a1", "name": "動畫一", "maxAch": 8}])

    def test_new_open_save_state(self):
        st, _ = self.req("POST", "/api/event/new", {"name": "第二屆 Yile"})
        self.assertEqual(st, 200)
        _, state = self.req("GET", "/api/state")
        self.assertEqual(state["current"], "第二屆 Yile")
        ev = {"title": "T", "vol": 0.5, "achievements": [{"id": "a1", "name": "成就", "card": ""}],
              "groups": [{"id": "g1", "name": "隊", "img": "", "anim": "a1", "ach": ["a1"]}]}
        st, saved = self.req("POST", "/api/event/save", ev)
        self.assertEqual(st, 200)
        _, state = self.req("GET", "/api/state")
        self.assertEqual(state["event"], saved)
        self.assertEqual(state["event"]["groups"][0]["ach"], ["a1"])
        self.assertEqual(self.req("POST", "/api/event/open", {"name": "不存在"})[0], 404)
        self.assertEqual(self.req("POST", "/api/event/open", {"name": "第二屆 Yile"})[0], 200)

    def test_current_persisted_in_settings(self):
        self.req("POST", "/api/event/new", {"name": "E1"})
        srv2 = make_server(self.root, 0)
        try:
            self.assertEqual(srv2.app.current, "E1")
        finally:
            srv2.server_close()

    def test_no_settings_and_no_events_current_none(self):
        _, state = self.req("GET", "/api/state")
        self.assertIsNone(state["current"])
        self.assertIsNone(state["event"])

    def test_no_settings_falls_back_to_newest_event(self):
        import os
        for n in ("舊的", "新的"):
            self.req("POST", "/api/event/new", {"name": n})
        base = self.root / "events"
        os.utime(base / "舊的" / "event.json", (1000, 1000))
        os.utime(base / "新的" / "event.json", (2000, 2000))
        (self.root / "settings.json").unlink()
        srv2 = make_server(self.root, 0)
        try:
            self.assertEqual(srv2.app.current, "新的")
        finally:
            srv2.server_close()

    def test_cross_origin_post_rejected(self):
        self.req("POST", "/api/event/new", {"name": "E"})
        ev = {"title": "原本", "achievements": [], "groups": []}
        self.assertEqual(self.req("POST", "/api/event/save", ev)[0], 200)
        bad = dict(ev, title="被改")
        st, _ = self.req("POST", "/api/event/save", bad, {"Origin": "http://evil.example"})
        self.assertEqual(st, 403)
        _, state = self.req("GET", "/api/state")
        self.assertEqual(state["event"]["title"], "原本")
        ok = dict(ev, title="正常")
        for o in (f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"):
            self.assertEqual(self.req("POST", "/api/event/save", ok, {"Origin": o})[0], 200)

    def test_new_rejects_bad_name(self):
        self.assertEqual(self.req("POST", "/api/event/new", {"name": "../x"})[0], 400)
        self.assertEqual(self.req("POST", "/api/event/new", {"name": "dup"})[0], 200)
        self.assertEqual(self.req("POST", "/api/event/new", {"name": "dup"})[0], 409)

    def test_upload_and_serve(self):
        name = "第二屆 Yile"
        self.req("POST", "/api/event/new", {"name": name})
        st, res = self.req("POST", "/api/upload?kind=card&id=a1", PNG,
                           {"X-Filename": urllib.parse.quote("圖.png")})
        self.assertEqual(st, 200)
        st, content = self.req("GET", "/events/" + urllib.parse.quote(name) + "/" + res["path"], raw=True)
        self.assertEqual((st, content), (200, PNG))
        st, _ = self.req("GET", "/events/" + urllib.parse.quote(name) + "/../settings.json")
        self.assertEqual(st, 404)
        st, _ = self.req("GET", "/events/" + urllib.parse.quote(name) + "/%2e%2e/%2e%2e/settings.json")
        self.assertEqual(st, 404)

    def test_upload_too_large(self):
        self.req("POST", "/api/event/new", {"name": "E"})
        st, _ = self.req("POST", "/api/upload?kind=card&id=a1", b"x" * (20 * 1024 * 1024 + 1),
                         {"X-Filename": "a.png"})
        self.assertEqual(st, 413)

    def test_play_payload_fallback_anim(self):
        self.req("POST", "/api/event/new", {"name": "E"})
        ev = {"title": "T", "achievements": [{"id": "a1", "name": "甲", "card": "assets/c1.png"},
                                              {"id": "a2", "name": "乙", "card": ""}],
              "groups": [{"id": "g1", "name": "隊", "img": "assets/t.png", "anim": "nope", "ach": ["a1"]}]}
        self.req("POST", "/api/event/save", ev)
        st, p = self.req("GET", "/api/play/g1")
        self.assertEqual(st, 200)
        self.assertEqual(p["anim"], "a1")
        self.assertEqual(p["team"], "隊")
        self.assertEqual(p["teamImg"], "/events/E/assets/t.png")
        self.assertEqual(p["achievements"], [{"name": "甲", "card": "/events/E/assets/c1.png"}])
        self.assertEqual(len(p["allAchievements"]), 2)
        self.assertEqual(p["total"], 2)
        self.assertEqual(self.req("GET", "/api/play/zz")[0], 404)

    def test_cmd_broadcast(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(b"GET /api/sse?role=stage HTTP/1.1\r\nHost: x\r\n\r\n")
        buf = b""
        while b": hi" not in buf:
            chunk = s.recv(4096)
            self.assertTrue(chunk, "SSE connection closed before hello")
            buf += chunk
        self.assertEqual(self.srv.app.clients("stage"), 1)
        self.assertEqual(self.req("GET", "/api/state")[1]["stageClients"], 1)  # 控制台顯示投影連線數用
        st, res = self.req("POST", "/api/cmd", {"cmd": "play", "g": "g1"})
        self.assertEqual((st, res), (200, {"clients": 1}))
        while b"data:" not in buf:
            chunk = s.recv(4096)
            self.assertTrue(chunk, "SSE connection closed before data")
            buf += chunk
        line = [l for l in buf.decode("utf-8").split("\n") if l.startswith("data:")][0]
        self.assertEqual(json.loads(line[5:]), {"cmd": "play", "g": "g1"})

    def test_cmd_on_command(self):
        got = []
        srv = make_server(self.root, 0, on_command=lambda b: got.append(b) or {"ok": True, "msg": "hi"})
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        r = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/cmd",
                                   data=b'{"cmd":"fullscreen"}', method="POST")
        with urllib.request.urlopen(r) as resp:
            self.assertEqual(json.loads(resp.read()), {"ok": True, "msg": "hi"})
        self.assertEqual(got, [{"cmd": "fullscreen"}])

    def test_no_reuse_address(self):
        self.assertIs(self.srv.allow_reuse_address, False)

    def test_play_urls_encoded_for_special_names(self):
        name = "100% #1"
        self.req("POST", "/api/event/new", {"name": name})
        st, res = self.req("POST", "/api/upload?kind=card&id=a1", PNG, {"X-Filename": "c.png"})
        ev = {"title": "T", "achievements": [{"id": "a1", "name": "甲", "card": res["path"]}],
              "groups": [{"id": "g1", "name": "隊", "img": "", "anim": "a1", "ach": ["a1"]}]}
        self.req("POST", "/api/event/save", ev)
        _, p = self.req("GET", "/api/play/g1")
        card = p["achievements"][0]["card"]
        self.assertNotIn("#", card)
        st, content = self.req("GET", card, raw=True)
        self.assertEqual((st, content), (200, PNG))

    def test_bad_content_length_is_400(self):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(s.close)
        s.sendall(b"POST /api/cmd HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n")
        self.assertTrue(s.recv(4096).startswith(b"HTTP/1.0 400"))

    def test_save_with_wrong_types_returns_json_error(self):
        self.req("POST", "/api/event/new", {"name": "E"})
        st, _ = self.req("POST", "/api/event/save", {"achievements": "x"})
        self.assertEqual(st, 400)
        self.assertEqual(self.req("GET", "/api/state")[0], 200)

    def test_on_command_exception_is_500(self):
        def boom(b):
            raise RuntimeError("x")
        srv = make_server(self.root, 0, on_command=boom)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        r = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/cmd",
                                   data=b'{"cmd":"fullscreen"}', method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(r)
        self.assertEqual(cm.exception.code, 500)
        cm.exception.close()

    def test_js_content_type(self):
        (self.root / "kit" / "a.js").write_text("1", encoding="utf-8")
        with urllib.request.urlopen(self.url("/kit/a.js")) as resp:
            self.assertTrue(resp.headers["Content-Type"].startswith("text/javascript"))

    def test_root_redirect_and_static(self):
        st, body = self.req("GET", "/console/", raw=True)
        self.assertEqual((st, body), (200, b"console"))
        st, body = self.req("GET", "/anims/a1/index.html", raw=True)
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
