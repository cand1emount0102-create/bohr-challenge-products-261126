#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一键端到端：发现输入 → 数据口径确认 → 图型计划 → 统计 → 渲染 → 图注/编码 → 契约落位 → 独立复核。

用法:
    python "$SKILL_DIR/scripts/run_case.py" --input /input --work work --out output
可选:
    --plan my_plan.json     Agent 审阅/覆盖后的作图计划（不传则按数据结构×分析目的自动规划）
    --keep-duplicates       真实实验重复场景：重复行只标记不去重
退出码: 0 成功（status=success 或 partial）/ 3 失败（status=failed）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vizlib as V  # noqa: E402
import discover_inputs  # noqa: E402
import prepare_data  # noqa: E402
import plan_chart  # noqa: E402
import compute_stats  # noqa: E402
import render_figures  # noqa: E402
import make_caption  # noqa: E402
import verify_figure  # noqa: E402
import align_contract  # noqa: E402


def _clean_out(out_dir: str):
    V.ensure_dir(out_dir)
    for d in ("figures", "data", "stats", "code"):
        p = os.path.join(out_dir, d)
        if os.path.isdir(p):
            shutil.rmtree(p)
    for n in ("caption.md", "encoding.json", "chart_selection.json", "verification.json",
              "data_prep_report.md", "usage.md", "result.json", "_contract_report.json",
              "figure_meta.json"):
        p = os.path.join(out_dir, n)
        if os.path.isfile(p):
            os.remove(p)


def _digest_stats(stats: dict) -> dict:
    out = {"chart_type": stats.get("chart_type"), "panels": {}}
    for pid, blk in (stats.get("panels") or {}).items():
        if "groups" in blk and "test" in blk:
            t = blk.get("test") or {}
            es = t.get("effect_size") or {}
            out["panels"][pid] = {
                "variable": blk.get("variable"), "n_valid": blk.get("n_valid"),
                "groups": [{"group": g.get("group"), "n": g.get("n"), "median": g.get("median"),
                            "mean": g.get("mean"), "sd": g.get("sd"), "iqr": g.get("iqr")} for g in blk.get("groups") or []],
                "test": {"name": t.get("name"), "statistic": t.get("statistic"), "p": t.get("p"),
                         "effect_size": es, "method_zh": t.get("method_zh")},
                "pairwise": t.get("pairwise") or [],
            }
        elif "pearson_r" in blk or "note" in blk:
            out["panels"][pid] = {k: blk.get(k) for k in (
                "x", "y", "n", "pearson_r", "pearson_p", "pearson_ci_low", "pearson_ci_high",
                "spearman_rho", "spearman_p", "ols_slope", "ols_intercept", "r_squared", "note")}
            if blk.get("by_group"):
                out["panels"][pid]["by_group"] = blk["by_group"]
        elif "matrix" in blk:
            out["panels"][pid] = {"variables": blk["variables"], "method": blk.get("method"),
                                  "color_range": blk.get("color_range"),
                                  "matrix": blk.get("matrix"), "n_pairs": blk.get("n_pairs"),
                                  "target": blk.get("target"),
                                  "target_correlations": blk.get("target_correlations")}
        elif "series" in blk:
            out["panels"][pid] = {"x": blk.get("x"), "y": blk.get("y"),
                                  "series": [{"series": s.get("series"), "n_valid": s.get("n_valid"),
                                              "trend": s.get("trend"),
                                              "points": s.get("points")} for s in blk["series"]]}
        elif "bin_edges" in blk or "desc" in blk:
            out["panels"][pid] = {k: blk.get(k) for k in ("variable", "n_valid", "n_missing_excluded", "n_bins",
                                                          "bins_rule", "bin_edges", "counts", "desc")}
        elif "counts" in blk and "groups" in blk:
            out["panels"][pid] = {k: blk.get(k) for k in ("group", "category", "groups", "categories",
                                                          "counts", "n_total", "chi2")}
    return out


