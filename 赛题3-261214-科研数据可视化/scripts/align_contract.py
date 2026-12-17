#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 8 · result.json 组装 —— 按 output_contract 字段语义落位（绝不写死字段名）。

output_contract 只在评测容器 /input/case.json 里随案例下发，字段名逐案例不同；
本脚本在 contract_adapter（契约发现/归一化）之上加一层语义槽解析：

    figures / charts / plots / figure_files / figures_paths     → figures
    code / plot_code / plotting_code / script / code_path       → code
    caption / figure_caption / captions / legend / caption_text → caption
    encoding / visual_encoding / encoding_mapping / aesthetics  → encoding
    ...

落位顺序：精确名 → 语义别名 → 词元重叠 → 按类型补默认值（并如实记 defaulted / status=partial）。
同时把 case_id / status / sources / uncertainty / changes / artifacts / 校验和 带上。

用法:
    python scripts/align_contract.py --case /input/case.json --values work/values.json \
        --out /app/output/result.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import contract_adapter as ca  # noqa: E402
from vizlib import ensure_dir, relpath, sha256_file, write_json, read_json  # noqa: E402

SLOTS = {
    "figures": ["figures", "figure", "figures_paths", "figure_paths", "figure_files", "charts",
                "plots", "visualizations", "chart_files", "output_figures", "image_files",
                "figure_outputs", "figure_list", "chart_paths", "plot_files", "image_paths",
                "图件", "图", "图表", "图片", "图像"],
    "code": ["code", "plot_code", "plotting_code", "drawing_code", "script", "scripts",
             "code_path", "script_path", "plot_script", "implementation_code", "source_code",
             "figure_code", "generated_code", "code_file", "plotting_script", "drawing_script",
             "绘图代码", "代码", "脚本"],
    "caption": ["caption", "figure_caption", "captions", "caption_path", "figure_legend",
                "legend_text", "caption_text", "figure_caption_text", "caption_file", "legend",
                "图注", "图题", "说明文字"],
    "encoding": ["encoding", "visual_encoding", "encoding_mapping", "encodings", "aesthetics",
                 "visual_mapping", "channel_mapping", "mapping", "visual_encoding_notes",
                 "encoding_spec", "encoding_table", "视觉编码", "编码", "编码映射"],
    "chart_selection": ["chart_selection", "chart_type", "chart_choice", "selection",
                        "chart_rationale", "chart_recommendation", "图型选择", "图表选择", "选型"],
    "statistics": ["statistics", "stats", "statistical_results", "test_results", "summary_stats",
                   "statistical_summary", "检验结果", "统计结果", "统计"],
    "data_preparation": ["data_preparation", "data_cleaning", "cleaning", "preparation",
                         "data_quality", "quality_report", "cleaning_report", "qc_log",
                         "quality_log", "prep_log", "cleaning_log", "preprocessing",
                         "数据处理", "清洗"],
    "verification": ["verification", "self_check", "checks", "audit", "consistency_checks",
                     "validation", "preflight", "verify", "复核", "自检", "校验"],
    "summary": ["summary", "conclusion", "abstract", "answer", "key_findings", "findings",
                "result_summary", "结论", "摘要", "小结"],
    "sources": ["sources", "source", "provenance", "evidence", "locators", "citations",
                "references", "data_sources", "来源", "证据", "数据来源"],
    "uncertainty": ["uncertainty", "uncertainties", "limitations", "caveats", "risks",
                    "open_questions", "open_issues", "unresolved", "不确定", "局限", "未解决项"],
    "changes": ["changes", "change_log", "changes_made", "modifications", "transform_log",
                "processing_log", "变更", "变更记录", "改动", "日志"],
    "status": ["status", "state", "outcome", "状态"],
    "artifacts": ["artifacts", "outputs", "deliverables", "files", "generated_files", "产物", "输出文件"],
    "rerun": ["rerun", "reproduce", "reproduction", "run_command", "how_to_run", "复跑", "复现命令"],
    "code_manifest": ["code_manifest", "script_manifest", "code_files", "代码清单"],
}


