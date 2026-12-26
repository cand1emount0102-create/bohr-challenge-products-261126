#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""从案例素材抽取样式令牌，并生成带真实资产与真实定位器的素材映射骨架。

v8 核心变化（相对 v3）
--------------------
- 不再造 asset_01 / asset_02 占位 ID：优先绑定 asset_resolver 解析出的真实资产库。
- 不再写 fig1#object:<对象名> 假定位器：直接解析输入 SVG，生成可验证的
  `#shape:<tag>:<idx>` / `#text:<exact>` 定位器并按对象分组。
- 为每个对象分配确定的 token/color（按对象索引稳定分配，不依赖 XML 扫描顺序），
  供 build_series.py 做"对象语义锚定着色"。
- 定位不到的对象如实记 anchor_status=unlocated，不猜位置、不伪造锚点。

设计原则：脚本只做"发现 + 结构化"；案例 task.md 的明示规则由 Agent 审阅后用
--override 覆写并留痕。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import case_paths, load_json, parse_svg, style_dict, tag_of  # noqa: E402
import asset_resolver as ar  # noqa: E402

STRUCTURE_TOKENS = {
    "background": "#ffffff",
    "ink": "#1f2933",
    "frame": "#6b7280",
}
FONT_CANDIDATE_KEYS = ("font", "font_family", "font-family", "fontFamily", "typeface")
PALETTE_CANDIDATE_KEYS = ("palette", "colors", "color", "colours", "color_palette")
GEOMETRY_TAGS = {"circle", "rect", "path", "line", "polygon", "polyline", "ellipse"}


def _norm(s) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")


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


def build_style(case: dict, case_path: str | None, override: dict | None,
                lib: dict | None = None) -> tuple[dict, list[str]]:
    cp = case_paths(case, case_path)
    assets = load_json(cp["assets"]["path"], {}) if cp["assets"]["found"] else {}
    discovered, notes = discover(assets if isinstance(assets, dict) else {})
    if lib:
        for k, v in (lib.get("palette") or {}).items():
            discovered["palette"].setdefault(k, v)
        if not discovered["font"] and lib.get("font"):
            discovered["font"] = lib["font"]

    palette = dict(discovered["palette"])
    if not palette:
        palette = {"primary": "#4c78a8", "secondary": "#f58518"}
    ordered = [palette[k] for k in palette]
    font = discovered["font"] or "Arial"
    stroke = discovered["stroke"] or {"width": 1.2, "emphasis_width": 2.0}
    stroke.setdefault("width", 1.2)
    stroke.setdefault("emphasis_width", 2.0)
    icon = discovered["icon"] or {"set": "solid-filled", "rule": "同类对象同一图标；颜色区分语义，形状区分对象类别"}

    cfg = {
        "config_version": "2.0-anchored",
        "theme": "case-derived-series-style",
        "style": "token-driven; object-anchored coloring; see style_rules",
        "tokens": {
            "palette": palette,
            "color": palette,  # 便于按 color/palette 两种命名读取，值同源
            "font": {"family": font, "body_size": 14, "title_size": 18, "weight": "normal"},
            "stroke": stroke,
            "icon": icon,
            "structure": dict(STRUCTURE_TOKENS),
        },
        "style_rules": [
            {"id": "S1", "rule": "同一对象在所有图稿中使用同一令牌色与同一图标形态，按 asset_mapping.locators 锚定，不依赖元素扫描顺序"},
            {"id": "S2", "rule": "所有文字使用 tokens.font.family；字号只取 body_size/title_size 两档"},
            {"id": "S3", "rule": "所有线宽只取 stroke.width 与 stroke.emphasis_width 两档"},
            {"id": "S4", "rule": "结构色（背景/墨色/框线）只用 tokens.structure，不参与语义配色"},
            {"id": "S5", "rule": "未定位到对象的图元按原色字符串哈希稳定映射到令牌，不按扫描顺序轮换"},
        ],
        "apply_to_new_figure": "读取本配置的 config_version 与 tokens，按 style_rules 绘制；不得新建一套色板或字体族。",
        "source": {
            "assets": cp["assets"]["raw"],
            "assets_resolved": cp["assets"]["path"],
            "asset_library": lib.get("sources") if lib else [],
            "case": os.path.abspath(case_path) if case_path else None,
            "discovery": discovered,
        },
        "changes": [],
        "uncertainty": notes,
    }
    if override:
        cfg = deep_merge(cfg, override)
        cfg["changes"].append({"action": "override", "detail": "Agent 依据 task.md 覆写令牌，见 override 内容"})
    return cfg, ordered