def _summary_text(plan: dict, stats: dict, prep: dict, verify_rep: dict) -> str:
    ct = plan.get("chart_type")
    acct = prep.get("row_accounting") or {}
    parts = [f"图型：{plan.get('chart_type_zh') or ct}（{ct}）；图幅 {plan['figure']['width_mm']}×{plan['figure']['height_mm']} mm，"
             f"输出 SVG(可编辑文字)+PNG {plan['export']['png_dpi']} dpi+PDF(嵌入字体)。"]
    for pid, blk in (stats.get("panels") or {}).items():
        if "groups" in blk and "test" in blk:
            t = blk.get("test") or {}
            es = t.get("effect_size") or {}
            if t.get("name") in ("descriptive_only", "unavailable", None):
                parts.append(f"面板({pid}) {blk.get('variable')}: 有效 n={blk.get('n_valid')}，仅描述统计。")
            else:
                es_name = {"eta_squared": "η²", "epsilon_squared": "ε²", "cohen_d": "Cohen's d",
                           "rank_biserial_r": "r_rb"}.get(es.get("name"), es.get("name"))
                val = f" = {es['value']:.3f}" if isinstance(es.get("value"), (int, float)) else ""
                parts.append(f"面板({pid}) {blk.get('variable')}: 有效 n={blk.get('n_valid')}，"
                             f"{t.get('name')} {V.fmt_p(t.get('p'))}，{es_name}{val}。")
        elif blk.get("pearson_r") is not None:
            parts.append(f"面板({pid}) {blk.get('y')} vs {blk.get('x')}: n={blk.get('n')}，Pearson r={blk['pearson_r']:.3f}"
                         f"（{V.fmt_p(blk.get('pearson_p'))}），Spearman ρ={blk.get('spearman_rho'):.3f}，R²={blk.get('r_squared'):.3f}。")
        elif "matrix" in blk:
            _x = f"相关矩阵 {len(blk['variables'])} 个变量，Pearson r 色标固定 [-1,1]，格内标注系数。"
            if blk.get("target_correlations"):
                _top = "、".join(f"{d['variable']}(r={d['r']:.2f})" for d in blk["target_correlations"][:3])
                _x += f" 与目标变量 {blk.get('target')} 的 |r| 前三：{_top}。"
            elif blk.get("matrix"):
                _vs = blk["variables"]; _mat = blk["matrix"]; _best = (0.0, None)
                for _i in range(len(_vs)):
                    for _j in range(_i + 1, len(_vs)):
                        _r = float(_mat[_i][_j])
                        if abs(_r) > _best[0]:
                            _best = (abs(_r), f"{_vs[_i]} vs {_vs[_j]} r={_r:.2f}")
                if _best[1]:
                    _x += f" 绝对相关最强的一对：{_best[1]}。"
            parts.append(_x)
        elif "series" in blk:
            parts.append(f"折线面板({pid})：{len(blk['series'])} 个系列，均值±SD。")
        elif "counts" in blk:
            parts.append(f"直方图面板({pid}) n={blk.get('n_valid')}，{blk.get('n_bins')} 箱（{blk.get('bins_rule')}）+ KDE。")
        elif "groups" in blk and "counts" in blk:
            parts.append(f"堆叠构成 n={blk.get('n_total')}。")
    # 主要发现（数据驱动、只陈述图上可核对的事实，不作因果推断）
    _find = []
    for pid, blk in (stats.get("panels") or {}).items():
        if "groups" in blk and "test" in blk and blk.get("groups"):
            _gs = [g for g in blk["groups"] if g.get("median") is not None]
            if len(_gs) >= 2:
                _hi = max(_gs, key=lambda g: g["median"]); _lo = min(_gs, key=lambda g: g["median"])
                if _hi["group"] != _lo["group"]:
                    _find.append(f"({pid}) {blk.get('variable')} 中位数最高组 {_hi['group']}（{_hi['median']:.3g}）"
                                 f"、最低组 {_lo['group']}（{_lo['median']:.3g}）")
        elif blk.get("pearson_r") is not None:
            _d = "正" if blk["pearson_r"] >= 0 else "负"
            _find.append(f"({pid}) {blk.get('y')} 与 {blk.get('x')} 呈{_d}相关 r={blk['pearson_r']:.3f}（R²={blk.get('r_squared', float('nan')):.3f}）")
    if _find:
        _prefix = (f"主要发现（前 {min(6, len(_find))} 项，共 {len(_find)} 个面板；仅为描述性事实、不代表因果）："
                   if len(_find) > 6 else "主要发现（描述性事实、不代表因果）：")
        parts.append(_prefix + "；".join(_find[:6]) + "。")
    parts.append(f"数据口径：原始 {acct.get('raw_rows')} 行，去重 {acct.get('dropped_duplicates', 0)} 行后分析 {acct.get('kept_analysis_rows')} 行；"
                 f"缺失 blank={prep.get('missing_total', {}).get('blank', 0)} / sentinel={prep.get('missing_total', {}).get('sentinel', 0)} 格，"
                 "不插补、按变量成对排除；异常值只标记不删除。")
    parts.append(f"独立复核：{verify_rep.get('n_pass')}/{verify_rep.get('n_total')} 通过，all_pass={verify_rep.get('all_pass')}。")
    return "".join(parts)


