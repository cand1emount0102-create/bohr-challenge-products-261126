#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""result.json 组装 —— 按 output_contract 的**字段语义**落位，不写死字段名。

为什么要多做这一层
------------------
`output_contract` 只在评测容器 `/input/case.json` 里下发，字段名逐案例不同
（同一个意思可能叫 `changes`、`transform_log`、`modification_log`）。
契约适配器能"发现"契约，但按字段名精确匹配时，换一套命名就会退回按类型补空值 ——
等于交了空壳。本脚本在适配器之上加一层**语义解析**：

    cleaned_table / cleaned_dataset / result_table  → 同一个语义槽 "table"
    transform_log / changes / modification_log      → 同一个语义槽 "changes"
    field_issues / per_field_issues / problem_list  → 同一个语义槽 "field_issues"

落位顺序：精确名 → 别名表 → 词元重叠 → 按类型补默认值（并如实记为 defaulted，status 降 partial）。

用法
----
    python scripts/align_contract.py --case /input/case.json --values work/values.json \
        --out /app/output/result.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contract_adapter as ca  # noqa: E402  （复用"契约发现/归一化"能力）
from cleanlib import sha256, write_json  # noqa: E402

# 语义槽 → 关键词（中英混排都认；顺序无关，命中即算）
SLOTS = {
    "table": ["cleaned_table", "clean_table", "cleaned_dataset", "cleaned_data", "clean_data",
              "result_table", "output_table", "processed_table", "cleaned_file", "cleaned_csv",
              "dataset", "table", "cleaned", "clean",
              "清洗表", "结果表", "清洗后表"],
    "quality_report": ["quality_report", "data_quality_report", "quality_report_path",
                       "quality_report_file", "report_path", "report_file", "qc_report",
                       "report", "quality", "report_md", "质量报告", "质量报告路径"],
    "field_issues": ["field_issues", "field_level_issues", "per_field_issues", "field_issue_list",
                     "field_problems", "column_issues", "field_quality", "issue_list",
                     "field_issues_summary", "field_issue", "per_field", "field_level",
                     "issue", "problem", "profile",
                     "字段级问题清单", "字段级", "问题清单"],
    "changes": ["changes", "change_log", "transform_log", "transformation_log",
                "modification_log", "edit_log", "change_records", "change_records_list",
                "modifications", "diff", "trace", "changes_made", "transformations", "conversion_log",
                "变更日志", "变更记录", "改动", "变更"],
    "rules": ["rules", "cleaning_rules", "rule_table", "rule_set", "rule_config", "rules_yaml",
              "policy", "policies", "rules_applied", "rules_file", "config",
              "规则表", "清洗规则", "规则"],
    "row_accounting": ["row_accounting", "row_counts", "row_summary", "accounting",
                       "row_conservation", "row_stats", "row_count_summary", "行数守恒", "行数"],
    "unit_mapping": ["unit_mapping", "unit_conversions", "unit_conversion_map", "unit_table",
                     "unit_map", "conversions", "units", "unit", "conversion", "mapping",
                     "conversion_table", "单位换算", "单位映射", "单位"],
    "missing_states": ["missing_states", "missing_value_states", "missing_state", "missing_detail",
                       "missing_summary", "missing_values", "missingness", "missing", "four_states",
                       "nd", "lod", "缺失状态", "缺失四态", "缺失"],
    "outliers": ["outliers", "outlier_flags", "flagged_outliers", "anomaly_flags", "anomalies",
                 "outlier_records", "flagged", "anomaly", "异常标记", "异常值", "异常"],
    "approx_duplicates": ["approx_duplicates", "approximate_duplicates", "near_duplicates",
                          "duplicate_groups", "duplicate_flags", "近似重复", "重复组"],
    "primary_key_conflicts": ["primary_key_conflicts", "key_conflicts", "pk_conflicts",
                              "duplicate_keys", "主键冲突"],
    "datetime_records": ["datetime_records", "date_conversion", "date_conversions", "date_normalization",
                         "datetime_normalization", "日期规范化", "日期"],
    "uncertainty": ["uncertainty", "uncertainties", "limitations", "limitation", "open_questions",
                    "open_question", "open_issues", "risks", "risk", "caveats", "unresolved",
                    "不确定", "未解决项"],
    "sources": ["sources", "source_files", "input_sources", "provenance", "evidence", "locators",
                "source", "locator", "citation", "citations", "references", "input_snapshot",
                "来源", "证据", "输入快照"],
    "status": ["status", "state", "outcome", "状态"],
    "summary": ["summary", "conclusion", "abstract", "key_findings", "findings", "answer",
                "result_summary", "结论", "摘要", "小结"],
    "artifacts": ["artifacts", "artifact", "outputs", "files", "deliverables", "generated_files",
                  "产物", "输出文件"],
    "verification": ["verification", "self_check", "checks", "audit", "consistency_checks",
                     "validation", "verification_report", "quality_checks",
                     "复核", "自检", "一致性"],
    "workorder_coverage": ["workorder_coverage", "work_order_coverage", "task_coverage",
                           "workorder_checklist", "checklist", "工单核对", "工单覆盖"],
    "downstream_handoff": ["downstream_handoff", "handoff", "handoff_notes", "analysis_readiness",
                           "下游交接"],
    "descriptive_stats": ["descriptive_stats", "descriptive_statistics", "summary_stats",
                          "observed_stats", "描述统计", "描述性统计"],
    "statistics": ["statistics", "stats", "metrics", "summary_statistics", "numerical_summary",
                   "统计结果", "统计"],
    "figures": ["figures", "figure", "charts", "plots", "visualizations", "charts_figures",
                "图", "图表"],
    "code": ["code", "scripts", "script", "script_files", "code_manifest", "implementation",
             "代码", "脚本"],
    "table_meta": ["table_meta", "input_meta", "source_meta", "table_info", "元数据", "源表信息"],
    "contract_fields": ["contract_fields"],
}


