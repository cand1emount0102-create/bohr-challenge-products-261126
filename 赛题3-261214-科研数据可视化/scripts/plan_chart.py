#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 3 · 图型选择与图象计划（数据结构 × 分析目的 → 推荐图型 + 被拒图型理由）。

输出 work/plot_plan.json：渲染器只按计划执行；计划可被 Agent 审阅/覆盖后传入 --plan。
规则是显式的（见 references/chart-selection.md），不针对任何具体列名硬编码。

用法:
    python scripts/plan_chart.py --work work [--plan my_plan.json]
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vizlib as V  # noqa: E402
import theme as T  # noqa: E402

LETTERS = "abcdefghijklmnopqrstuvwxyz"

PURPOSE_KW = {
    "comparison": ["比较", "差异", "对比", "不同", "组间", "compare", "comparison", "difference",
                   "differ", "across groups", "between groups", "higher", "lower"],
    "distribution": ["分布", "直方图", "核密度", "distribution", "histogram", "density", "spread",
                     "dispersion"],
    "relationship": ["相关", "关系", "关联", "回归", "随", "correlation", "relationship",
                     "association", "regression", "effect of", "versus", " vs ", " vs."],
    "trend": ["趋势", "随时间", "时间序列", "走势", "trend", "over time", "time series",
              "time-course", "timecourse", "longitudinal"],
    "composition": ["构成", "占比", "比例", "组成", "composition", "proportion", "share",
                    "percentage", "breakdown", "makeup"],
    "multivariate": ["多变量", "多维", "相关矩阵", "热图", "主成分", "multivariate", "heatmap",
                     "correlation matrix", "pca", "profile", "多个指标", "多指标"],
}

CHART_ZH = {
    "box_strip": "箱线图 + 个体散点（可多面板分面）",
    "bar_error": "均值±SD 条形图 + 个体散点（类别过多时水平放置）",
    "scatter_trend": "散点图 + 回归线 + 95% 置信带",
    "heatmap_corr": "相关系数热图（标注系数与色标范围）",
    "line_series": "折线图 + 误差带/误差线（有序或时间轴）",
    "histogram_density": "直方图 + 核密度曲线",
    "stacked_bar": "堆叠条形图（构成/占比）",
}


def detect_purpose(task_text: str) -> tuple[str, dict]:
    t = (task_text or "").lower()
    scores = {}
    for p, kws in PURPOSE_KW.items():
        scores[p] = sum(1 for k in kws if k.lower() in t)
    best = max(scores, key=lambda k: (scores[k], -list(PURPOSE_KW).index(k)))
    if scores[best] == 0:
        return "auto", scores
    return best, scores


def _pick_group(cat_cols: list[dict], mentions: list[str]) -> dict | None:
    if not cat_cols:
        return None
    cands = [c for c in cat_cols if 2 <= c["unique_count"] <= 12]
    if not cands:
        cands = [c for c in cat_cols if 2 <= c["unique_count"] <= 30]
    if not cands:
        return None
    for c in cands:
        if c["field"] in mentions:
            return c
    # 未点名：类别数少、样本较均衡、非 ID 的优先
    def score(c):
        top = c.get("top_values") or []
        bal = (top[0][1] / max(1, c["n_valid"])) if top else 1.0
        return (-c["unique_count"], bal)
    return sorted(cands, key=score)[0]


def _label_for(field: str, dictionary: dict) -> dict:
    ent = (dictionary.get("fields") or {}).get(field, {})
    unit = ent.get("unit") or (dictionary.get("units") or {}).get(field)
    label_en = ent.get("label_en") or None
    label_zh = ent.get("label_zh") or None
    label = ent.get("label") or field
    return {"name": field, "unit": unit, "unit_unknown": not bool(unit),
            "label": label, "label_en": label_en, "label_zh": label_zh}


