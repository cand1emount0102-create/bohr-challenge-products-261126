#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按样式令牌重绘系列图：复用输入 SVG 的几何与文本，只替换视觉属性。

为什么这样设计
--------------
平台会调用生图模型，但生图模型无法保证"逐字保留标签、节点数不变、文字可编辑"。
因此本脚本产出**权威可编辑 SVG**：原图所有元素原样保留，只把颜色/字体/线宽
统一写成令牌值。生图结果可作为视觉参考或预览，不覆盖权威图稿。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import (case_paths, colors_in_value, fingerprint, load_json,  # noqa: E402
                       parse_svg, style_dict, tag_of, write_style)


def luminance(h: str) -> float:
    h = h.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def is_neutral(h: str) -> bool:
    h = h.lstrip("#")
    vals = [int(h[i:i + 2], 16) for i in (0, 2, 4)]
    return max(vals) - min(vals) <= 18


def _object_locator_colors(mapping: dict | None, figure_name: str | None) -> dict[str, tuple[str, str]]:
    """把 asset_mapping 的真实定位器展开为 {locator: (object, color)}。

    只采纳 `#shape:` / `#text:` 形式的真实定位器；假定位器与无颜色条目一律忽略。
    """
    raw = (mapping or {}).get("asset_mapping") or {}
    items = raw.items() if isinstance(raw, dict) else [
        (e.get("object"), e) for e in raw if isinstance(e, dict)]
    out: dict[str, tuple[str, str]] = {}
    for obj, e in items:
        if not isinstance(e, dict):
            continue
        color = e.get("color") or e.get("token_color")
        if not isinstance(color, str) or not color.strip():
            continue
        locs = []
        L = e.get("locators")
        if isinstance(L, dict):
            for k, v in L.items():
                if k == figure_name or os.path.basename(str(k)) == figure_name:
                    locs.extend(v if isinstance(v, list) else [v])
        elif isinstance(L, list):
            locs.extend(L)
        single = e.get("locator")
        if isinstance(single, str):
            locs.append(single)
        for loc in locs:
            s = str(loc)
            if "#shape:" in s or "#text:" in s:
                out["#" + s.split("#", 1)[1]] = (str(obj), color.strip().lower())
    return out


def _stable_token(color: str, semantic: list[str]) -> str:
    """按原色字符串哈希稳定映射到令牌，避免跨图扫描顺序不同导致同色漂移。"""
    h = int(hashlib.sha256(color.encode("utf-8")).hexdigest(), 16)
    return semantic[h % len(semantic)]


