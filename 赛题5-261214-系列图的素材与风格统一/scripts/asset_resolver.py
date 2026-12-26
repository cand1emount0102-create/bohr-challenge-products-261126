#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""资产解析器：把案例给出的可用素材解析为带真实 ID 与矢量规范的资产库。

与 v3-v5 的差别
--------------
旧版 derive_style.py 只是递归抽色板/字体，并给映射造 asset_01、asset_02 占位 ID；
"指定对象和素材是否用对"在最终图稿上没有可见证据。本脚本直接消费真实素材文件
（JSON 素材清单 / SVG 图标 / 位图素材），产出 asset_library.json：

  assets[asset_id] = {
      "asset_id": <真实键名或文件名，不造占位序号>,
      "asset_path": <真实素材来源>,
      "kind": "vector" | "raster" | "token_only",
      "shape_family": "circle" | "rect" | "path" | ... | None,
      "vector_spec": {"tag": "path", "d": "...", "viewBox": [..]} | None,
      "color_token": "#..." | None,
      "matched_objects": [...]
  }

只依赖标准库；不猜测、不编造素材内容。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import colors_in_value, load_json, parse_svg, style_dict, tag_of  # noqa: E402

VECTOR_TAGS = {"circle", "rect", "path", "line", "polygon", "polyline", "ellipse"}
ASSET_KEYS = ("asset", "assets", "icon", "icons", "symbol", "symbols", "material",
              "materials", "object", "objects", "shape", "shapes", "reference")
ID_KEYS = ("asset_id", "id", "name", "key", "object", "label", "title")
SPEC_KEYS = ("svg", "path", "d", "shape", "shape_family", "viewBox", "viewbox")
FILE_KEYS = ("file", "path", "asset_path", "src", "source", "url")


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")


def _resolve(raw, case_path: str | None) -> str | None:
    """与 svg_utils._resolve 一致的多级根解析，兼容 cwd=/app/work 与 /input 挂载。"""
    if not isinstance(raw, str) or not raw.strip():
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


def asset_sources(case: dict, case_path: str | None) -> list[dict]:
    """收集 case.json 中全部素材来源（不局限于单个 files.assets）。"""
    files = case.get("files") or {}
    raw_list = []
    for key, val in files.items():
        kl = str(key).lower()
        if any(k in kl for k in ("asset", "icon", "symbol", "material", "reference", "style")):
            if isinstance(val, list):
                raw_list.extend(val)
            elif val is not None:
                raw_list.append(val)
    for key in ("assets", "materials", "icons", "symbols"):
        val = case.get(key)
        if isinstance(val, list):
            raw_list.extend(val)
        elif isinstance(val, dict):
            raw_list.append(val)
    out, seen = [], set()
    for item in raw_list:
        p = _resolve(item, case_path) if isinstance(item, str) else None
        key = p or (json.dumps(item, ensure_ascii=False, sort_keys=True) if not isinstance(item, str) else item)
        if key in seen:
            continue
        seen.add(key)
        out.append({"raw": item, "path": p,
                    "inline": None if p else (item if not isinstance(item, str) else None)})
    return out


def _shape_family_of(tag: str, attrib: dict) -> str:
    if tag != "polygon":
        return tag
    pts = re.findall(r"[-+]?\d*\.?\d+", attrib.get("points", ""))
    n = len(pts) // 2
    if n == 3:
        return "triangle"
    if n == 4:
        return "diamond"
    if n == 10:
        return "star"
    if n == 12:
        return "cross"
    return "polygon"


def _vector_from_svg_text(text: str) -> dict | None:
    root = parse_svg(text)
    if root is None:
        return None
    vb = root.attrib.get("viewBox") or ""
    try:
        vb_list = [float(x) for x in vb.replace(",", " ").split()]
    except ValueError:
        vb_list = []
    if len(vb_list) != 4:
        w = float(re.match(r"([\d.]+)", str(root.attrib.get("width", ""))).group(1)) \
            if re.match(r"([\d.]+)", str(root.attrib.get("width", ""))) else 100.0
        h = float(re.match(r"([\d.]+)", str(root.attrib.get("height", ""))).group(1)) \
            if re.match(r"([\d.]+)", str(root.attrib.get("height", ""))) else 100.0
        vb_list = [0.0, 0.0, w, h]
    for elem in root.iter():
        tag = tag_of(elem)
        if tag not in VECTOR_TAGS:
            continue
        d = style_dict(elem)
        cols = colors_in_value(d.get("fill", "")) | colors_in_value(d.get("stroke", ""))
        spec = {"tag": tag, "shape_family": _shape_family_of(tag, elem.attrib),
                "viewBox": vb_list, "attrs": dict(elem.attrib),
                "color_token": sorted(cols)[0] if cols else None}
        if tag == "path" and elem.attrib.get("d"):
            spec["d"] = elem.attrib["d"]
        return spec
    return None


