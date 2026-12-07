"""Game Jam 頒獎秀進入點: 起伺服器、開投影與控制台視窗、控制台關閉後自動結束。"""
import ctypes
import sys
import threading
import time
from pathlib import Path

from app import browser
from app.web import make_server

ROOT = Path(__file__).resolve().parent
PORT = 8791
BASE = f"http://127.0.0.1:{PORT}"
STARTUP_GRACE = 20  # 秒: 啟動後這段時間內不判斷控制台是否還在
CONSOLE_GONE = 8    # 秒: 控制台超過這麼久沒連線就結束


def on_command(body):
    cmd = body.get("cmd")
    if cmd == "fullscreen":
        return {"ok": True, "msg": browser.toggle_fullscreen()}
    if cmd == "openStage":
        return {"ok": True, "msg": browser.open_stage(f"{BASE}/stage/")}
    return {"ok": False, "error": "unknown command"}


def main():
    no_browser = "--no-browser" in sys.argv
    try:
        srv = make_server(ROOT, PORT, on_command)
    except OSError:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("Game Jam 頒獎控制台", "控制台已經開著了(或連接埠被占用), 請先關掉另一個控制台。")
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    app = srv.app
    started = time.time()
    if not no_browser:
        browser.open_stage(f"{BASE}/stage/")
        browser.open_console(f"{BASE}/console/")
    try:
        while True:
            time.sleep(1)
            if no_browser:
                continue
            if (time.time() - started > STARTUP_GRACE and app.clients("console") == 0
                    and time.time() - app.last_console_seen > CONSOLE_GONE):
                break
    except KeyboardInterrupt:
        pass
    srv.shutdown()
    srv.server_close()


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    main()
