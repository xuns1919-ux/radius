"""攒话 — 一句话攒着，下次见面先说（2026-12-03，实例拥有者批准的 v0.3 补充）。

Radius 自己的做法，不是照抄任何现成系统：不做队列系统、不做梦境、
不做思念评分、不做定时推送、不主动推送。就是一句话攒着，下次见面
先看到，说完划掉。

存放在 <data_dir>/pending.json（与 store.json 分开的一份小文件），每条
只有四个字段：id、text、created_at、said。不再加别的字段，不评分、
不打标签、不排优先级。

攒话与感觉本身无关：不参与相似度、不参与影子期、不影响任何 Episode。
radius_get 只顺带一个 pending_count（数字，不展开内容），内容只通过
radius_pending_list 拿。
"""

from __future__ import annotations

import json
import os
import uuid

from schema import utcnow_iso

FILENAME = "pending.json"


def _path(data_dir: str) -> str:
    return os.path.join(data_dir, FILENAME)


def _load(data_dir: str) -> dict:
    path = _path(data_dir)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data.setdefault("pending", [])
        return data
    return {"pending": []}


def _save(data_dir: str, data: dict):
    path = _path(data_dir)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def new_pending_id() -> str:
    return "pd_" + uuid.uuid4().hex[:12]


def add_pending(data_dir: str, text: str) -> dict:
    """攒一句。空文本拒绝。"""
    text = (text or "").strip()
    if not text:
        raise ValueError("radius_pending_add: text is required")
    data = _load(data_dir)
    entry = {"id": new_pending_id(), "text": text,
             "created_at": utcnow_iso(), "said": False}
    data["pending"].append(entry)
    _save(data_dir, data)
    return dict(entry)


def list_pending(data_dir: str) -> list:
    """还没说过的攒话，按攒的时间正序——最先攒的先说。"""
    return [dict(e) for e in _load(data_dir)["pending"] if not e.get("said")]


def pending_count(data_dir: str) -> int:
    return len(list_pending(data_dir))


def mark_said(data_dir: str, pending_id: str) -> dict:
    """把一条标为已说过。已经说过的再标一次也行，不报错。"""
    data = _load(data_dir)
    for entry in data["pending"]:
        if entry["id"] == pending_id:
            entry["said"] = True
            _save(data_dir, data)
            return dict(entry)
    raise ValueError(f"radius_pending_done: unknown pending id {pending_id!r}")
