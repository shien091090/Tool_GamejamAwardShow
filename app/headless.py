"""headless Chrome 輔助(測試與遷移工具共用)。"""
import base64
import os
import shutil
import socket
import subprocess
import tempfile
import time

from .browser import CHROME, WSConn, devtools_json


_job = None


def _kill_children_on_exit():
    """把目前程序放進「關閉即結束」的 Windows Job, 之後開的 Chrome 都會跟著進去。
    程序不管怎麼結束(正常、例外、被強制終止), 系統關掉 Job 時就會一併結束這些 Chrome。"""
    global _job
    if _job is not None or os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class BASIC_LIMIT(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class EXTENDED_LIMIT(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC_LIMIT), ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return
    info = EXTENDED_LIMIT()
    info.BasicLimitInformation.LimitFlags = 0x2000 | 0x800  # KILL_ON_JOB_CLOSE | BREAKAWAY_OK(Chrome 沙箱需要)
    if (k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())):
        _job = job  # 刻意不關: handle 隨程序結束由系統關閉, 才會觸發清理


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Headless:
    def __init__(self):
        self.proc = None
        self.conn = None
        self.profile = None
        self.port = None

    def __enter__(self):
        self.profile = tempfile.mkdtemp(prefix="gamejam-headless-")
        self.port = _free_port()
        _kill_children_on_exit()
        self.proc = subprocess.Popen(
            [str(CHROME), "--headless=new", f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile}",
             "--autoplay-policy=no-user-gesture-required", "--mute-audio", "--no-first-run", "--disable-gpu", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                devtools_json(self.port, "/json/version")
                return self
            except OSError:
                time.sleep(0.1)
        self.__exit__()
        raise RuntimeError("headless Chrome 沒有啟動")

    def __exit__(self, *exc):
        if self.conn:
            self.conn.close()
            self.conn = None
        if self.proc:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                pass
            self.proc = None
        if self.profile:
            for _ in range(10):  # Chrome 子程序剛結束時檔案可能還被鎖住
                shutil.rmtree(self.profile, ignore_errors=True)
                if not os.path.exists(self.profile):
                    break
                time.sleep(0.3)
            self.profile = None

    def open(self, url):
        if not self.conn:
            page = next(t for t in devtools_json(self.port, "/json/list") if t.get("type") == "page")
            self.conn = WSConn(page["webSocketDebuggerUrl"])
            self.conn.call("Runtime.enable")
            self.conn.call("Page.enable")
        with self.conn._cond:
            start = len(self.conn.events)
        r = self.conn.call("Page.navigate", {"url": url})
        if r.get("errorText"):
            raise RuntimeError(f"navigate failed: {r['errorText']}")
        if r.get("loaderId"):
            # 跨文件導覽: 等「這次」導覽之後的 load 事件, 避免舊頁面已是 complete 就提早返回
            with self.conn._cond:
                self.conn._cond.wait_for(lambda: any(e.get("method") == "Page.loadEventFired"
                                                     for e in self.conn.events[start:]), 15)
        self.wait("document.readyState === 'complete' && location.href !== 'about:blank'", 15)

    def eval(self, js, timeout=10):
        r = self.conn.call("Runtime.evaluate", {"expression": js, "awaitPromise": True, "returnByValue": True},
                           timeout=timeout)
        if "exceptionDetails" in r:
            d = r["exceptionDetails"]
            raise RuntimeError((d.get("exception") or {}).get("description") or d.get("text", "eval error"))
        return r["result"].get("value")

    def console_errors(self):
        out = []
        with self.conn._cond:
            events = list(self.conn.events)
        for e in events:
            p = e.get("params", {})
            if e.get("method") == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                out.append((d.get("exception") or {}).get("description") or d.get("text", "exception"))
            elif e.get("method") == "Runtime.consoleAPICalled" and p.get("type") == "error":
                out.append(" ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", [])))
        return out

    def wait(self, js_cond, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.eval(js_cond, timeout=5):
                    return True
            except (RuntimeError, TimeoutError, OSError):
                pass
            time.sleep(0.1)
        return False

    def screenshot(self, path, clip=None):
        params = {"format": "png"}
        if clip:
            x, y, w, h = clip
            params["clip"] = {"x": x, "y": y, "width": w, "height": h, "scale": 1}
        r = self.conn.call("Page.captureScreenshot", params, timeout=20)
        with open(path, "wb") as f:
            f.write(base64.b64decode(r["data"]))

