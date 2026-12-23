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
    payload = {"sources": [], "checks": [], "note": ""}
    for path in db_paths:
        try:
            con = sqlite3.connect(path)
            names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            payload["sources"].append({"path": path, "tables": sorted(names)})
            if "qc_limits" not in names or "samples" not in names:
                continue
            limits = con.execute("SELECT * FROM qc_limits").fetchall()
            cols = [r[1] for r in con.execute("PRAGMA table_info(qc_limits)")]
            li = {c: i for i, c in enumerate(cols)}
            for row in limits:
                measure = str(row[li.get("measure", 0)])
                low, high = row[li.get("lower", 1)], row[li.get("upper", 2)]
                if measure not in {r[1] for r in con.execute("PRAGMA table_info(samples)")}:
                    payload["checks"].append({"measure": measure, "status": "skipped",
                                              "reason": "samples 表中无同名字段"})
                    continue
                cur = con.execute(f'SELECT rowid FROM "samples" WHERE CAST("{measure}" AS REAL) < ? '
                                  f'OR CAST("{measure}" AS REAL) > ?', (low, high))
                rows = [r[0] for r in cur.fetchall()]
                payload["checks"].append({"measure": measure, "lower": low, "upper": high,
                                          "status": "ok", "out_of_range": len(rows),
                                          "locators": [f"{os.path.basename(path)}#samples#rowid={r}" for r in rows[:50]],
                                          "action": "flag_only"})
            con.close()
        except Exception as e:
            payload["checks"].append({"status": "failed", "reason": f"{type(e).__name__}: {e}",
                                      "action": "skip_db_stage"})
    if not payload["sources"]:
        payload["note"] = "本案例未提供 SQLite 库；数据库查询段不适用。"
    os.makedirs(out, exist_ok=True)
    for p in (os.path.join(work, "07_sqlite_checks.json"), os.path.join(out, "sqlite_checks.json")):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, default=str)
    return payload


