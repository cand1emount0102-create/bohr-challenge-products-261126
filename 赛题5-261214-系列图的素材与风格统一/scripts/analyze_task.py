#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""任务理解与分析证据：把 case.json / task.md / resources.yaml 读成结构化事实。

加固"理解任务"与"分析"两个维度：
  1. 明确列出案例要求（对象、素材、保留项、图稿数量、契约字段、task.md 约束）与证据来源；
  2. 逐图给出改动前指纹、跨图差异诊断（配色/字体/线宽/方向/对象标签分布）；
  3. 生成可核对的需求清单 requirement_checklist（要求 → 来源 → 验证方式 → 风险）；
  4. 信息缺失进 unknowns / uncertainty，不静默假设，不编造科学内容。

输出 work/task_analysis.json 与 output/audit/task_analysis.json，供 Agent 与评审直接核对。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import case_paths, fingerprint, load_json  # noqa: E402
import asset_resolver as ar  # noqa: E402

REQUIREMENT_PATTERNS = [
    ("style_color", r"(#[0-9a-fA-F]{6}|配色|颜色|调色|palette|color)", "配色/色板要求"),
    ("style_font", r"(字体|font|字号|Helvetica|Arial|Georgia|Garamond)", "字体要求"),
    ("style_stroke", r"(线宽|描边|stroke|粗细)", "线宽要求"),
    ("object_shape", r"(画法|图标|形状|圆形|方形|三角|菱形|icon|shape)", "对象画法/图标要求"),
    ("content_preserve", r"(保留|不改|逐字|原文|标签|数值|节点|方向|preserve)", "科学内容保留要求"),
    ("asset_usage", r"(素材|参考图|参考样式|图标库|asset|material)", "素材与参考样式要求"),
    ("figure_count", r"(新增|替换|增补|张图|图稿数量|orientation|竖版|横版)", "图稿数量/方向/增量要求"),
    ("reuse", r"(复用|沿用|继续|一致|统一|reusable|consisten)", "规则复用与一致性要求"),
]


def _read_text(path: str | None) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        return open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""


def _extract_task_requirements(task_text: str) -> list[dict]:
    """从 task.md 抽取可核对的要求片段（原文证据，不臆造结论）。"""
    out = []
    lines = [ln.strip() for ln in task_text.splitlines() if ln.strip()]
    for rid, pat, label in REQUIREMENT_PATTERNS:
        hits = [ln for ln in lines if re.search(pat, ln, re.I)]
        if hits:
            out.append({"id": rid, "label": label, "evidence": hits[:4],
                        "source": "task.md"})
    return out


def _jaccard(a, b) -> float:
    sa, sb = set(a), set(b)
    u = sa | sb
    return len(sa & sb) / len(u) if u else 1.0


