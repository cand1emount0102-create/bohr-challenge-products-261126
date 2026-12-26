#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""对象级素材落地：按 asset_mapping 把真实素材形状/画法 1:1 落到目标图元上。

为什么 1:1 替换
--------------
"统一对象画法/图标"要求真正改变对象形状，而不只是改颜色；同时"科学内容零改动"
要求文本、节点数、连接关系、画布方向不变。本脚本对每个指定对象做**一个输入图元
→ 一个输出图元**的原位替换：元素总数与文本内容严格不变，形状族/颜色/线宽来自
资产库与样式令牌，替换关系逐条写进 placement_report，可核对、可解释、可回退。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import (parse_svg, style_dict, tag_of, write_style)  # noqa: E402

SHAPE_WORDS = {
    "circle": "circle", "round": "circle", "dot": "circle",
    "rect": "rect", "square": "rect", "box": "rect", "bar": "rect",
    "triangle": "triangle", "tri": "triangle", "diamond": "diamond",
    "star": "star", "cross": "cross", "arrow": "arrow", "line": "line",
    "polygon": "polygon", "path": "path", "ellipse": "ellipse",
}
LABEL_WORDS = ("label", "text", "title", "caption", "legend", "annotation", "heading")


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")


def _num(v, default=None):
    if v is None:
        return default
    try:
        return float(re.match(r"\s*([-+]?[\d.]+)", str(v)).group(1))
    except (ValueError, AttributeError):
        return default


def bbox_of(elem) -> tuple[float, float, float, float] | None:
    """提取图元 bbox=(x, y, w, h)，用于原位 1:1 替换。"""
    tag = tag_of(elem)
    a = elem.attrib
    if tag == "circle":
        cx, cy, r = _num(a.get("cx"), 0), _num(a.get("cy"), 0), _num(a.get("r"), 20)
        return cx - r, cy - r, 2 * r, 2 * r
    if tag == "ellipse":
        cx, cy = _num(a.get("cx"), 0), _num(a.get("cy"), 0)
        rx, ry = _num(a.get("rx"), 20), _num(a.get("ry"), 20)
        return cx - rx, cy - ry, 2 * rx, 2 * ry
    if tag == "rect":
        x, y = _num(a.get("x"), 0), _num(a.get("y"), 0)
        w, h = _num(a.get("width"), 40), _num(a.get("height"), 40)
        return x, y, w, h
    if tag == "line":
        x1, y1 = _num(a.get("x1"), 0), _num(a.get("y1"), 0)
        x2, y2 = _num(a.get("x2"), 40), _num(a.get("y2"), 40)
        return min(x1, x2), min(y1, y2), max(abs(x2 - x1), 8), max(abs(y2 - y1), 8)
    if tag in ("polygon", "polyline"):
        nums = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+", a.get("points", ""))]
        xs, ys = nums[0::2], nums[1::2]
        if xs and ys:
            return min(xs), min(ys), max(max(xs) - min(xs), 8), max(max(ys) - min(ys), 8)
    if tag == "path":
        nums = [float(x) for x in re.findall(r"[-+]?\d*\.?\d+", a.get("d", ""))]
        xs, ys = nums[0::2], nums[1::2]
        if len(xs) >= 2 and len(ys) >= 2:
            return min(xs), min(ys), max(max(xs) - min(xs), 8), max(max(ys) - min(ys), 8)
    if tag == "text":
        x, y = _num(a.get("x"), 0), _num(a.get("y"), 0)
        fs = _num(style_dict(elem).get("font-size"), 14)
        return x, y - fs, max(fs * 4, 20), fs * 1.2
    return None