def run_case(input_dir: str, work_dir: str, out_dir: str, plan_path: str | None = None,
             keep_duplicates: bool = False) -> dict:
    input_dir, work_dir, out_dir = (os.path.abspath(p) for p in (input_dir, work_dir, out_dir))
    V.ensure_dir(input_dir); V.ensure_dir(work_dir); _clean_out(out_dir)

    # 1 发现输入
    inv = discover_inputs.run(input_dir, work_dir)
    case_rel = inv.get("case_path")
    case_path = os.path.join(input_dir, case_rel) if case_rel else None
    case = V.read_json(case_path, {}) if case_path and os.path.isfile(case_path) else {}
    if not isinstance(case, dict):
        case = {}
    if not case.get("case_id"):
        case["case_id"] = inv.get("case_id") or "unknown"
    if case_path:
        case["__path__"] = case_path

    # 2 数据口径
    prep = prepare_data.prepare(work_dir, keep_duplicates=keep_duplicates)
    if prep.get("status") != "ok":
        return _fail(case, work_dir, out_dir, f"输入表不可用: {prep.get('reason')}")

    # 3 计划
    plan = plan_chart.make_plan(work_dir, plan_path)
    if plan.get("status") != "ok":
        return _fail(case, work_dir, out_dir, f"作图计划失败: {plan.get('reason')}")

    # 4 统计
    stats = compute_stats.compute(work_dir)
    if stats.get("status") != "ok":
        return _fail(case, work_dir, out_dir, f"统计计算失败: {stats.get('reason')}")

    # 5 渲染
    meta = render_figures.render(os.path.join(work_dir, "prepared_data.csv"),
                                 os.path.join(work_dir, "plot_plan.json"),
                                 os.path.join(work_dir, "stats.json"), out_dir)
    if meta.get("status") != "ok":
        return _fail(case, work_dir, out_dir, f"渲染失败: {meta.get('reason')}")

    # 6 发布数据与代码
    data_dir = V.ensure_dir(os.path.join(out_dir, "data"))
    shutil.copyfile(os.path.join(work_dir, "prepared_data.csv"), os.path.join(data_dir, "plot_data.csv"))
    for n in ("change_log.csv", "dropped_rows.csv", "missing_report.csv", "duplicate_flags.csv"):
        src = os.path.join(work_dir, n)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(data_dir, n))
    code_dir = V.ensure_dir(os.path.join(out_dir, "code"))
    for n in ("render_figures.py", "theme.py"):
        shutil.copyfile(os.path.join(HERE, n), os.path.join(code_dir, n))
    shutil.copyfile(os.path.join(work_dir, "plot_plan.json"), os.path.join(code_dir, "plot_plan.json"))
    sdir = V.ensure_dir(os.path.join(out_dir, "stats"))
    shutil.copyfile(os.path.join(work_dir, "stats.json"), os.path.join(sdir, "summary_stats.json"))

    # 7 图注/编码/文档/统计 CSV
    cap = make_caption.make(work_dir, out_dir)
    if cap.get("status") != "ok":
        return _fail(case, work_dir, out_dir, f"图注生成失败: {cap.get('reason')}")
    enc = V.read_json(os.path.join(out_dir, "encoding.json"), {})
    caption_text = V.read_text(os.path.join(out_dir, "caption.md"))

    # 8 组装 values（写入 result.json 后再独立复核契约字段）
    changes_rows = []
    cl_path = os.path.join(out_dir, "data", "change_log.csv")
    if os.path.isfile(cl_path):
        import csv as _csv
        with open(cl_path, encoding="utf-8", newline="") as f:
            changes_rows = list(_csv.DictReader(f))
    first_loc = ""
    # 源表定位来自 prepared_data 首列
    try:
        import csv as _csv
        with open(os.path.join(data_dir, "plot_data.csv"), encoding="utf-8") as f:
            r0 = list(_csv.DictReader(f))
        if r0:
            first_loc = r0[0].get("_source_row", "")
    except Exception:
        pass

    outputs_rel = []
    for base, _, names in os.walk(out_dir):
        for n in names:
            rel = V.relpath(os.path.join(base, n), out_dir)
            if rel not in ("result.json", "_contract_report.json", "verification.json"):
                outputs_rel.append(rel)
    outputs_rel.sort()
    code_manifest = []
    for rel in ("code/render_figures.py", "code/theme.py", "code/plot_plan.json"):
        p = os.path.join(out_dir, rel)
        if os.path.isfile(p):
            code_manifest.append({"path": rel, "sha256": V.sha256_file(p)})

    uncertainty = list(plan.get("uncertainty") or [])
    acct = prep.get("row_accounting") or {}
    if acct.get("dropped_duplicates"):
        uncertainty.append(
            f"检测到 {acct.get('dropped_duplicates')} 行完全重复并按‘保留首次出现’去重（逐行登记于 data/dropped_rows.csv）；"
            "若该重复是真实实验重复而非转写重复，请用 --keep-duplicates 复跑（只标记不去重），图中 n 会相应增加。")
    kept_dups = int(prep.get("kept_duplicates") or 0)
    if acct.get("dropped_duplicates", 0) == 0 and kept_dups > 0:
        uncertainty.append(
            f"检测到 {kept_dups} 行完全重复记录；按当前口径（{prep.get('duplicate_policy_source') or prep.get('duplicate_policy')}）"
            "仅标记未删除，重复观测保留在分析集（各组 n 包含这些行）。若确认属于转写/存储重复而非真实重复观测，"
            "请在数据字典 QC 规则中声明去重或改用默认宽表口径复跑。")
    if (prep.get("missing_total") or {}).get("sentinel") or (prep.get("missing_total") or {}).get("blank"):
        uncertainty.append(
            f"缺失单元格（blank={(prep.get('missing_total') or {}).get('blank')}，sentinel={(prep.get('missing_total') or {}).get('sentinel')}）"
            "已判为缺失并按变量成对排除，未做任何插补；图中各面板 n 已相应减少（非完整数据点不参与计算与误差线）。")
    if (meta.get("warnings") or []):
        uncertainty.extend(meta.get("warnings"))
    if (meta.get("notes") or []):
        uncertainty.extend(meta.get("notes"))
    provenance = {
        "input_files": inv.get("hashes"),
        "table": plan["source"].get("table"),
        "table_kind": plan["source"].get("table_kind"),
        "terminal": plan["source"].get("terminal"),
        "rows_raw": acct.get("raw_rows"), "rows_analysis": acct.get("kept_analysis_rows"),
        "first_row_locator": first_loc,
        "dictionary_files": inv.get("dictionary_files") or [],
        "rule_ids": ["R01_detect_missing", "R02_normalize_datetime", "R03_normalize_category",
                     "R04_drop_exact_duplicate", "R05_sentinel_is_missing", "R06_outlier_flag_only"],
        "preparation": prep.get("row_accounting"),
        "missing_total": prep.get("missing_total"),
        "changes_count": prep.get("changes_count"),
    }

    def build_values(status_tentative: str, verify_summary: dict | None) -> dict:
        return {
            "case_id": case.get("case_id"),
            "status": status_tentative,
            "figures": meta.get("files") or [],
            "code": "code/render_figures.py",
            "caption": "caption.md",
            "caption_text": caption_text,
            "encoding": enc,
            "chart_selection": V.read_json(os.path.join(out_dir, "chart_selection.json"), {}),
            "statistics": _digest_stats(stats),
            "data_preparation": provenance,
            "verification": verify_summary or {"status": "pending"},
            "sources": [
                {"locator": f"{plan['source'].get('table')}#{first_loc or 'L2'}",
                 "claim": "作图所用的原始数据行（清洗后分析集见 data/plot_data.csv，_source_row 逐行可回查）"},
                {"locator": "data/change_log.csv", "claim": "分类/日期逐格归一记录（old→new+rule_id+源行定位）"},
                {"locator": "data/dropped_rows.csv", "claim": "完全重复行删除记录（保留行与删除行 locator）"},
                {"locator": "data/missing_report.csv", "claim": "blank/sentinel 缺失状态逐格登记（未插补）"},
                {"locator": "stats/summary_stats.json", "claim": "图中所有统计数字的来源（描述统计/检验/相关）"},
                {"locator": "encoding.json", "claim": "视觉编码与源字段的映射（位置/颜色/形状/面积/分面/误差线）"},
            ] + [{"locator": d, "claim": "数据字典/材料（单位与字段语义来源）"} for d in (inv.get("dictionary_files") or [])],
            "uncertainty": uncertainty + ([] if verify_summary is None or verify_summary.get("all_pass") else [
                "独立复核存在未通过项：" + "; ".join(
                    f"{c['label']}({c['measured']})" for c in (verify_summary.get("failed_checks") or []))]),
            "changes": [
                {"locator": r.get("locator"), "row_id": r.get("row_id"), "field": r.get("field"),
                 "old": r.get("old"), "new": r.get("new"), "rule_id": r.get("rule_id"),
                 "reason": r.get("reason")} for r in changes_rows[:200]
            ],
            "rerun": "python code/render_figures.py --data data/plot_data.csv --plan code/plot_plan.json "
                     "--stats stats/summary_stats.json --out .",
            "code_manifest": code_manifest,
            "outputs": outputs_rel,
        }

    values0 = build_values("success", None)
    V.write_json(os.path.join(work_dir, "values.json"), values0)
    result, report = align_contract.build(case, values0, out_dir, outputs_rel)
    V.write_json(os.path.join(out_dir, "result.json"), result)
    V.write_json(os.path.join(out_dir, "_contract_report.json"), report)

    # 9 独立复核（含契约字段与可复跑）
    verify_rep = verify_figure.verify(work_dir, out_dir, os.path.join(out_dir, "result.json"))
    failed = [{"label": c["label"], "measured": c["measured"], "id": c["id"]} for c in verify_rep["checks"] if not c["pass"]]
    status_final = "success"
    if (not verify_rep.get("all_pass")) or report.get("unresolved") or report.get("defaulted_by_type"):
        status_final = "partial"
    if any("字体" in str(w) for w in (meta.get("warnings") or [])):
        status_final = "partial"
    verify_summary = {
        "all_pass": verify_rep.get("all_pass"), "n_pass": verify_rep.get("n_pass"),
        "n_total": verify_rep.get("n_total"), "report": "verification.json",
        "failed_checks": failed[:10],
        "determinism": verify_rep.get("determinism"),
        "axis_and_text_checks": "svg_labels/annotation_match",
        "accessibility": next((c["measured"] for c in verify_rep["checks"] if c["id"] == "accessibility"), None),
    }
    values = build_values(status_final, verify_summary)
    V.write_json(os.path.join(work_dir, "values.json"), values)
    result, report = align_contract.build(case, values, out_dir, outputs_rel)
    # 保留诚实状态（不被 default 覆盖）
    result["status"] = status_final
    V.write_json(os.path.join(out_dir, "result.json"), result)
    V.write_json(os.path.join(out_dir, "_contract_report.json"), report)
    V.write_json(os.path.join(work_dir, "run_summary.json"), {
        "status": status_final, "chart_type": plan["chart_type"], "panels": plan["figure"]["n_panels"],
        "figures": meta.get("files"), "verification": {"all_pass": verify_rep.get("all_pass"),
                                                       "n_pass": verify_rep.get("n_pass"), "n_total": verify_rep.get("n_total")},
        "contract_report": report,
    })
    # 最终摘要写回 values（保持 summary 与最终状态一致）
    result["summary"] = _summary_text(plan, stats, prep, verify_rep)
    V.write_json(os.path.join(out_dir, "result.json"), result)
    V.write_json(os.path.join(out_dir, "_contract_report.json"), {
        **report, "values_written": True,
        "note": "status 由独立复核决定；summary 在复核后写入",
    })
    print(f"[run_case] 完成：status={status_final}；图型 {plan['chart_type']}；"
          f"复核 {verify_rep.get('n_pass')}/{verify_rep.get('n_total')}；输出 {out_dir}")
    return {"status": status_final, "plan": plan, "stats": stats, "verification": verify_rep,
            "result": result, "contract_report": report}