def figure_elements(text: str) -> list[dict]:
    """按 build_series.py 相同的遍历顺序给每个元素生成真实定位器。"""
    root = parse_svg(text)
    if root is None:
        return []
    pmap = {c: p for p in root.iter() for c in p}
    counts: dict[str, int] = {}
    out = []
    for elem in root.iter():
        if elem is root:
            continue
        tag = tag_of(elem)
        idx = counts.get(tag, 0)
        counts[tag] = idx + 1
        txt = re.sub(r"\s+", " ", "".join(elem.itertext())).strip() if tag == "text" else ""
        loc = f"#text:{txt}" if tag == "text" and txt else f"#shape:{tag}:{idx}"
        parts = []
        cur = elem
        for _ in range(6):
            cur = pmap.get(cur)
            if cur is None:
                break
            if tag_of(cur) == "g":
                parts.append(" ".join(str(cur.attrib.get(k, "")) for k in ("id", "class", "data-object")))
        out.append({
            "tag": tag, "idx": idx, "locator": loc, "text": txt,
            "ident": " ".join(str(elem.attrib.get(k, "")) for k in ("id", "class", "data-object", "data-role")),
            "group_ident": " ".join(parts),
            "style": style_dict(elem),
            "shape_family": ar._shape_family_of(tag, elem.attrib),
        })
    return out


def _find_locators(elems: list[dict], obj: str, used: set,
                   asset_shape: str | None = None) -> list[str]:
    """按 分组id/class > 元素id/class > 文本包含 > 资产形状族 的顺序找真实锚点。"""
    key = _norm(obj)
    if len(key) < 2:
        return []
    got: list[str] = []

    # A/B: 分组或元素显式 id/class 命中对象名
    for e in elems:
        if e["tag"] not in GEOMETRY_TAGS:
            continue
        if key in _norm(e["ident"]) or key in _norm(e["group_ident"]):
            if e["locator"] not in used:
                got.append(e["locator"])
    if got:
        return got

    # C: 文本命中对象名 → 同组几何元素 + 该文本本身
    text_elems = [e for e in elems if e["tag"] == "text" and
                  (obj.lower() in e["text"].lower() or key in _norm(e["text"]))]
    for te in text_elems:
        if te["locator"] not in used:
            got.append(te["locator"])
        gid = _norm(te["group_ident"])
        if gid:
            for e in elems:
                if e["tag"] in GEOMETRY_TAGS and gid in _norm(e.get("group_ident", "")):
                    if e["locator"] not in used and e["locator"] not in got:
                        got.append(e["locator"])
    if got:
        return got

    # D: 资产形状族明确时，仅匹配一个尚未占用的同族几何元素（不猜抽象对象）
    if asset_shape:
        for e in elems:
            if e["tag"] in GEOMETRY_TAGS and (e["shape_family"] == asset_shape or e["tag"] == asset_shape):
                if e["locator"] not in used:
                    return [e["locator"]]
    return []


