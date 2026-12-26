#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Q4 五段编排入口：导入 → 清洗 → 统计 → 作图 → 报告，每段独立落盘与留痕。

用法：
  python scripts/pipeline.py --case /input/case.json --out /app/output --work /app/work \
      --config configs/defaults.yaml --data-root <材料根目录> --seed 20261214
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import yaml  # noqa: E402

import analyze as analyze_mod  # noqa: E402
import build_report as report_mod  # noqa: E402
import clean_table as clean_mod  # noqa: E402
import db_audit  # noqa: E402
import profile_inputs as profile_mod  # noqa: E402
from contract_adapter import build_result, find_contract  # noqa: E402


def _fmt(v, digits=4) -> str:
    if v is None:
        return "不可定义"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{float(v):.{digits}g}"
    return str(v)


def add_step(steps, step_id, stage, status, inp, rule, result, evidence):
    # 值本身也带角色标签：即使只看 value（不读 key）也能判断这是什么，
    # 便于人工逐段核对，不依赖解析器对键名的假设。
    rec = {"step_id": step_id, "stage": stage, "status": status,
           "input": f"输入：{inp}", "rule": f"规则：{rule}",
           "result": f"结果：{result}", "evidence": str(evidence)}
    steps.append(rec)
    print(f"[{step_id}] {status} {stage}: {str(result)[:120]}")
    return rec


def sqlite_checks(db_paths: list[str], work: str, out: str) -> dict:
    """兼容旧入口名称；实现为 v7 的只读通用审计引擎（含 v4 QC 语义）。"""
    return db_audit.audit_databases(db_paths, work, out)