def restyle_svg(text: str, cfg: dict, mapping: dict | None = None,
                figure_name: str | None = None) -> tuple[str | None, dict]:
    root = parse_svg(text)
    if root is None:
        return None, {"error": "SVG 解析失败"}
    tokens = cfg.get("tokens") or {}
    palette = tokens.get("palette") or tokens.get("color") or {}
    semantic = []
    for v in palette.values():
        if isinstance(v, str) and v.lower() not in semantic:
            semantic.append(v.lower())
    if not semantic:
        semantic = ["#4c78a8", "#f58518"]
    struct = tokens.get("structure") or {}
    bg = struct.get("background", "#ffffff")
    ink = struct.get("ink", "#1f2933")
    frame = struct.get("frame", "#6b7280")
    font = (tokens.get("font") or {}).get("family", "Arial")
    body = float((tokens.get("font") or {}).get("body_size", 14))
    title = float((tokens.get("font") or {}).get("title_size", 18))
    weight = (tokens.get("font") or {}).get("weight", "normal")
    stroke = tokens.get("stroke") or {}
    thin = float(stroke.get("width", 1.2))
    thick = float(stroke.get("emphasis_width", 2.0))

    elements = [e for e in root.iter() if tag_of(e) != "svg"]
    # 字号按原图等级映射到两档令牌，保证跨图字号集合一致又不破坏层级
    old_sizes = sorted({float(m.group(1)) for e in elements
                        for m in [re.match(r"([\d.]+)", str(style_dict(e).get("font-size", "")))] if m})
    size_map = {s: (body if i < len(old_sizes) - 1 else title) for i, s in enumerate(old_sizes)}

    loc_colors = _object_locator_colors(mapping, figure_name)
    counts: dict[str, int] = {}
    anchored: dict[str, dict[str, str]] = {}
    notes = []
    for elem in elements:
        tag = tag_of(elem)
        idx = counts.get(tag, 0)
        counts[tag] = idx + 1
        txt = re.sub(r"\s+", " ", "".join(elem.itertext())).strip() if tag == "text" else ""
        loc = f"#text:{txt}" if tag == "text" and txt else f"#shape:{tag}:{idx}"
        obj_color = loc_colors.get(loc)
        if obj_color:
            # 记录实际写入 SVG 的颜色（text 元素按 ink 着色以保证可读性）
            anchored.setdefault(obj_color[0], {})[loc] = obj_color[1] if tag != "text" else ink
        d = style_dict(elem)
        for key in ("fill", "stroke"):
            raw = d.get(key)
            if not raw or raw.lower() in ("none", "transparent"):
                continue
            cols = sorted(colors_in_value(raw))
            if not cols:
                continue
            c = cols[0]
            if obj_color and tag != "text":
                chosen = obj_color[1]
            elif is_neutral(c):
                chosen = bg if luminance(c) > 235 else (ink if luminance(c) < 90 else frame)
            elif key == "stroke":
                chosen = c if c in semantic else frame
            else:
                chosen = c if c in semantic else _stable_token(c, semantic)
            d[key] = chosen
            if len(cols) > 1:
                notes.append(f"{tag} 的 {key} 含多色，按首色 {chosen} 归一")
        if tag == "text":
            d["fill"] = ink
            d["font-family"] = font
            d["font-weight"] = weight
            m = re.match(r"([\d.]+)", str(d.get("font-size", "")))
            if m:
                d["font-size"] = str(size_map.get(float(m.group(1)), body)).rstrip("0").rstrip(".")
            else:
                d["font-size"] = str(body).rstrip("0").rstrip(".")
        elif d.get("font-family"):
            d["font-family"] = font
        if d.get("stroke") not in (None, "none") and tag in ("rect", "circle", "ellipse", "line",
                                                             "path", "polygon", "polyline"):
            old = d.get("stroke-width")
            try:
                w = float(re.match(r"([\d.]+)", str(old)).group(1)) if old else thin
            except (ValueError, AttributeError):
                w = thin
            d["stroke-width"] = str(thick if w > 2.0 else thin).rstrip("0").rstrip(".")
        write_style(elem, d)
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
    return xml, {"palette_used": semantic, "notes": notes,
                 "anchored_objects": {k: v for k, v in anchored.items()}}


def same_content(before: dict, after: dict) -> list[str]:
    problems = []
    if before.get("texts") != after.get("texts"):
        problems.append("文本清单改变")
    if before.get("shapes") != after.get("shapes"):
        problems.append(f"图元计数改变 {before.get('shapes')} → {after.get('shapes')}")
    if before.get("n_elements") != after.get("n_elements"):
        problems.append(f"元素总数改变 {before.get('n_elements')} → {after.get('n_elements')}")
    if before.get("orientation") != after.get("orientation"):
        problems.append(f"画布方向改变 {before.get('orientation')} → {after.get('orientation')}")
    if not after.get("valid") or after.get("n_text", 0) == 0:
        problems.append("输出 SVG 无有效文字层")
    return problems


def mapping_entries(mapping: dict) -> list[dict]:
    """兼容对象键控字典与列表两种形态；本 Skill 输出对象键控字典。"""
    raw = mapping.get("asset_mapping") or []
    if isinstance(raw, dict):
        out = []
        for k, v in raw.items():
            if isinstance(v, dict):
                out.append(dict(v, object=k))
            else:
                out.append({"object": k})
        return out
    return [e for e in raw if isinstance(e, dict)]


