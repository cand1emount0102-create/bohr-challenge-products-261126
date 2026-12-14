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
    "table": ["cleaned_table", "clean_table", "cleaned", "clean", "dataset", "table",
              "清洗表", "结果表", "cleaned_data", "processed_table"],
    "quality_report": ["quality_report", "quality", "report", "report_path", "质量报告"],
    "field_issues": ["field_issues", "field_issue", "per_field", "field_level", "issue",
                     "problem", "profile", "字段级", "问题清单"],
    "changes": ["transform_log", "change_log", "changes", "modification", "diff",
                "trace", "变更", "改动"],
    "rules": ["rules", "rule_set", "policy", "config", "规则"],
    "row_accounting": ["row_accounting", "row_counts", "accounting", "row_summary",
                       "conservation", "行数", "守恒"],
    "unit_mapping": ["unit_mapping", "unit", "units", "conversion", "mapping", "单位"],
    "missing_states": ["missing_states", "missing", "missingness", "nd", "lod",
                       "缺失", "四态"],
    "outliers": ["outliers", "flagged", "anomaly", "异常"],
    "uncertainty": ["uncertainty", "uncertainties", "limitation", "open_question",
                    "risk", "不确定"],
    "sources": ["sources", "source", "evidence", "locator", "citation", "provenance",
                "来源", "证据"],
    "status": ["status", "state", "outcome", "状态"],
    "summary": ["summary", "conclusion", "abstract", "answer", "结论", "摘要"],
    "artifacts": ["artifacts", "artifact", "files", "deliverables", "outputs", "产物"],
    "verification": ["verification", "self_check", "audit", "checks", "复核", "自检"],
    "code": ["code", "script", "scripts", "implementation", "代码"],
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
            k = k.casefold()
            if k and (k in low or low in k) and abs(len(k) - len(low)) <= 12:
                return slot
    ft = tokens(field)
    best, best_hit = None, 0
    for slot, keys in SLOTS.items():
        hit = len(ft & {t for k in keys for t in tokens(k)})
        if hit > best_hit:
            best, best_hit = slot, hit
    return best if best_hit else None


def _default_for(t: str):
    return {"string": "", "number": None, "integer": None, "boolean": False,
            "array": [], "object": {}}.get(t)


def build(case: dict, values: dict, out_dir: str, artifacts: list[str]) -> tuple[dict, dict]:
    contract, src = ca.find_contract(case)
    contract = contract or {}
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
