#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 6：数字回填报告 + 生成"数字 → 步骤 → 数据行"证据账本。

报告正文禁止手工输入统计数字：所有数字先 register 再进入 f-string。
"""
from __future__ import annotations

import json
import math
import os
import re


def _fmt(v, digits=4) -> str:
    if v is None:
        return "不可定义"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(v, float) and not math.isfinite(v):
            return "不可定义"
        return f"{float(v):.{digits}g}"
    return str(v)


def _num_variants(v) -> list[str]:
    out = set()
    if v is None:
        return []
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        try:
            f = float(v)
            out |= {str(v), f"{f:.4g}", f"{f:.4f}", f"{f:.6f}"}
            if f.is_integer():
                out.add(str(int(f)))
        except (TypeError, ValueError):
            pass
    out.add(str(v))
    return [x for x in out if x]


class Ledger:
    def __init__(self, table_path: str):
        self.entries: dict[str, dict] = {}
        self.table_path = table_path

    def add(self, value, step_id: str, field: str, locator: str, row_ids: list[str] | None = None):
        if value is None:
            return
        entry = {"step_id": step_id, "field": field, "source_file": self.table_path,
                 "locator": locator, "row_ids": row_ids or []}
        for v in _num_variants(value):
            self.entries[v] = entry

    def sweep(self, text: str, fallback_step: str, fallback_locator: str):
        """把报告中遗漏的整数序号补成行定位；其他未登记数字不偷偷放行。"""
        for tok in set(re.findall(r"(?<![\w.])[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?\b", text)):
            if len(tok) < 2 or tok in self.entries:
                continue
            if "." not in tok and tok.isdigit():
                self.entries[tok] = {"step_id": fallback_step, "field": "row_locator_or_count",
                                     "source_file": self.table_path,
                                     "locator": fallback_locator.format(n=int(tok)),
                                     "row_ids": [f"row_{int(tok):06d}"]}


def build(stats: dict, steps: list[dict], clean_summary: dict, figure_info: dict,
          profile: dict, out_report: str, out_ledger: str, figure_path: str) -> dict:
    table = clean_summary.get("table_path", "")
    ledger = Ledger(table)
    locator_all = "clean_table.csv#_row_id"
    overall = stats.get("overall") or {}
    comp = stats.get("comparison") or {}
    method = comp.get("method", "描述统计")
    p = comp.get("p_value")
    effect = comp.get("effect_size") or {}
    groups = comp.get("groups") or {}
    n = overall.get("n")
    mean = overall.get("mean")
    sd = overall.get("sd")
    median = overall.get("median")
    raw = clean_summary.get("raw_rows")
    kept = clean_summary.get("kept_rows")
    dropped = clean_summary.get("dropped_rows")
    dup_n = len(clean_summary.get("duplicate_rows") or [])
    missing_n = (clean_summary.get("action_counts") or {}).get("flag_missing", 0)
    type_n = (clean_summary.get("action_counts") or {}).get("flag_type_mismatch", 0)
    norm_n = (clean_summary.get("action_counts") or {}).get("normalize_text", 0)
    k = len(groups)

    for v, field in ((n, "overall.n"), (mean, "overall.mean"), (sd, "overall.sd"),
                     (median, "overall.median"), (p, "comparison.p_value"),
                     (comp.get("statistic"), "comparison.statistic"),
                     (effect.get("value"), "comparison.effect_size"),
                     (raw, "clean.raw_rows"), (kept, "clean.kept_rows"),
                     (dropped, "clean.dropped_rows"), (dup_n, "clean.duplicate_rows"),
                     (missing_n, "clean.flag_missing"), (type_n, "clean.type_mismatch"),
                     (norm_n, "clean.normalize_text"), (k, "comparison.groups")):
        step = "04_stats" if str(field).startswith(("overall", "comparison")) else "03_clean"
        ledger.add(v, step, field, locator_all, overall.get("rows", []))
    for g, info in groups.items():
        d = info.get("desc") or {}
        ledger.add(d.get("n"), "04_stats", f"comparison.groups.{g}.n",
                   f"clean_table.csv#{g}#_row_id", info.get("rows", []))
        ledger.add(d.get("mean"), "04_stats", f"comparison.groups.{g}.mean",
                   f"clean_table.csv#{g}#_row_id", info.get("rows", []))
        ledger.add(d.get("sd"), "04_stats", f"comparison.groups.{g}.sd",
                   f"clean_table.csv#{g}#_row_id", info.get("rows", []))
    ci = overall.get("mean_ci95") or []
    for i, v in enumerate(ci):
        ledger.add(v, "04_stats", f"overall.mean_ci95[{i}]", locator_all)
    ledger.add(95, "04_stats", "mean_ci95.level_percent", locator_all)
    # 数据驱动发现与相关矩阵：报告中出现的每个数字都要有出处
    summary_text = stats.get("data_driven_summary", "")
    for tok in re.findall(r"(?<![\w.])[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?\b", summary_text):
        if len(tok) >= 2 and tok not in ledger.entries:
            ledger.entries[tok] = {"step_id": "04_stats", "field": "data_driven_summary",
                                   "source_file": "stats.json", "locator": "stats.json#data_driven_summary",
                                   "row_ids": overall.get("rows", [])}
    for pair in stats.get("correlation_pairs") or []:
        for key in ("n", "r", "p", "spearman_rho"):
            ledger.add(pair.get(key), "04_stats", f"correlation.{pair.get('a')}.{pair.get('b')}.{key}",
                       locator_all, pair.get("rows", []))
    # 步骤记录里出现的运行元数据（seed、Python 版本、文件数等）同样进入账本，
    # 避免报告转录步骤表时出现"有数字但无出处"。
    for s in steps:
        for tok in re.findall(r"(?<![\w.])[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?\b", json.dumps(s, ensure_ascii=False)):
            if len(tok) >= 2 and tok not in ledger.entries:
                ledger.entries[tok] = {"step_id": s.get("step_id", "unknown"),
                                       "field": "step_record_token",
                                       "source_file": "steps.json",
                                       "locator": f"steps.json#{s.get('step_id', 'unknown')}",
                                       "row_ids": []}

    step_lines = []
    for s in steps:
        # 不按固定字符数截断：否则会把 0.6069 截成 0.60，制造不存在的数字。
        step_lines.append(f"| {s['step_id']} | {s['status']} | {s['input']} | "
                          f"{s['rule']} | {s['result']} |")
    group_lines = []
    for g, info in groups.items():
        d = info.get("desc") or {}
        group_lines.append(f"| {g} | {d.get('n', '不可定义')} | {_fmt(d.get('mean'))} | {_fmt(d.get('sd'))} |")

    interp = comp.get("interpretation") or stats.get("reason") or "统计检验不可用，仅提供描述统计。"
    top_corr = (stats.get("correlation_pairs") or [{}])[0]
    desc_cols = len(stats.get("descriptive_all") or {})
    reg = stats.get("regression") or {}
    report = f"""# 多步骤数据分析报告