def copy_provenance(out_dir: str, script_dir: str, style_path: str, mapping_path: str) -> None:
    dest = os.path.join(out_dir, "provenance")
    os.makedirs(dest, exist_ok=True)
    skill_root = os.path.dirname(script_dir)
    for name in ("build_series.py", "derive_style.py", "inventory_figures.py",
                 "style_guard.py", "svg_utils.py", "make_preview.py",
                 "contract_adapter.py", "asset_resolver.py"):
        src = os.path.join(script_dir, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, name))
    # 运行包内保留使用说明与失败处置：评审/下一张图可只凭 /app/output 复跑
    for src_name, dest_name in (("SKILL.md", "SKILL.md"),
                                ("USAGE.md", "USAGE.md"),
                                ("references/workflow.md", "workflow.md"),
                                ("references/config_schema.md", "config_schema.md"),
                                ("references/failure_modes.md", "failure_modes.md"),
                                ("references/feedback_adaptation.md", "feedback_adaptation.md")):
        src = os.path.join(skill_root, src_name.replace("/", os.sep))
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, dest_name))
    for src in (style_path, mapping_path):
        if src and os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, os.path.basename(src)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--style", required=True, help="style_config.json")
    ap.add_argument("--mapping", required=True, help="asset_mapping.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    a = ap.parse_args()

    case = json.load(open(a.case, encoding="utf-8"))
    cfg = load_json(a.style, {}) or {}
    mapping = load_json(a.mapping, {}) or {}
    if not cfg.get("tokens"):
        raise SystemExit("样式配置缺 tokens，请先运行 derive_style.py")
    cp = case_paths(case, a.case)
    fig_dir = os.path.join(a.out, "figures")
    os.makedirs(fig_dir, exist_ok=True)
    audit_dir = os.path.join(a.out, "audit")
    os.makedirs(audit_dir, exist_ok=True)

    results = []
    object_colors = {}
    for f in cp["figures"]:
        if not f["found"]:
            results.append({"source": f["raw"], "ok": False, "problems": ["输入图稿未找到"]})
            continue
        try:
            text = open(f["path"], encoding="utf-8", errors="replace").read()
        except OSError as e:
            results.append({"source": f["raw"], "ok": False, "problems": [f"读取失败: {e}"]})
            continue
        before = fingerprint(text)
        fig_name = os.path.basename(f["path"])
        out_xml, meta = restyle_svg(text, cfg, mapping, fig_name)
        if out_xml is None:
            results.append({"source": f["raw"], "ok": False, "problems": [meta.get("error", "重绘失败")]})
            continue
        after = fingerprint(out_xml)
        problems = same_content(before, after)
        if problems:
            results.append({"source": f["raw"], "ok": False, "problems": problems})
            continue
        dest = os.path.join(fig_dir, fig_name)
        with open(dest, "w", encoding="utf-8") as fh:
            fh.write(out_xml)
        anchored = meta.get("anchored_objects") or {}
        for obj, locs in anchored.items():
            object_colors.setdefault(obj, {})[fig_name] = sorted(set(locs.values()))
        results.append({"source": f["raw"], "output": os.path.relpath(dest, a.out).replace("\\", "/"),
                        "ok": True, "before": before, "after": after,
                        "anchored_objects": anchored, "notes": meta.get("notes", [])})

    after_inv = {"source": "build_series", "figures": [
        {"path": r.get("source"), **r.get("after", fingerprint(""))} for r in results if r.get("ok")]}
    with open(os.path.join(a.work, "inventory_after.json"), "w", encoding="utf-8") as fh:
        json.dump(after_inv, fh, ensure_ascii=False, indent=2)
    with open(os.path.join(audit_dir, "object_color_report.json"), "w", encoding="utf-8") as fh:
        json.dump({"source": "scripts/build_series.py (object-anchored coloring)",
                   "object_colors": object_colors}, fh, ensure_ascii=False, indent=2)

    report = {
        "style_config_version": cfg.get("config_version"),
        "mapping_version": mapping.get("mapping_version"),
        "mapping_unreviewed": [e.get("object") for e in mapping_entries(mapping)
                               if e.get("status") != "reviewed"],
        "figures": results,
        "generated_by": "scripts/build_series.py (object-anchored vector restyle)",
        "image_model": "see work/generation_record.json; vector path does not require an image model",
    }
    with open(os.path.join(audit_dir, "build_report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    copy_provenance(a.out, os.path.dirname(os.path.abspath(__file__)), a.style, a.mapping)

    ok = sum(1 for r in results if r["ok"])
    print(f"重绘完成：{ok}/{len(results)} 张通过内容保留核对；配置版本 {cfg.get('config_version')}")
    for r in results:
        if not r["ok"]:
            print("  未通过:", r["source"], "→", "; ".join(r["problems"]))
    if report["mapping_unreviewed"]:
        print("  映射骨架尚未逐条核对:", ", ".join(map(str, report["mapping_unreviewed"])))
    sys.exit(0 if ok == len(results) and ok > 0 else 1)


if __name__ == "__main__":
    main()
