#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从案例素材抽取样式令牌，并生成素材映射骨架。

设计原则：不写死任何案例的颜色/字体/对象名。脚本只做"发现 + 结构化"，
案例 `task.md` 中明示的规则由 Agent 审阅后用 --override 覆写并留痕。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import case_paths, load_json  # noqa: E402

STRUCTURE_TOKENS = {
    "background": "#ffffff",
    "ink": "#1f2933",
    "frame": "#6b7280",
}
FONT_CANDIDATE_KEYS = ("font", "font_family", "font-family", "fontFamily", "typeface")
PALETTE_CANDIDATE_KEYS = ("palette", "colors", "color", "colours", "color_palette")


def _hex(v) -> str | None:
    if not isinstance(v, str):
        return None
    s = v.strip().lower()
    m = re.fullmatch(r"#([0-9a-f]{6})", s)
    if m:
        return "#" + m.group(1)
    m = re.fullmatch(r"#([0-9a-f]{3})", s)
    if m:
        return "#" + "".join(c * 2 for c in m.group(1))
    return None


def discover(assets: dict) -> tuple[dict, list[str]]:
    """递归发现色板/字体；返回 (发现结果, 说明)。"""
    found = {"palette": {}, "font": None, "stroke": {}, "icon": {}}
    notes = []

    def walk(obj, depth=0):
        if depth > 6:
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                if kl in PALETTE_CANDIDATE_KEYS and isinstance(v, dict):
                    for nk, nv in v.items():
                        h = _hex(nv)
                        if h and str(nk).lower() not in found["palette"]:
                            found["palette"][str(nk).lower()] = h
                if kl in FONT_CANDIDATE_KEYS and isinstance(v, str) and not found["font"]:
                    found["font"] = v
                if kl in ("stroke", "linewidth", "line_width") and isinstance(v, dict) and not found["stroke"]:
                    found["stroke"] = dict(v)
                if kl in ("icon", "icon_set", "symbol") and isinstance(v, dict) and not found["icon"]:
                    found["icon"] = dict(v)
                walk(v, depth + 1)
        elif isinstance(obj, list):
            for item in obj[:30]:
                walk(item, depth + 1)

    walk(assets)
    if not found["palette"]:
        notes.append("素材中未发现色板，使用结构色降级；真实科学配色需 Agent 从 task.md 补入 override")
    if not found["font"]:
        notes.append("素材中未发现字体，使用 Arial 作为默认族名；若案例指定字体须用 override 覆写")
    return found, notes


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def build_style(case: dict, case_path: str | None, override: dict | None) -> dict:
    cp = case_paths(case, case_path)
    assets = load_json(cp["assets"]["path"], {}) if cp["assets"]["found"] else {}
    discovered, notes = discover(assets if isinstance(assets, dict) else {})

    palette = dict(discovered["palette"])
    if not palette:
        palette = {"primary": "#4c78a8", "secondary": "#f58518"}
    # 按发现顺序轮换，保证"色板少于对象数"时仍有确定规则
    ordered = [palette[k] for k in palette]
    font = discovered["font"] or "Arial"
    stroke = discovered["stroke"] or {"width": 1.2, "emphasis_width": 2.0}
    stroke.setdefault("width", 1.2)
    stroke.setdefault("emphasis_width", 2.0)
    icon = discovered["icon"] or {"set": "solid-filled", "rule": "同类对象同一图标；颜色区分语义，形状区分对象类别"}

    cfg = {
        "config_version": "1.0",
        "theme": "case-derived-series-style",
        "style": "token-driven; see style_rules",
        "tokens": {
            "palette": palette,
            "color": palette,  # 便于按 color/palette 两种命名读取，值同源
            "font": {"family": font, "body_size": 14, "title_size": 18, "weight": "normal"},
            "stroke": stroke,
            "icon": icon,
            "structure": dict(STRUCTURE_TOKENS),
        },
        "style_rules": [
            {"id": "S1", "rule": "同一对象在所有图稿中使用同一图标形态与同一令牌色"},
            {"id": "S2", "rule": "所有文字使用 tokens.font.family；字号只取 body_size/title_size 两档"},
            {"id": "S3", "rule": "所有线宽只取 stroke.width 与 stroke.emphasis_width 两档"},
            {"id": "S4", "rule": "结构色（背景/墨色/框线）只用 tokens.structure，不参与语义配色"},
        ],
        "apply_to_new_figure": "读取本配置的 config_version 与 tokens，按 style_rules 绘制；不得新建一套色板或字体族。",
        "source": {
            "assets": cp["assets"]["raw"],
            "assets_resolved": cp["assets"]["path"],
            "case": os.path.abspath(case_path) if case_path else None,
            "discovery": discovered,
        },
        "changes": [],
        "uncertainty": notes,
    }
    # 对象级样式表：让"指定对象用对素材/画法"可被逐条核验，也让新图可直接查表
    objects = [str(o) for o in (case.get("objects") or [])] or list(palette)
    cfg["object_style"] = {
        obj: {
            "token": ordered[i % len(ordered)] if ordered else None,
            "token_name": list(palette)[i % len(palette)] if palette else None,
            "shape_rule": "沿用输入图稿中该对象的形状；不为统一而改形",
            "font_role": "title" if i == 0 else "body",
            "stroke_role": "stroke.width",
            "locator_rule": f"<figure>#object:{obj}",
        }
        for i, obj in enumerate(objects)
    }
    if override:
        cfg = deep_merge(cfg, override)
        cfg["changes"].append({"action": "override", "detail": "Agent 依据 task.md 覆写令牌，见 override 内容"})
    return cfg, ordered