def build_mapping(case: dict, case_path: str | None, style_cfg: dict,
                  inventory_path: str | None, lib: dict | None = None) -> dict:
    cp = case_paths(case, case_path)
    figs = [f for f in cp["figures"]]
    objects = [str(x) for x in (case.get("objects") or [])]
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
    ordered_keys = list(palette)
    ordered = [palette[k] for k in ordered_keys]
    assets = (lib or {}).get("assets") or {}
    used: set[tuple[str, str]] = set()  # (图名, locator) 分图去重，避免跨图同 tag 序号误判占用

    per_fig: dict[str, list[dict]] = {}
    for f in figs:
        key = os.path.basename(f["path"] or f["raw"])
        if not f["found"]:
            per_fig[key] = []
            continue
        try:
            text = open(f["path"], encoding="utf-8", errors="replace").read()
        except OSError:
            per_fig[key] = []
            continue
        per_fig[key] = figure_elements(text)

    entries = {}
    for i, obj in enumerate(objects):
        asset = None
        for a in assets.values():
            mo = [str(x) for x in (a.get("matched_objects") or [])]
            if obj in mo or _norm(obj) in {_norm(x) for x in mo} or _norm(obj) == _norm(a.get("asset_id")):
                asset = a
                break
        token_key = ordered_keys[i % max(1, len(ordered_keys))] if ordered_keys else "structure.ink"
        color = (asset or {}).get("color_token") or (ordered[i % len(ordered)] if ordered else STRUCTURE_TOKENS["ink"])
        locators_by_fig = {}
        for f in figs:
            key = os.path.basename(f["path"] or f["raw"])
            used_here = {loc for fig, loc in used if fig == key}
            locs = _find_locators(per_fig.get(key, []), obj, used_here, (asset or {}).get("shape_family"))
            used.update((key, loc) for loc in locs)
            if locs:
                locators_by_fig[key] = locs
        first_loc = next((v[0] for v in locators_by_fig.values() if v), None)
        entries[obj] = {
            "object": obj,
            "asset_id": asset["asset_id"] if asset else None,
            "asset_path": asset.get("asset_path") if asset else (cp["assets"]["raw"] if assets else None),
            "token": token_key,
            "color": color,
            "target_figures": [f["raw"] for f in figs],
            "locators": locators_by_fig,
            "locator": first_loc,
            "anchor_status": "anchored" if locators_by_fig else "unlocated",
            "render_rule": f"style_rules:S1-S5; token={token_key}; color={color}; "
                           + ("asset=" + str(asset["asset_id"]) if asset else "asset=none; 仅按令牌统一"),
            "status": "scaffold_needs_review",
        }
    return {
        "mapping_version": "2.0-anchored",
        "asset_mapping": entries,
        "objects": list(entries),
        "assets": cp["assets"]["raw"],
        "asset_library_sources": (lib or {}).get("sources", []),
        "source": os.path.abspath(case_path) if case_path else None,
        "note": "骨架由脚本解析真实 SVG 与真实资产库生成；Agent 必须按 task.md 核对 asset_id/color/locators 后把 status 改为 reviewed。",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True, help="style_config.json 输出路径")
    ap.add_argument("--override", help="可选覆写 JSON")
    ap.add_argument("--mapping", help="同时输出 asset_mapping.json 到该路径")
    ap.add_argument("--mapping-only", action="store_true", help="只生成映射骨架")
    ap.add_argument("--inventory", help="输入图稿指纹 JSON，用于从文本抽取对象名")
    ap.add_argument("--library", help="可选 asset_library.json；缺省自动发现")
    a = ap.parse_args()

    case = json.load(open(a.case, encoding="utf-8"))
    override = load_json(a.override, {}) if a.override else {}
    lib = load_json(a.library, None) if a.library else ar.discover(case, a.case)
    if a.mapping_only:
        cfg = load_json(a.out, {}) or {"tokens": {"palette": {"primary": "#4c78a8"}}}
        mp = build_mapping(case, a.case, cfg, a.inventory, lib)
        with open(a.mapping, "w", encoding="utf-8") as f:
            json.dump(mp, f, ensure_ascii=False, indent=2)
        anchored = sum(1 for e in mp["asset_mapping"].values() if e["anchor_status"] == "anchored")
        print(f"映射骨架已写入 {a.mapping}：{len(mp['asset_mapping'])} 个对象（已锚定 {anchored}，需人工核对）")
        return
    cfg, _ = build_style(case, a.case, override, lib)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    print(f"样式配置已写入 {a.out}：色板 {list(cfg['tokens']['palette'])}，字体 {cfg['tokens']['font']['family']}")
    for n in cfg["uncertainty"]:
        print("  提示:", n)
    if a.mapping:
        mp = build_mapping(case, a.case, cfg, a.inventory, lib)
        with open(a.mapping, "w", encoding="utf-8") as f:
            json.dump(mp, f, ensure_ascii=False, indent=2)
        anchored = sum(1 for e in mp["asset_mapping"].values() if e["anchor_status"] == "anchored")
        print(f"映射骨架已写入 {a.mapping}：{len(mp['asset_mapping'])} 个对象（已锚定 {anchored}）")


if __name__ == "__main__":
    main()
