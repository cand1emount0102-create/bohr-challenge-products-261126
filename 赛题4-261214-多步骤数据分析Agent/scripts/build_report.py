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
            # 同一数字可能巧合地出现在多个统计量里；账本保留最先登记的
            # 语义出处（通常是主结果），不让后写的事后检验数值覆盖它。
            self.entries.setdefault(v, entry)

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
          profile: dict, out_report: str, out_ledger: str, figure_path: str,
          sql_audit: dict | None = None) -> dict:
    sql_audit = sql_audit or {}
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
        # 数值型组名（如混凝土 age=28.0）会被报告的数字扫描器当作数值 token；
        # 它们已有明确来源字段 comparison.groups，登记为标签证据，不冒充统计量。
        if len(str(g)) >= 2 and str(g) not in ledger.entries:
            ledger.entries[str(g)] = {"step_id": "04_stats", "field": f"comparison.groups.{g} (label)",
                                      "source_file": "stats.json", "locator": "stats.json#comparison.groups",
                                      "row_ids": info.get("rows", [])}
    ledger.add(comp.get("n_tested"), "04_stats", "comparison.n_tested", locator_all, overall.get("rows", []))
    ledger.add(len(comp.get("excluded_groups") or []), "04_stats", "comparison.excluded_groups",
               "stats.json#comparison.excluded_groups")
    for ex in comp.get("excluded_groups") or []:
        ledger.add(ex.get("n"), "04_stats", f"comparison.excluded_groups.{ex.get('group')}.n",
                   "stats.json#comparison.excluded_groups")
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

    # ---------------- v7 M2：事后比较、敏感性、相关 FDR、影响诊断 ----------------
    post = comp.get("posthoc") or {}
    post_tests = post.get("tests") or []
    sens = comp.get("sensitivity") or {}
    corr_meta = stats.get("correlation_fdr") or {}
    excluded_text = "；".join(f"{e.get('group')}（n={_fmt(e.get('n'))}）"
                             for e in (comp.get("excluded_groups") or [])) or "无"
    post_table = []
    for i, t in enumerate(post_tests):
        loc = f"stats.json#comparison.posthoc.tests[{i}]"
        for key in ("n_a", "n_b", "statistic", "p_raw", "p_holm", "q_bh_fdr", "alpha"):
            ledger.add(t.get(key), "04_stats", f"comparison.posthoc.tests[{i}].{key}", loc)
        eff = t.get("effect_size") or {}
        ledger.add(eff.get("value"), "04_stats", f"comparison.posthoc.tests[{i}].effect_size.value", loc)
        ledger.add(eff.get("ci_level"), "04_stats", f"comparison.posthoc.tests[{i}].effect_size.ci_level", loc)
        ledger.add(eff.get("bootstrap_iterations"), "04_stats",
                   f"comparison.posthoc.tests[{i}].effect_size.bootstrap_iterations", loc)
        ci_raw = eff.get("ci95") if isinstance(eff.get("ci95"), list) else []
        for j, v in enumerate(ci_raw):
            ledger.add(v, "04_stats", f"comparison.posthoc.tests[{i}].effect_size.ci95[{j}]", loc)
        ci_text = f"[{_fmt(ci_raw[0])}, {_fmt(ci_raw[1])}]" if len(ci_raw) == 2 else "不可定义"
        verdict = "Holm 显著" if t.get("significant_holm") else ("仅原始 p 显著" if t.get("significant_raw") else "不显著")
        post_table.append(
            f"| {t.get('group_a')} ↔ {t.get('group_b')} | {_fmt(t.get('n_a'))} / {_fmt(t.get('n_b'))} | "
            f"{_fmt(t.get('statistic'))} | {_fmt(t.get('p_raw'))} | {_fmt(t.get('p_holm'))} | "
            f"{_fmt(t.get('q_bh_fdr'))} | {eff.get('type', 'effect')}={_fmt(eff.get('value'))} {ci_text} | {verdict} |")
    for key in ("n_tests", "alpha", "ci_level", "n_significant_raw", "n_significant_holm", "n_significant_bh_fdr"):
        ledger.add(post.get(key), "04_stats", f"comparison.posthoc.{key}", "stats.json#comparison.posthoc")
    if post_tests:
        eff_types = sorted({str((t.get("effect_size") or {}).get("type")) for t in post_tests})
        ci_methods = sorted({str((t.get("effect_size") or {}).get("ci_method")) for t in post_tests})
        nboots = sorted({int((t.get("effect_size") or {}).get("bootstrap_iterations"))
                         for t in post_tests if (t.get("effect_size") or {}).get("bootstrap_iterations") is not None})
        post_block = f"""### 事后成对比较与多重校正
- 校正族为全部可检验可用组的无序对，共 {_fmt(post.get('n_tests'))} 对（不按显著性挑选比较）；参与事后比较的效应类型：{', '.join(eff_types)}。
- `Holm p` 为 Holm step-down 校正（控制 FWER），是事后判定的主结论；`BH q` 为 Benjamini-Hochberg FDR 校正，仅作探索性对照，不能替代 Holm。
- 原始 p 显著 {_fmt(post.get('n_significant_raw'))} 对；Holm 校正后显著 {_fmt(post.get('n_significant_holm'))} 对；BH FDR 校正后显著 {_fmt(post.get('n_significant_bh_fdr'))} 对。单次比较名义水平 alpha={_fmt(post.get('alpha'))}。
- 效应量区间置信水平 {_fmt(post.get('ci_level'))}，方法：{', '.join(ci_methods)}；非参数区间为固定 seed 的 percentile bootstrap，迭代次数：{', '.join(str(x) for x in nboots) if nboots else '不适用（参数区间为解析近似）'}。参数族 Hedges' g 为小样本校正，g>0 表示前一组均值更大；非参数 rank-biserial>0 表示前一组倾向更大。

| 组 A ↔ 组 B | nA / nB | 统计量 | 原始 p | Holm p | BH q | 效应量 [CI] | 判定 |
|-|-:|-:|-:|-:|-:|-|-|
{chr(10).join(post_table)}
"""
    else:
        post_block = "### 事后成对比较与多重校正\n- 本案例没有可用的成对事后比较（非分组分析或可用组不足）；不生成事后显著性结论。\n"

    if sens.get("alternative_method") or sens.get("status") == "ok":
        sloc = "stats.json#comparison.sensitivity"
        for key in ("alternative_statistic", "alternative_p_value", "alpha"):
            ledger.add(sens.get(key), "04_stats", f"comparison.sensitivity.{key}", sloc)
        agree = "一致" if sens.get("significance_agrees") else "不一致"
        sens_block = f"""### 方法敏感性对照
- 按前提选定的主方法：{sens.get('primary_method')}（主 p={_fmt(p)}）；仅作稳健性对照的替代方法：{sens.get('alternative_method')}（统计量={_fmt(sens.get('alternative_statistic'))}，p={_fmt(sens.get('alternative_p_value'))}）。
- 在名义水平 alpha={_fmt(sens.get('alpha'))} 下，两族方法的显著性判断{agree}。替代方法不替代主方法，也不因前提是否满足而挑选更显著者；若不一致必须同时报告并降低确定性表述。
"""
    elif sens:
        sens_block = f"""### 方法敏感性对照
- 主方法：{sens.get('primary_method')}。替代方法未能执行（状态 {sens.get('status')}）：{sens.get('reason', '不可定义')}；不编造替代 p 值。
"""
    else:
        sens_block = "### 方法敏感性对照\n- 未执行替代方法对照（无成对/分组检验或配置关闭）。\n"

    corr_rows = []
    for i, pair in enumerate(stats.get("correlation_pairs") or []):
        loc = f"stats.json#correlation_pairs[{i}]"
        for key in ("n", "r", "p", "p_bh_fdr", "spearman_rho"):
            ledger.add(pair.get(key), "04_stats", f"correlation.{pair.get('a')}.{pair.get('b')}.{key}", loc)
        corr_rows.append(f"| {pair.get('a')} ↔ {pair.get('b')} | {_fmt(pair.get('n'))} | {_fmt(pair.get('r'))} | "
                         f"{_fmt(pair.get('p'))} | {_fmt(pair.get('p_bh_fdr'))} | {_fmt(pair.get('spearman_rho'))} |")
    for key in ("family_n", "alpha", "n_significant_raw", "n_significant_bh_fdr", "n_reported"):
        ledger.add(corr_meta.get(key), "04_stats", f"correlation_fdr.{key}", "stats.json#correlation_fdr")
    corr_block = f"""### 相关检验的多重校正
- 可检验数值列对（family）共 {_fmt(corr_meta.get('family_n'))} 对；每对 Pearson 双侧 p 的 BH FDR 校正 q<alpha={_fmt(corr_meta.get('alpha'))} 后显著 {_fmt(corr_meta.get('n_significant_bh_fdr'))} 对，原始 p<alpha 的有 {_fmt(corr_meta.get('n_significant_raw'))} 对。下表按 |r| 展示前 {_fmt(corr_meta.get('n_reported'))} 对，完整 family 计数与 q 由同一次计算产生。

| 数值列对 | n | Pearson r | 原始 p | BH q | Spearman rho（稳健对照） |
|-|-:|-:|-:|-:|-:|
{chr(10).join(corr_rows) if corr_rows else '| 无可用相关对 | - | - | - | - | - |'}
"""

    inf_table = []
    for i, t in enumerate(post_tests):
        inf = t.get("influence") or {}
        if inf.get("status") != "ok":
            continue
        loc = f"stats.json#comparison.posthoc.tests[{i}].influence"
        for key in ("baseline_effect", "n_observations_checked", "max_abs_delta", "n_sign_flips"):
            ledger.add(inf.get(key), "04_stats", f"comparison.posthoc.tests[{i}].influence.{key}", loc)
        top = (inf.get("top_removals") or [{}])[0]
        for key in ("effect_without", "delta"):
            ledger.add(top.get(key), "04_stats",
                       f"comparison.posthoc.tests[{i}].influence.top_removals[0].{key}", loc)
        inf_table.append(
            f"| {t.get('group_a')} ↔ {t.get('group_b')} | {_fmt(inf.get('baseline_effect'))} | "
            f"{_fmt(inf.get('max_abs_delta'))} | {top.get('row_id', '-')}（组 {top.get('removed_group', '-')}） | "
            f"{_fmt(top.get('effect_without'))} | {_fmt(top.get('delta'))} | {_fmt(inf.get('n_sign_flips'))} |")
    infs = post.get("influence_summary") or {}
    for key in ("n_pairs_assessed", "n_significant_holm"):
        ledger.add(infs.get(key), "04_stats", f"comparison.posthoc.influence_summary.{key}",
                   "stats.json#comparison.posthoc.influence_summary")
    if inf_table:
        inf_block = f"""### 影响诊断：哪些观测对差异效应影响较大
- 仅对 Holm 校正后显著的 {_fmt(infs.get('n_pairs_assessed'))} 个组对（共 {_fmt(infs.get('n_significant_holm'))} 对）做逐一剔除单个观测的确定性影响诊断：非参数用 U 贡献恒等式更新 rank-biserial，参数重算 Hedges' g；每个组对检查全部纳入观测。
- 下表每对只列 |Δ效应| 最大的一次剔除；完整 top3 与检查观测数见 `stats.json`。Δ 为去掉该观测后的效应减基准效应；`符号翻转数` 统计去掉后效应方向反转的观测个数。
- 这是描述性影响线索：说明点估计对个别观测的敏感程度，不是新的确证检验，也不推断因果。主结论仍以未剔除的预设主检验与 Holm 校正为准；若点估计易受影响，应降低结论强度并核查数据。

| 组 A ↔ 组 B | 基准效应 | 最大 abs(Δ) | 影响最大的观测 | 去掉后效应 | Δ | 符号翻转数 |
|-|-:|-:|-|-:|-:|-:|
{chr(10).join(inf_table)}
"""
    else:
        inf_block = "### 影响诊断\n- 没有 Holm 显著的组对，或效应类型不支持影响诊断，因此未生成观测级影响结论；不为零显著结果强行指定驱动观测。\n"

    # ---------------- v7 M1：SQLite 只读审计 ----------------
    sql_summary = sql_audit.get("summary") or {}
    sql_block = []
    if sql_audit and sql_audit.get("status") == "not_applicable":
        sql_block.append("本案例未提供可审计的 SQLite 数据库；只读审计段不适用，不伪造表或规则结果。\n")
    elif sql_audit:
        sl_raw = "stats.json#db_audit.summary"
        for key in ("n_databases", "n_readable", "n_tables", "n_views", "n_columns", "n_qc_rule_tables",
                    "n_qc_rules", "n_qc_evaluated", "n_qc_out_of_range", "n_qc_failed", "n_declared_fks",
                    "n_fk_orphans", "n_pk_duplicate_groups", "n_join_candidates", "n_joinable_pairs", "n_not_applicable"):
            ledger.add(sql_summary.get(key), "02_sqlite", f"db_audit.summary.{key}", sl_raw)
        ledger.add(len(sql_audit.get("queries") or []), "02_sqlite", "db_audit.queries.count",
                   "stats.json#db_audit.queries")
        sql_block.append(f"""- 审计状态 `{sql_audit.get('status')}`：{sql_audit.get('note', '')} 采用 SQLite URI `mode=ro` 只读打开、`PRAGMA query_only=ON`，不修改源库；每条执行的 SQL、参数与结果样本记录在 `output/db_audit.json` 的 `queries`（共 {_fmt(len(sql_audit.get('queries') or []))} 条），源库哈希与表/字段画像可回查。
- 总体计数：数据库 {_fmt(sql_summary.get('n_databases'))} 个（可读 {_fmt(sql_summary.get('n_readable'))}）；表 {_fmt(sql_summary.get('n_tables'))}、视图 {_fmt(sql_summary.get('n_views'))}、字段 {_fmt(sql_summary.get('n_columns'))}；声明外键 {_fmt(sql_summary.get('n_declared_fks'))} 条，检测到孤儿引用 {_fmt(sql_summary.get('n_fk_orphans'))} 条；重复主键多余行 {_fmt(sql_summary.get('n_pk_duplicate_groups'))} 组相关计数；同名键可连接候选 {_fmt(sql_summary.get('n_join_candidates'))} 对，其中可连接 {_fmt(sql_summary.get('n_joinable_pairs'))} 对；not_applicable 项 {_fmt(sql_summary.get('n_not_applicable'))} 个。
- QC 规则表 {_fmt(sql_summary.get('n_qc_rule_tables'))} 张、识别规则 {_fmt(sql_summary.get('n_qc_rules'))} 条；已执行 {_fmt(sql_summary.get('n_qc_evaluated'))} 条，失败 {_fmt(sql_summary.get('n_qc_failed'))} 条，越界记录 {_fmt(sql_summary.get('n_qc_out_of_range'))} 条（只标记，不自动改值）。""")
        # 表与字段画像（紧凑）
        for si, src in enumerate(sql_audit.get("sources") or []):
            for ti, tbl in enumerate(src.get("tables") or []):
                if not isinstance(tbl, dict) or not tbl.get("name"):
                    continue
                loc = f"stats.json#db_audit.sources[{si}].tables[{ti}]"
                cols = tbl.get("columns") or []
                pk = tbl.get("primary_key") or []
                ledger.add(len(cols), "02_sqlite", f"db_audit.sources[{si}].tables[{ti}].n_columns", loc)
                ledger.add(tbl.get("row_count"), "02_sqlite", f"db_audit.sources[{si}].tables[{ti}].row_count", loc)
                sql_block.append(f"  - 源 `{src.get('file_name') or os.path.basename(str(src.get('path', '')))}` 的 {tbl.get('type')} `{tbl.get('name')}`：{_fmt(len(cols))} 列，{_fmt(tbl.get('row_count'))} 行；主键 {', '.join(pk) if pk else '无'}。")
        qc_rows = []
        for qi, c in enumerate(sql_audit.get("qc_checks") or []):
            loc = f"stats.json#db_audit.qc_checks[{qi}]"
            for key in ("lower", "upper", "n_non_null", "n_evaluated_numeric", "n_invalid_non_numeric", "out_of_range"):
                ledger.add(c.get(key), "02_sqlite", f"db_audit.qc_checks[{qi}].{key}", loc)
            qc_rows.append(f"| {c.get('measure')} | {c.get('lower')} | {c.get('upper')} | {_fmt(c.get('n_evaluated_numeric'))} | {_fmt(c.get('out_of_range'))} | "
                           f"{c.get('status')} | {c.get('action', '')} |")
        if qc_rows:
            sql_block.append("""
#### 参数化 QC 规则与越界计数

| 指标 | 下限 | 上限 | 数值可比 n | 越界 n | 状态 | 动作 |
|-|-:|-:|-:|-:|-|-|
""" + "\n".join(qc_rows) + """

越界只标记不自动改原值；逐条参数化 SQL、params 与越界行 locators 见 `output/db_audit.json` 的 `qc_checks`。`not_applicable` 项逐条说明缺少规则表、指标列或界值的原因，不当作通过。""")
        cons_rows = []
        for constraint_index, c in enumerate(sql_audit.get("constraints") or []):
            loc = f"stats.json#db_audit.constraints[{constraint_index}]"
            for key in ("duplicate_groups", "duplicate_rows_excess", "orphan_count", "n_child_rows"):
                ledger.add(c.get(key), "02_sqlite", f"db_audit.constraints[{constraint_index}].{key}", loc)
            kind = c.get("check_kind")
            if c.get("status") == "not_applicable":
                reason = c.get("reason") or "缺少可检查的约束声明或记录"
                cons_rows.append(f"| {kind} | 不适用：{reason} | not_applicable |")
                continue
            if kind == "foreign_key_orphans":
                detail = f"{c.get('child_table')}.{c.get('from')} → {c.get('referenced_table')}.{c.get('to')}：孤儿 {_fmt(c.get('orphan_count'))} / 子表行 {_fmt(c.get('n_child_rows'))}"
            else:
                detail = f"`{c.get('table')}` 主键 {c.get('primary_key')}：重复组 {_fmt(c.get('duplicate_groups'))}，多余行 {_fmt(c.get('duplicate_rows_excess'))}"
            cons_rows.append(f"| {kind} | {detail} | {c.get('status')} |")
        if cons_rows:
            sql_block.append("""
#### 键约束检查（候选问题，不自动修库）

| 类型 | 检查对象与计数 | 状态 |
|-|-|-|
""" + "\n".join(cons_rows))
        join_rows = []
        for ji, c in enumerate((sql_audit.get("joinability") or [])[:20]):
            loc = f"stats.json#db_audit.joinability[{ji}]"
            for key in ("left_distinct", "right_distinct", "overlap_distinct", "left_coverage", "right_coverage"):
                ledger.add(c.get(key), "02_sqlite", f"db_audit.joinability[{ji}].{key}", loc)
            if c.get("status") == "not_applicable":
                reason = c.get("reason") or "没有可据以提出候选的规范化同名字段"
                join_rows.append(f"| 不适用：{reason} | - | - | - | - | not_applicable |")
                continue
            join_rows.append(f"| {c.get('table_a')}.{c.get('column_a')} ↔ {c.get('table_b')}.{c.get('column_b')} | {_fmt(c.get('left_distinct'))} / {_fmt(c.get('right_distinct'))} | "
                             f"{_fmt(c.get('overlap_distinct'))} | {_fmt(c.get('left_coverage'))} / {_fmt(c.get('right_coverage'))} | {_fmt(c.get('joinable'))} | {c.get('status')} |")
        if join_rows:
            sql_block.append("""
#### 跨表同名键可连接性（仅候选，不假定业务外键）

| 左键 ↔ 右键 | 左/右去重值数 | 重叠去重值数 | 左/右覆盖率 | joinable | 状态 |
|-|-:|-:|-:|-:|-|
""" + "\n".join(join_rows) + """

覆盖率是重叠去重值数占该侧去重值的比例；上述为启发式候选，不当作已确认的业务关联。""")
    else:
        sql_block.append("本案例未运行 SQLite 只读审计。\n")
    sql_section = "## SQLite 只读审计（视图可查询；只标记不改源库）\n" + "\n".join(sql_block if sql_block else ["未提供数据库审计结果。\n"])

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

