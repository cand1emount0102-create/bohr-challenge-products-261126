#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""平台出分后：把评语转成可执行的修订清单（不自动改代码、不猜分）。

用法：
  python scripts/feedback.py --feedback report/platform_feedback.md --out work/feedback_plan.md

输入评语原文由用户从网站复制，保存在工作区 report/（不要放进提交包）。
脚本只做"关键词 → 复查项 + 建议改动位置"的映射，供人确认后逐项落地。
"""
from __future__ import annotations

import argparse
import os
from datetime import datetime

RULES = [
    ("数值/正确性|结果不对|算错|incorrect|wrong|numeric", "复核 stats.json 与 change_log：抽样 3 个数字从源行重算；检查哨兵/重复口径是否与材料一致。", "scripts/analyze.py, scripts/clean_table.py"),
    ("步骤|编排|可回溯|traceab|证据|来源|locator", "检查五段步骤是否都有 input/rule/result/status/evidence；traceability 每个数字是否指向真实 step_id 与行号。", "SKILL.md §2/H2-H3, scripts/build_report.py"),
    ("报告|结论|解读|interpret", "确认正文数字全部由 build_report.py 回填；结论与 effect size/CI 同时出现，不只写 p 值。", "scripts/build_report.py, scripts/analyze.py"),
    ("图|可视化|figure|chart|caption", "核对图注 n/单位/误差定义与 stats.json 一致；SVG 含文字层；图与代码同源。", "scripts/plot_figure.py"),
    ("稳定|异常|失败|empty|encoding|error|robust", "按 SKILL.md §5 逐类复跑：空表/列缺失/类型不符/编码/连接失败/权限/除零，确认 status 诚实。", "SKILL.md §5, scripts/pipeline.py"),
    ("效率|耗时|请求|token|budget", "减少重复读表与无关产物；五段落盘一次完成，保留 pipeline_snapshot 供复跑。", "scripts/pipeline.py"),
    ("文档|复用|示例|usage|依赖|边界", "补齐 references/usage.md 的适用、依赖、示例、边界、维护；确认示例标注为示意。", "references/usage.md"),
    ("契约|字段|result.json|contract", "确认当次 case.json 的 output_contract 字段全部落在 result.json；_contract_report.json 无 missing/defaulted。", "scripts/contract_adapter.py"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feedback", required=True, help="平台评语原文（md/txt/json 均可）")
    ap.add_argument("--out", required=True, help="修订计划输出路径（工作区，不进提交包）")
    a = ap.parse_args()
    text = open(a.feedback, encoding="utf-8", errors="replace").read()
    lower = text.lower()
    lines = ["# 平台评语 → 修订计划", "",
             "> 本文件由脚本按关键词生成，只是待办清单；实际改动需人工确认后落到新版本副本。",
             "> 评分数字与评语原文不要写进 SUBMISSION.md 或任何提交文件。", "",
             f"生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}", "",
             "## 评语原文（工作区留档）", "", "```text", text[:6000], "```", "", "## 命中项与建议", ""]
    hit = 0
    for pattern, action, where in RULES:
        keys = [k.strip() for k in pattern.split("|")]
        if any(k.lower() in lower for k in keys):
            hit += 1
            lines += [f"### {pattern}", "", f"- 复查：{action}", f"- 主要改动位置：{where}", ""]
    if not hit:
        lines += ["- 未命中预设关键词。请人工阅读评语，按 SKILL.md 的 H1–H8 逐条判断要改哪一段。", ""]
    lines += ["## 落地步骤", "",
              "1. 复制当前版本目录为 v(n+1)，只在新副本上改。",
              "2. 用本地复刻案例重跑 baseline 与 skill，比较「实际效果 / 使用增益」两个指标；跌了就回滚。",
              "3. 重跑 `scripts/verify.py`，确认五项自检仍为 all_pass。",
              "4. 更新 SUBMISSION.md 的「好效果」，写明真实对照与边界；不写平台分数。", ""]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"命中 {hit} 组修订建议 → {a.out}")


if __name__ == "__main__":
    main()