def _norm_field(name) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    s = s.casefold()
    s = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "_", s)
    return s.strip("_")


def tokens(name) -> set:
    """字段名/别名切成词；英文单复数做轻量归一（units -> unit），中文整词保留。"""
    out = set()
    for t in _norm_field(name).split("_"):
        if not t:
            continue
        out.add(t)
        if len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            out.add(t[:-1])
    return out


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def resolve_slot(field):
    """按语义把契约字段名映射到槽位。

    规则（按优先级）：
      1) 归一化后与别名完全相同；
      2) 别名的词全部出现在字段词里（如 unit_conversions -> unit_conversion_map）；
      3) 字段词全部出现在别名词里（如 units -> unit_mapping 的 units）；
      4) 有长度>=3 的公共词，按覆盖率给弱分；
      5) 中文别名作为子串命中。
    同分保持 SLOTS 声明顺序；低于阈值返回 None（交给类型默认并记 defaulted）。
    """
    f = _norm_field(field)
    if not f:
        return None
    ft = tokens(field)

    for slot, keys in SLOTS.items():
        for k in keys:
            if f == _norm_field(k):
                return slot

    best, best_score = None, 0
    for slot, keys in SLOTS.items():
        slot_score = 0
        for k in keys:
            kn = _norm_field(k)
            if not kn:
                continue
            if _CJK_RE.search(kn):
                if kn in f:
                    slot_score = max(slot_score, 50 + 5 * len(kn))
                continue
            kt = tokens(k)
            if kt and kt <= ft:
                slot_score = max(slot_score, 100 + 10 * len(kt))
            elif ft and ft <= kt and all(len(t) >= 3 for t in ft):
                slot_score = max(slot_score, 70 + 4 * len(ft))
            else:
                good = {t for t in (kt & ft) if len(t) >= 3}
                if good:
                    slot_score = max(slot_score, 20 + 6 * len(good) * (len(good) / len(kt)))
        if slot_score > best_score:
            best, best_score = slot, slot_score
    return best if best_score >= 20 else None


def _default_for(t: str):
    return {"string": "", "number": None, "integer": None, "boolean": False,
            "array": [], "object": {}}.get(t)