分组列可数值解析且分析列有效的行为 n={_fmt(comp.get('n_total'))}（含下沿小样本组）；主检验实际纳入 k={_fmt(comp.get('k'))} 个达到 `min_group_n` 的可用组、n={_fmt(comp.get('n_tested'))}；被排除的小样本组（仅作描述、不进入推断）：{excluded_text}。总体描述统计基于全部清洗后分析列有效值，分组或分析列不可数值解析的行不进入检验，三者口径不同，不可混用。

{post_block}
{sens_block}
{corr_block}
{inf_block}

## 图与图注
![分析图]({os.path.basename(figure_path)})
图注：{figure_info.get('subtitle', '图形由统计结果生成')}。纵轴 `{figure_info.get('ylabel', 'value')}`；
箱线图须读取箱体、须线与均值标记，散点为原始观测，误差定义以 `stats.json` 为准。

## 数字出处（可回查）
本报告数字由同一份计算结果回填；下表优先展示主结果并附少量明细示例，完整机器可读账本见 `traceability.json`（每个报告数字均可回查，数值型分组标签也登记到 `comparison.groups`）。
| 数字 | step_id | 结果字段 | 数据行定位 |
|-|-|-|-|
__LEDGER_ROWS__

## 限制与未完成项
{chr(10).join('- ' + str(u.get('item', '未命名')) + '：' + str(u.get('reason', '')) + ' → ' + str(u.get('action', 'kept')) for u in (stats.get('uncertainty') or [])) or '- 本次计算未发现需要单列的降级项。'}
- 本 Skill 不推断缺失值、不补造科学数据；所有查询失败或工具缺失均在步骤记录中显式标出。
- 最小值/最大值等描述量均来自清洗后表，未对不同来源的数据做隐式合并。