def _shape_from_token(shape: str, x: float, y: float, w: float, h: float, token: str,
                      thin: float) -> ET.Element | None:
    """按形状族在 bbox 内生成单个可编辑矢量图元（只使用令牌色）。"""
    st = f"fill:{token};stroke:none;stroke-width:{thin}"
    cx, cy = x + w / 2, y + h / 2
    if shape == "circle":
        e = ET.Element("circle", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}",
                                  "r": f"{min(w, h) / 2:.2f}", "style": st})
        return e
    if shape == "rect":
        e = ET.Element("rect", {"x": f"{x:.2f}", "y": f"{y:.2f}",
                                "width": f"{w:.2f}", "height": f"{h:.2f}", "style": st})
        return e
    if shape == "ellipse":
        e = ET.Element("ellipse", {"cx": f"{cx:.2f}", "cy": f"{cy:.2f}",
                                   "rx": f"{w / 2:.2f}", "ry": f"{h / 2:.2f}", "style": st})
        return e
    if shape == "triangle":
        pts = f"{cx:.2f},{y:.2f} {x + w:.2f},{y + h:.2f} {x:.2f},{y + h:.2f}"
        return ET.Element("polygon", {"points": pts, "style": st})
    if shape == "diamond":
        pts = f"{cx:.2f},{y:.2f} {x + w:.2f},{cy:.2f} {cx:.2f},{y + h:.2f} {x:.2f},{cy:.2f}"
        return ET.Element("polygon", {"points": pts, "style": st})
    if shape == "star":
        pts = []
        for i in range(10):
            ang = -3.14159265 / 2 + i * 3.14159265 / 5
            rr = 0.5 if i % 2 else 1.0
            pts.append(f"{cx + (w / 2) * rr * math.cos(ang):.2f},"
                       f"{cy + (h / 2) * rr * math.sin(ang):.2f}")
        return ET.Element("polygon", {"points": " ".join(pts), "style": st})
    if shape == "cross":
        t = min(w, h) * 0.28
        pts = (f"{cx - t:.2f},{y:.2f} {cx + t:.2f},{y:.2f} {cx + t:.2f},{cy - t:.2f} "
               f"{x + w:.2f},{cy - t:.2f} {x + w:.2f},{cy + t:.2f} {cx + t:.2f},{cy + t:.2f} "
               f"{cx + t:.2f},{y + h:.2f} {cx - t:.2f},{y + h:.2f} {cx - t:.2f},{cy + t:.2f} "
               f"{x:.2f},{cy + t:.2f} {x:.2f},{cy - t:.2f} {cx - t:.2f},{cy - t:.2f}")
        return ET.Element("polygon", {"points": pts, "style": st})
    if shape == "line":
        return ET.Element("line", {"x1": f"{x:.2f}", "y1": f"{cy:.2f}",
                                   "x2": f"{x + w:.2f}", "y2": f"{cy:.2f}",
                                   "style": f"fill:none;stroke:{token};stroke-width:{thin}"})
    return None


def _shape_from_spec(vspec: dict, x: float, y: float, w: float, h: float,
                     token: str, thin: float) -> ET.Element | None:
    """把资产库中的矢量规范按 bbox 落到目标位置；复杂 path 用 viewBox 归一化变换。"""
    d = vspec.get("d")
    vb = vspec.get("viewBox") or [0, 0, 100, 100]
    if isinstance(d, str) and d.strip() and len(vb) == 4 and vb[2] > 0 and vb[3] > 0:
        sx, sy = w / vb[2], h / vb[3]
        tx, ty = x - vb[0] * sx, y - vb[1] * sy
        return ET.Element("path", {"d": d,
                                   "transform": f"translate({tx:.2f},{ty:.2f}) scale({sx:.4f},{sy:.4f})",
                                   "style": f"fill:{token};stroke:none;stroke-width:{thin}"})
    shape = vspec.get("shape_family") or vspec.get("tag")
    return _shape_from_token(str(shape or "").lower(), x, y, w, h, token, thin)


def _resolve_asset(obj: str, entry: dict, lib: dict, cfg: dict) -> dict | None:
    assets = lib.get("assets") or {}
    aid = entry.get("asset_id")
    if isinstance(aid, str) and aid in assets:
        return assets[aid]
    # 映射里是无效占位 ID 时，按对象名在真实资产库中查找，绝不沿用伪 ID
    n_obj = _norm(obj)
    for a in assets.values():
        if _norm(a.get("asset_id")) == n_obj or n_obj in _norm(a.get("asset_id")):
            return a
    for a in assets.values():
        if n_obj and n_obj in [_norm(x) for x in (a.get("matched_objects") or [])]:
            return a
    for a in assets.values():
        na = _norm(a.get("asset_id"))
        if na and (na in n_obj or n_obj in na):
            return a
    for a in assets.values():
        if a.get("shape_family") and _norm(a.get("shape_family")) in n_obj:
            return a
    return None


