#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把统计分析结果按 output_contract 的**字段语义**落位到 result.json。

为什么不能写死字段名
--------------------
`output_contract` 随案例变化（descriptive / effect_size / ... 还是
summary_stats / effect / ci 只有在评测容器的 /input/case.json 里才知道）。
本脚本读取契约，对每个契约字段：
  1. 先精确/别名匹配 values；
  2. 再按字段名的语义（description/stat/effect/interval/interpret...）映射到真实结果；
  3. 仍映射不到的按类型补默认值并在 _contract_report.json 标 defaulted，status 降为 partial。

用法
----
    python scripts/align_contract.py --case /input/case.json --values work/values.json \
        --out /app/output/result.json --artifacts /app/output/clean_table.csv ...
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import contract_adapter as ca  # noqa: E402


def _norm(s: str) -> str:
    return "".join(ch for ch in str(s).lower() if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")


SEMANTIC = [
    (("descript", "summarystat", "statistics", "summary", "描述"), "descriptive"),
    (("method", "assumption", "design", "testused", "方法", "前提"), "method"),
    (("effectsize", "effect", "效应量"), "effect_size"),
    (("confidenceinterval", "confidence", "interval", "ci", "置信区间", "区间"), "confidence_interval"),
    (("interpret", "conclusion", "explanation", "narrat", "解读", "结论", "解释"), "interpretation"),
    (("stats", "statistics", "描述统计"), "descriptive"),
    (("cleanedtable", "cleantable", "table", "清洗表"), "cleaned_table"),
    (("changelog", "changes", "change", "transformlog", "变更"), "changes"),
    (("rowaccounting", "rows", "行数"), "row_accounting"),
    (("artifact", "file", "outputfile", "deliverable", "产物", "文件"), "artifacts"),
    (("uncertain", "limitation", "caveat", "不确定", "限制"), "uncertainty"),
    (("source", "evidence", "locator", "citation", "来源", "证据"), "sources"),
    (("statsresult", "testresult", "tests", "results", "统计结果", "检验结果"), "results"),
    (("report", "报告"), "analysis_report"),
    (("verification", "verify", "复核"), "verification"),
    (("code", "script", "复现代码"), "code_manifest"),
    (("status", "状态"), "status"),
    (("seed", "random", "种子"), "random_seed"),
    (("version", "依赖", "environment"), "environment"),
]


def enrich_values(contract: dict, values: dict) -> dict:
    """为契约里出现的每个字段补上语义对应的真实值（不改原 values 语义键）。"""
    out = dict(values)
    for name in contract:
        if name in out:
            continue
        low = _norm(name)
        # 别名由 contract_adapter 处理；这里做语义槽
        for keys, target in SEMANTIC:
            if any(k in low for k in keys):
                if target in out:
                    out[name] = out[target]
                break
    return out


def align(case_path: str, values_path: str, out_path: str, artifacts: list[str],
          contract_report_path: str | None = None) -> tuple[dict, dict]:
    case = json.load(open(case_path, encoding="utf-8"))
    case["__path__"] = os.path.abspath(case_path)
    values = json.load(open(values_path, encoding="utf-8"))
    contract, src = ca.find_contract(case)
    contract = contract or {}
    values2 = enrich_values(contract, values)
    case["__contract_source__"] = src
    result, report = ca.build_result(case, values2, artifacts, contract)
    # 若存在按类型补的默认字段且无法确认真实值 → 诚实降级 partial
    if report.get("defaulted_by_type") and result.get("status") == "success":
        result["status"] = "partial"
        report["status_downgraded"] = "契约字段存在按类型默认值，已降级 partial，需人工补齐"
    if report.get("missing"):
        result["status"] = "partial"
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    if contract_report_path:
        os.makedirs(os.path.dirname(os.path.abspath(contract_report_path)) or ".", exist_ok=True)
        with open(contract_report_path, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    return result, report


def main():
    ap = argparse.ArgumentParser(description="按 output_contract 语义写 result.json")
    ap.add_argument("--case", required=True)
    ap.add_argument("--values", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--artifacts", nargs="*", default=[])
    ap.add_argument("--report", help="_contract_report.json 输出路径（默认与 out 同目录）")
    a = ap.parse_args()
    rp = a.report or os.path.join(os.path.dirname(os.path.abspath(a.out)), "_contract_report.json")
    result, report = align(a.case, a.values, a.out, a.artifacts, rp)
    print(f"契约字段 {len(report['contract_fields'])} 个；来自 values {len(report['filled_from_values'])}，"
          f"语义/别名 {len(report['filled_from_values']) - len([k for k in report['filled_from_values'] if k in json.load(open(a.values, encoding='utf-8'))]) if False else ''}"
          f"默认 {len(report['defaulted_by_type'])}，缺失 {len(report['missing'])}")
    if report["defaulted_by_type"]:
        print("按类型补默认值（需换成真实值）:", ", ".join(report["defaulted_by_type"]))
    if report["missing"]:
        print("缺失字段:", ", ".join(report["missing"]))
    print(f"result.json: {a.out}  status={result.get('status')}")
    print(f"契约报告: {rp}")


if __name__ == "__main__":
    main()