def _fail(case: dict, work_dir: str, out_dir: str, reason: str) -> dict:
    """失败也写诚实的 result.json（status=failed，不产假图）。"""
    contract, src = align_contract.ca.find_contract(case)
    result = {"case_id": case.get("case_id") or "unknown", "status": "failed",
              "summary": f"未能完成：{reason}", "uncertainty": [reason],
              "sources": [], "changes": [], "artifacts": []}
    for name, spec in (contract or {}).items():
        t = spec.get("type")
        result[name] = {"string": "", "array": [], "object": {}, "number": None,
                        "integer": None, "boolean": False}.get(t, None)
    V.write_json(os.path.join(out_dir, "result.json"), result)
    V.write_json(os.path.join(out_dir, "verification.json"), {
        "all_pass": False, "n_pass": 0, "n_total": 1,
        "checks": [{"id": "pipeline", "label": "流程完成", "pass": False, "measured": reason}]})
    print(f"[run_case] 失败：{reason}")
    return {"status": "failed", "reason": reason, "result": result}


def main():
    ap = argparse.ArgumentParser(description="科研数据可视化 · 端到端 Skill")
    ap.add_argument("--input", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--plan", default=None)
    ap.add_argument("--keep-duplicates", action="store_true")
    a = ap.parse_args()
    r = run_case(a.input, a.work, a.out, plan_path=a.plan, keep_duplicates=a.keep_duplicates)
    sys.exit(0 if r.get("status") in ("success", "partial") else 3)


if __name__ == "__main__":
    main()