def _canvas_area(root) -> float:
    w = _num(root.attrib.get("width"), 100.0) or 100.0
    h = _num(root.attrib.get("height"), 100.0) or 100.0
    return abs(w * h)


def _is_backdrop(elem, root) -> bool:
    """排除背景大色块与无填充外框，避免把画布/边框当成语义对象。"""
    bb = bbox_of(elem)
    if not bb:
        return False
    area = abs(bb[2] * bb[3])
    if area > _canvas_area(root) * 0.55:
        return True
    d = style_dict(elem)
    if d.get("fill") in ("none", "transparent") and area > _canvas_area(root) * 0.35:
        return True
    return False


def _candidates(all_elems, root, tag: str, used: set[int]) -> list:
    return [e for e in all_elems if id(e) not in used and tag_of(e) == tag
            and not _is_backdrop(e, root)]


def _find_element(root, obj: str, locator: str, used: set[int]) -> ET.Element | None:
    all_elems = [e for e in root.iter() if tag_of(e) != "svg"]
    # 1) 显式 shape:<tag>[<index>]（索引按非背景候选计算；兼容旧全局索引）
    m = re.search(r"shape:([a-z]+)(?:\[(\d+)\])?", str(locator or ""), re.I)
    if m:
        tag, idx = m.group(1).lower(), int(m.group(2) or 0)
        cands = _candidates(all_elems, root, tag, used)
        if idx < len(cands):
            return cands[idx]
        raw = [e for e in all_elems if tag_of(e) == tag]
        if idx < len(raw):
            return raw[idx]
    # 2) 显式 id:<val>
    m = re.search(r"id:([^\s#]+)", str(locator or ""), re.I)
    if m:
        want = m.group(1)
        for e in all_elems:
            if e.attrib.get("id") == want or e.attrib.get("data-object") == want:
                return e
    # 3) 显式 text:<substr>
    m = re.search(r"text:(.+)", str(locator or ""), re.I)
    if m:
        want = m.group(1).strip().lower()
        for e in all_elems:
            if tag_of(e) == "text" and want in "".join(e.itertext()).strip().lower():
                return e
    # 4) 按对象 id / 文本 / 形状词 / 文本角色启发式定位
    n_obj = _norm(obj)
    for e in all_elems:
        if id(e) in used:
            continue
        if n_obj and (n_obj == _norm(e.attrib.get("id")) or n_obj == _norm(e.attrib.get("data-object"))):
            return e
    for e in all_elems:
        if id(e) in used or tag_of(e) != "text":
            continue
        if n_obj and n_obj in _norm("".join(e.itertext())):
            return e
    if any(re.search(rf"(?<![a-z]){w}(?![a-z])", n_obj) for w in LABEL_WORDS):
        cands = _candidates(all_elems, root, "text", used)
        if cands:
            return cands[0]
    for word, shape in SHAPE_WORDS.items():
        if re.search(rf"(?<![a-z]){word}(?![a-z])", n_obj):
            cands = _candidates(all_elems, root, shape, used)
            if cands:
                return cands[0]
            if shape == "triangle":
                cands = _candidates(all_elems, root, "polygon", used)
                if cands:
                    return cands[0]
    return None


