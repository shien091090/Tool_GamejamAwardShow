"""第二屆(舊版寫死)資料遷移為活動檔, 並可重新產生 kit/demo 示範素材。

用法:
  python tools/migrate_v2.py <桌面 GameJamAward 路徑> [活動名=第二屆] [--force]
  python tools/migrate_v2.py --demo        # 重新產生 kit/demo/ach-1..10.png 與 team.png
"""
import functools
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from app import events as ev  # noqa: E402
from app.headless import Headless  # noqa: E402

# 照第二屆 web/index.html 的 ALL(index 0..9)
ALL = [
    ("天籟之聲", "#b6f23c", "mic"), ("太複雜了吧", "#3fd0f0", "squig"), ("動物明星", "#ff4fc8", "rabbit"),
    ("無情工商", "#ffd23f", "ad"), ("這也太硬", "#a07bff", "skull"), ("這裡有人類", "#ff8a3d", "palette"),
    ("That's Party", "#b6f23c", "pad"), ("這也太多了吧", "#ffd23f", "stars"), ("發瘋啦嚴厲譴責", "#ff4fc8", "flame"),
    ("精神時光屋", "#3fd0f0", "cycle"),
]
TOO_MANY = 7  # 「這也太多了吧」: 勾滿 5 項以上自動獲得
ANIMS = ["slot", "cards", "fireworks", "gacha"]
DEMO_COLORS = ["#ff5d73", "#ff8a3d", "#ffd23f", "#b6f23c", "#3fd08a",
               "#3fd0f0", "#4f8bff", "#a07bff", "#ff4fc8", "#c9a27a"]


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class _Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Chrome 關閉時閒置的 keep-alive 連線被重置是正常的, 不印 traceback
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)


