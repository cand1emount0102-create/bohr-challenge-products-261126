#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把已定稿的 SVG 栅格化为 PNG 预览（不是生图模型输出）。

只画 SVG 中常见的 rect/circle/ellipse/line/polygon/text；不支持的图元跳过并在
元数据里列出，避免"看起来有图但内容缺失"的假预览。
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import parse_svg, style_dict, tag_of  # noqa: E402


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _font(size, family):
    from PIL import ImageFont
    names = [family, "DejaVuSans.ttf", "arial.ttf", "msyh.ttc"]
    for n in names:
        if not n:
            continue
        try:
            return ImageFont.truetype(n, max(8, int(size)))
        except OSError:
            continue
    return ImageFont.load_default()


def rasterize(svg_text: str, dest: str, scale: float = 2.0) -> dict:
    from PIL import Image, ImageDraw
    root = parse_svg(svg_text)
    if root is None:
        return {"ok": False, "error": "SVG 解析失败"}
    vb = root.attrib.get("viewBox", "0 0 420 300").replace(",", " ").split()
    try:
        x0, y0, w, h = (float(v) for v in vb[:4])
    except ValueError:
        x0, y0, w, h = 0.0, 0.0, 420.0, 300.0
    canvas = Image.new("RGB", (int(w * scale), int(h * scale)), "white")
    draw = ImageDraw.Draw(canvas)
    skipped = []

    def xy(v):
        return (v - x0) * scale

    def rgba(style, key, fallback):
        v = style.get(key, fallback)
        if not v or v.lower() in ("none", "transparent"):
            return None
        m = re.match(r"#([0-9a-fA-F]{6})", v)
        if m:
            hx = m.group(1)
            return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
        m = re.match(r"#([0-9a-fA-F]{3})", v)
        if m:
            hx = "".join(c * 2 for c in m.group(1))
            return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))
        return {"black": (0, 0, 0), "white": (255, 255, 255)}.get(v.lower(), (90, 90, 90))

    for elem in root.iter():
        tag = tag_of(elem)
        if tag == "svg":
            continue
        st = style_dict(elem)
        fill = rgba(st, "fill", "#ffffff")
        stroke = rgba(st, "stroke", "none")
        sw = max(1, int(_num(st.get("stroke-width"), 1) * scale))
        a = elem.attrib
        try:
            if tag == "rect":
                box = (xy(_num(a.get("x"))), xy(_num(a.get("y"))),
                       xy(_num(a.get("x")) + _num(a.get("width"))),
                       xy(_num(a.get("y")) + _num(a.get("height"))))
                draw.rectangle(box, fill=fill, outline=stroke, width=sw if stroke else 1)
            elif tag in ("circle", "ellipse"):
                cx, cy = xy(_num(a.get("cx"))), xy(_num(a.get("cy")))
                if tag == "circle":
                    r = _num(a.get("r")) * scale
                    box = (cx - r, cy - r, cx + r, cy + r)
                else:
                    rx, ry = _num(a.get("rx")) * scale, _num(a.get("ry")) * scale
                    box = (cx - rx, cy - ry, cx + rx, cy + ry)
                draw.ellipse(box, fill=fill, outline=stroke, width=sw if stroke else 1)
            elif tag == "line":
                draw.line((xy(_num(a.get("x1"))), xy(_num(a.get("y1"))),
                           xy(_num(a.get("x2"))), xy(_num(a.get("y2")))), fill=stroke or fill, width=sw)
            elif tag in ("polygon", "polyline"):
                pts = [(xy(_num(p.split(",")[0])), xy(_num(p.split(",")[1])))
                       for p in a.get("points", "").split() if "," in p]
                if len(pts) >= 2:
                    if tag == "polygon" and fill:
                        draw.polygon(pts, fill=fill)
                    draw.line(pts + ([pts[0]] if tag == "polygon" else []), fill=stroke or fill, width=sw)
            elif tag == "text":
                txt = "".join(elem.itertext()).strip()
                if txt:
                    draw.text((xy(_num(a.get("x"))), xy(_num(a.get("y"))) - _num(st.get("font-size"), 14) * scale),
                              txt, font=_font(_num(st.get("font-size"), 14) * scale, st.get("font-family")),
                              fill=fill or (31, 41, 51))
            elif tag in ("path", "use", "image"):
                skipped.append(tag)
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{tag}:{type(e).__name__}")
    os.makedirs(os.path.dirname(os.path.abspath(dest)) or ".", exist_ok=True)
    canvas.save(dest, format="PNG")
    return {"ok": True, "path": dest, "size": canvas.size, "skipped_elements": skipped}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--dpi", type=int, default=150, help="仅写入元数据；栅格尺寸由 scale 决定")
    a = ap.parse_args()
    dest_dir = os.path.join(a.out, "previews")
    os.makedirs(dest_dir, exist_ok=True)
    files = sorted(glob.glob(os.path.join(a.out, "**", "*.svg"), recursive=True))
    meta = {"tool": "scripts/make_preview.py (local PIL rasterizer, NOT an image-generation model)",
            "dpi_label": a.dpi, "scale": a.scale, "items": []}
    for src in files:
        text = open(src, encoding="utf-8", errors="replace").read()
        name = os.path.splitext(os.path.basename(src))[0] + ".png"
        rec = rasterize(text, os.path.join(dest_dir, name), a.scale)
        rec["source_svg"] = os.path.relpath(src, a.out).replace("\\", "/")
        meta["items"].append(rec)
    with open(os.path.join(dest_dir, "preview_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"预览已生成 {len(meta['items'])} 张：{dest_dir}")
    for r in meta["items"]:
        if r.get("skipped_elements"):
            print("  跳过图元:", r["source_svg"], sorted(set(r["skipped_elements"])))


if __name__ == "__main__":
    main()