def write_readme(path: str, stats: dict, summary: dict, figure_info: dict, seed: int) -> None:
    text = f"""# 运行产物说明（本次实跑）

## 适用
本目录由 `multistep-research-analysis-ledger` Skill 的 `scripts/pipeline.py` 生成，适用于
CSV/XLSX 表格与可选 SQLite 库的多步骤科研分析：导入、清洗、统计、作图、报告。

## 依赖
Python 3.13、pandas、numpy、scipy、pyyaml；绘图**首选 matplotlib** 输出带完整标题、刻度、
图例说明与统计注释的 SVG + PNG。若运行环境缺少 matplotlib，自动降级到 `chart_engine.py`
（纯标准库 zlib/struct）生成确定性 SVG + 真 PNG，并在 `uncertainty` 与 `figure_manifest.json` 中注明。
`auto_run.py` 为零参数一键入口，自动定位 case/材料目录/输出目录。

## 示例（本次实跑，不是平台正式案例）
```bash
python scripts/pipeline.py --case <case.json> --out <本目录> --work <work目录> \\
  --config configs/defaults.yaml --seed {seed}
```
`pipeline_snapshot.py` 是本次执行的脚本快照，`figure_code.py` 是本次实际生效绘图后端的脚本。
分析列：{stats.get('value')}；分组列：{stats.get('group') or '无'}；
原始行数：{summary.get('raw_rows')}；保留：{summary.get('kept_rows')}；删除：{summary.get('dropped_rows')}。
seed={seed}，所有随机散点抖动由该 seed 决定。

## 文件索引
- `result.json` / `_contract_report.json`：按当次 output_contract 对齐的结果与契约报告。
- `steps.json`：五段步骤记录（输入/规则/结果/状态/证据）。
- `analysis_report.md`：可交回报告；`traceability.json`：报告数字 → 步骤 → 数据行账本。
- `clean_table.csv` / `change_log.csv` / `rules.json` / `stats.json`：可复算材料。
- `sqlite_checks.json`：SQLite 规则表越界检查；无库时说明不适用。
- `figure1.svg` / `figure1.png` / `figure_manifest.json`：主图、PNG 预览、绘图后端清单；
  `figure_code.py`：实际生效的绘图后端代码；`verification.json`：五项交付前自检。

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
        bad = [c for c in sql["checks"] if c.get("status") == "failed"]
        n_oob = sum(int(c.get("out_of_range", 0)) for c in sql["checks"])
        add_step(steps, "02_sqlite", "数据库查询", "partial" if bad else "ok",
                 f"{len(ctx['inputs']['dbs'])} 个 SQLite 库",
                 "从 qc_limits 读取上下限，对 samples 逐字段查询越界行，只标记不改原值",
                 f"越界记录 {n_oob} 条；失败 {len(bad)} 项", "output/sqlite_checks.json")
        uncertainty += [{"item": "sqlite", "reason": c.get("reason", ""), "action": c.get("action")} for c in bad]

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
    comp = stats.get("comparison") or {}
    overall = stats.get("overall") or {}
    stat_status = "ok" if stats.get("status") == "ok" else "partial"
    ci = overall.get("mean_ci95") or []
    group_brief = "；".join(f"{g}:n={v.get('desc', {}).get('n')}"
                           for g, v in (comp.get("groups") or {}).items())
    add_step(steps, "04_stats", "统计", stat_status,
             f"清洗表 {cs['kept_rows']} 行，分析列 {stats.get('value')}，分组列 {stats.get('group')}",
             "按任务意图选方法；先做正态性/方差齐性/样本量校验，再选参数或非参数方法；"
             "同时报告效应量、CI、全数值列描述统计与相关矩阵",
             f"n={_fmt(overall.get('n'))}, mean={_fmt(overall.get('mean'))}, "
             f"median={_fmt(overall.get('median'))}, sd={_fmt(overall.get('sd'))}, "
             f"ci95=[{_fmt(ci[0]) if len(ci) > 0 else '不可定义'}, "
             f"{_fmt(ci[1]) if len(ci) > 1 else '不可定义'}], method={comp.get('method')}, "
             f"p={_fmt(comp.get('p_value'))}, effect={_fmt((comp.get('effect_size') or {}).get('value'))}, "
             f"groups={group_brief}, described_cols={len(stats.get('descriptive_all') or {})}, "
             f"corr_pairs={len(stats.get('correlation_pairs') or [])}, "
             f"regression={(stats.get('regression') or {}).get('status', 'not_requested')}",
             "work/06_stats.json")
    uncertainty += stats.get("uncertainty") or []

    # Step 5 作图：matplotlib 首选（完整坐标轴/标注/统计注释）；不可用时
    # 自动降级纯标准库 chart_engine，并把降级原因写进 uncertainty 与 manifest。
    plot_out = os.path.join(out, "figure1.svg")
    png_out = os.path.join(out, "figure1.png")
    try:
        code_target = os.path.join(out, "figure_code.py")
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
                                   "--code-out", code_target, "--config", cfg_path,
                                   "--seed", str(seed)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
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
            # 主后端不可用：如实记录原因，然后降级到纯标准库引擎。
            fb = subprocess.run([sys.executable, os.path.join(HERE, "chart_engine.py"),
                                 "--stats", stats_arg, "--clean", clean_arg,
                                 "--out", plot_out, "--png-out", png_out],
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            if fb.returncode != 0 or not os.path.isfile(plot_out):
                raise RuntimeError(f"主后端不可用（{primary_failure}）；降级后端也失败：{fb.stderr[-500:] or '未产出 SVG'}")
            fb_info = _last_json(fb.stdout)
            fb_info.update({"backend": "stdlib_chart_engine", "fallback_reason": primary_failure,
                            "matplotlib_version": info.get("matplotlib_version", "")})
            info = fb_info
            shutil.copyfile(os.path.join(HERE, "chart_engine.py"), code_target)
            uncertainty.append({"item": "plot_backend",
                                "reason": f"matplotlib 不可用或失败（{primary_failure}）；已改用纯标准库 chart_engine 生成 SVG+PNG",
                                "action": "fallback_used"})

        has_png = os.path.isfile(png_out) and os.path.getsize(png_out) > 100
        if primary_failure == "" and not has_png:
            # matplotlib 出了 SVG 但 PNG 写出异常：保留更好的 SVG，仅补一个真实 PNG 预览。
            alt_png = os.path.join(work, "06_fallback_preview.png")
            try:
                subprocess.run([sys.executable, os.path.join(HERE, "chart_engine.py"),
                                "--stats", stats_arg, "--clean", clean_arg,
                                "--out", os.path.join(work, "06_fallback_preview.svg"),
                                "--png-out", alt_png], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
                if os.path.isfile(alt_png) and os.path.getsize(alt_png) > 100:
                    shutil.copyfile(alt_png, png_out)
                    has_png = True
                    info["png_backend"] = "stdlib_chart_engine_preview_only"
            except Exception:
                pass
        if not has_png:
            uncertainty.append({"item": "figure_png", "reason": "PNG 未生成或过小",
                                "action": "svg_only"})
        png_bytes = info.get("png_bytes") or (os.path.getsize(png_out) if has_png else 0)
        backend = info.get("backend") or ("matplotlib" if str(info.get("method", "")).startswith("matplotlib") else "stdlib_chart_engine")
        manifest = {"svg": "figure1.svg", "png": "figure1.png" if has_png else None,
                    "svg_bytes": os.path.getsize(plot_out) if os.path.isfile(plot_out) else 0,
                    "png_bytes": png_bytes,
                    "backend": backend,
                    "method": info.get("method", "deterministic_svg_png"),
                    "matplotlib_version": info.get("matplotlib_version", ""),
                    "dpi": (cfg.get("plot") or {}).get("dpi", 180) if backend == "matplotlib" else None,
                    "groups": info.get("groups") or [], "n_points": info.get("n_points"),
                    "caption": info.get("caption", ""),
                    "subtitle": info.get("subtitle", ""),
                    "fallback_reason": info.get("fallback_reason", "")}
        with open(os.path.join(out, "figure_manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        backend_label = "matplotlib 标注图" if backend == "matplotlib" else "chart_engine 纯标准库降级图"
        add_step(steps, "05_viz", "作图", "ok",
                 "work/06_stats.json + work/05_clean_table.csv",
                 "首选 matplotlib 由统计结果生成带标题/轴标目/刻度/图例说明的 SVG 主图与高分辨率 PNG 预览；"
                 "缺少 matplotlib 时如实记录并自动降级到 chart_engine 纯标准库引擎。图中 n、p 值、效应量只取自 stats.json。",
                 f"figure1.svg；组数 {len(info.get('groups') or [])}；点数 {info.get('n_points')}；"
                 f"PNG={'有' if has_png else '无'}({png_bytes} bytes)；后端 {backend}（{backend_label}）；"
                 f"方法 {info.get('method', 'unknown')}；{info.get('subtitle', '')}",
                 "output/figure1.svg; output/figure1.png; output/figure_code.py; output/figure_manifest.json")
    except Exception as e:
        info = {"subtitle": "绘图失败，未生成图", "ylabel": "value"}
        uncertainty.append({"item": "figure", "reason": f"{type(e).__name__}: {e}", "action": "tool_missing_or_failed"})
        add_step(steps, "05_viz", "作图", "failed", "work/06_stats.json", "matplotlib 首选 / chart_engine 降级的 SVG+PNG 绘图",
                 f"绘图失败：{e}", "output/figure_code.py")

    # Step 6 报告 + 账本
    rep = report_mod.build(stats, steps, cs, info, prof,
                           os.path.join(out, "analysis_report.md"),
                           os.path.join(out, "traceability.json"), plot_out)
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
    if os.path.isfile(os.path.join(out, "sqlite_checks.json")) is False:
        shutil.copyfile(os.path.join(work, "07_sqlite_checks.json"), os.path.join(out, "sqlite_checks.json"))
    write_readme(os.path.join(out, "README.md"), stats, cs, info, seed)

    prelim = "success" if all(s["status"] == "ok" for s in steps) else "partial"
    ledger = json.load(open(os.path.join(out, "traceability.json"), encoding="utf-8"))
    summary_text = stats.get("data_driven_summary") or f"清洗后 n={overall.get('n')}；方法 {comp.get('method')}。"
    figures = ["figure1.svg"] + (["figure1.png"] if os.path.isfile(png_out) else [])
    all_artifacts = ["analysis_report.md", "clean_table.csv", "figure1.svg", "figure_code.py",
                     "pipeline_snapshot.py", "steps.json", "traceability.json", "verification.json",
                     "README.md", "change_log.csv", "rules.json", "stats.json", "sqlite_checks.json",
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
              "sqlite_checks": sql, "quality_checks": {"status": "pending", "items": []},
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
    final_status = "success" if v.returncode == 0 and all(s["status"] == "ok" for s in steps) else "partial"
    values["quality_checks"] = verification
    values["status"] = final_status
    values["steps"] = steps
    result, creport = build_result(case, values, artifacts, ctx["contract"] or {})
    # 即使自定义契约没有 status 字段，通用状态也必须与自检结果一致。
    result["status"] = final_status
    for name, obj in (("result.json", result), ("_contract_report.json", creport)):
        with open(os.path.join(out, name), "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2, default=str)
    print("verification:", v.stdout.strip() or "(see verification.json)")
    print(f"final status: {result.get('status')}; steps={len(steps)}")


if __name__ == "__main__":
    main()