def tokens(name: str) -> set[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    return {t for t in re.split(r"[^0-9a-zA-Z\u4e00-\u9fff]+", s.casefold()) if t}


def resolve_slot(field: str) -> str | None:
    low = str(field).casefold()
    for slot, keys in SLOTS.items():
        if low in [k.casefold() for k in keys]:
            return slot
    for slot, keys in SLOTS.items():
        for k in keys:
            kk = k.casefold()
            if kk and (kk in low or low in kk) and abs(len(kk) - len(low)) <= 24:
                return slot
    ft = tokens(field)
    best, best_hit = None, 0
    for slot, keys in SLOTS.items():
        hit = len(ft & {t for k in keys for t in tokens(k)})
        if hit > best_hit:
            best, best_hit = slot, hit
    return best if best_hit else None


# 描述文本兜底（部分契约字段名很新，但 description 会写清所需内容）
DESC_HINTS = [
    (("绘图代码", "作图代码", "plot code", "plotting code", "figure code", "script"), "code"),
    (("图注", "图题", "caption", "legend"), "caption"),
    (("图件", "图形文件", "图片", "figure", "chart", "plot file", "svg", "png", "pdf"), "figures"),
    (("视觉编码", "编码", "encoding", "aesthetic", "mapping"), "encoding"),
    (("选型", "推荐图型", "chart selection", "chart choice", "recommendation", "rationale"), "chart_selection"),
    (("统计", "检验", "statistic", "test result"), "statistics"),
    (("清洗", "预处理", "数据质量", "clean", "preprocess", "quality"), "data_preparation"),
    (("复核", "校验", "自检", "verif", "validation", "audit", "check"), "verification"),
    (("变更", "改动", "日志", "change log", "change_log", "modification", "transform"), "changes"),
    (("不确定", "局限", "风险", "uncertain", "limitation", "caveat"), "uncertainty"),
    (("来源", "证据", "source", "provenance", "evidence"), "sources"),
]


def _slot_from_desc(desc: str) -> str | None:
    d = str(desc or "").casefold()
    if not d:
        return None
    for words, slot in DESC_HINTS:
        if any(w in d for w in words):
            return slot
    return None


def _default_for(t: str):
    return {"string": "", "number": None, "integer": None, "boolean": False,
            "array": [], "object": {}}.get(t)


def build(case: dict, values: dict, out_dir: str, artifacts: list[str]) -> tuple[dict, dict]:
    contract, src = ca.find_contract(case)
    contract = contract or {}
    result: dict = {}
    filled, defaulted, unresolved, mapping = [], [], [], {}
    for name, spec in contract.items():
        slot = resolve_slot(name) or _slot_from_desc(spec.get("desc"))
        val, how = None, ""
        if slot and slot in values and values[slot] is not None:
            val, how = values[slot], f"semantic:{slot}"
        elif name in values and values[name] is not None:
            val, how = values[name], "exact_name"
        elif slot is None and isinstance(spec.get("enum"), list) and spec["enum"]:
            val, how = spec["enum"][0], "enum_first"
        if val is not None:
            result[name] = val
            filled.append(name)
            mapping[name] = {"slot": slot, "how": how}
        else:
            d = _default_for(spec.get("type"))
            if d is None:
                unresolved.append(name)
                result[name] = None
                mapping[name] = {"slot": slot, "how": "unresolved"}
            else:
                result[name] = d
                defaulted.append(name)
                mapping[name] = {"slot": slot, "how": "default_by_type"}
    # 契约之外的真实证据也带上，不丢信息
    for k, v in values.items():
        result.setdefault(k, v)
    case_id = case.get("case_id") or case.get("id") or case.get("caseId") or values.get("case_id") or "unknown"
    result.setdefault("case_id", case_id)
    tentative_fail = bool(defaulted or unresolved)
    result.setdefault("status", "partial" if tentative_fail else (values.get("status") or "success"))
    result.setdefault("sources", values.get("sources") or [])
    result.setdefault("uncertainty", values.get("uncertainty") or [])
    result.setdefault("changes", values.get("changes") or [])
    result.setdefault("summary", values.get("summary") or "")
    if artifacts:
        result.setdefault("artifacts", artifacts)
        result["artifact_checksums"] = {
            a: (sha256_file(os.path.join(out_dir, a)) if os.path.isfile(os.path.join(out_dir, a)) else None)
            for a in artifacts}
    result["contract_fields"] = sorted(contract)
    report = {
        "contract_source": src or "<not found>",
        "contract_fields": {k: (v.get("type") or "") for k, v in contract.items()},
        "mapping": mapping,
        "filled": sorted(filled),
        "defaulted_by_type": sorted(defaulted),
        "unresolved": sorted(unresolved),
        "note": "defaulted_by_type 为按类型补的占位值，交付前应替换为真实结果；unresolved 必须补齐。",
    }
    return result, report


def main():
    ap = argparse.ArgumentParser(description="按契约字段语义组装 result.json")
    ap.add_argument("--case", required=True)
    ap.add_argument("--values", required=True)
    ap.add_argument("--out", default="output/result.json")
    ap.add_argument("--artifacts", nargs="*", default=None,
                    help="相对 out 目录的产物路径；缺省自动收集 out 目录文件")
    a = ap.parse_args()
    case = read_json(a.case, {})
    if not isinstance(case, dict):
        sys.exit(f"无法读取 case.json: {a.case}")
    case["__path__"] = os.path.abspath(a.case)
    values = read_json(a.values, {})
    if not isinstance(values, dict):
        sys.exit(f"无法读取 values.json: {a.values}")
    out_dir = os.path.dirname(os.path.abspath(a.out))
    ensure_dir(out_dir)
    if a.artifacts is None:
        skip = {"result.json", "_contract_report.json", "verification.json"}
        artifacts = sorted(relpath(os.path.join(b, n), out_dir)
                           for b, _, ns in os.walk(out_dir) for n in ns if n not in skip)
    else:
        artifacts = a.artifacts
    result, report = build(case, values, out_dir, artifacts)
    write_json(a.out, result)
    write_json(os.path.join(out_dir, "_contract_report.json"), report)
    print(f"[align] 契约来源: {report['contract_source']}，字段 {len(report['contract_fields'])} 个；"
          f"语义落位 {len(report['filled'])}，按类型补 {len(report['defaulted_by_type'])}，无法解析 {len(report['unresolved'])}")
    for k, v in report["mapping"].items():
        print(f"  {k:<22} ← {v['how']}")
    sys.exit(0 if not report["unresolved"] else 3)


if __name__ == "__main__":
    main()
