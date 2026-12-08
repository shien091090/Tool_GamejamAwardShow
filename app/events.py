"""活動檔讀寫與資產管理。

結構: <root>/<活動名>/event.json 與 <root>/<活動名>/assets/。
"""
import json
import os
import shutil
import time
from pathlib import Path

EVENT_FILE = "event.json"
ASSET_DIR = "assets"
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_BAD_CHARS = set('/\\:*?"<>|')


def valid_name(name: str) -> bool:
    if not isinstance(name, str) or not name or len(name) > 60:
        return False
    if name in (".", "..") or name != name.strip():
        return False
    return not any(c in _BAD_CHARS for c in name)


def _dir(root, name) -> Path:
    if not valid_name(name):
        raise ValueError(f"invalid event name: {name!r}")
    return Path(root) / name


def list_events(root) -> list[str]:
    root = Path(root)
    if not root.is_dir():
        return []
    items = [p for p in root.iterdir() if (p / EVENT_FILE).is_file()]
    items.sort(key=lambda p: (p / EVENT_FILE).stat().st_mtime, reverse=True)
    return [p.name for p in items]


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for i in range(10):   # Windows: 別的請求剛好正在讀目標檔時 replace 會被拒, 稍等重試
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 9:
                raise
            time.sleep(0.05)


def new_event(root, name, copy_from=None) -> dict:
    target = _dir(root, name)
    if target.exists():
        raise FileExistsError(name)
    if copy_from is None:
        data = {"title": name, "achievements": [], "groups": [], "vol": 0.8}
        (target / ASSET_DIR).mkdir(parents=True)
    else:
        src = _dir(root, copy_from)
        data = load_event(root, copy_from)
        (target / ASSET_DIR).mkdir(parents=True)
        try:
            if (src / ASSET_DIR).is_dir():
                shutil.copytree(src / ASSET_DIR, target / ASSET_DIR, dirs_exist_ok=True)
            data = normalize(data)
            _write_json(target / EVENT_FILE, data)
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            raise
        return data
    data = normalize(data)
    _write_json(target / EVENT_FILE, data)
    return data


def load_event(root, name) -> dict:
    path = _dir(root, name) / EVENT_FILE
    return json.loads(path.read_text(encoding="utf-8"))


def save_event(root, name, data: dict) -> dict:
    d = _dir(root, name)
    d.mkdir(parents=True, exist_ok=True)
    data = normalize(data)
    _write_json(d / EVENT_FILE, data)
    return data


def _assign_id(items, prefix):
    used = {i["id"] for i in items if isinstance(i.get("id"), str) and i["id"]}
    n = 1
    for i in items:
        if not (isinstance(i.get("id"), str) and i["id"]):
            while f"{prefix}{n}" in used:
                n += 1
            i["id"] = f"{prefix}{n}"
            used.add(i["id"])


def normalize(data) -> dict:
    data = dict(data)
    data.setdefault("title", "")
    data.setdefault("vol", 0.8)
    achs = []
    for a in data.get("achievements") or []:
        achs.append({"id": a.get("id"), "name": a.get("name", ""), "card": a.get("card", "")})
    groups = []
    for g in data.get("groups") or []:
        groups.append({"id": g.get("id"), "name": g.get("name", ""), "img": g.get("img", ""),
                       "anim": g.get("anim", ""), "ach": list(g.get("ach") or [])})
    _assign_id(achs, "a")
    _assign_id(groups, "g")
    valid = {a["id"] for a in achs}
    for g in groups:
        seen = []
        for x in g["ach"]:
            if x in valid and x not in seen:
                seen.append(x)
        g["ach"] = seen
    data["achievements"] = achs
    data["groups"] = groups
    return data


def save_asset(root, name, kind, item_id, filename, data: bytes) -> str:
    if kind not in ("card", "team"):
        raise ValueError(f"invalid kind: {kind!r}")
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise ValueError(f"extension not allowed: {ext!r}")
    if not item_id or any(c in _BAD_CHARS for c in item_id):
        raise ValueError(f"invalid item id: {item_id!r}")
    adir = _dir(root, name) / ASSET_DIR
    adir.mkdir(parents=True, exist_ok=True)
    stamp = format(int(time.time() * 1000) & 0xFFFFFFFF, "08x")
    fname = f"{kind}-{item_id}-{stamp}{ext}"
    (adir / fname).write_bytes(data)
    return f"{ASSET_DIR}/{fname}"