def build_auto_plan(work_dir: str) -> dict:
    inv = V.read_json(os.path.join(work_dir, "00_inventory.json"), {}) or {}
    prep = V.read_json(os.path.join(work_dir, "prepare_report.json"), {}) or {}
    dictionary = V.read_json(os.path.join(work_dir, "data_dictionary.json"), {}) or {}
    task_text = V.read_text(os.path.join(work_dir, "task_text.md"))
    profile = prep.get("profile") or []
    if not profile:
        return {"schema": "viz-plan/1", "status": "failed", "reason": "无可用字段（prepare_report.profile 为空）"}

    numeric = [p for p in profile if p["inferred_type"] == "numeric" and p.get("n_valid", 0) > 0]
    usable_numeric = [p for p in numeric if not p.get("constant")]
    dropped_notes = []
    empty_cols = [p["field"] for p in profile if p["inferred_type"] == "empty" and not p.get("n_valid")]
    if empty_cols:
        dropped_notes.append("整列缺失(empty)字段不参与图型候选：" + ", ".join(empty_cols))
    for p in numeric:
        if p.get("constant"):
            dropped_notes.append(f"字段 {p['field']} 为常量（唯一值 {p.get('unique_count')}），不参与比较图")
    notes: list[str] = list(dropped_notes)
    uncertainty: list[str] = []
    cat = [p for p in profile if p["inferred_type"] == "categorical" and p.get("n_valid", 0) > 0]
    dt_cols = [p for p in profile if p["inferred_type"] == "datetime" and p.get("n_valid", 0) > 0]
    # 可用作分组/类别的列：2–12 类、非 ID 型（唯一值数不超过有效样本的 70%）
    cat_valid = []
    for p in cat:
        nun = int(p.get("unique_count") or 0)
        nval = max(1, int(p.get("n_valid") or 1))
        name_low = str(p["field"]).lower()
        if 2 <= nun <= 30 and nun <= 0.7 * nval and not name_low.endswith("_id") and name_low not in ("id", "编号"):
            cat_valid.append(p)

    # 低基数整数列（如 class=1/2/3）在缺少字典 categories 声明时也作为候选分组：
    # 仅当列名像分组/类别词，或字典明确声明 categories 时才转分类，避免把真实数值测量误当分组。
    GROUP_NAME_HINT = ("class", "group", "label", "category", "type", "treatment", "species",
                       "condition", "batch", "cluster", "arm", "cohort", "grade", "品种", "组", "类别", "分组", "处理")
    derived_cat = []
    dict_fields_all = dictionary.get("fields") or {}
    for p in list(usable_numeric):
        if not (2 <= int(p.get("unique_count") or 0) <= 8):
            continue
        lo, hi = p.get("min"), p.get("max")
        if lo is None or hi is None or lo < 0:
            continue
        if not (float(lo).is_integer() and float(hi).is_integer() and (hi - lo + 1) <= 12):
            continue
        name_low = str(p["field"]).lower()
        declared_cats = (dict_fields_all.get(p["field"]) or {}).get("categories")
        if declared_cats or any(h in name_low for h in GROUP_NAME_HINT):
            q = dict(p)
            q["inferred_type"] = "categorical"
            q["_derived_from_numeric"] = True
            derived_cat.append(q)
    if derived_cat:
        cat = cat + derived_cat
        for q in derived_cat:
            nval = max(1, int(q.get("n_valid") or 1))
            if 2 <= int(q.get("unique_count") or 0) <= 12 and int(q.get("unique_count") or 0) <= 0.7 * nval:
                cat_valid.append(q)
        derived_names = {q["field"] for q in derived_cat}
        usable_numeric = [p for p in usable_numeric if p["field"] not in derived_names]
        notes.append("低基数整数列按分组处理：" + ", ".join(sorted(derived_names)) + "（类别数少且为整数编码，不参与连续测量）")
    elif not cat and len(usable_numeric) >= 3:
        # 无表头 / 无分类列（如 UCI .data）：若恰有一个 2–8 整数编码列、其余为连续测量 → 按分组编码处理
        int_cands = []
        for p in usable_numeric:
            nun = int(p.get("unique_count") or 0)
            lo, hi = p.get("min"), p.get("max")
            if 2 <= nun <= 8 and lo is not None and hi is not None and \
                    float(lo).is_integer() and float(hi).is_integer() and (hi - lo + 1) <= 12:
                int_cands.append(p)
        if len(int_cands) == 1:
            q = dict(int_cands[0])
            q["inferred_type"] = "categorical"
            q["_derived_from_numeric"] = True
            cat = [q]
            cat_valid.append(q)
            usable_numeric = [p for p in usable_numeric if p["field"] != q["field"]]
            notes.append(f"无表头/无分类列：{q['field']} 为 {q['unique_count']} 个整数编码且其余为连续测量 → "
                         "按分组编码处理（如语义不符可用 --plan 覆盖）")
    names_all = [p["field"] for p in profile]
    mentioned = V.find_mentions(task_text, names_all)
    # 同时用字典里的中文/英文标签匹配
    label_hits = []
    for p in profile:
        lab = _label_for(p["field"], dictionary)
        for labtxt in (lab.get("label_zh"), lab.get("label_en")):
            if labtxt and str(labtxt).lower() in (task_text or "").lower():
                if p["field"] not in label_hits:
                    label_hits.append(p["field"])
    mentioned = list(dict.fromkeys(mentioned + label_hits))

    purpose, purpose_scores = detect_purpose(task_text)

    num_mentions = [m for m in mentioned if m in [p["field"] for p in usable_numeric]]
    cat_mentions = [m for m in mentioned if m in [p["field"] for p in cat]]
    dt_mentions = [m for m in mentioned if m in [p["field"] for p in dt_cols]]
    # 目标变量（因变量）识别：显式命名线索（strength/target/response/...）或语境“预测/对…的影响”
    TARGET_HINTS = ("compressive_strength", "strength", "target", "response", "outcome", "yield",
                    "performance", "score", "dependent", "因变量", "目标变量")
    target_col = None
    target_src = ""
    cand_t = [p for p in usable_numeric
              if p["field"] in mentioned and any(h in p["field"].lower() for h in TARGET_HINTS)]
    if len(cand_t) == 1:
        target_col, target_src = cand_t[0], "name_hint+mentioned"
    if target_col is None:
        for p in usable_numeric:
            fn = re.escape(p["field"])
            if re.search(r"(预测|解释|影响|决定|驱动|因变量|目标变量)[^。；;\n]{0,14}" + fn, task_text, re.I) or \
               re.search(fn + r"[^。；;\n]{0,8}(为|作为)?(因变量|目标变量|响应变量)", task_text, re.I):
                target_col, target_src = p, "context_pattern"
                break
    predictors: list[str] = []
    if target_col is not None:
        # 任务使用"各成分/各因素/各指标/哪些因素"等泛指时，预测变量取全部非目标数值字段（不只看被点名字段）
        generic_all = any(k in task_text for k in (
            "各成分", "各因素", "各变量", "各指标", "各测量", "各字段", "各个成分", "各个因素",
            "哪些因素", "哪些变量", "哪些指标", "所有成分", "多个指标", "成分", "因素"))
        predictors = [f for f in num_mentions if f != target_col["field"]]
        if generic_all or not predictors:
            predictors = [p["field"] for p in usable_numeric if p["field"] != target_col["field"]]
        notes.append(f"识别目标变量（因变量）：{target_col['field']}（依据：{target_src}）；"
                     f"候选预测/关联变量 {len(predictors)} 个：{', '.join(predictors[:10])}"
                     + ("…" if len(predictors) > 10 else ""))

    # 强多变量意图（相关矩阵/热图/多变量/PCA）优先于泛化的“相关/关系”关键词
    tl = (task_text or "").lower()
    strong_multi = any(k in tl for k in ("相关矩阵", "热图", "heatmap", "correlation matrix", "pca", "主成分"))
    soft_multi = any(k in tl for k in ("多变量", "multivariate", "多指标", "多个指标"))
    if strong_multi or (soft_multi and len(num_mentions) >= 3):
        purpose = "multivariate"
        purpose_scores["multivariate"] = max(1, purpose_scores.get("multivariate", 0)) + 2
    group = _pick_group(cat_valid, cat_mentions or mentioned)

    # ---------- 长表识别：1 个数值列 + 2 个分类列（一个作为分组、一个作为指标名） ----------
    long_facet = None
    if len(usable_numeric) == 1 and len(cat_valid) >= 2 and purpose in ("comparison", "distribution", "auto"):
        val = usable_numeric[0]
        cand_cats = list(cat_valid)
        if len(cand_cats) >= 2:
            G_HINT = ("group", "treatment", "class", "species", "condition", "batch", "arm", "cohort",
                      "组", "分组", "处理", "类别")
            M_HINT = ("measure", "metric", "variable", "indicator", "feature", "parameter", "analyte",
                      "指标", "变量", "参数", "检测项", "项目")
            best = None
            for g_c in cand_cats:
                for m_c in cand_cats:
                    if g_c["field"] == m_c["field"] or not (2 <= m_c["unique_count"] <= 8):
                        continue
                    gname = str(g_c["field"]).lower()
                    mname = str(m_c["field"]).lower()
                    score = (2 if any(h in gname for h in G_HINT) else 0) + \
                            (2 if any(h in mname for h in M_HINT) else 0) + \
                            (1 if g_c.get("field") == (group or {}).get("field") else 0) + \
                            (1 if g_c["unique_count"] != m_c["unique_count"] else 0)
                    if best is None or score > best[0]:
                        best = (score, g_c, m_c)
            if best and best[0] > 0:
                group = best[1]
                measure = best[2]
                long_facet = measure
                notes.append(f"识别为长表：数值列 {val['field']}，分组列 {group['field']}，指标列 {measure['field']} → 按指标分面")
            else:
                group2 = cand_cats[0]
                measure2 = next((c for c in cand_cats[1:] if 2 <= c["unique_count"] <= 8), None)
                if measure2 is not None:
                    group, long_facet = group2, measure2
                    notes.append(f"识别为长表：数值列 {val['field']}，分组列 {group['field']}，指标列 {measure2['field']} → 按指标分面")

    # ---------- 主决策表 ----------
    chart_type = None
    x_field = None
    y_fields: list[str] = []
    panel_defs: list[dict] = []
    orientation = "v"

    def lab(field: str) -> dict:
        l = _label_for(field, dictionary)
        # 图内标签：优先英文（国际期刊习惯且避免跨环境缺中文字形）；无英文时退回原字段名/标签
        l["display"] = l.get("label_en") or l.get("label") or field
        return l

    if long_facet is not None:
        chart_type = "box_strip"
        val = usable_numeric[0]
        x_field = group["field"]
        y_fields = [val["field"]]
        for i, (lv, cnt) in enumerate(long_facet.get("top_values") or []):
            panel_defs.append({"id": LETTERS[i], "variable": val["field"], "filter_field": long_facet["field"],
                               "filter_value": lv, "obs_count": cnt})
        purpose_eff = "comparison"
    elif len(usable_numeric) == 0 and len(cat_valid) >= 2 and group is not None and group["unique_count"] <= 12:
        # 纯分类表 + 构成分析 → 堆叠条形（频数/占比），不需要数值列
        chart_type = "stacked_bar"
        x_field = group["field"]
        second = next((c["field"] for c in cat_valid if c["field"] != group["field"] and 2 <= c["unique_count"] <= 12), None)
        if second is None:
            return {"schema": "viz-plan/1", "status": "failed",
                    "reason": "没有数值字段，且分类列不足以构成 2 个有效分类变量"}
        y_fields = [second]
        purpose_eff = "composition"
        notes.append(f"纯分类数据：以 {group['field']} 为分组、{second} 为构成类别绘制堆叠条形（频数/百分比）")
    elif group is not None and usable_numeric:
        purpose_eff = purpose if purpose in ("comparison", "distribution", "composition", "multivariate") else "comparison"
        if target_col is not None and purpose in ("relationship", "multivariate") and len(predictors) >= 3:
            # 多预测变量 vs 单一目标变量 → 全数值相关矩阵（含目标），并在统计/图注排序与目标的相关
            chart_type = "heatmap_corr"
            x_field = None
            y_fields = [p["field"] for p in usable_numeric]
            purpose_eff = "multivariate"
            notes.append("关系建模：预测变量较多 → 用全数值相关矩阵热图总览（含目标变量），再由统计表/图注给出与目标的 |r| 排序，不任意挑两个变量")
        elif target_col is not None and purpose in ("relationship", "multivariate") and len(predictors) <= 2 and predictors:
            chart_type = "scatter_trend"
            x_field = predictors[0]
            y_fields = [target_col["field"]]
            purpose_eff = "relationship"
            notes.append(f"关系建模：x={predictors[0]}，y={target_col['field']}（目标变量）")
        elif purpose == "multivariate" and len(usable_numeric) >= 3:
            chart_type = "heatmap_corr"
            x_field = None
            y_fields = [p["field"] for p in usable_numeric]
            purpose_eff = "multivariate"
        # 关系类并明确点两个数值 + 有分组 → 散点按组着色
        elif purpose == "relationship" and len(num_mentions) >= 2:
            chart_type = "scatter_trend"
            x_field, y_fields = num_mentions[0], [num_mentions[1]]
            purpose_eff = "relationship"
        elif purpose == "composition" and len(cat_valid) >= 2 and usable_numeric and group["unique_count"] <= 12:
            chart_type = "stacked_bar"
            x_field = group["field"]
            second = cat_mentions[1] if len(cat_mentions) >= 2 else [c["field"] for c in cat_valid if c["field"] != group["field"]][0]
            y_fields = [second]
            purpose_eff = "composition"
        else:
            # 分组比较/分布：优先箱线+散点；若分组类别 >10 → 水平均值±SD 条形
            chosen_nums = num_mentions if num_mentions else [p["field"] for p in usable_numeric]
            # 分组类别按字典/natural 顺序（保持数据出现顺序，便于阅读）
            if group["unique_count"] > 10:
                chart_type = "bar_error"
                orientation = "h"
                x_field = group["field"]
                y_fields = [chosen_nums[0]]
                notes.append(f"分组类别数 {group['unique_count']} > 10：改用水平均值±SD 条形图（避免箱线图过密），保留全部类别")
                purpose_eff = "comparison"
            else:
                chart_type = "box_strip"
                x_field = group["field"]
                if len(chosen_nums) > 16:
                    extra = chosen_nums[16:]
                    notes.append(f"候选指标 {len(chosen_nums)} 个，单图最多 16 面板：已绘制前 16 个；"
                                 f"余下 {len(extra)} 个（{', '.join(extra)}）统计量完整保留在 stats/summary_stats.csv 与 hypothesis_tests.csv，"
                                 "未静默丢弃")
                    chosen_nums = chosen_nums[:16]
                y_fields = chosen_nums
                purpose_eff = "comparison" if purpose in ("comparison", "auto") else purpose
    else:
        # 无分组：按数值/时间字段决策
        if dt_cols and (dt_mentions or purpose == "trend") and usable_numeric:
            chart_type = "line_series"
            x_field = (dt_mentions or [dt_cols[0]["field"]])[0]
            y_fields = [(num_mentions or [usable_numeric[0]["field"]])[0]]
            purpose_eff = "trend"
        elif target_col is not None and purpose in ("relationship", "multivariate", "auto") and len(predictors) >= 3:
            chart_type = "heatmap_corr"
            x_field = None
            y_fields = [p["field"] for p in usable_numeric]
            purpose_eff = "multivariate"
            notes.append("关系建模：多预测变量与单一目标变量 → 全数值相关矩阵热图（含目标）；"
                         "与目标的 |r| 排序写入图注并另存 stats/correlation_with_target.csv")
        elif target_col is not None and purpose in ("relationship", "multivariate", "auto") and predictors:
            chart_type = "scatter_trend"
            x_field = predictors[0]
            y_fields = [target_col["field"]]
            purpose_eff = "relationship"
            notes.append(f"关系建模：x={predictors[0]}，y={target_col['field']}（目标变量）")
        elif purpose == "multivariate" and len(usable_numeric) >= 3:
            chart_type = "heatmap_corr"
            x_field = None
            y_fields = [p["field"] for p in usable_numeric]
            purpose_eff = "multivariate"
        elif purpose == "relationship" and len(num_mentions) >= 2:
            chart_type = "scatter_trend"
            x_field, y_fields = num_mentions[0], [num_mentions[1]]
            purpose_eff = "relationship"
        elif len(num_mentions) == 1 and purpose in ("distribution", "auto") and len(usable_numeric) >= 1:
            chart_type = "histogram_density"
            x_field = num_mentions[0]
            y_fields = [num_mentions[0]]
            purpose_eff = "distribution"
        elif len(usable_numeric) == 1:
            chart_type = "histogram_density"
            x_field = usable_numeric[0]["field"]
            y_fields = [usable_numeric[0]["field"]]
            purpose_eff = "distribution"
        elif len(usable_numeric) == 2:
            chart_type = "scatter_trend"
            x_field, y_fields = usable_numeric[0]["field"], [usable_numeric[1]["field"]]
            purpose_eff = "relationship"
        elif len(usable_numeric) >= 3:
            chart_type = "heatmap_corr"
            x_field = None
            y_fields = [p["field"] for p in usable_numeric]
            purpose_eff = "multivariate"
        elif len(usable_numeric) == 0:
            return {"schema": "viz-plan/1", "status": "failed",
                    "reason": "没有可用于作图的数值字段（可能整列缺失或均为文本）",
                    "profile_fields": [p["field"] for p in profile]}

    # ---------- 显式图型要求（任务文本点名图型时覆盖自动推断） ----------
    tl_req = (task_text or "").lower()
    CHART_REQ = [
        (("箱线图", "箱式图", "box plot", "boxplot", "box-and-whisker"), "box_strip", "箱线图"),
        (("直方图", "密度图", "histogram", "density plot", "density chart"), "histogram_density", "直方图/密度图"),
        (("散点图", "scatter plot", "scatterplot", "scatter"), "scatter_trend", "散点图"),
        (("热图", "heatmap", "heat map", "相关矩阵", "相关性矩阵", "correlation matrix"), "heatmap_corr", "相关热图"),
        (("折线图", "趋势图", "line chart", "line plot", "line graph"), "line_series", "折线图"),
        (("堆叠图", "堆叠条形", "构成图", "stacked bar", "stacked chart"), "stacked_bar", "堆叠条形图"),
        (("条形图", "柱状图", "均值柱", "bar chart", "bar graph", "column chart", "bar plot"), "bar_error", "均值±SD 条形图"),
    ]
    req_ct, req_word = None, None
    for words, ct_req, label_req in CHART_REQ:
        if any(w in tl_req for w in words):
            req_ct, req_word = ct_req, label_req
            break
    if req_ct is not None and req_ct != chart_type:
        auto_ct = chart_type
        applied = None
        if req_ct == "box_strip" and group is not None and usable_numeric:
            chosen = [p["field"] for p in usable_numeric] if not num_mentions else list(num_mentions)
            chart_type, x_field, y_fields, purpose_eff = "box_strip", group["field"], chosen[:16], "comparison"
            orientation = "v"
            panel_defs = []
            applied = True
        elif req_ct == "bar_error" and group is not None and usable_numeric:
            chosen = [p["field"] for p in usable_numeric] if not num_mentions else list(num_mentions)
            chart_type, x_field, y_fields, purpose_eff = "bar_error", group["field"], [chosen[0]], "comparison"
            orientation = "h" if group["unique_count"] > 10 else "v"
            panel_defs = [{"id": "a", "variable": chosen[0]}]
            applied = True
        elif req_ct == "scatter_trend" and len(usable_numeric) >= 2:
            if target_col is not None and predictors:
                x_field, y_fields = predictors[0], [target_col["field"]]
            elif len(num_mentions) >= 2:
                x_field, y_fields = num_mentions[0], [num_mentions[1]]
            else:
                x_field, y_fields = usable_numeric[0]["field"], [usable_numeric[1]["field"]]
            chart_type, purpose_eff, panel_defs, orientation = "scatter_trend", "relationship", [], "v"
            applied = True
        elif req_ct == "heatmap_corr" and len(usable_numeric) >= 3:
            chart_type, x_field, purpose_eff, panel_defs, orientation = "heatmap_corr", None, "multivariate", [], "v"
            y_fields = [p["field"] for p in usable_numeric]
            applied = True
        elif req_ct == "line_series" and dt_cols and usable_numeric:
            x_field = (dt_mentions or [dt_cols[0]["field"]])[0]
            y_fields = [(num_mentions or [usable_numeric[0]["field"]])[0]]
            chart_type, purpose_eff, panel_defs, orientation = "line_series", "trend", [], "v"
            applied = True
        elif req_ct == "histogram_density" and usable_numeric:
            x_field = (num_mentions or [usable_numeric[0]["field"]])[0]
            y_fields = [x_field]
            chart_type, purpose_eff, panel_defs, orientation = "histogram_density", "distribution", [], "v"
            applied = True
        elif req_ct == "stacked_bar" and len(cat_valid) >= 2:
            x_field = group["field"] if group is not None else cat_valid[0]["field"]
            second = (cat_mentions[1] if len(cat_mentions) >= 2 else
                      next((c["field"] for c in cat_valid if c["field"] != x_field), None))
            if second is not None:
                y_fields = [second]
                chart_type, purpose_eff, panel_defs, orientation = "stacked_bar", "composition", [], "v"
                applied = True
        if applied:
            notes.append(f"任务明确要求图型（{req_word}）→ 采用 {chart_type}（覆盖自动推断 {auto_ct}）")
        else:
            notes.append(f"任务提到图型（{req_word}），但当前数据结构不支持该图型（{auto_ct} 更合适）→ 保留自动选择并在 uncertainty 说明")
            uncertainty.append(f"任务文本提到“{req_word}”，但数据字段（数值 {len(usable_numeric)} 个 / 分类 {len(cat_valid)} 个 / 时间 {len(dt_cols)} 个）不足以直接绘制该图型，已改用 {chart_type} 并在图注说明理由")

    if not y_fields:
        return {"schema": "viz-plan/1", "status": "failed", "reason": "未能确定要绘制的数值字段"}

    # ---------- 面板定义 ----------
    if chart_type in ("box_strip", "bar_error") and not panel_defs:
        for i, yf in enumerate(y_fields):
            panel_defs.append({"id": LETTERS[i], "variable": yf})
    elif chart_type == "bar_error" and orientation == "h":
        panel_defs = [{"id": "a", "variable": y_fields[0]}]
    elif chart_type == "scatter_trend":
        panel_defs = [{"id": "a", "variable": y_fields[0]}]
    elif chart_type in ("heatmap_corr",):
        panel_defs = [{"id": "a", "variable": None}]
    elif chart_type == "line_series":
        panel_defs = [{"id": "a", "variable": y_fields[0]}]
    elif chart_type == "histogram_density":
        panel_defs = [{"id": "a", "variable": y_fields[0]}]
    elif chart_type == "stacked_bar":
        panel_defs = [{"id": "a", "variable": y_fields[0]}]

    # 标签
    x_lab = lab(x_field) if x_field else None
    panel_labels = []
    for pd in panel_defs:
        if pd.get("variable"):
            L = lab(pd["variable"])
            unit_txt = f"{L['display']} ({L['unit']})" if L.get("unit") else f"{L['display']} (unit: not specified in source)"
            if pd.get("filter_value") is not None:
                title_base = f"{pd['filter_value']}"
            else:
                title_base = f"{L['display']}"
            panel_labels.append({
                "id": pd["id"], "variable": pd["variable"], "display": L["display"],
                "ylabel": unit_txt, "title_base": title_base,
                "unit": L.get("unit"), "unit_unknown": L.get("unit_unknown", True),
                "label_zh": L.get("label_zh"),
            })
        else:
            panel_labels.append({"id": pd["id"], "variable": None, "display": "Correlation",
                                 "ylabel": "Variable", "title_base": "Correlation", "unit": None,
                                 "unit_unknown": False})

    varlabels = {f: lab(f)["display"] for f in (y_fields or [])}
    if chart_type == "heatmap_corr":
        # 热图：每个数值变量一个显示名（字典英文标签优先），面板只占位
        panel_labels = [{"id": "a", "variable": y_fields[0] if y_fields else None,
                         "display": "Correlation matrix", "ylabel": "Variable",
                         "title_base": "Correlation matrix", "unit": None, "unit_unknown": False}]
    elif chart_type == "stacked_bar":
        cat_disp = lab(y_fields[0])["display"]
        panel_labels = [{"id": "a", "variable": y_fields[0], "display": cat_disp,
                         "ylabel": "Percentage of samples (%)", "title_base": cat_disp,
                         "unit": "%", "unit_unknown": False}]
    n_panels = len(panel_defs)
    if n_panels <= 1:
        layout, width_mm, height_mm = "single", T.SINGLE_COL_MM, 82.0
        if chart_type == "line_series":
            height_mm = 86.0
        elif chart_type == "scatter_trend":
            height_mm = 84.0
        elif chart_type == "heatmap_corr":
            height_mm = 108.0
    elif n_panels == 2:
        layout, width_mm, height_mm = "1x2", T.DOUBLE_COL_MM, 78.0
    elif n_panels == 3:
        layout, width_mm, height_mm = "1x3", T.DOUBLE_COL_MM, 72.0
    elif n_panels <= 4:
        layout, width_mm, height_mm = "2x2", T.DOUBLE_COL_MM, 132.0
    elif n_panels <= 6:
        layout, width_mm, height_mm = "2x3", T.DOUBLE_COL_MM, 190.0
    else:
        # 多指标（如 Wine 13 项化学指标）：紧凑小多图网格覆盖全部指标，不截断
        gcols = 3 if n_panels <= 9 else 4
        grows = int(math.ceil(n_panels / gcols))
        layout, width_mm = f"grid{gcols}", T.DOUBLE_COL_MM
        height_mm = round(24.0 + grows * 50.0, 1)
        notes.append(f"{n_panels} 个指标采用 {grows}×{gcols} 小多图网格（全部指标均绘制，画布 "
                     f"{width_mm:.0f}×{height_mm:.0f} mm，最小字号 ≥7 pt）")
    if chart_type in ("heatmap_corr",):
        nvar = len(y_fields)
        layout = "single"
        width_mm = max(T.SINGLE_COL_MM, 170.0 if nvar > 6 else 120.0)
        height_mm = 130.0 if nvar > 6 else 108.0
    if chart_type == "bar_error" and orientation == "h":
        layout = "single_h"
        width_mm = T.SINGLE_COL_MM
        ng = group["unique_count"] if group else 8
        height_mm = max(72.0, min(240.0, 22.0 + 5.4 * ng))

    # 导出规格：从任务文本读取 dpi / 栏宽偏好（不命中用默认）
    png_dpi = T.PNG_DPI
    if "600 dpi" in task_text.lower() or "600dpi" in task_text.lower():
        png_dpi = 600
    if "单栏" in task_text or "single column" in task_text.lower():
        width_mm = T.SINGLE_COL_MM
    elif "双栏" in task_text and n_panels <= 1:
        width_mm = T.DOUBLE_COL_MM

    # 标题
    grp_lab = lab(x_field)["display"] if group is not None else (x_lab["display"] if x_lab else "")
    if chart_type == "box_strip":
        if len(panel_labels) == 1:
            title = f"{panel_labels[0]['display']} by {grp_lab}"
        else:
            title = f"Distribution of measurements by {grp_lab}"
    elif chart_type == "bar_error":
        title = f"{panel_labels[0]['display']} by {grp_lab}"
    elif chart_type == "scatter_trend":
        title = f"{panel_labels[0]['display']} vs {x_lab['display'] if x_lab else ''}"
    elif chart_type == "line_series":
        title = f"{panel_labels[0]['display']} over {x_lab['display'] if x_lab else ''}"
    elif chart_type == "histogram_density":
        title = f"Distribution of {panel_labels[0]['display']}"
    elif chart_type == "heatmap_corr":
        title = "Correlation matrix of numeric variables"
    elif chart_type == "stacked_bar":
        title = f"Composition by {grp_lab}"
    else:
        title = panel_labels[0]["display"] if panel_labels else "Figure"

    # 选择理由与被拒图型（评审可读）
    selection = _selection_block(chart_type, purpose_eff, panel_labels, group, orientation)

    # 误差线/统计约定
    if chart_type == "box_strip":
        stats_cfg = {"test": "auto", "alpha": 0.05, "pairwise": "holm",
                     "box": "median, IQR(Q1-Q3)", "whisker": "1.5xIQR",
                     "points": "all valid observations (deterministic jitter)",
                     "error_bar": {"type": "box_and_whisker",
                                   "definition": "中位线=中位数；箱体=IQR(Q1–Q3)；须线=1.5×IQR；散点为全部有效观测"}}
    elif chart_type == "bar_error":
        stats_cfg = {"test": "auto", "alpha": 0.05, "error_bar": {"type": "SD",
                     "definition": "误差线 = ±1 SD（标准差）"}, "baseline_zero": True}
    elif chart_type == "scatter_trend":
        stats_cfg = {"correlation": ["pearson", "spearman"], "ci_level": 0.95,
                     "trend": "OLS linear fit with 95% CI band (t-based)",
                     "error_bar": {"type": "95% CI band", "definition": "回归线 95% 置信带"}}
    elif chart_type == "heatmap_corr":
        stats_cfg = {"correlation": "pearson_with_spearman_check", "color_range": [-1.0, 1.0],
                     "error_bar": {"type": "none", "definition": "热图不适用误差线；格内为相关系数"}}
    elif chart_type == "line_series":
        stats_cfg = {"aggregate": "mean ± SD across replicates at each x", "alpha": 0.05,
                     "error_bar": {"type": "SD", "definition": "每个 x 处的误差线/带 = ±1 SD（重复观测）"}}
    elif chart_type == "histogram_density":
        stats_cfg = {"bins": "auto (Freedman-Diaconis 或 Sturges，8–30)",
                     "error_bar": {"type": "none", "definition": "直方图不适用误差线；柱高=频数"}}
    else:
        stats_cfg = {"test": "chi2_independence", "alpha": 0.05,
                     "error_bar": {"type": "none", "definition": "堆叠条形图不适用误差线"}}

    # 配色/形状分配依据最终类别
    plan = {
        "schema": "viz-plan/1",
        "status": "ok",
        "case_id": inv.get("case_id", "unknown"),
        "question": task_text.strip()[:1000],
        "language": "zh" if V.has_cjk(task_text) else "en",
        "purpose": purpose_eff,
        "purpose_scores": purpose_scores,
        "chart_type": chart_type,
        "chart_type_zh": CHART_ZH.get(chart_type, chart_type),
        "orientation": orientation,
        "format": "long" if long_facet else "wide",
        "figure": {"id": "fig1", "layout": layout, "n_panels": n_panels,
                   "width_mm": round(width_mm, 1), "height_mm": round(height_mm, 1)},
        "variables": {
            "x": x_field,
            "y": y_fields,
            "group": group["field"] if group else None,
            "facet": long_facet["field"] if long_facet else None,
            "target": (target_col["field"] if (target_col is not None and chart_type in ("heatmap_corr", "scatter_trend")) else None),
            "panels": panel_defs,
        },
        "labels": {
            "title": title,
            "variable_labels": varlabels,
            "x": (f"{x_lab['display']}" if x_lab else ""),
            "x_axis": (None if x_lab is None else _x_axis_label(x_lab, group, x_field, chart_type)),
            "axis_notes": [],
            "panels": panel_labels,
            "legend_title": x_lab["display"] if (x_lab and chart_type in ("box_strip", "bar_error", "stacked_bar")) else "Group",
        },
        "stats": stats_cfg,
        "style": {
            "theme": "accessible-light", "palette": "okabe-ito", "font": "auto",
            "font_sizes_pt": T.FONT_SIZES, "min_font_pt": T.MIN_FONT_PT,
            "linewidth_pt": T.LINEWIDTH, "min_linewidth_pt": T.MIN_LINEWIDTH_PT,
            "grid_axis": "y", "spines": "left+bottom", "jitter": "deterministic",
            "seed": T.SEED,
        },
        "export": {"formats": ["svg", "png", "pdf"], "png_dpi": png_dpi,
                   "svg_text_as_text": True, "pdf_fonttype": 42,
                   "width_mm": round(width_mm, 1), "height_mm": round(height_mm, 1)},
        "selection": selection,
        "notes": notes,
        "uncertainty": uncertainty,
        "source": {"table": prep.get("source"), "table_kind": prep.get("source_kind"),
                   "terminal": prep.get("table"), "rows_raw": prep.get("raw_rows"),
                   "rows_analysis": prep.get("analysis_rows")},
    }
    return plan