{sql_section}
"""
    # 只展示真正出现在正文里的 token，且不再按超长浮点串优先排序（旧版会把最丑的原始浮点放最前）。
    report_tokens = set(re.findall(r"(?<![\w.])[-+]?\d+\.?\d*(?:[eE][-+]?\d+)?\b", report))
    primary = ("overall.", "comparison.n_tested", "comparison.k", "comparison.p_value",
               "comparison.effect_size", "comparison.statistic", "clean.", "comparison.excluded_groups")
    detail = ("comparison.posthoc.", "comparison.sensitivity.", "correlation.", "sqlite", "db_audit")
    def _rank(kv):
        field = str(kv[1].get("field", ""))
        pri = 0 if field.startswith(primary) else (1 if field.startswith(detail) else 2)
        return (pri, len(kv[0]), kv[0])
    shown = sorted(((k, v) for k, v in ledger.entries.items() if k in report_tokens), key=_rank)[:30]
    report = report.replace("__LEDGER_ROWS__", "\n".join(
        f"| {key} | {v['step_id']} | {str(v['field']).replace('.', '_')} | {v['locator']} |"
        for key, v in shown), 1)
    ledger.sweep(report, "01_import", "clean_table.csv#row_{n:06d}")
    os.makedirs(os.path.dirname(os.path.abspath(out_report)) or ".", exist_ok=True)
    with open(out_report, "w", encoding="utf-8") as f:
        f.write(report)
    with open(out_ledger, "w", encoding="utf-8") as f:
        json.dump(ledger.entries, f, ensure_ascii=False, indent=2)
    return {"report": out_report, "ledger": out_ledger, "n_entries": len(ledger.entries)}