def analyze(case: dict, case_path: str, task_md: str | None, task_text: str,
            resources_yaml: str | None, lib: dict | None = None) -> dict:
    cp = case_paths(case, case_path)
    lib = lib if lib is not None else ar.discover(case, case_path)
    contract = case.get("output_contract")
    contract_fields = {}
    contract_source = "none"
    if isinstance(contract, dict):
        contract_fields = {str(k): (str(v) if not isinstance(v, dict) else str(v.get("type", "any")))
                           for k, v in contract.items()}
        contract_source = "case.json#output_contract"
    elif isinstance(contract, list):
        contract_fields = {str(x): "any" for x in contract}
        contract_source = "case.json#output_contract"
    else:
        from contract_adapter import find_contract  # noqa: E402
        found, src = find_contract(case)
        contract_fields = {k: v.get("type", "any") for k, v in (found or {}).items()}
        contract_source = src or "none"

    figs = []
    for f in cp["figures"]:
        p = f["path"] or f["raw"]
        txt = _read_text(p)
        fp = fingerprint(txt)
        figs.append({"figure": f["raw"], "path": p, "readable": bool(txt), **fp})

    all_colors = [set(x.get("colors") or []) for x in figs if x.get("valid")]
    all_fonts = sorted({c for x in figs if x.get("valid") for c in (x.get("fonts") or [])})
    all_widths = sorted({c for x in figs if x.get("valid") for c in (x.get("stroke_widths") or [])})
    orientations = sorted({x.get("orientation") for x in figs if x.get("valid")})
    common_colors = set.intersection(*all_colors) if all_colors else set()
    union_colors = set.union(*all_colors) if all_colors else set()
    differences = []
    if len(all_colors) >= 2:
        differences.append(f"跨图配色交集/并集={_jaccard(common_colors, union_colors):.2f}"
                           f"（共同 {len(common_colors)} 色 / 共 {len(union_colors)} 色）")
    if len(all_fonts) > 1:
        differences.append(f"字体不统一：{all_fonts}")
    if len(all_widths) > 2:
        differences.append(f"线宽档位偏多：{all_widths}")
    if len(orientations) > 1:
        differences.append(f"画布方向不一致：{orientations}")
    if not differences:
        differences.append("改动前跨图视觉属性已基本一致，重点在保持统一与内容零改动")

    objects = [str(o) for o in (case.get("objects") or [])]
    must_preserve = [str(x) for x in (case.get("must_preserve") or [])]
    unknowns = []
    if not objects:
        unknowns.append("case.json 未给 objects 清单；将按改动前文本清单保守抽取对象，并标 uncertainty")
    if not contract_fields:
        unknowns.append("case.json 未发现 output_contract；按题面通用字段交付并标 uncertainty")
    if not lib.get("assets"):
        unknowns.append("素材中未发现独立矢量资产；仅按真实色板/字体令牌统一样式，不虚构 asset_id")
    if task_text and not objects:
        unknowns.append("task.md 含自然语言对象约束但 case.json 无 objects，需以 task.md 明示为准")

    checklist = [
        {"id": "R1", "requirement": "覆盖 case/task 指定的全部对象", "source": "case.json#objects / task.md",
         "verified_by": "audit/task_analysis.json#task_understanding.objects + asset_mapping.json",
         "target": objects},
        {"id": "R2", "requirement": "使用案例给出的真实素材与参考样式", "source": "case.json#files / task.md",
         "verified_by": "assets/asset_library.json + style_config.json#source",
         "target": list((lib.get("assets") or {}).keys())},
        {"id": "R3", "requirement": "跨图统一配色/字体/线宽/对象画法", "source": "题面评分维度二",
         "verified_by": "style_config.json#tokens + audit/style_audit.json",
         "target": {"palette": sorted(set().union(*all_colors)) if all_colors else [],
                    "fonts": all_fonts, "stroke_widths": all_widths}},
        {"id": "R4", "requirement": "原有科学内容与布局方向零改动", "source": "case.json#must_preserve / 题面评分维度三",
         "verified_by": "work/inventory_before.json vs work/inventory_after.json + audit/style_audit.json",
         "target": {"must_preserve": must_preserve, "orientations": orientations}},
        {"id": "R5", "requirement": "图稿数量与可编辑 SVG 交付", "source": "case.json#expected_figures / 题面评分维度四",
         "verified_by": "output/figures/*.svg + audit/delivery_check.json",
         "target": {"expected_figures": case.get("expected_figures"), "actual_figures": len(figs)}},
        {"id": "R6", "requirement": "result.json 满足 output_contract", "source": contract_source,
         "verified_by": "output/result.json + output/_contract_report.json",
         "target": sorted(contract_fields)},
        {"id": "R7", "requirement": "配置与映射可被下一张新图沿用", "source": "题面评分维度四 / 增量要求",
         "verified_by": "style_config.json#apply_to_new_figure + asset_mapping.json#target_figures",
         "target": "对象键控映射 + 版本化令牌"},
    ]

    return {
        "analyzer_version": "1.0",
        "case_id": case.get("case_id") or case.get("id") or case.get("caseId"),
        "inputs": {
            "case_json": os.path.abspath(case_path) if case_path else None,
            "task_md": {"path": task_md, "found": bool(task_text), "requirements": _extract_task_requirements(task_text)},
            "resources_yaml": {"path": resources_yaml, "found": bool(resources_yaml and os.path.isfile(resources_yaml))},
        },
        "task_understanding": {
            "goal": "系列科研插图的素材复用与风格统一：统一对象画法/图标/配色/字体，保留原科学内容，支持新增或替换图稿",
            "objects": objects,
            "must_preserve": must_preserve,
            "expected_figures": case.get("expected_figures"),
            "figure_files": [f["raw"] for f in cp["figures"]],
            "asset_files": [s["raw"] for s in ar.asset_sources(case, case_path)],
            "output_contract": {"source": contract_source, "fields": contract_fields},
            "unknowns": unknowns,
        },
        "figure_analysis": figs,
        "consistency_diagnosis": {
            "before": {"palette_jaccard": round(_jaccard(common_colors, union_colors), 3),
                       "fonts": all_fonts, "stroke_widths": all_widths, "orientations": orientations},
            "differences": differences,
            "strategy": "令牌统一（颜色/字体/线宽）+ 保留几何与文本；默认不改对象形状以保护科学语义",
        },
        "asset_analysis": {
            "count": len(lib.get("assets") or {}),
            "asset_ids": list((lib.get("assets") or {}).keys()),
            "palette": lib.get("palette") or {},
            "font": lib.get("font"),
            "notes": lib.get("discovery_notes") or [],
        },
        "requirement_checklist": checklist,
        "uncertainty": list(unknowns) + list(lib.get("discovery_notes") or []),
    }


def main():
    ap = argparse.ArgumentParser(description="结构化解析案例任务与跨图差异")
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True, help="task_analysis.json 输出路径")
    ap.add_argument("--task-md", help="可选 task.md 路径；缺省自动探测")
    ap.add_argument("--lib", help="可选 asset_library.json 路径")
    a = ap.parse_args()

    case = json.load(open(a.case, encoding="utf-8"))
    case_dir = os.path.dirname(os.path.abspath(a.case))
    task_candidates = [a.task_md, os.path.join(case_dir, "task.md"), "/input/task.md"]
    task_md = next((p for p in task_candidates if p and os.path.isfile(p)), None)
    task_text = _read_text(task_md)
    res_candidates = [os.path.join(case_dir, "environment", "resources.yaml"),
                      "/input/environment/resources.yaml"]
    resources_yaml = next((p for p in res_candidates if os.path.isfile(p)), None)
    lib = load_json(a.lib, None) if a.lib else None
    data = analyze(case, a.case, task_md, task_text, resources_yaml, lib)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"任务分析已写入 {a.out}：对象 {len(data['task_understanding']['objects'])}，"
          f"图稿 {len(data['figure_analysis'])}，契约字段 {len(data['task_understanding']['output_contract']['fields'])}，"
          f"需求清单 {len(data['requirement_checklist'])}")
    for d in data["consistency_diagnosis"]["differences"]:
        print("  诊断:", d)


if __name__ == "__main__":
    main()