def _x_axis_label(x_lab: dict, group: dict | None, x_field: str, chart_type: str) -> str:
    """分类分组轴不需要单位后缀；连续/时间轴给单位，未声明单位时如实标注而不编造。"""
    is_cat = (group is not None and group.get("field") == x_field) or chart_type in ("box_strip", "bar_error", "stacked_bar")
    if is_cat or chart_type in ("line_series", "histogram_density"):
        return x_lab["display"]
    if x_lab.get("unit"):
        return f"{x_lab['display']} ({x_lab['unit']})"
    return f"{x_lab['display']} (unit: not specified in source)"


def _selection_block(chart_type: str, purpose: str, panel_labels: list[dict], group: dict | None,
                     orientation: str) -> dict:
    ns = len(panel_labels)
    var_txt = ", ".join(p["display"] for p in panel_labels[:6]) + ("…" if ns > 6 else "")
    if chart_type == "box_strip":
        why = [f"数据结构：连续变量（{var_txt}）× 无序分类分组（{group['field'] if group else 'n/a'}，"
               f"{group['unique_count'] if group else 'n/a'} 类）",
               "分析目的：分组比较/分布差异 —— 需要同时看到中心位置、离散程度与个体观测",
               "箱线图显示中位数与 IQR、须线显示 1.5×IQR 范围，叠加个体散点保留分布形状与离群点，"
               "不因均值条形图掩盖偏态或多峰",
               f"多指标用 {ns} 个面板共享分组轴、各自独立纵轴并带单位，避免量纲差异大的指标硬塞双轴"]
        rejected = [
            {"type": "pie", "reason": "分类无序且目标是分布比较而非构成：角度/面积会夸大差异，读者无法读出中位数与离散度"},
            {"type": "bar_without_error", "reason": "只画均值看不出组内离散、偏态与离群点，容易把重叠的组误判为有差异"},
            {"type": "dual_axis", "reason": "多指标量纲不同应用分面/小多图，而不是左右双轴制造伪相关"},
            {"type": "3d_or_truncated_bar", "reason": "3D 透视与截断基线的柱形都会扭曲长度/面积编码"},
        ]
    elif chart_type == "bar_error":
        why = [f"连续变量（{var_txt}）× 分类分组（{group['field'] if group else 'n/a'}，"
               f"{group['unique_count'] if group else 'n/a'} 类）",
               "类别较多（>10）→ 水平条形 + 均值±SD + 个体散点，保证类别标签不重叠、可读",
               "柱从 0 基线起算，避免截断柱长夸大组间差异；误差线明确为 SD 并叠加原始观测"]
        rejected = [
            {"type": "pie", "reason": "无序分类比较不应用角度/面积编码"},
            {"type": "vertical_bar", "reason": f"类别数 {group['unique_count'] if group else 'n/a'} 过多，竖放标签会重叠不可读"},
            {"type": "box_only", "reason": "类别多时箱线图主体过密，水平均值±SD 更紧凑且保留个体点"},
        ]
    elif chart_type == "scatter_trend":
        why = ["数据结构：两个连续变量",
               "分析目的：相关/关系 —— 散点保留全部观测对，回归线给趋势方向与幅度，95% 置信带表示拟合不确定性",
               "同时报告 Pearson r（含 Fisher z 95% CI）与 Spearman ρ 稳健性对照，并检查线性/正态前提",
               "若 x 跨度超过 100 倍且全为正，自动使用 log10 横轴并明确标注（避免把对数轴当线性轴）"]
        rejected = [
            {"type": "bar", "reason": "连续-连续关系应按位置（散点）编码，分组求均值柱会丢失配对信息"},
            {"type": "dual_axis", "reason": "双轴会制造任意缩放下的伪相关"},
            {"type": "pie", "reason": "不适用连续变量关系"},
        ]
    elif chart_type == "heatmap_corr":
        why = ["数据结构：≥3 个连续变量（多变量）",
               "分析目的：多变量关联概览 —— 相关矩阵热图用颜色+数值双编码，色标固定 [-1,1] 且标注系数",
               "用色盲友好的发散配色（负=蓝、零=白、正=朱红）并标注每个格子的相关系数，避免只靠颜色"]
        rejected = [
            {"type": "scatter_matrix", "reason": f"{len(panel_labels)} 个变量两两散点矩阵面板过多、单栏不可读，热图更紧凑"},
            {"type": "bar", "reason": "相关是成对对称关系，条形图不适合表达矩阵结构"},
        ]
    elif chart_type == "line_series":
        why = ["数据结构：有序/时间 x + 连续 y",
               "分析目的：趋势 —— 折线保持 x 的顺序连续性；有重复观测时每点画均值±SD 误差线/带并说明重复数",
               "用点标记+线型同时编码系列，色盲/灰度可辨"]
        rejected = [
            {"type": "parallel_bars", "reason": "把有序/时间序列画成并列柱会割裂连续性、掩盖趋势形状"},
            {"type": "dual_axis", "reason": "双轴缩放会制造虚假的同步/反向走势"},
        ]
    elif chart_type == "histogram_density":
        why = ["数据结构：单个连续变量",
               "分析目的：分布 —— 直方图显示频数形状（自动 bin 宽，8–30 箱），核密度曲线辅助看峰态",
               "图中标注 n、缺失排除数与 bin 规则；不把不同量纲变量混在一个坐标轴"]
        rejected = [
            {"type": "pie", "reason": "连续变量分布不能用饼图的角度编码"},
            {"type": "bar_of_means", "reason": "单个连续变量没有分组均值可画，均值柱会隐藏双峰/偏态"},
        ]
    else:  # stacked_bar
        why = ["数据结构：两个分类变量",
               "分析目的：构成/占比 —— 堆叠条形展示各构成比例，段内/段旁标注百分比并给出总 n",
               "使用色盲友好配色 + 纹理冗余，避免用饼图的角度判断占比"]
        rejected = [
            {"type": "pie", "reason": "饼图角度判断精度差、类别多时不可读；构成比较用堆叠条形更准确"},
            {"type": "3d_pie", "reason": "3D 透视会扭曲面积/角度"},
        ]
    return {"recommended": chart_type, "recommended_zh": CHART_ZH.get(chart_type, chart_type),
            "why": why, "rejected": rejected,
            "purpose": purpose,
            "rule_source": "references/chart-selection.md"}


