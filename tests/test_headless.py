import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 子程序開一個 headless Chrome 後不呼叫 __exit__ 就直接結束, 模擬測試中途被中斷
CHILD = (
    "import os, sys; sys.path.insert(0, sys.argv[1]);"
    "from app.headless import Headless;"
    "h = Headless().__enter__();"
    "print(h.proc.pid, ' '.join(h.proc.args), flush=True);"
    "os._exit(1)"
)


def _alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


class HeadlessCleanupTest(unittest.TestCase):
    def test_chrome_dies_when_owner_process_exits_abruptly(self):
        r = subprocess.run([sys.executable, "-c", CHILD, str(ROOT)], capture_output=True, text=True, timeout=60)
        pid, args = r.stdout.strip().split(" ", 1)
        try:
            deadline = time.time() + 10
            while _alive(pid) and time.time() < deadline:
                time.sleep(0.2)
            self.assertFalse(_alive(pid), "主程序異常結束後 headless Chrome 還活著")
        finally:
            subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True)

    def test_headless_chrome_is_muted(self):
        from app.headless import Headless
        with Headless() as h:
            self.assertIn("--mute-audio", h.proc.args)


if __name__ == "__main__":
    unittest.main()