def build_mapping(case: dict, case_path: str | None, style_cfg: dict, inventory_path: str | None) -> dict:
    cp = case_paths(case, case_path)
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
    # 以对象名作为键：一个对象一条记录，便于直接按 case.json 的 objects 查表复用
    entries = {}
    for i, obj in enumerate(objects):
        entries[str(obj)] = {
            "object": str(obj),
            "asset_id": f"asset_{(i % max(1, len(ordered))) + 1:02d}",
            "asset_path": cp["assets"]["raw"],
            "target_figures": figs,
            "render_rule": f"style_rules:S1-S4; token={ordered[i % max(1, len(ordered))] if ordered else 'structure.ink'}",
            "locator": f"{figs[0] if figs else '<figure>'}#object:{obj}",
            "status": "scaffold_needs_review",
        }
    return {
        "mapping_version": "1.0",
        "asset_mapping": entries,
        "objects": list(entries),
        "assets": cp["assets"]["raw"],
        "source": os.path.abspath(case_path) if case_path else None,
        "note": "骨架由脚本生成；Agent 必须按 task.md 核对 asset_id/render_rule/locator 后把 status 改为 reviewed。",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True, help="style_config.json 输出路径")
    ap.add_argument("--override", help="可选覆写 JSON")
    ap.add_argument("--mapping", help="同时输出 asset_mapping.json 到该路径")
    ap.add_argument("--mapping-only", action="store_true", help="只生成映射骨架")
    ap.add_argument("--inventory", help="输入图稿指纹 JSON，用于从文本抽取对象名")
    a = ap.parse_args()

    case = json.load(open(a.case, encoding="utf-8"))
    override = load_json(a.override, {}) if a.override else {}
    if a.mapping_only:
        cfg = load_json(a.out, {}) or {"tokens": {"palette": {"primary": "#4c78a8"}}}
        mp = build_mapping(case, a.case, cfg, a.inventory)
        with open(a.mapping, "w", encoding="utf-8") as f:
            json.dump(mp, f, ensure_ascii=False, indent=2)
        print(f"映射骨架已写入 {a.mapping}：{len(mp['asset_mapping'])} 个对象（需人工核对）")
        return
    cfg, _ = build_style(case, a.case, override)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"样式配置已写入 {a.out}：色板 {list(cfg['tokens']['palette'])}，字体 {cfg['tokens']['font']['family']}")
    for n in cfg["uncertainty"]:
        print("  提示:", n)
    if a.mapping:
        mp = build_mapping(case, a.case, cfg, a.inventory)
        with open(a.mapping, "w", encoding="utf-8") as f:
            json.dump(mp, f, ensure_ascii=False, indent=2)
        print(f"映射骨架已写入 {a.mapping}：{len(mp['asset_mapping'])} 个对象（需人工核对）")


if __name__ == "__main__":
    main()