def normalize_external(plan: dict, auto: dict) -> dict:
    """把 Agent 传入的精简计划合并进自动计划（支持 x/y/group 简写）。"""
    p = copy.deepcopy(auto)
    if not isinstance(plan, dict):
        return p
    # 简写字段
    if "chart_type" in plan:
        p["chart_type"] = plan["chart_type"]
        p["chart_type_zh"] = CHART_ZH.get(p["chart_type"], p["chart_type"])
    if "x" in plan:
        p.setdefault("variables", {})["x"] = plan["x"]
    if "y" in plan:
        yy = plan["y"]
        p.setdefault("variables", {})["y"] = yy if isinstance(yy, list) else [yy]
    if "group" in plan:
        p.setdefault("variables", {})["group"] = plan["group"]
    for k in ("purpose", "orientation", "notes", "uncertainty", "language"):
        if k in plan:
            p[k] = plan[k]
    if "title" in plan:
        p.setdefault("labels", {})["title"] = plan["title"]
    for sec in ("figure", "labels", "stats", "style", "export", "selection", "variables"):
        if isinstance(plan.get(sec), dict):
            p.setdefault(sec, {}).update(plan[sec])
    # 若外部改了 y，重建面板/标签
    ylist = (p.get("variables") or {}).get("y") or []
    if plan.get("chart_type") or plan.get("y"):
        if p["chart_type"] not in ("heatmap_corr",) and ylist and len(ylist) != len((p.get("variables") or {}).get("panels") or []):
            p["variables"]["panels"] = [{"id": LETTERS[i], "variable": y} for i, y in enumerate(ylist)]
    if isinstance(plan.get("panels"), list):
        p["variables"]["panels"] = plan["panels"]
    p["external_overrides"] = sorted(plan.keys())
    return p


