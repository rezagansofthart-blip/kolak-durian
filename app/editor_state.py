"""Validasi dan normalisasi draft Editor Video sebelum preview dan render."""

import math
import re
from uuid import uuid4

from .editor_fonts import font_family

MAX_GAIN = 10.0  # +20 dB
_COLOR = re.compile(r"#[0-9a-fA-F]{6}\Z")
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]")


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _number(value, default, low, high):
    if type(value) not in (int, float) or value < -1e12 or value > 1e12 or not math.isfinite(value):
        value = default
    return max(low, min(float(value), high))


def _color(value, default):
    return value.lower() if isinstance(value, str) and _COLOR.fullmatch(value) else default


def _enabled(value, default=False):
    return value if isinstance(value, bool) else default


def ordered_scenes(scenes, requested):
    """Urutkan ID scene yang stabil dan tambahkan scene yang belum masuk draf."""
    by_order = {scene["order"]: scene for scene in scenes}
    if not isinstance(requested, list):
        return list(by_order.values())
    order = dict.fromkeys(item for item in requested if type(item) is int and item in by_order)
    order.update(dict.fromkeys(item for item in by_order if item not in order))
    return [by_order[item] for item in order]


def _style(value, *, caption=False):
    style = _mapping(value)
    align = style.get("align")
    return {
        "font": font_family(style.get("font")),
        "size": _number(style.get("size"), 52 if caption else 64, 12, 150),
        "color": _color(style.get("color"), "#ffffff"),
        "outline": _color(style.get("outline"), "#141814"),
        "outline_width": _number(style.get("outline_width"), 3, 0, 12),
        "shadow": _number(style.get("shadow"), 1, 0, 12),
        "bg": _color(style.get("bg"), None),
        "x": _number(style.get("x"), 0.5, 0, 1),
        "y": _number(style.get("y"), 0.85 if caption else 0.28, 0, 1),
        "bold": _enabled(style.get("bold"), True),
        "italic": _enabled(style.get("italic")),
        "align": align if align in ("left", "center", "right") else "center",
    }


def _overlays(entries, duration, lengths=None):
    if not isinstance(entries, list):
        return []
    output = []
    ids = set()
    for entry in entries[:4096 if lengths is not None else 256]:
        item = _mapping(entry)
        text = item.get("text")
        if not isinstance(text, str):
            continue
        text = _CONTROL.sub("", text[:2000].replace("\r\n", "\n").replace("\r", "\n")).strip()
        if not text:
            continue
        limit = duration
        if lengths is not None:
            order = item.get("scene_order")
            if type(order) is not int or order not in lengths:
                continue
            limit = lengths[order]
        start = _number(item.get("start"), 0, 0, max(0, limit - 0.01))
        end = _number(item.get("end"), limit, min(limit, start + 0.01), limit)
        item_id = item.get("id")
        if not isinstance(item_id, str) or not _ID.fullmatch(item_id) or item_id in ids:
            item_id = uuid4().hex
        ids.add(item_id)
        row = {"id": item_id, "text": text, "start": start, "end": end}
        if lengths is None:
            row["style"] = _style(item.get("style"))
        else:
            row["scene_order"] = order
        output.append(row)
    return output


def normalize_draft(value, scenes, music_asset):
    draft = _mapping(value)
    lengths = {scene["order"]: scene["duration"] for scene in scenes}
    raw_speeds = _mapping(draft.get("speeds"))
    speeds = {str(order): _number(raw_speeds.get(str(order)), 1, 0.25, 4) for order in lengths}
    duration = sum(length / speeds[str(order)] for order, length in lengths.items())
    music = None
    raw_music = _mapping(draft.get("music"))
    if music_asset and raw_music.get("id") == music_asset["id"]:
        length = music_asset["duration"]
        trim_start = _number(raw_music.get("trim_start"), 0, 0, max(0, length - 0.01))
        trim_end = _number(raw_music.get("trim_end"), length, min(length, trim_start + 0.01), length)
        start = _number(raw_music.get("start"), 0, 0, max(0, duration - 0.01))
        loop = _enabled(raw_music.get("loop"))
        playable = duration - start if loop else min(duration - start, trim_end - trim_start)
        music = {
            "id": music_asset["id"],
            "start": start,
            "trim_start": trim_start,
            "trim_end": trim_end,
            # 0 dB (gain 1) = volume asli; batas −60…+20 dB seperti CapCut (gain 0–10)
            "volume": _number(raw_music.get("volume"), 1, 0, MAX_GAIN),
            "fade_in": _number(raw_music.get("fade_in"), 0, 0, playable),
            "fade_out": _number(raw_music.get("fade_out"), 0, 0, playable),
            "loop": loop,
        }
    enhance = _enabled(draft.get("enhance"))
    resolution = "1080p" if enhance or draft.get("resolution") == "1080p" else "source"
    return {
        "scene_order": [scene["order"] for scene in ordered_scenes(scenes, draft.get("scene_order"))],
        "speeds": speeds,
        "dialogue_volume": _number(draft.get("dialogue_volume"), 1, 0, MAX_GAIN),
        "music": music,
        "captions": _overlays(draft.get("captions"), duration, lengths),
        "captions_enabled": _enabled(draft.get("captions_enabled"), True),
        "caption_style": _style(draft.get("caption_style"), caption=True),
        "texts": _overlays(draft.get("texts"), duration),
        "resolution": resolution,
        "enhance": enhance,
    }
