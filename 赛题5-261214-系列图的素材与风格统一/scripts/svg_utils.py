# -*- coding: utf-8 -*-
"""Q5 共用小工具：SVG 指纹与输入路径解析。

只依赖 Python 标准库。所有函数都对"读不到/解析不了"返回明确标记，
不猜测、不静默补数据 —— 这是 Skill 的诚实性要求。
"""
from __future__ import annotations

import json
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter

HEX_RE = re.compile(r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})\b")
RGB_RE = re.compile(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)", re.I)
NAMED = {
    "red": "#ff0000", "blue": "#0000ff", "green": "#008000", "black": "#000000",
    "white": "#ffffff", "gray": "#808080", "grey": "#808080", "orange": "#ffa500",
    "purple": "#800080", "yellow": "#ffff00", "cyan": "#00ffff", "magenta": "#ff00ff",
}
STYLE_KEYS = ("fill", "stroke", "font-family", "font-size", "stroke-width",
              "font-weight", "opacity", "fill-opacity", "stroke-opacity")
SHAPE_TAGS = {"circle", "rect", "path", "line", "polygon", "polyline", "ellipse", "text", "image", "use"}

# 输出时保留默认命名空间，避免出现 <ns0:svg> 导致下游把可编辑 SVG 误判为无效
ET.register_namespace("", "http://www.w3.org/2000/svg")


def tag_of(elem) -> str:
    return elem.tag.rsplit("}", 1)[-1].lower()


def parse_svg(text: str):
    low = (text or "").lower()
    if not text or ("<svg" not in low and ":svg" not in low):
        return None
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        cleaned = re.sub(r"^\ufeff", "", text).strip()
        try:
            return ET.fromstring(cleaned)
        except ET.ParseError:
            return None


def style_dict(elem) -> dict:
    d = {}
    for part in elem.attrib.get("style", "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            d[k.strip().lower()] = v.strip()
    for k in STYLE_KEYS:
        if k in elem.attrib:
            d.setdefault(k, elem.attrib[k])
    return d


def write_style(elem, d: dict) -> None:
    """把样式属性从散落的 attribute 收到 style 字符串，避免双重来源。"""
    for k in STYLE_KEYS:
        elem.attrib.pop(k, None)
    if d:
        elem.attrib["style"] = ";".join(f"{k}:{v}" for k, v in d.items() if v not in (None, ""))


def colors_in_value(val: str) -> set[str]:
    out = set()
    if not val:
        return out
    v = val.strip().lower()
    if v in ("none", "transparent", "inherit", "currentcolor", ""):
        return out
    for m in HEX_RE.finditer(v):
        h = m.group(1)
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        out.add("#" + h)
    for m in RGB_RE.finditer(v):
        try:
            r, g, b = (int(float(x)) for x in m.groups()[:3])
            out.add(f"#{r:02x}{g:02x}{b:02x}")
        except ValueError:
            pass
    if v in NAMED:
        out.add(NAMED[v])
    return out


def _number(s):
    if s is None:
        return None
    m = re.match(r"([\d.]+)", str(s))
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def fingerprint(svg_text: str) -> dict:
    root = parse_svg(svg_text)
    info = {
        "valid": root is not None, "texts": [], "colors": [], "fonts": [],
        "font_sizes": [], "stroke_widths": [], "shapes": {}, "n_elements": 0,
        "n_text": 0, "n_path": 0, "width": None, "height": None,
        "orientation": "unknown", "tags": [],
    }
    if root is None:
        return info
    w, h = _number(root.attrib.get("width")), _number(root.attrib.get("height"))
    vb = root.attrib.get("viewBox") or ""
    if w is None or h is None:
        parts = vb.replace(",", " ").split()
        if len(parts) == 4:
            try:
                w, h = float(parts[2]), float(parts[3])
            except ValueError:
                pass
    info["width"], info["height"] = w, h
    if w and h:
        info["orientation"] = "landscape" if w > h * 1.02 else ("portrait" if h > w * 1.02 else "square")

    colors, fonts = set(), set()
    shapes = Counter()
    tags = []
    for elem in root.iter():
        info["n_elements"] += 1
        tag = tag_of(elem)
        tags.append(tag)
        if tag in SHAPE_TAGS:
            shapes[tag] += 1
        if tag == "text":
            info["n_text"] += 1
            txt = "".join(elem.itertext()).strip()
            if txt:
                info["texts"].append(re.sub(r"\s+", " ", txt))
        if tag == "path":
            info["n_path"] += 1
        d = style_dict(elem)
        colors |= colors_in_value(d.get("fill", "")) | colors_in_value(d.get("stroke", ""))
        ff = d.get("font-family")
        if ff and ff.lower() not in ("sans-serif", "serif", "monospace"):
            for f in re.split(r"[,\s]+", ff.strip().strip("'\"")):
                if f:
                    fonts.add(f.strip("'\""))
        fs, sw = _number(d.get("font-size")), _number(d.get("stroke-width"))
        if fs is not None:
            info["font_sizes"].append(fs)
        if sw is not None:
            info["stroke_widths"].append(sw)
    info["colors"] = sorted(colors)
    info["fonts"] = sorted(fonts)
    info["shapes"] = dict(sorted(shapes.items()))
    info["tags"] = tags
    return info


def _resolve(raw: str, case_path: str | None) -> str | None:
    """按多级候选根解析 case 里的相对路径，兼容 cwd=/app/work 与 /input 挂载。"""
    if not raw or not isinstance(raw, str):
        return None
    case_dir = os.path.dirname(os.path.abspath(case_path)) if case_path else os.getcwd()
    cands = [raw]
    base = case_dir
    for _ in range(5):
        cands.append(os.path.join(base, raw))
        parent = os.path.dirname(base)
        if parent == base:
            break
        base = parent
    base = os.getcwd()
    for _ in range(3):
        cands.append(os.path.join(base, raw))
        parent = os.path.dirname(base)
        if parent == base:
            break
        base = parent
    env_root = os.environ.get("CASE_ROOT")
    if env_root:
        cands.append(os.path.join(env_root, raw))
    cands += [os.path.join("/input", raw), os.path.join("/input", os.path.basename(raw))]
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def case_paths(case: dict, case_path: str | None) -> dict:
    """从 case.json 的 files 段解析图稿/素材，返回带绝对路径的结构。"""
    files = case.get("files") or {}
    figs_raw = files.get("figures") or files.get("figure") or []
    if isinstance(figs_raw, str):
        figs_raw = [figs_raw]
    figs = []
    for raw in figs_raw:
        p = _resolve(raw if isinstance(raw, str) else str(raw), case_path)
        figs.append({"raw": str(raw), "path": p, "found": bool(p)})
    assets_raw = files.get("assets") or files.get("asset") or files.get("reference_style")
    if isinstance(assets_raw, list):
        assets_raw = assets_raw[0] if assets_raw else None
    ap = _resolve(assets_raw, case_path) if isinstance(assets_raw, str) else None
    return {
        "figures": figs,
        "assets": {"raw": assets_raw, "path": ap, "found": bool(ap)},
        "task_md": _resolve("task.md", case_path),
    }


def load_json(path: str, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default