def validate_plan(plan: dict) -> list[str]:
    errs = []
    if plan.get("status") == "failed":
        return [plan.get("reason", "plan failed")]
    cols = set(plan.get("_columns") or [])
    ct = plan.get("chart_type")
    if ct not in CHART_ZH:
        errs.append(f"未知 chart_type: {ct}")
    v = plan.get("variables") or {}
    if ct == "heatmap_corr":
        if len(v.get("y") or []) < 2:
            errs.append("heatmap_corr 至少需要 2 个数值字段")
    else:
        if not v.get("y"):
            errs.append("缺少要绘制的数值字段 y")
        if v.get("x") is None and ct not in ("histogram_density",):
            errs.append("缺少 x 字段（分组/自变量/时间）")
    if cols:
        for f in [v.get("x"), v.get("group"), v.get("facet")] + list(v.get("y") or []):
            if f and f not in cols:
                errs.append(f"计划引用的字段不存在: {f}")
    if not (plan.get("labels") or {}).get("panels"):
        errs.append("labels.panels 为空（缺少面板定义）")
    return errs


def make_plan(work_dir: str, external_plan: str | None = None) -> dict:
    work_dir = os.path.abspath(work_dir)
    prep = V.read_json(os.path.join(work_dir, "prepare_report.json"), {}) or {}
    auto = build_auto_plan(work_dir)
    if isinstance(auto, dict) and auto.get("status") == "ok":
        auto["_columns"] = list(prep.get("columns") or [])
    plan = auto
    if external_plan:
        ext = V.read_json(external_plan, None)
        if not isinstance(ext, dict):
            sys.exit(f"无法读取外部计划 JSON: {external_plan}")
        plan = normalize_external(ext, auto)
        plan["_columns"] = list(prep.get("columns") or [])
    errs = validate_plan(plan)
    if errs and plan.get("status") == "ok":
        plan["status"] = "failed"
        plan["reason"] = "; ".join(errs)
        plan["validation_errors"] = errs
    plan.pop("_columns", None)
    if plan.get("status") == "ok":
        # 统一 checklist：数值字段存在性与单位未知提示
        for pl in plan["labels"]["panels"]:
            if pl.get("unit_unknown") and pl.get("variable"):
                msg = f"字段 {pl['variable']} 在输入字典/任务材料中未声明单位，纵轴标注为 'unit not specified in source'，不编造单位"
                if msg not in plan["uncertainty"]:
                    plan["uncertainty"].append(msg)
    V.write_json(os.path.join(work_dir, "plot_plan.json"), plan)
    return plan


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True)
    ap.add_argument("--plan", help="Agent 审阅/覆盖后的计划 JSON")
    a = ap.parse_args()
    plan = make_plan(a.work, a.plan)
    if plan.get("status") != "ok":
        print(f"[plan] 计划失败: {plan.get('reason')}")
        sys.exit(3)
    print(f"[plan] {plan['chart_type']}（{plan['chart_type_zh']}），{plan['figure']['n_panels']} 个面板，"
          f"图幅 {plan['figure']['width_mm']}×{plan['figure']['height_mm']} mm，DPI {plan['export']['png_dpi']}")
    print(f"[plan] 推荐理由: {plan['selection']['why'][0]}")
    print(f"[plan] 被拒图型: " + "; ".join(f"{r['type']}={r['reason'][:28]}" for r in plan['selection']['rejected']))


if __name__ == "__main__":
    main()
