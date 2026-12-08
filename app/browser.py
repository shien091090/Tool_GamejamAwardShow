"""螢幕偵測、開 Chrome 視窗、最小 DevTools websocket 客戶端、全螢幕切換。"""
import base64
import ctypes
import json
import os
import socket
import struct
import subprocess
import tempfile
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
DEBUG_PORT = 9231  # 投影用 Chrome 的 DevTools 連接埠(只聽本機)
STAGE_PROFILE = Path(tempfile.gettempdir()) / "gamejam-award-chrome"
CONSOLE_PROFILE = Path(tempfile.gettempdir()) / "gamejam-award-console"


def monitors():
    res = []
    try:
        user32 = ctypes.windll.user32

        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

        class MI(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]

        CB = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(RECT), ctypes.c_double)

        def cb(hm, hdc, rc, data):
            mi = MI()
            mi.cbSize = ctypes.sizeof(MI)
            user32.GetMonitorInfoW(ctypes.c_void_p(hm), ctypes.byref(mi))
            r = mi.rcMonitor
            res.append((r.l, r.t, r.r, r.b, bool(mi.dwFlags & 1)))
            return 1

        user32.EnumDisplayMonitors(None, None, CB(cb), 0)
    except Exception:
        pass
    return res


# ---------- 最小 websocket 客戶端 ----------

