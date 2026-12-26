#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从案例素材抽取样式令牌，并生成绑定真实素材的映射骨架。

设计原则：不写死任何案例的颜色/字体/对象名。脚本只做"发现 + 结构化"，
案例 `task.md` 中明示的规则由 Agent 审阅后用 --override 覆写并留痕。

v6 变化：接入 asset_resolver 的真实资产库；映射不再造 asset_01 占位 ID，
而是绑定真实 asset_id / asset_path / shape_family / 可解析 locator。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import case_paths, load_json  # noqa: E402
import asset_resolver as ar  # noqa: E402
import object_placer as op  # noqa: E402

STRUCTURE_TOKENS = {
    "background": "#ffffff",
    "ink": "#1f2933",
    "frame": "#6b7280",
}


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _locator_for(obj: str, svg_text: str, fig_raw: str) -> str | None:
    """只对对象名含明确形状词/文本角色词时生成图元定位；语义名留给 Agent 核对，绝不猜。"""
    root = op.parse_svg(svg_text)
    if root is None:
        return None
    n_obj = op._norm(obj)
    words = list(op.SHAPE_WORDS) + list(op.LABEL_WORDS)
    if not any(re.search(rf"(?<![a-z]){w}(?![a-z])", n_obj) for w in words):
        return None
    elem = op._find_element(root, obj, "", set())
    if elem is None:
        return None
    tag = op.tag_of(elem)
    all_same = [e for e in root.iter() if op.tag_of(e) == tag]
    idx = all_same.index(elem) if elem in all_same else 0
    return f"{fig_raw}#shape:{tag}[{idx}]"


def build_style(case: dict, case_path: str | None, override: dict | None,
                lib: dict | None = None) -> tuple[dict, list[str]]:
    cp = case_paths(case, case_path)
    lib = lib if lib is not None else ar.discover(case, case_path)
    palette = dict(lib.get("palette") or {})
    if not palette:
        palette = {"primary": "#4c78a8", "secondary": "#f58518"}
    ordered = [palette[k] for k in palette]
    font = lib.get("font") or "Arial"
    stroke = {"width": 1.2, "emphasis_width": 2.0}
    for src in ar.asset_sources(case, case_path):
        obj = src["inline"] if src["inline"] is not None else (load_json(src["path"], None) if src["path"] else None)
        if isinstance(obj, dict) and isinstance(obj.get("stroke"), dict):
            stroke.update(obj["stroke"])
            break
    stroke.setdefault("width", 1.2)
    stroke.setdefault("emphasis_width", 2.0)
    icon = {"set": "asset-grounded", "rule": "同类对象按 asset_library 中同一素材形状与同一令牌色绘制；形状区分对象类别"}
    notes = list(lib.get("discovery_notes") or [])

    cfg = {
        "config_version": "1.0",
        "theme": "case-derived-series-style",
        "style": "token-driven; asset-grounded object shapes",
        "tokens": {
            "palette": palette,
            "color": palette,
            "font": {"family": font, "body_size": 14, "title_size": 18, "weight": "normal"},
            "stroke": stroke,
            "icon": icon,
            "structure": dict(STRUCTURE_TOKENS),
        },
        "style_rules": [
            {"id": "S1", "rule": "同一对象在所有图稿中使用同一素材形状（asset_library.shape_family）与同一令牌色"},
            {"id": "S2", "rule": "所有文字使用 tokens.font.family；字号只取 body_size/title_size 两档"},
            {"id": "S3", "rule": "所有线宽只取 stroke.width 与 stroke.emphasis_width 两档"},
            {"id": "S4", "rule": "结构色（背景/墨色/框线）只用 tokens.structure，不参与语义配色"},
            {"id": "S5", "rule": "对象→素材→图元 locator 逐条登记在 asset_mapping.json；无矢量素材时只按令牌统一样式并写 uncertainty"},
        ],
        "apply_to_new_figure": "读取本配置的 config_version、tokens 与 asset_library，按 style_rules 绘制；不得新建一套色板或字体族。",
        "asset_library_ref": "work/asset_library.json",
        "asset_library_summary": {
            "count": len(lib.get("assets") or {}),
            "asset_ids": list((lib.get("assets") or {}).keys()),
        },
        "source": {
            "assets": cp["assets"]["raw"],
            "assets_resolved": cp["assets"]["path"],
            "case": os.path.abspath(case_path) if case_path else None,
            "discovery": {"palette": palette, "font": font, "assets": list((lib.get("assets") or {}).keys())},
        },
        "changes": [],
        "uncertainty": notes,
    }
    objects = [str(o) for o in (case.get("objects") or [])] or list(palette)
    obj_style = {}
    for i, obj in enumerate(objects):
        asset = op._resolve_asset(obj, {}, lib, cfg)
        token = ordered[i % len(ordered)] if ordered else None
        if asset and asset.get("color_token") and asset["color_token"].lower() in [c.lower() for c in ordered]:
            token = next(c for c in ordered if c.lower() == asset["color_token"].lower())
        shape_rule = (f"沿用输入图稿中该对象的形状与语义；参考真实素材 {asset['asset_id']} "
                      f"(shape_family={asset['shape_family']})，仅在显式启用精确资产落地时替换"
                      if asset and asset.get("shape_family") else
                      "沿用输入图稿中该对象的形状；无矢量素材，仅按令牌统一")
        obj_style[obj] = {
            "asset_id": asset["asset_id"] if asset else None,
            "shape_family": asset.get("shape_family") if asset else None,
            "token": token,
            "token_name": list(palette)[i % len(palette)] if palette else None,
            "shape_rule": shape_rule,
            "font_role": "title" if i == 0 else "body",
            "stroke_role": "stroke.width",
            "locator_rule": f"<figure>#object:{obj}",
        }
        if asset is None:
            notes.append(f"对象 {obj} 未匹配到独立矢量素材；仅按令牌统一样式，不虚构素材 ID")
    cfg["object_style"] = obj_style
    cfg["uncertainty"] = notes
    if override:
        cfg = deep_merge(cfg, override)
        cfg["changes"].append({"action": "override", "detail": "Agent 依据 task.md 覆写令牌与对象样式，见 override 内容"})
    return cfg, ordered


