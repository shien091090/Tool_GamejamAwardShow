"""HTTP API、靜態檔與 SSE 指令通道。"""
import json
import mimetypes
import queue
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import events as ev
from .anims import list_anims

MAX_UPLOAD = 20 * 1024 * 1024
STATIC = ("console", "stage", "kit", "anims")
STAGE_CMDS = {"play", "standby", "mute", "setvol"}
HOST_CMDS = {"fullscreen", "openStage"}
CTYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
          ".ogg": "audio/ogg", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
          ".webp": "image/webp", ".gif": "image/gif", ".svg": "image/svg+xml"}


class BadRequest(Exception):
    pass


class AwardServer(ThreadingHTTPServer):
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        # 瀏覽器關閉時閒置的 keep-alive 連線被重置是正常的, 不印 traceback
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class App:
    def __init__(self, root_dir, events_dir, anims_dir, settings_path, on_command=None):
        self.root_dir = Path(root_dir)
        self.events_dir = Path(events_dir)
        self.anims_dir = Path(anims_dir)
        self.settings_path = Path(settings_path)
        self.on_command = on_command
        self.last_console_seen = 0.0
        self._lock = threading.Lock()
        self._clients = {"stage": [], "console": []}
        self.current = self._load_current()

    def _load_current(self):
        try:
            name = json.loads(self.settings_path.read_text(encoding="utf-8")).get("current")
        except (OSError, ValueError, AttributeError):
            name = None
        if isinstance(name, str) and ev.valid_name(name) and (self.events_dir / name / ev.EVENT_FILE).is_file():
            return name
        events = ev.list_events(self.events_dir)   # 沒有有效的上次活動: 用最近修改的
        return events[0] if events else None

    def set_current(self, name):
        self.current = name
        tmp = self.settings_path.with_name(self.settings_path.name + ".tmp")
        tmp.write_text(json.dumps({"current": name}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.settings_path)

    def add_client(self, role):
        q = queue.Queue()
        with self._lock:
            self._clients[role].append(q)
        return q

    def remove_client(self, role, q):
        with self._lock:
            if q in self._clients[role]:
                self._clients[role].remove(q)

    def broadcast(self, role, msg) -> int:
        data = json.dumps(msg, ensure_ascii=False)
        with self._lock:
            for q in self._clients[role]:
                q.put(data)
            return len(self._clients[role])

    def clients(self, role) -> int:
        with self._lock:
            return len(self._clients[role])


class Handler(BaseHTTPRequestHandler):
    server_version = "AwardShow"

    def log_message(self, *a):
        pass

    @property
    def app(self) -> App:
        return self.server.app

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # ---- 回應工具 ----
    def send_bytes(self, body, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, obj, code=200):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", code)

    def err(self, code, msg=""):
        self.send_json({"ok": False, "error": msg or str(code)}, code)

    def content_length(self) -> int:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise BadRequest("bad content-length")
        if n < 0:
            raise BadRequest("bad content-length")
        return n

    def read_body(self) -> bytes:
        n = self.content_length()
        return self.rfile.read(n) if n > 0 else b""

    def read_json(self):
        try:
            data = json.loads(self.read_body().decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    # ---- 靜態 ----
    def serve_file(self, base: Path, rel: str):
        try:
            base = base.resolve()
            target = (base / rel).resolve()
            target.relative_to(base)
            if target.is_dir():
                target = target / "index.html"
            body = target.read_bytes()
        except (OSError, ValueError):
            return self.err(404)
        ctype = CTYPES.get(target.suffix.lower()) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/json":
            ctype += "; charset=utf-8"
        self.send_bytes(body, ctype)

    def serve_static(self, parts):
        top = parts[0]
        base = self.app.anims_dir if top == "anims" else self.app.root_dir / top
        self.serve_file(base, "/".join(parts[1:]))

    def serve_event_file(self, parts):
        if len(parts) < 2:
            return self.err(404)
        name = parts[0]
        if not ev.valid_name(name):
            return self.err(404)
        self.serve_file(self.app.events_dir / name, "/".join(parts[1:]))

    # ---- 路由 ----
    def _guarded(self, fn):
        try:
            fn()
        except BadRequest as e:
            self.err(400, str(e))
        except OSError:
            raise
        except Exception as e:
            self.err(500, f"{type(e).__name__}: {e}")

    def do_GET(self):
        self._guarded(self._get)

    def do_POST(self):
        self._guarded(self._post)

    def _get(self):
        u = urlsplit(self.path)
        path = u.path
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/console/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/api/state":
            return self.api_state()
        if path.startswith("/api/play/"):
            return self.api_play(unquote(path[len("/api/play/"):]))
        if path == "/api/sse":
            return self.api_sse(parse_qs(u.query).get("role", [""])[0])
        parts = [unquote(p) for p in path.split("/")[1:]]
        if parts[0] == "events":
            return self.serve_event_file(parts[1:])
        if parts[0] in STATIC:
            if len(parts) == 1:
                self.send_response(302)
                self.send_header("Location", f"/{parts[0]}/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self.serve_static(parts)
        self.err(404)

    def _post(self):
        u = urlsplit(self.path)
        path = u.path
        origin = self.headers.get("Origin")
        if origin is not None:
            port = self.server.server_address[1]
            if origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
                return self.err(403, "forbidden origin")
        if path == "/api/upload":
            return self.api_upload(parse_qs(u.query))
        body = self.read_json()
        if body is None:
            return self.err(400, "bad json")
        routes = {"/api/event/new": self.api_new, "/api/event/open": self.api_open,
                  "/api/event/save": self.api_save, "/api/cmd": self.api_cmd}
        fn = routes.get(path)
        if fn is None:
            return self.err(404)
        fn(body)

    # ---- API ----
    def api_state(self):
        app = self.app
        event = None
        if app.current:
            try:
                event = ev.load_event(app.events_dir, app.current)
            except (OSError, ValueError):
                event = None
        self.send_json({"events": ev.list_events(app.events_dir), "current": app.current,
                        "event": event, "anims": list_anims(app.anims_dir),
                        "stageClients": app.clients("stage")})

    def api_new(self, body):
        name = body.get("name")
        copy_from = body.get("copyFrom") or None
        if not ev.valid_name(name) or (copy_from is not None and not ev.valid_name(copy_from)):
            return self.err(400, "invalid name")
        try:
            ev.new_event(self.app.events_dir, name, copy_from)
        except FileExistsError:
            return self.err(409, "exists")
        except (FileNotFoundError, ValueError):
            return self.err(404, "copyFrom not found")
        self.app.set_current(name)
        self.app.broadcast("stage", {"cmd": "refresh"})
        self.send_json({"ok": True})

    def api_open(self, body):
        name = body.get("name")
        if not ev.valid_name(name) or not (self.app.events_dir / name / ev.EVENT_FILE).is_file():
            return self.err(404, "not found")
        self.app.set_current(name)
        self.app.broadcast("stage", {"cmd": "refresh"})
        self.send_json({"ok": True})

    def api_save(self, body):
        if not self.app.current:
            return self.err(400, "no current event")
        try:
            saved = ev.save_event(self.app.events_dir, self.app.current, body)
        except (AttributeError, TypeError, ValueError):
            return self.err(400, "invalid event data")
        self.send_json(saved)

    def api_upload(self, q):
        app = self.app
        n = self.content_length()
        if n > MAX_UPLOAD:
            left = n
            while left > 0:  # 讀掉內容再回應, 避免用戶端寫入中被斷線
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                left -= len(chunk)
            return self.err(413, "too large")
        data = self.rfile.read(n) if n > 0 else b""
        if not app.current:
            return self.err(400, "no current event")
        kind = q.get("kind", [""])[0]
        item_id = q.get("id", [""])[0]
        filename = unquote(self.headers.get("X-Filename", ""))
        try:
            rel = ev.save_asset(app.events_dir, app.current, kind, item_id, filename, data)
        except ValueError as e:
            return self.err(400, str(e))
        self.send_json({"path": rel})

    def api_play(self, gid):
        app = self.app
        if not app.current:
            return self.err(404, "no current event")
        try:
            data = ev.load_event(app.events_dir, app.current)
        except (OSError, ValueError):
            return self.err(404, "event missing")
        group = next((g for g in data["groups"] if g["id"] == gid), None)
        if group is None:
            return self.err(404, "group not found")

        def url(rel):
            return f"/events/{quote(app.current, safe='')}/{quote(rel, safe='/')}" if rel else None

        by_id = {a["id"]: a for a in data["achievements"]}
        allach = [{"name": a["name"], "card": url(a["card"])} for a in data["achievements"]]
        mine = [{"name": by_id[i]["name"], "card": url(by_id[i]["card"])} for i in group["ach"] if i in by_id]
        anims = list_anims(app.anims_dir)
        ids = [a["id"] for a in anims]
        anim = group["anim"] if group["anim"] in ids else (ids[0] if ids else "")
        self.send_json({"team": group["name"], "teamImg": url(group["img"]), "achievements": mine,
                        "allAchievements": allach, "total": len(allach), "anim": anim})

    def api_cmd(self, body):
        cmd = body.get("cmd")
        if cmd in STAGE_CMDS:
            return self.send_json({"clients": self.app.broadcast("stage", body)})
        if cmd in HOST_CMDS:
            if not self.app.on_command:
                return self.err(501, "no host")
            return self.send_json(self.app.on_command(body))
        self.err(400, "unknown cmd")

    def api_sse(self, role):
        if role not in ("stage", "console"):
            return self.err(400, "bad role")
        app = self.app
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        q = app.add_client(role)
        try:
            self.wfile.write(b": hi\n\n")
            self.wfile.flush()
            if role == "console":
                app.last_console_seen = time.time()
            while True:
                try:
                    self.wfile.write(f"data: {q.get(timeout=10)}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    if role == "console":
                        app.last_console_seen = time.time()
                self.wfile.flush()
        except OSError:
            pass
        finally:
            app.remove_client(role, q)


def make_server(root_dir, port, on_command=None, events_dir=None, anims_dir=None, settings_path=None):
    root = Path(root_dir)
    srv = AwardServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.app = App(root, events_dir or root / "events", anims_dir or root / "anims",
                  settings_path or root / "settings.json", on_command)
    return srv