def place_assets(svg_text: str, cfg: dict, mapping: dict, lib: dict,
                 figure_raw: str = "<figure>") -> tuple[str, list[dict]]:
    root = parse_svg(svg_text)
    if root is None:
        return svg_text, []
    tokens = cfg.get("tokens") or {}
    palette = tokens.get("palette") or tokens.get("color") or {}
    allowed = {str(v).lower() for v in palette.values() if isinstance(v, str)}
    struct = tokens.get("structure") or {}
    allowed |= {str(v).lower() for v in struct.values() if isinstance(v, str)}
    stroke = tokens.get("stroke") or {}
    thin = float(stroke.get("width", 1.2))
    style_by_obj = cfg.get("object_style") or {}
    raw_entries = mapping.get("asset_mapping") or {}
    if not isinstance(raw_entries, dict):
        return svg_text, []

    parent_map = {c: p for p in root.iter() for c in p}
    used: set[int] = set()
    placements: list[dict] = []

    for obj, entry in raw_entries.items():
        if not isinstance(entry, dict):
            continue
        targets = entry.get("target_figures") or []
        if targets and figure_raw not in targets and os.path.basename(figure_raw) not in [
                os.path.basename(str(t)) for t in targets]:
            continue
        asset = _resolve_asset(str(obj), entry, lib, cfg)
        obj_style = style_by_obj.get(str(obj)) or {}
        token = str(obj_style.get("token") or "").lower()
        if token not in allowed:
            token = (asset or {}).get("color_token") or ""
        if token not in allowed:
            token = next(iter(allowed), None)
        locators = entry.get("locators") or {}
        fig_name = os.path.basename(figure_raw)
        locator = locators.get(fig_name) or locators.get(figure_raw) or entry.get("locator", "")
        elem = _find_element(root, str(obj), locator, used)
        if elem is None:
            placements.append({"figure": figure_raw, "object": str(obj),
                               "placement_mode": "unlocated",
                               "asset_id": (asset or {}).get("asset_id"),
                               "locator": locator,
                               "reason": "未能在该图定位对象图元，保持原样"})
            continue
        used.add(id(elem))
        tag = tag_of(elem)
        before_style = style_dict(elem)
        base = {"figure": figure_raw, "object": str(obj),
                "asset_id": (asset or {}).get("asset_id"),
                "asset_path": (asset or {}).get("asset_path"),
                "locator": locator,
                "before_tag": tag,
                "token": token,
                "shape_family": (asset or {}).get("shape_family")}

        if tag == "text":
            # 文本对象绝不替换：只统一字体/墨色，内容逐字保留
            d = dict(before_style)
            d["font-family"] = (tokens.get("font") or {}).get("family", d.get("font-family", "Arial"))
            d["fill"] = struct.get("ink", "#1f2933")
            write_style(elem, d)
            placements.append(dict(base, after_tag="text", placement_mode="text_style"))
            continue

        vspec = (asset or {}).get("vector_spec")
        bbox = bbox_of(elem)
        new_elem = None
        if vspec and bbox:
            new_elem = _shape_from_spec(vspec, *bbox, token or "#1f2933", thin)
        elif not vspec and bbox and (asset or {}).get("shape_family"):
            new_elem = _shape_from_token(str(asset["shape_family"]).lower(), *bbox,
                                         token or "#1f2933", thin)
        if new_elem is not None:
            parent = parent_map.get(elem)
            if parent is not None:
                idx = list(parent).index(elem)
                parent.remove(elem)
                parent.insert(idx, new_elem)
                used.add(id(new_elem))
                placements.append(dict(base, after_tag=tag_of(new_elem),
                                       placement_mode="asset_vector_placed",
                                       bbox=[round(v, 2) for v in bbox]))
                continue
        # 资产无矢量规范：只按令牌统一现有图元样式，不虚构形状
        d = dict(before_style)
        if token:
            if d.get("fill") not in (None, "none", "transparent"):
                d["fill"] = token
            if d.get("stroke") not in (None, "none", "transparent"):
                d["stroke"] = token
        write_style(elem, d)
        placements.append(dict(base, after_tag=tag, placement_mode="style_only",
                               reason="资产无矢量规范，按令牌统一现有图元"))

    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
    return xml, placements


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--svg", required=True)
    ap.add_argument("--style", required=True)
    ap.add_argument("--mapping", required=True)
    ap.add_argument("--library", required=True)
    ap.add_argument("--figure", default="<figure>")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", required=True)
    a = ap.parse_args()
    cfg = load_json(a.style, {})
    mapping = load_json(a.mapping, {})
    lib = load_json(a.library, {})
    text = open(a.svg, encoding="utf-8", errors="replace").read()
    xml, placements = place_assets(text, cfg, mapping, lib, a.figure)
    with open(a.out, "w", encoding="utf-8") as fh:
        fh.write(xml)
    with open(a.report, "w", encoding="utf-8") as fh:
        json.dump(placements, fh, ensure_ascii=False, indent=2)
    print(f"素材落地：{sum(1 for p in placements if p.get('placement_mode') == 'asset_vector_placed')}/{len(placements)} 个对象完成矢量替换")


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


if __name__ == "__main__":
    main()