def _vector_from_entry(entry: dict) -> dict | None:
    """从 JSON 素材条目里提取矢量规范：支持内联 svg 片段或 path/shape 字段。"""
    svg_raw = entry.get("svg") or entry.get("svg_path") or entry.get("markup")
    if isinstance(svg_raw, str) and "<svg" in svg_raw.lower():
        return _vector_from_svg_text(svg_raw)
    shape = entry.get("shape_family") or entry.get("shape")
    if isinstance(shape, str):
        return {"tag": shape.lower(), "shape_family": shape.lower(),
                "viewBox": [0.0, 0.0, 100.0, 100.0], "attrs": {}}
    d = entry.get("d") or entry.get("path_data")
    if isinstance(d, str):
        return {"tag": "path", "d": d, "viewBox": [0.0, 0.0, 100.0, 100.0], "attrs": {}}
    return None


def _entry_id(entry: dict, fallback: str) -> str:
    for k in ID_KEYS:
        v = entry.get(k)
        if isinstance(v, (str, int)) and str(v).strip():
            return str(v).strip()
    return fallback


def _collect_entries(obj, depth: int, prefix: str, out: list[dict]) -> None:
    if depth > 6:
        return
    if isinstance(obj, dict):
        # 判定是否为"一个素材条目"：含 ID/文件名与矢量或颜色/形状字段
        has_id = any(k in obj for k in ID_KEYS)
        has_spec = any(k in obj for k in SPEC_KEYS) or any(k in obj for k in FILE_KEYS)
        if has_id and has_spec and not any(k == "palette" for k in obj):
            out.append(dict(obj))
            return
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in ("palette", "color", "colors", "font", "stroke", "structure", "tokens"):
                continue
            if any(w in kl for w in ("asset", "icon", "symbol", "object", "material", "shape")) and isinstance(v, (dict, list)):
                _collect_entries(v, depth + 1, str(k), out)
            elif isinstance(v, (dict, list)):
                _collect_entries(v, depth + 1, prefix, out)
    elif isinstance(obj, list):
        for i, item in enumerate(obj[:60]):
            _collect_entries(item, depth + 1, prefix, out)


