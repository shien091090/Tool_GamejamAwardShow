"""動畫外掛掃描: <anims_dir>/<id>/anim.json + index.html。"""
import json
from pathlib import Path


def list_anims(anims_dir) -> list[dict]:
    anims_dir = Path(anims_dir)
    if not anims_dir.is_dir():
        return []
    out = []
    for d in sorted((p for p in anims_dir.iterdir() if p.is_dir()), key=lambda p: p.name):
        if not (d / "index.html").is_file():
            continue
        try:
            meta = json.loads((d / "anim.json").read_text(encoding="utf-8"))
            if not isinstance(meta, dict):
                continue
        except (OSError, ValueError):
            continue
        max_ach = meta.get("maxAch", 10)
        out.append({"id": d.name, "name": str(meta.get("name") or d.name),
                    "maxAch": max_ach if isinstance(max_ach, int) else 10})
    return out
