import tempfile
import threading
import unittest
from pathlib import Path

from app.web import make_server
from tests.chrome import Headless


class BrowserTest(unittest.TestCase):
    def test_headless_eval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "console").mkdir()
            (root / "console" / "index.html").write_text("<title>ok</title>", encoding="utf-8")
            srv = make_server(root, 0)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
            try:
                with Headless() as h:
                    h.open(f"http://127.0.0.1:{port}/console/")
                    self.assertEqual(h.eval("document.title"), "ok")
                    self.assertEqual(h.eval("Promise.resolve(1+1)"), 2)
                    self.assertTrue(h.wait("document.readyState === 'complete'", 5))
                    self.assertEqual(h.console_errors(), [])
                    h.eval("setTimeout(() => { throw new Error('boom') }, 0)")
                    self.assertTrue(h.wait("true", 1))
                    h.eval("new Promise(r => setTimeout(r, 200))")
                    self.assertEqual(len(h.console_errors()), 1)
            finally:
                srv.shutdown()
                srv.server_close()


    def test_second_open_waits_for_new_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "console").mkdir()
            (root / "console" / "a.html").write_text("<title>a</title>", encoding="utf-8")
            (root / "console" / "b.html").write_text("<title>b</title>", encoding="utf-8")
            srv = make_server(root, 0)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
            try:
                with Headless() as h:
                    for _ in range(3):
                        for name in ("a", "b"):
                            h.eval("window.__old = 1") if h.conn else None
                            h.open(f"http://127.0.0.1:{port}/console/{name}.html")
                            self.assertEqual(h.eval("[document.title, window.__old || 0]"), [name, 0])
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