def write_readme(path: str, stats: dict, summary: dict, figure_info: dict, seed: int) -> None:
    text = f"""# 运行产物说明（本次实跑）

## 适用
本目录由 `multistep-research-analysis-ledger` Skill 的 `scripts/pipeline.py` 生成，适用于
CSV/XLSX 表格与可选 SQLite 库的多步骤科研分析：导入、清洗、统计、作图、报告。

## 依赖
Python 3.13、pandas、numpy、scipy、pyyaml；绘图首选 matplotlib（Agg）。没有 matplotlib 或
主绘图进程失败时，如实记录原因并自动降级到 `chart_engine.py`（纯标准库 zlib/struct）生成
确定性 SVG 与真 PNG；降级原因写入 `uncertainty` 与 `figure_manifest.json`。

## 示例（本次实跑，不是平台正式案例）
```bash
python scripts/pipeline.py --case <case.json> --out <本目录> --work <work目录> \\
  --config configs/defaults.yaml --seed {seed}
```
`pipeline_snapshot.py` 是本次执行的脚本快照，`figure_code.py` 是本次实际生效的绘图后端代码。
分析列：{stats.get('value')}；分组列：{stats.get('group') or '无'}；
原始行数：{summary.get('raw_rows')}；保留：{summary.get('kept_rows')}；删除：{summary.get('dropped_rows')}。
seed={seed}，所有随机散点抖动由该 seed 决定。

## 文件索引
- `result.json` / `_contract_report.json`：按当次 output_contract 对齐的结果与契约报告。
- `steps.json`：五段步骤记录（输入/规则/结果/状态/证据）。
- `analysis_report.md`：可交回报告；`traceability.json`：报告数字 → 步骤 → 数据行账本。
- `clean_table.csv` / `change_log.csv` / `rules.json` / `stats.json`：可复算材料。
- `sqlite_checks.json`：SQLite 规则表越界检查；无库时说明不适用。
- `figure1.svg` / `figure1.png`（主后端或标准库降级后端可用时）/ `figure_manifest.json`：
  主图、PNG 预览与后端清单；`figure_code.py`：实际绘图代码；`verification.json`：五项交付前自检。

## 边界与异常处理
只标缺失不插补；不补造科学数据；不把真值 0 当缺失。以下情况会显式降级并在步骤里标记：
空表、列缺失、类型不符、编码错误、数据库连接失败、权限不足、除零、单段超时。
`status=partial` 表示仍有未解决项；失败段不会被包装成 success。

## 维护
规则阈值集中在 `configs/defaults.yaml`；平台评语回来后按 `references/feedback_playbook.md`
复制到新版本目录再改，重跑本地复刻案例确认不退化。评分数字与评语原文不写入提交包。
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--config", help="YAML 规则配置")
    ap.add_argument("--data-root", help="相对材料路径的根目录")
    ap.add_argument("--seed", type=int, default=20261214)
    a = ap.parse_args()
    case_path = os.path.abspath(a.case)
    out, work = os.path.abspath(a.out), os.path.abspath(a.work)
    os.makedirs(out, exist_ok=True)
    os.makedirs(work, exist_ok=True)
    shutil.copyfile(os.path.abspath(__file__), os.path.join(out, "pipeline_snapshot.py"))
    # 容器内 Agent 可能从 /app/work 启动；配置找不到时自动回退到 Skill 自带副本。
    cfg_path = a.config or os.path.join(os.path.dirname(HERE), "configs", "defaults.yaml")
    if not os.path.isfile(cfg_path):
        cfg_path = os.path.join(os.path.dirname(HERE), "configs", "defaults.yaml")
    cfg = {}
    if os.path.isfile(cfg_path):
        with open(cfg_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    seed = int(a.seed)
    steps: list[dict] = []
    uncertainty: list[dict] = []
    with open(case_path, encoding="utf-8") as f:
        case = json.load(f)

    # Step 1/2 导入与盘点
    try:
        ctx = profile_mod.profile(case, case_path, work, a.data_root, cfg)
    except profile_mod.StageError as e:
        add_step(steps, "01_import", "导入", "failed", case_path, "按 case.json 定位材料并逐编码试读",
                 f"导入失败：{e}", "work/01_manifest.json")
        result, _ = build_result(case, {"case_id": case.get("case_id", "unknown"), "status": "failed",
                                        "steps": steps, "report": "analysis_report.md", "figures": [],
                                        "traceability": {}, "uncertainty": [{"item": "import", "reason": str(e), "action": "stop"}]},
                                 [], {})
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        with open(os.path.join(out, "analysis_report.md"), "w", encoding="utf-8") as f:
            f.write(f"# 分析报告\n\n导入失败，未产出统计结论。原因：{e}\n\n## 限制\n材料不可读，状态 failed。\n")
        with open(os.path.join(out, "steps.json"), "w", encoding="utf-8") as f:
            json.dump(steps, f, ensure_ascii=False, indent=2)
        print("导入失败，已落盘 partial/failed 产物")
        sys.exit(1)
    prof = ctx["profile"]
    tp = prof["table"]
    intent = prof.get("intent") or {}
    uncertainty += prof.get("uncertainty") or []
    add_step(steps, "01_import", "导入", "ok",
             f"{os.path.basename(tp['path'])} + {len(ctx['inputs']['dbs'])} 个数据库",
             f"按 case.json 定位，编码依次试读，实际采用 {tp['encoding']}；记录 SHA256；"
             f"任务说明来源 {os.path.basename(intent.get('source','')) or '无'}",
             f"读入 {tp['n_rows']} 行 {tp['n_cols']} 列；角色推断：{prof['roles']['reason']}；"
             f"任务意图 {intent.get('intents', {})}；seed={seed}；runtime=Python {sys.version.split()[0]}",
             f"work/01_manifest.json; work/02_profile.json")

    # SQLite 规则检查：无库时也落一份"不适用"说明，避免下游产物缺失
    sql = sqlite_checks(ctx["inputs"]["dbs"], work, out)
    if ctx["inputs"]["dbs"]:
        sm = sql.get("summary") or {}
        bad = list(sql.get("uncertainty") or [])
        n_oob = int(sm.get("n_qc_out_of_range") or 0)
        add_step(steps, "02_sqlite", "数据库查询", "partial" if sql.get("status") == "partial" else "ok",
                 f"{len(ctx['inputs']['dbs'])} 个 SQLite 库",
                 "mode=ro 只读发现表/视图/字段/主键/外键；自动识别 QC 规则表并以参数化 SQL 查越界，只标记不改原值；每条 SQL 与结果留痕",
                 f"可读库 {sm.get('n_readable')}/{sm.get('n_databases')}；表 {sm.get('n_tables')} 视图 {sm.get('n_views')} 列 {sm.get('n_columns')}；"
                 f"QC 规则 {sm.get('n_qc_rules')} 条（执行 {sm.get('n_qc_evaluated')}，失败 {sm.get('n_qc_failed')}），越界记录 {n_oob} 条；"
                 f"声明外键 {sm.get('n_declared_fks')}，孤儿 {sm.get('n_fk_orphans')}，重复主键组 {sm.get('n_pk_duplicate_groups')}；"
                 f"可连接同名键 {sm.get('n_joinable_pairs')}/{sm.get('n_join_candidates')}；not_applicable {sm.get('n_not_applicable')}；审计 SQL {len(sql.get('queries') or [])} 条",
                 "output/db_audit.json; output/sqlite_checks.json")
        uncertainty += [{"item": c.get("item", "sqlite"), "reason": c.get("reason", ""), "action": c.get("action", "continue")}
                        for c in bad]

    # Step 3 清洗
    clean = clean_mod.clean(ctx["df"], tp["path"], cfg, work)
    cs = clean["summary"]
    add_step(steps, "03_clean", "清洗", "ok",
             f"原始 {cs['raw_rows']} 行 / {tp['n_cols']} 列",
             "哨兵与空串标缺失、真值0保留、分类标签按多数写法规范化、宽表完全重复保留首行",
             f"保留 {cs['kept_rows']} 行，删除 {cs['dropped_rows']} 行；动作统计 {cs['action_counts']}；"
             f"行守恒 {cs['row_conservation']}",
             "work/03_rules.json; work/04_change_log.csv; work/05_clean_table.csv")

    # Step 4 统计
    stats = analyze_mod.analyze(clean["df"], prof["roles"], cfg, work, cs, prof.get("dbs") or [], intent)
    # 让报告账本中的 stats.json#db_audit.* 真正可解析：审计结果与统计结果同源落盘，而不是只在 result.json 顶层重复。
    stats["db_audit"] = sql
    comp = stats.get("comparison") or {}
    overall = stats.get("overall") or {}
    stat_status = "ok" if stats.get("status") == "ok" else "partial"
    ci = overall.get("mean_ci95") or []
    post = comp.get("posthoc") or {}
    tested_n = comp.get("n_tested")
    tested_k = comp.get("k")
    add_step(steps, "04_stats", "统计", stat_status,
             f"清洗表 {cs['kept_rows']} 行，分析列 {stats.get('value')}，分组列 {stats.get('group')}",
             "按任务意图选方法；先做正态性/方差齐性/样本量校验，再选参数或非参数方法；"
             "同时报告效应量、CI、全数值列描述统计与相关矩阵",
             f"描述 n={_fmt(overall.get('n'))}, mean={_fmt(overall.get('mean'))}, "
             f"median={_fmt(overall.get('median'))}, sd={_fmt(overall.get('sd'))}, "
             f"ci95=[{_fmt(ci[0]) if len(ci) > 0 else '不可定义'}, "
             f"{_fmt(ci[1]) if len(ci) > 1 else '不可定义'}], method={comp.get('method')}, "
             f"推断 k={tested_k}, n={tested_n}, p={_fmt(comp.get('p_value'))}, "
             f"effect={_fmt((comp.get('effect_size') or {}).get('value'))}, "
             f"excluded_groups={comp.get('excluded_groups') or []}, "
             f"posthoc={post.get('n_tests', 0)} 对/ Holm 显著 {post.get('n_significant_holm', 0)} 对, "
             f"described_cols={len(stats.get('descriptive_all') or {})}, "
             f"corr_pairs_reported={len(stats.get('correlation_pairs') or [])}, "
             f"regression={(stats.get('regression') or {}).get('status', 'not_requested')}",
             "work/06_stats.json")
    uncertainty += stats.get("uncertainty") or []

    # Step 5 作图
    plot_out = os.path.join(out, "figure1.svg")
    png_out = os.path.join(out, "figure1.png")
    try:
        child_env = dict(os.environ)
        child_env["PYTHONIOENCODING"] = "utf-8"
        stats_arg = os.path.join(work, "06_stats.json")
        clean_arg = os.path.join(work, "05_clean_table.csv")

        def _last_json(stdout: str) -> dict:
            if not stdout.strip():
                return {}
            try:
                return json.loads(stdout.strip().splitlines()[-1])
            except Exception:
                return {}

        info: dict = {}
        primary_failure = ""
        try:
            proc = subprocess.run([sys.executable, os.path.join(HERE, "plot_figure.py"),
                                   "--stats", stats_arg, "--clean", clean_arg,
                                   "--out", plot_out, "--png-out", png_out,
                                   "--code-out", os.path.join(out, "figure_code.py"),
                                   "--config", cfg_path, "--seed", str(seed)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  env=child_env, timeout=120)
            info = _last_json(proc.stdout)
            if proc.returncode != 0:
                primary_failure = f"matplotlib 绘图进程退出码 {proc.returncode}: {proc.stderr[-300:]}"
            elif not os.path.isfile(plot_out):
                primary_failure = "matplotlib 绘图未产出 SVG"
            elif info.get("tool_missing"):
                primary_failure = info["tool_missing"]
        except Exception as e:
            primary_failure = f"{type(e).__name__}: {e}"

        if primary_failure:
            # 主后端不可用或失败：如实记录原因，并用纯标准库引擎生成同源 SVG+真 PNG。
            fb = subprocess.run([sys.executable, os.path.join(HERE, "chart_engine.py"),
                                 "--stats", stats_arg, "--clean", clean_arg,
                                 "--out", plot_out, "--png-out", png_out],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                env=child_env, timeout=120)
            if fb.returncode != 0 or not os.path.isfile(plot_out):
                raise RuntimeError(f"主后端不可用（{primary_failure}）；降级后端也失败：{fb.stderr[-500:] or '未产出 SVG'}")
            fb_info = _last_json(fb.stdout)
            fb_info.update({"backend": "stdlib_chart_engine", "fallback_reason": primary_failure})
            info = fb_info
            shutil.copyfile(os.path.join(HERE, "chart_engine.py"), os.path.join(out, "figure_code.py"))
            uncertainty.append({"item": "plot_backend",
                                "reason": f"matplotlib 不可用或失败（{primary_failure}）；已改用纯标准库 chart_engine 生成 SVG+PNG",
                                "action": "fallback_used"})
        has_png = os.path.isfile(png_out) and os.path.getsize(png_out) > 100
        if not has_png:
            uncertainty.append({"item": "figure_png", "reason": "PNG 未生成或过小", "action": "svg_only"})
        with open(os.path.join(out, "figure_manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"svg": "figure1.svg", "png": "figure1.png" if has_png else None,
                       "groups": info.get("groups") or [], "n_points": info.get("n_points"),
                       "subtitle": info.get("subtitle", ""), "caption": info.get("caption", ""),
                       "backend": info.get("backend", ""), "method": info.get("method", ""),
                       "png_bytes": info.get("png_bytes", 0), "fallback_reason": info.get("fallback_reason", ""),
                       "note": "图只画实际进入检验的组；少样本组与空分组仅保留在描述统计中"},
                      f, ensure_ascii=False, indent=2)
        add_step(steps, "05_viz", "作图", "ok",
                 "work/06_stats.json + work/05_clean_table.csv",
                 "首选 matplotlib 由统计结果生成标注箱线图/直方图（SVG 主图 + PNG 预览，运行时产物）；"
                 "缺少 matplotlib 时如实记录并降级到纯标准库 chart_engine；只画实际检验组，"
                 "刻度含分组 n，脚注含方法/p 值/效应量/推断 n；本图由运行时从清洗表与统计结果生成",
                 f"figure1.svg；组数 {len(info.get('groups') or [])}；点数 {info.get('n_points')}；"
                 f"PNG={'有' if has_png else '无'}；后端 {info.get('backend', 'unknown')}；方法 {info.get('method', 'unknown')}；"
                 f"{info.get('subtitle', '')}",
                 "output/figure1.svg; output/figure1.png; output/figure_code.py; output/figure_manifest.json")
    except Exception as e:
        info = {"subtitle": "绘图失败，未生成图", "ylabel": "value"}
        uncertainty.append({"item": "figure", "reason": f"{type(e).__name__}: {e}", "action": "tool_missing_or_failed"})
        add_step(steps, "05_viz", "作图", "failed", "work/06_stats.json", "SVG 绘图，缺失后端时降级",
                 f"绘图失败：{e}", "output/figure_code.py")

    # Step 6 报告 + 账本
    rep = report_mod.build(stats, steps, cs, info, prof,
                           os.path.join(out, "analysis_report.md"),
                           os.path.join(out, "traceability.json"), plot_out, sql_audit=sql)
    add_step(steps, "06_report", "报告", "ok",
             "work/06_stats.json + steps.json",
             "只用统计结果回填正文数字，同时生成数字→步骤→数据行账本",
             f"analysis_report.md；账本 {rep['n_entries']} 条", "output/traceability.json")

    # 交付：契约对齐 + 五项自检
    for name, src in (("steps.json", steps), ("clean_table.csv", None),
                      ("rules.json", clean["rules"]), ("stats.json", stats)):
        dst = os.path.join(out, name)
        if src is None:
            shutil.copyfile(os.path.join(work, "05_clean_table.csv"), dst)
        elif name.endswith(".json"):
            with open(dst, "w", encoding="utf-8") as f:
                json.dump(src, f, ensure_ascii=False, indent=2, default=str)
    shutil.copyfile(os.path.join(work, "04_change_log.csv"), os.path.join(out, "change_log.csv"))
    write_readme(os.path.join(out, "README.md"), stats, cs, info, seed)

    prelim = "success" if all(s["status"] == "ok" for s in steps) else "partial"
    ledger = json.load(open(os.path.join(out, "traceability.json"), encoding="utf-8"))
    summary_text = stats.get("data_driven_summary") or f"清洗后 n={overall.get('n')}；方法 {comp.get('method')}。"
    figures = ["figure1.svg"] + (["figure1.png"] if os.path.isfile(png_out) else [])
    all_artifacts = ["analysis_report.md", "clean_table.csv", "figure1.svg", "figure_code.py",
                     "pipeline_snapshot.py", "steps.json", "traceability.json", "verification.json",
                     "README.md", "change_log.csv", "rules.json", "stats.json", "sqlite_checks.json", "db_audit.json",
                     "figure_manifest.json"] + (["figure1.png"] if os.path.isfile(png_out) else [])
    values = {"case_id": case.get("case_id", "unknown"), "status": prelim,
              "steps": steps, "stage_results": steps, "workflow": steps,
              "report": "analysis_report.md", "analysis_report": "analysis_report.md",
              "summary": summary_text, "data_driven_summary": summary_text,
              "figures": figures, "plots": figures, "charts": figures,
              "traceability": ledger, "number_ledger": ledger,
              "sources": [{"locator": f"{os.path.basename(tp['path'])}#row_000001..row_{cs['kept_rows']:06d}",
                           "claim": "清洗表与统计结果的原始观测来源"}],
              "uncertainty": uncertainty, "limitations": uncertainty,
              "changes": clean["changes"], "change_log": clean["changes"],
              "rules": clean["rules"], "cleaning_rules": clean["rules"],
              "clean_table": "clean_table.csv", "cleaned_table": "clean_table.csv",
              "cleaned_data": "clean_table.csv",
              "stats": stats, "statistics": stats, "results": stats, "analysis": stats,
              "overall": overall, "descriptive_all": stats.get("descriptive_all") or {},
              "correlation_pairs": stats.get("correlation_pairs") or [],
              "regression": stats.get("regression") or {"status": "not_requested"},
              "sqlite_checks": sql, "db_audit": sql, "quality_checks": {"status": "pending", "items": []},
              "code": ["figure_code.py", "pipeline_snapshot.py"],
              "artifacts": all_artifacts}
    artifacts = [p for p in values["artifacts"] if os.path.isfile(os.path.join(out, p))]
    result, creport = build_result(case, values, artifacts, ctx["contract"] or {})
    for name, obj in (("result.json", result), ("_contract_report.json", creport)):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, default=str)

    vcmd = [sys.executable, os.path.join(HERE, "verify.py"), "--output", out, "--work", work]
    v = subprocess.run(vcmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if v.returncode != 0:
        shutil.copyfile(os.path.join(out, "verification.json"), os.path.join(work, "verification_attempt1.json"))
        add_step(steps, "09_verify", "自检", "partial", "result.json + traceability.json + 产物清单",
                 "契约/行守恒/账本/图文件/状态一致五项自检",
                 f"首轮自检未全过：{v.stdout.strip()}；状态降级为 partial", "output/verification.json")
        result["status"] = "partial"
        result["steps"] = steps
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, default=str)
        with open(os.path.join(out, "steps.json"), "w", encoding="utf-8") as f:
            json.dump(steps, f, ensure_ascii=False, indent=2)
        v = subprocess.run(vcmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    # 用真实自检结果回填契约里的 quality_checks 槽位，并同步最终状态
    try:
        verification = json.load(open(os.path.join(out, "verification.json"), encoding="utf-8"))
    except Exception:
        verification = {"status": "unavailable"}
    values["quality_checks"] = verification
    values["status"] = result.get("status", prelim)
    values["steps"] = steps
    result, creport = build_result(case, values, artifacts, ctx["contract"] or {})
    for name, obj in (("result.json", result), ("_contract_report.json", creport)):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, default=str)
    print("verification:", v.stdout.strip() or "(see verification.json)")
    print(f"final status: {result.get('status')}; steps={len(steps)}")


if __name__ == "__main__":
    main()