def build_mapping(case: dict, case_path: str | None, style_cfg: dict,
                  inventory_path: str | None, lib: dict | None = None) -> dict:
    cp = case_paths(case, case_path)
    lib = lib if lib is not None else ar.discover(case, case_path)
    figs = [f["raw"] for f in cp["figures"]]
    objects = case.get("objects") or []
    if not objects and inventory_path and os.path.isfile(inventory_path):
        inv = load_json(inventory_path, {}) or {}
        seen, texts = set(), []
        for f in inv.get("figures", []):
            for t in f.get("texts", []):
                if t not in seen:
                    seen.add(t)
                    texts.append(t)
        objects = texts[:12]
    if not objects:
        objects = ["object_1", "object_2"]
    palette = style_cfg["tokens"]["palette"]
    ordered = list(palette)
    obj_style = style_cfg.get("object_style") or {}
    svg_cache = {f["raw"]: open(f["path"], encoding="utf-8", errors="replace").read()
                 for f in cp["figures"] if f["found"]}

    entries = {}
    for i, obj in enumerate(objects):
        obj = str(obj)
        asset = op._resolve_asset(obj, {}, lib, style_cfg)
        token = (obj_style.get(obj) or {}).get("token") or (ordered[i % max(1, len(ordered))] if ordered else "structure.ink")
        aid = asset["asset_id"] if asset else (f"palette.{list(palette)[i % len(palette)]}" if palette else "structure.ink")
        apath = asset["asset_path"] if asset else cp["assets"]["raw"]
        shape = asset.get("shape_family") if asset else None
        loc = None
        for fraw, stext in svg_cache.items():
            loc = _locator_for(obj, stext, fraw)
            if loc:
                break
        render_rule = (f"style_rules:S1-S5; asset={aid}; shape={shape}; token={token}"
                       if shape else f"style_rules:S1-S5; token={token}; shape=from_input")
        entries[obj] = {
            "object": obj,
            "asset_id": aid,
            "asset_path": apath,
            "shape_family": shape,
            "target_figures": figs,
            "render_rule": render_rule,
            "locator": loc or f"{figs[0] if figs else '<figure>'}#object:{obj}",
            "status": "scaffold_needs_review",
        }
    used_ids = {e["asset_id"] for e in entries.values()}
    unused = [a["asset_id"] for a in (lib.get("assets") or {}).values() if a["asset_id"] not in used_ids]
    return {
        "mapping_version": "1.0",
        "asset_mapping": entries,
        "objects": list(entries),
        "assets": cp["assets"]["raw"],
        "asset_library_ref": "work/asset_library.json",
        "unused_assets": unused,
        "source": os.path.abspath(case_path) if case_path else None,
        "note": "骨架由脚本按真实资产库生成；Agent 必须按 task.md 核对 asset_id/render_rule/locator 后把 status 改为 reviewed。",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True, help="style_config.json 输出路径")
    ap.add_argument("--override", help="可选覆写 JSON")
    ap.add_argument("--mapping", help="同时输出 asset_mapping.json 到该路径")
    ap.add_argument("--mapping-only", action="store_true", help="只生成映射骨架")
    ap.add_argument("--inventory", help="输入图稿指纹 JSON，用于从文本抽取对象名")
    ap.add_argument("--library", help="asset_library.json 路径（可选，缺省重新发现）")
    a = ap.parse_args()

    case = json.load(open(a.case, encoding="utf-8"))
    override = load_json(a.override, {}) if a.override else {}
    lib = load_json(a.library, None) if a.library else ar.discover(case, a.case)
    if a.mapping_only:
        cfg = load_json(a.out, {}) or {"tokens": {"palette": {"primary": "#4c78a8"}}}
        mp = build_mapping(case, a.case, cfg, a.inventory, lib)
        with open(a.mapping, "w", encoding="utf-8") as f:
            json.dump(mp, f, ensure_ascii=False, indent=2)
        print(f"映射骨架已写入 {a.mapping}：{len(mp['asset_mapping'])} 个对象（需人工核对）")
        return
    cfg, _ = build_style(case, a.case, override, lib)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"样式配置已写入 {a.out}：色板 {list(cfg['tokens']['palette'])}，字体 {cfg['tokens']['font']['family']}，资产 {len((lib or {}).get('assets') or {})}")
    for n in cfg["uncertainty"]:
        print("  提示:", n)
    if a.mapping:
        mp = build_mapping(case, a.case, cfg, a.inventory, lib)
        with open(a.mapping, "w", encoding="utf-8") as f:
            json.dump(mp, f, ensure_ascii=False, indent=2)
        print(f"映射骨架已写入 {a.mapping}：{len(mp['asset_mapping'])} 个对象（需人工核对）")


if __name__ == "__main__":
    main()