def build(case: dict, values: dict, out_dir: str, artifacts: list[str]) -> tuple[dict, dict]:
    contract, src = ca.find_contract(case)
    contract = contract or {}
    # 语义槽兜底：清洗结果在 values 里以 cleaned_table 存放，但契约字段可能叫
    # cleaned_dataset / clean_table / data_table 等；这里统一补一个 "table" 槽，
    # 否则换一个契约命名就会落到 default_by_type（空串）。
    values = dict(values)
    if "table" not in values and "cleaned_table" in values:
        values["table"] = values["cleaned_table"]
    if "changes" not in values and "transform_log" in values:
        values["changes"] = values["transform_log"]
    result: dict = {}
    filled, defaulted, unresolved, mapping = [], [], [], {}

    for name, spec in contract.items():
        slot = resolve_slot(name)
        val = None
        how = ""
        if slot and slot in values:
            val = values[slot]
            how = f"semantic:{slot}"
        elif name in values:
            val = values[name]
            how = "exact_name"
        elif slot is None and isinstance(spec.get("enum"), list) and spec["enum"]:
            val = spec["enum"][0]
            how = "enum_first"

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

    # 契约字段之外的证据也带上（不丢信息；不同契约命名下评审仍能查到）
    for k, v in values.items():
        result.setdefault(k, v)

    # 契约字段之外的通用必需项（题面硬性要求，且不覆盖已填内容）
    case_id = case.get("case_id") or case.get("id") or case.get("caseId") or "unknown"
    result.setdefault("case_id", case_id)
    result.setdefault("status", "success" if not (defaulted or unresolved) else "partial")
    result.setdefault("sources", values.get("sources") or [])
    result.setdefault("uncertainty", values.get("uncertainty") or [])
    result.setdefault("changes", values.get("changes") or [])
    result.setdefault("summary", values.get("summary") or "")
    if artifacts:
        result.setdefault("artifacts", artifacts)
        result["artifact_checksums"] = {
            a: (sha256(os.path.join(out_dir, a)) if os.path.isfile(os.path.join(out_dir, a)) else None)
            for a in artifacts}
    result["contract_fields"] = sorted(contract)

    report = {
        "contract_source": src or "<not found>",
        "contract_fields": {k: v.get("type") for k, v in contract.items()},
        "mapping": mapping,
        "filled": sorted(filled),
        "defaulted_by_type": sorted(defaulted),
        "unresolved": sorted(unresolved),
        "note": "defaulted_by_type 是按类型补的占位值，交付前应替换为真实结果；"
                "unresolved 无法按类型推断，必须补。",
    }
    return result, report


def main():
    ap = argparse.ArgumentParser(description="按契约字段语义组装 result.json")
    ap.add_argument("--case", required=True)
    ap.add_argument("--values", required=True)
    ap.add_argument("--out", default="output/result.json")
    ap.add_argument("--artifacts", nargs="*", default=None,
                    help="相对 out 目录的产物路径；缺省自动收集 out 目录下所有文件")
    a = ap.parse_args()

    case = json.load(open(a.case, encoding="utf-8"))
    case["__path__"] = os.path.abspath(a.case)
    values = json.load(open(a.values, encoding="utf-8"))
    out_dir = os.path.dirname(os.path.abspath(a.out))

    if a.artifacts is None:
        skip = {"result.json", "_contract_report.json"}
        artifacts = sorted(os.path.relpath(os.path.join(b, n), out_dir).replace("\\", "/")
                           for b, _, ns in os.walk(out_dir) for n in ns
                           if n not in skip)
    else:
        artifacts = a.artifacts

    result, report = build(case, values, out_dir, artifacts)
    write_json(a.out, result)
    write_json(os.path.join(out_dir, "_contract_report.json"), report)

    print(f"契约来源: {report['contract_source']}，字段 {len(report['contract_fields'])} 个")
    print(f"语义落位 {len(report['filled'])}，按类型补 {len(report['defaulted_by_type'])}，"
          f"无法解析 {len(report['unresolved'])}")
    for k, v in report["mapping"].items():
        print(f"  {k:<24} ← {v['how']}")
    sys.exit(0 if not report["unresolved"] else 3)


if __name__ == "__main__":
    main()