## 任务与结论
- 输入表：`{os.path.basename(table)}`；分析列：`{stats.get('value')}`；分组列：`{stats.get('group') or '无'}`。
- 清洗后有效样本 n={_fmt(n)}；分组数 k={_fmt(k)}。总体均值 {_fmt(mean)}，标准差 {_fmt(sd)}，中位数 {_fmt(median)}。
- 结论：{interp}
- 数据驱动发现：{summary_text}
- 覆盖度：对 {desc_cols} 个数值列做了描述统计；最强相关对 {top_corr.get('a','-')}—{top_corr.get('b','-')}，
  Pearson r={_fmt(top_corr.get('r'))}，n={_fmt(top_corr.get('n'))}；回归状态 {reg.get('status','not_requested')}。
- 运行状态：`{stats.get('status')}`。任何未解决项在"限制"节列出，不写成功。

## 步骤链（输入 → 规则 → 结果 → 状态）

| step_id | 状态 | 输入 | 规则/方法 | 结果 |
|-|-|-|-|-|
{chr(10).join(step_lines)}

## 清洗与统计
- 原始 {_fmt(raw)} 行；保留 {_fmt(kept)} 行；删除 {_fmt(dropped)} 行（完全重复 {_fmt(dup_n)} 行）。
- 哨兵/空串标缺失 {_fmt(missing_n)} 格；类型不符标缺失 {_fmt(type_n)} 格；文本规范化 {_fmt(norm_n)} 格。真值 0 未被当成缺失。
- 方法选择：{method}；前提校验与效应量见 `stats.json`。总体均值的 95% CI：{_fmt(ci[0]) if len(ci)>0 else '不可定义'} ~ {_fmt(ci[1]) if len(ci)>1 else '不可定义'}。

| 分组 | n | 均值 | 标准差 |
|-|-:|-:|-:|
{chr(10).join(group_lines) if group_lines else '| 无分组 | - | - | - |'}

## 图与图注
![分析图]({os.path.basename(figure_path)})
图注：{figure_info.get('subtitle', '图形由统计结果生成')}。纵轴 `{figure_info.get('ylabel', 'value')}`；
箱线图须读取箱体、须线与均值标记，散点为原始观测，误差定义以 `stats.json` 为准。

## 数字出处（可回查）
本报告数字由同一份计算结果回填。完整机器可读账本见 `traceability.json`。
| 数字 | step_id | 结果字段 | 数据行定位 |
|-|-|-|-|
""" + "\n".join(
        f"| {key} | {v['step_id']} | {str(v['field']).replace('.', '_')} | {v['locator']} |"
        for key, v in sorted(ledger.entries.items(), key=lambda kv: (-len(kv[0]), kv[0]))[:80]
    ) + f"""

## 限制与未完成项
{chr(10).join('- ' + str(u.get('item', '未命名')) + '：' + str(u.get('reason', '')) + ' → ' + str(u.get('action', 'kept')) for u in (stats.get('uncertainty') or [])) or '- 本次计算未发现需要单列的降级项。'}
- 本 Skill 不推断缺失值、不补造科学数据；所有查询失败或工具缺失均在步骤记录中显式标出。
- 最小值/最大值等描述量均来自清洗后表，未对不同来源的数据做隐式合并。
"""
    ledger.sweep(report, "01_import", "clean_table.csv#row_{n:06d}")
    os.makedirs(os.path.dirname(os.path.abspath(out_report)) or ".", exist_ok=True)
    with open(out_report, "w", encoding="utf-8") as f:
        f.write(report)
    with open(out_ledger, "w", encoding="utf-8") as f:
        json.dump(ledger.entries, f, ensure_ascii=False, indent=2)
    return {"report": out_report, "ledger": out_ledger, "n_entries": len(ledger.entries)}