class WSConn:
    """DevTools 用的持久 websocket 連線: 背景執行緒收訊息, 指令回應用 id 對應, 事件累積在 events。"""
    CRLF = "\r\n"

    def __init__(self, ws_url, timeout=3):
        u = urlparse(ws_url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=timeout)
        self.sock.settimeout(None)
        key = base64.b64encode(os.urandom(16)).decode()
        req = self.CRLF.join([f"GET {u.path} HTTP/1.1", f"Host: {u.hostname}:{u.port}", "Upgrade: websocket",
                              "Connection: Upgrade", f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13", "", ""])
        self.sock.sendall(req.encode())
        end = (self.CRLF + self.CRLF).encode()
        buf = b""
        while end not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise OSError("websocket handshake failed")
            buf += chunk
        head, self._rest = buf.split(end, 1)
        if b" 101 " not in head.split(self.CRLF.encode(), 1)[0]:
            raise OSError("websocket handshake rejected")
        self.events = []
        self._next_id = 0
        self._cond = threading.Condition()
        self._results = {}
        self._closed = False
        self._send_lock = threading.Lock()
        threading.Thread(target=self._reader, daemon=True).start()

    def _need(self, k):
        while len(self._rest) < k:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise OSError("connection closed")
            self._rest += chunk
        out, self._rest = self._rest[:k], self._rest[k:]
        return out

    def _send_frame(self, opcode, payload):
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            hdr = bytes([0x80 | opcode, 0x80 | n])
        elif n < 65536:
            hdr = bytes([0x80 | opcode, 0x80 | 126]) + struct.pack(">H", n)
        else:
            hdr = bytes([0x80 | opcode, 0x80 | 127]) + struct.pack(">Q", n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(hdr + mask + masked)

    def _reader(self):
        text = b""
        try:
            while True:
                b0, b1 = self._need(2)
                ln = b1 & 0x7F
                if ln == 126:
                    ln = struct.unpack(">H", self._need(2))[0]
                elif ln == 127:
                    ln = struct.unpack(">Q", self._need(8))[0]
                data = self._need(ln)
                op = b0 & 0x0F
                if op == 9:
                    self._send_frame(10, data)
                    continue
                if op == 8:
                    break
                if op in (1, 0):
                    text += data
                    if b0 & 0x80:
                        msg = json.loads(text)
                        text = b""
                        with self._cond:
                            if "id" in msg:
                                self._results[msg["id"]] = msg
                            else:
                                self.events.append(msg)
                            self._cond.notify_all()
        except (OSError, ValueError):
            pass
        finally:
            with self._cond:
                self._closed = True
                self._cond.notify_all()

    def call(self, method, params=None, timeout=10):
        with self._cond:
            self._next_id += 1
            cid = self._next_id
        self._send_frame(1, json.dumps({"id": cid, "method": method, "params": params or {}}).encode())
        with self._cond:
            if not self._cond.wait_for(lambda: cid in self._results or self._closed, timeout):
                raise TimeoutError(f"cdp timeout: {method}")
            if cid not in self._results:
                raise OSError("connection closed")
            msg = self._results.pop(cid)
        if "error" in msg:
            raise OSError(msg["error"].get("message", "cdp error"))
        return msg.get("result", {})

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def cdp_call(ws_url, method, params=None):
    """對一個 DevTools websocket 送一個指令並回傳結果。"""
    conn = WSConn(ws_url)
    try:
        return conn.call(method, params, timeout=5)
    finally:
        conn.close()


def devtools_json(port, path):
    return json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=2))


# ---------- 開視窗 ----------

def _launch(profile, url, extra):
    args = [str(CHROME), f"--user-data-dir={profile}", "--autoplay-policy=no-user-gesture-required",
            "--no-first-run", "--disable-session-crashed-bubble", f"--app={url}"] + extra
    return subprocess.Popen(args)


def activate_existing_stage() -> bool:
    """DevTools 埠上已有投影頁就把它切到前景並回傳 True; 連不上或沒有投影頁回傳 False。"""
    try:
        tabs = devtools_json(DEBUG_PORT, "/json/list")
        page = next((t for t in tabs if t.get("type") == "page" and "/stage/" in t.get("url", "")), None)
        if not page:
            return False
        try:
            devtools_json(DEBUG_PORT, "/json/activate/" + page["id"])
        except Exception:
            pass   # 切前景失敗不影響「已開著」的判斷
        return True
    except Exception:
        return False


def open_stage(url) -> str:
    if activate_existing_stage():
        return "投影網頁已開著"
    second = next((m for m in monitors() if not m[4]), None)
    if not CHROME.exists():
        import webbrowser
        webbrowser.open(url)
        return "找不到 Chrome, 用預設瀏覽器開啟, 請拖到投影螢幕按 F11"
    extra = [f"--remote-debugging-port={DEBUG_PORT}"]
    if second:
        extra += [f"--window-position={second[0] + 50},{second[1] + 50}", "--window-size=1280,720", "--start-fullscreen"]
        msg = "投影網頁已開在延伸螢幕"
    else:
        extra += ["--new-window"]
        msg = "沒偵測到第二個螢幕, 投影網頁開在主螢幕"
    _launch(STAGE_PROFILE, url, extra)
    return msg


def open_console(url):
    primary = next((m for m in monitors() if m[4]), None)
    extra = ["--new-window", "--window-size=1400,900"]
    if primary:
        extra.append(f"--window-position={primary[0] + 40},{primary[1] + 40}")
    if not CHROME.exists():
        import webbrowser
        webbrowser.open(url)
        return None
    return _launch(CONSOLE_PROFILE, url, extra)


def toggle_fullscreen() -> str:
    try:
        tabs = devtools_json(DEBUG_PORT, "/json/list")
        page = next((t for t in tabs if t.get("type") == "page" and "/stage/" in t.get("url", "")), None)
        if not page:
            return "找不到投影網頁, 請先開啟投影網頁(舊視窗要先關掉再開)"
        ws = devtools_json(DEBUG_PORT, "/json/version")["webSocketDebuggerUrl"]
        r = cdp_call(ws, "Browser.getWindowForTarget", {"targetId": page["id"]})
        full = r["bounds"].get("windowState", "normal") == "fullscreen"
        cdp_call(ws, "Browser.setWindowBounds", {"windowId": r["windowId"],
                                                  "bounds": {"windowState": "normal" if full else "fullscreen"}})
        return "已切成視窗模式" if full else "已切成全螢幕"
    except Exception as e:
        return f"切換失敗: {e}"