def discover(case: dict, case_path: str | None) -> dict:
    sources = asset_sources(case, case_path)
    assets: dict[str, dict] = {}
    palette: dict[str, str] = {}
    font = None
    notes: list[str] = []

    def add_asset(entry: dict, src_raw, src_path):
        aid = _entry_id(entry, os.path.splitext(os.path.basename(str(src_raw)))[0] if isinstance(src_raw, str) else "")
        if not aid:
            return
        if aid in assets:
            return
        vspec = _vector_from_entry(entry)
        file_val = next((entry.get(k) for k in FILE_KEYS if isinstance(entry.get(k), str)), None)
        file_path = _resolve(file_val, case_path) if file_val else None
        if vspec is None and file_path:
            ext = os.path.splitext(file_path)[1].lower()
            if ext == ".svg":
                try:
                    vspec = _vector_from_svg_text(open(file_path, encoding="utf-8", errors="replace").read())
                except OSError:
                    vspec = None
        raw_color = entry.get("color") or entry.get("fill") or entry.get("token")
        cols = colors_in_value(str(raw_color)) if isinstance(raw_color, str) else set()
        color = (vspec or {}).get("color_token") or (sorted(cols)[0] if cols else None)
        kind = "vector" if vspec else ("raster" if (file_path and os.path.splitext(file_path)[1].lower()
                                                   in (".png", ".jpg", ".jpeg", ".webp")) else "token_only")
        assets[str(aid)] = {
            "asset_id": str(aid),
            "asset_path": file_val or (src_raw if isinstance(src_raw, str) else None),
            "asset_path_resolved": file_path or src_path,
            "kind": kind,
            "shape_family": (vspec or {}).get("shape_family") or (vspec or {}).get("tag"),
            "vector_spec": vspec,
            "color_token": color,
            "matched_objects": [str(x) for x in (entry.get("objects") or entry.get("for_object")
                                                 or ([entry["object"]] if entry.get("object") else []))],
            "source": str(src_raw),
        }

    for src in sources:
        p = src["path"]
        if p and os.path.splitext(p)[1].lower() == ".svg":
            try:
                vspec = _vector_from_svg_text(open(p, encoding="utf-8", errors="replace").read())
            except OSError:
                vspec = None
            aid = os.path.splitext(os.path.basename(p))[0]
            assets[aid] = {"asset_id": aid, "asset_path": src["raw"], "asset_path_resolved": p,
                           "kind": "vector" if vspec else "token_only",
                           "shape_family": (vspec or {}).get("tag"),
                           "vector_spec": vspec,
                           "color_token": (vspec or {}).get("color_token"),
                           "matched_objects": [], "source": src["raw"]}
            continue
        if p and os.path.splitext(p)[1].lower() in (".png", ".jpg", ".jpeg", ".webp"):
            aid = os.path.splitext(os.path.basename(p))[0]
            assets[aid] = {"asset_id": aid, "asset_path": src["raw"], "asset_path_resolved": p,
                           "kind": "raster", "shape_family": None, "vector_spec": None,
                           "color_token": None, "matched_objects": [], "source": src["raw"]}
            continue
        obj = src["inline"] if src["inline"] is not None else (load_json(p, None) if p else None)
        if obj is None:
            if isinstance(src["raw"], str):
                notes.append(f"素材路径不可读，不猜测内容：{src['raw']}")
            continue
        if not isinstance(obj, dict):
            notes.append("素材结构不是字典，跳过条目发现")
            continue
        # 递归抽色板/字体
        def walk(o, depth=0):
            nonlocal font
            if depth > 6:
                return
            if isinstance(o, dict):
                for k, v in o.items():
                    kl = _norm(k)
                    if kl in ("palette", "colors", "color", "colour", "colours") and isinstance(v, dict):
                        for nk, nv in v.items():
                            for c in colors_in_value(str(nv)):
                                palette[str(nk)] = c
                    elif kl in ("font", "font_family", "typeface") and isinstance(v, str) and not font:
                        font = v
                    walk(v, depth + 1)
            elif isinstance(o, list):
                for item in o[:40]:
                    walk(item, depth + 1)
        walk(obj)
        entries: list[dict] = []
        _collect_entries(obj, 0, "", entries)
        for e in entries:
            add_asset(e, src["raw"], p)
        if not entries and palette:
            # 只有色板：以真实色板键为资产 ID，不伪造 asset_01
            for k, c in palette.items():
                aid = f"palette.{k}"
                assets.setdefault(aid, {
                    "asset_id": aid, "asset_path": src["raw"], "asset_path_resolved": p,
                    "kind": "token_only", "shape_family": None, "vector_spec": None,
                    "color_token": c, "matched_objects": [], "source": src["raw"]})
    if not assets:
        notes.append("案例未给出可解析的独立素材条目；仅可按 style_config 令牌统一样式，不得虚构素材 ID")
    return {
        "library_version": "1.0",
        "sources": [{"raw": s["raw"], "resolved": s["path"]} for s in sources],
        "palette": palette,
        "font": font,
        "assets": assets,
        "discovery_notes": notes,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True, help="asset_library.json 输出路径")
    a = ap.parse_args()
    case = json.load(open(a.case, encoding="utf-8"))
    lib = discover(case, a.case)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(lib, fh, ensure_ascii=False, indent=2)
    print(f"资产库已写入 {a.out}：{len(lib['assets'])} 个真实资产，色板 {len(lib['palette'])} 项")
    for n in lib["discovery_notes"]:
        print("  提示:", n)


if __name__ == "__main__":
    main()