class Renderer:
    """以 stdlib http.server 提供 tools/ 目錄, headless Chrome 開 render_cards.html 截圖。

    (app.web 的靜態路徑只開放 console/stage/kit/anims, 不含 tools/, 所以自己起一個。)
    """

    def __enter__(self):
        handler = functools.partial(_Quiet, directory=str(REPO / "tools"))
        self.srv = _Server(("127.0.0.1", 0), handler)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}/render_cards.html"
        try:
            self.h = Headless().__enter__()
        except BaseException:
            self._stop_server()
            raise
        return self

    def _stop_server(self):
        self.srv.shutdown()
        self.srv.server_close()

    def __exit__(self, *exc):
        try:
            self.h.__exit__(None, None, None)
        finally:
            self._stop_server()

    def render(self, path, size=(512, 512), **params):
        h = self.h
        h.open(f"{self.base}?{urlencode(params)}")
        h.conn.call("Emulation.setDeviceMetricsOverride",
                    {"width": 1024, "height": 768, "deviceScaleFactor": 1, "mobile": False})
        h.conn.call("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
        if not h.wait("window.__ready === true || !!window.__error", 15) or h.eval("window.__error || ''"):
            raise RuntimeError(f"render failed: {params} {h.eval('window.__error || \"timeout\"')}")
        h.screenshot(str(path), clip=(0, 0, *size))


def pick_ach(original):
    """原勾選去掉「這也太多了吧」, 剩 ≥5 項再加回去。"""
    picks = [i for i in original if i != TOO_MANY]
    if len(picks) >= 5:
        picks.append(TOO_MANY)
    return picks


def _team_img(src_dir, img):
    if not img:
        return None
    p = Path(img)
    if not p.is_absolute():
        p = Path(src_dir) / p
    return p if p.is_file() else None


def _build(src_dir, settings, root, name) -> dict:
    """在 root 下建立全新的活動 name(root 為暫存區)。"""
    ev.new_event(root, name)
    achs = []
    with tempfile.TemporaryDirectory() as tmp, Renderer() as r:
        for i, (n, color, icon) in enumerate(ALL):
            aid = f"a{i + 1}"
            png = Path(tmp) / f"{aid}.png"
            r.render(png, name=n, color=color, icon=icon)
            achs.append({"id": aid, "name": n,
                         "card": ev.save_asset(root, name, "card", aid, "card.png", png.read_bytes())})
    groups = []
    for gi, g in enumerate(settings.get("groups") or []):
        gid = f"g{gi + 1}"
        img = _team_img(src_dir, g.get("img"))
        rel = ev.save_asset(root, name, "team", gid, img.name, img.read_bytes()) if img else ""
        if g.get("img") and not img:
            print(f"警告: 找不到 {g.get('name')} 的形象圖 {g.get('img')}", file=sys.stderr)
        groups.append({"id": gid, "name": g.get("name", ""), "img": rel, "anim": ANIMS[gi % len(ANIMS)],
                       "ach": [f"a{i + 1}" for i in pick_ach(g.get("ach") or []) if 0 <= i < len(ALL)]})
    data = {"title": settings.get("title", name), "vol": settings.get("vol", 0.8),
            "achievements": achs, "groups": groups}
    return ev.save_event(root, name, data)


def migrate(src_dir, events_root, name="第二屆", force=False) -> dict:
    """遷移成活動 name。先在暫存區建好, 成功才換上; 失敗時既有活動原封不動。

    活動已存在且 force=False → FileExistsError; 名稱不合法 → ValueError(動任何檔案之前)。
    """
    if not ev.valid_name(name):
        raise ValueError(f"invalid event name: {name!r}")
    src_dir, events_root = Path(src_dir), Path(events_root)
    target = events_root / name
    if target.exists() and not force:
        raise FileExistsError(name)
    settings = json.loads((src_dir / "settings.json").read_text(encoding="utf-8"))
    events_root.mkdir(parents=True, exist_ok=True)
    # 暫存區放在 events_root 底下(同一磁碟才能 rename), 名稱以 . 開頭且本身沒有 event.json, 不會被列成活動
    staging = Path(tempfile.mkdtemp(prefix=".migrate-", dir=events_root))
    try:
        data = _build(src_dir, settings, staging, name)
        backup = None
        if target.exists():
            backup = staging / ".old"
            os.replace(target, backup)
        try:
            os.replace(staging / name, target)
        except BaseException:
            if backup is not None:
                os.replace(backup, target)
            raise
        return data
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def render_demo(out_dir=REPO / "kit" / "demo"):
    out_dir = Path(out_dir)
    with Renderer() as r:
        for i, color in enumerate(DEMO_COLORS, 1):
            r.render(out_dir / f"ach-{i}.png", name=f"成就 {i}", color=color, num=str(i))
        r.render(out_dir / "team.png", size=(800, 450), mode="team", name="示範隊伍", color="#ff7a90")


def main(argv):
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():  # 被導向/管線時預設是系統編碼, 中文會變亂碼
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    if "--demo" in flags:
        render_demo()
        print(f"已更新 {REPO / 'kit' / 'demo'}")
        return 0
    if not args or len(args) > 2 or flags - {"--force"}:
        print(__doc__, file=sys.stderr)
        return 2
    src, name = Path(args[0]), (args[1] if len(args) > 1 else "第二屆")
    if not ev.valid_name(name):
        print(f"活動名「{name}」不合法(不可為 . 或 .., 不可含路徑符號, 前後不可有空白)", file=sys.stderr)
        return 2
    root = REPO / "events"
    if not (src / "settings.json").is_file():
        print(f"找不到 {src / 'settings.json'}", file=sys.stderr)
        return 1
    if (root / name).exists() and "--force" not in flags:
        print(f"活動「{name}」已存在於 {root}, 不覆蓋。確定要重建請加 --force。", file=sys.stderr)
        return 1
    data = migrate(src, root, name, force="--force" in flags)
    print(f"已建立 {root / name}")
    for g in data["groups"]:
        print(f"  {g['id']} {g['name']}: {g['anim']}, 成就 {len(g['ach'])} 項 {g['ach']}, 形象圖 {g['img'] or '(無)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
