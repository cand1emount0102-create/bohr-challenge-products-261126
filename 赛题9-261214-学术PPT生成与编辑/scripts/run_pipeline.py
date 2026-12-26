# -*- coding: utf-8 -*-
"""Q9 v5 一键流水线：inspect → analyze → figures → 模型主笔(证据 brief/校验) → edit/version → build → render → check → 模板保真审计 → finalize。

设计要点（针对平台隐藏案例的稳定性）：
  · 任何一步失败都不提前中止：记录 rc/耗时/日志到 work/pipeline_log.json，继续后续步骤；
  · 最终一定执行 finalize_result（即使缺 deck/verification 也产出诚实 status=partial 的 result.json）；
  · v5 默认要求执行 Agent 以内容作者身份写 work/authored_deck.json；prepare 只准备证据，脚本不代写正文；
  · 同一命令复跑：有 authored_deck.json 即校验并继续；--phase prepare/finish 可显式控制；
  · --legacy-auto 保留 v2 的自动拼句/旧 importing 流程，仅作无模型或 starting_deck 兼容；
  · 编辑与版本化（Q9 核心）：versions/v1|v2、edit_log.json（逐页 before/after/change/reason）、
    version_history.json（what/why/rollback）。
  · v5：在 v3 已证稳定主干上增加只读模板保真审计；不改变文稿/模板构建算法，不用审计结果改写模板。

用法:
  python scripts/run_pipeline.py --case /input/case.json --work work --outdir /app/output
  python scripts/run_pipeline.py --case input/case.json --work work --outdir output --edits work/edit_plan.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(p, obj):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def run_step(name, cmd, logdir, records, timeout=600):
    """执行一步并记录日志；不抛出、不退出（由调用方决定后续）。"""
    t0 = time.time()
    logfile = os.path.join(logdir, re.sub(r"[^\w.\-]+", "_", name) + ".log")
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        rc = r.returncode
        out = (r.stdout or b"").decode("utf-8", errors="replace")
        err = (r.stderr or b"").decode("utf-8", errors="replace")
        text = (out + ("\n[stderr]\n" + err if err.strip() else "")).strip()
    except Exception as e:  # noqa: BLE001
        rc, text = -1, f"EXCEPTION: {e}"
    dur = round(time.time() - t0, 2)
    with open(logfile, "w", encoding="utf-8") as f:
        f.write("$ " + " ".join(str(c) for c in cmd) + "\n\n" + text + "\n")
    tail = "\n".join(text.splitlines()[-8:])
    print(f"\n=== [{name}] rc={rc} ({dur}s) log={os.path.basename(logfile)} ===\n{tail}")
    records.append({"step": name, "rc": rc, "duration_sec": dur, "log": logfile,
                    "cmd": [str(c) for c in cmd]})
    return rc


def fallback_spec(work, inp):
    """论文/分析完全不可用时的最小诚实草稿（8 页骨架，不编造数据，注明需人工补充）。"""
    const = inp.get("constraints") or {}
    case_id = inp.get("case_id") or "case"
    lang = str(const.get("language") or "zh-CN").lower()
    en = lang.startswith("en")
    dur = const.get("duration_minutes") or 20
    aud = const.get("audience") or ""
    note_zh = "论文文本抽取或分析失败：本页为诚实占位骨架，未编造论文内容；请人工核对原文后补全要点、数值与图表引用。"
    note_en = "Paper extraction or analysis failed: this is an honest skeleton without fabricated content; please verify against the source and complete bullets, numbers and figure citations."
    T = (lambda zh, e: e) if en else (lambda zh, e: zh)
    slides = [
        {"role": "title", "title": str(case_id), "bullets": [],
         "subtitle": (f"{dur}-minute academic talk" if en else f"{dur} 分钟学术汇报") + (f" · {aud}" if aud else ""),
         "claim": str(case_id), "evidence": "Title, p.1", "notes": T("开场给听众定位：本次汇报的主线与范围。", "Frame the talk: storyline and scope.")},
        {"role": "background", "title": T("研究背景与问题", "Background and Research Question"), "bullets": [T(note_zh, note_en)],
         "claim": T("背景与问题", "Background and question"), "evidence": "Abstract, p.1",
         "notes": T("先交代领域痛点再落到问题；原文抽取失败需人工核对。", "Set up the pain point then the question; verify extraction manually.")},
        {"role": "methods", "title": T("方法与实验设计", "Methods and Experimental Design"), "bullets": [T(note_zh, note_en)],
         "claim": T("方法与设计", "Methods and design"), "evidence": "Methods, p.1",
         "notes": T("只讲支撑后续证据的关键步骤与对照。", "Cover only the steps and controls that back later evidence.")},
        {"role": "results_performance", "title": T("关键结果", "Key Results"), "bullets": [T(note_zh, note_en)],
         "claim": T("关键结果", "Key results"), "evidence": "Results, p.1",
         "notes": T("先给结论再给证据，数值须回到原文核对。", "State the conclusion then evidence; verify numbers against the paper.")},
        {"role": "results_mechanism", "title": T("结果与分析", "Results and Analysis"), "bullets": [T(note_zh, note_en)],
         "claim": T("结果与分析", "Results and analysis"), "evidence": "Results, p.1",
         "notes": T("解释现象背后的原因与证据链。", "Explain the mechanism or reasoning behind the observation.")},
        {"role": "limitations", "title": T("局限与不确定性", "Limitations and Outlook"), "bullets": [T(note_zh, note_en)],
         "claim": T("适用范围与未解决问题", "Scope and open questions"), "evidence": "Limitations, p.1",
         "notes": T("主动讲清适用边界与未回答的问题。", "State the scope and what remains open.")},
        {"role": "conclusion", "title": T("结论与展望", "Conclusions and Outlook"), "bullets": [T(note_zh, note_en)],
         "claim": T("结论与展望", "Conclusions and outlook"), "evidence": "Conclusion, p.1",
         "notes": T("用三句话收束并留出提问时间。", "Close in three sentences and leave time for questions.")},
        {"role": "data_summary", "title": T("关键数据备查", "Key Data Reference"), "bullets": [T(note_zh, note_en)],
         "claim": T("关键数据备查", "Key data reference"), "evidence": "p.1",
         "notes": T("备查页，不主动逐条念。", "Reference backup; do not read aloud.")},
    ]
    for i, s in enumerate(slides, 1):
        s["slide"] = i
    spec = {"meta": {"case_id": case_id, "language": const.get("language", "zh-CN"), "audience": aud,
                     "duration_minutes": dur, "slide_limit": const.get("slide_limit"),
                     "draft": "fallback-skeleton-v1", "skill_version": "q9-academic-deck-edit-v5",
                     "version": "v1", "warnings": ["使用 fallback_spec 最小骨架：上游抽取/分析失败"]},
            "slides": slides}
    dump_json(os.path.join(work, "deck_spec.json"), spec)
    return spec


def main():
    ap = argparse.ArgumentParser(description="Q9 v5 证据驱动学术汇报流水线：容错交付并审计模板保真（稳定主干来自 v3）")
    ap.add_argument("--case", default=None)
    ap.add_argument("--input-dir", default=None)
    ap.add_argument("--work", default="work")
    ap.add_argument("--outdir", default="output")
    ap.add_argument("--config", default=os.path.join(ROOT, "assets", "deck_config.json"))
    ap.add_argument("--template", default=None)
    ap.add_argument("--paper", default=None)
    ap.add_argument("--starting-deck", default=None)
    ap.add_argument("--edits", default=None, help="Agent 编辑计划 JSON（默认自动发现 work/edit_plan.json）")
    ap.add_argument("--redraft", action="store_true", help="重新起草 v1 并重新编辑（会重置版本快照）")
    ap.add_argument("--no-bundle", action="store_true")
    ap.add_argument("--phase", choices=("auto", "prepare", "finish"), default="auto",
                     help="v5 主路径：prepare 生成逐篇证据 brief 后停下；finish 校验模型主笔并交付；auto 按 authored 文件自动选择")
    ap.add_argument("--authored", default=None, help="模型主笔 JSON（默认 work/authored_deck.json）")
    ap.add_argument("--legacy-auto", action="store_true", help="兼容 v2 自动摘句；不用于 v5 质量主路径")
    a = ap.parse_args()
    py = sys.executable
    work = os.path.abspath(a.work)
    outdir = os.path.abspath(a.outdir)
    logdir = os.path.join(work, "logs")
    os.makedirs(work, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(logdir, exist_ok=True)
    cfg = os.path.abspath(a.config)
    records = []
    t_start = time.time()

    def pys(script):
        return os.path.join(HERE, script)

    # ---- 1 inspect ----
    cmd = [py, pys("inspect_inputs.py"), "--work", work, "--config", cfg]
    if a.case:
        cmd += ["--case", a.case]
    if a.input_dir:
        cmd += ["--input-dir", a.input_dir]
    if a.paper:
        cmd += ["--paper", a.paper]
    if a.template:
        cmd += ["--template", a.template]
    if a.starting_deck:
        cmd += ["--starting-deck", a.starting_deck]
    run_step("1/9 inspect_inputs", cmd, logdir, records)

    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    if not inp:
        inp = {"case_id": "", "constraints": {"language": "zh-CN"}, "warnings": ["inspect_inputs 未产出 01_inputs.json"]}

    # ---- 2 analyze / 3 figures ----
    run_step("2/9 analyze_paper", [py, pys("analyze_paper.py"), "--work", work], logdir, records)
    run_step("3/9 extract_figures", [py, pys("extract_figures.py"), "--work", work], logdir, records)

    spec_path = os.path.join(work, "deck_spec.json")
    authored_path = os.path.abspath(a.authored) if a.authored else os.path.join(work, "authored_deck.json")
    authored_mode = (not a.legacy_auto) and not bool(str(inp.get("starting_deck") or "").strip())
    if authored_mode:
        if a.phase == "prepare" or (a.phase == "auto" and not os.path.isfile(authored_path)):
            rcb = run_step("3b content_studio_prepare",
                           [py, pys("content_studio.py"), "prepare", "--work", work, "--config", cfg],
                           logdir, records, timeout=180)
            gate = {"required": True, "ok": rcb == 0, "authored_path": authored_path,
                    "brief_md": os.path.join(work, "authoring_brief.md"),
                    "brief_json": os.path.join(work, "authoring_brief.json"),
                    "instruction": ("请读取 authoring_brief.md 与 authoring_brief.json，以学术作者身份写 authored_deck.json；"
                                    "然后运行 content_studio.py validate 修正，再复跑同一命令或 --phase finish。")}
            dump_json(os.path.join(work, "content_gate.json"), gate)
            print("\n=== [AUTHORING_REQUIRED] 证据已就绪，等待模型主笔 ===")
            print(f"brief : {gate['brief_md']}")
            print(f"output: {authored_path}")
            print("流水线已移到内容质量门：没有模型撰写的 authored_deck.json 时不会退回自动拼句、不会伪成交付。")
            return 0 if rcb == 0 else 2

        rca = run_step("4/9 content_studio_assemble",
                       [py, pys("content_studio.py"), "assemble", "--work", work, "--authored", authored_path],
                       logdir, records, timeout=180)
        if rca != 0 or not os.path.isfile(spec_path):
            gate = {"required": False, "ok": False, "authored_path": authored_path,
                    "validation": os.path.join(work, "authored_validation.json"),
                    "instruction": "模型主笔稿未通过内容校验：按作者校验错误修正 authored_deck.json 后再运行 --phase finish。"}
            dump_json(os.path.join(work, "content_gate.json"), gate)
            print("\n=== [AUTHORING_VALIDATION_FAILED] 不合规稿未进入构建 ===")
            print(f"详见 {gate['validation']}；修正 authored_deck.json 后复跑，不要绕过校验。")
            return 2
        gate = {"required": False, "ok": True, "authored_path": authored_path,
                "validation": os.path.join(work, "authored_validation.json"),
                "instruction": "模型主笔已通过原文可追溯性/篇幅/角色/数值校验并组装为 v1。"}
        dump_json(os.path.join(work, "content_gate.json"), gate)
        # authored is the v1 draft; the following deterministic structural edit
        # creates a genuine v2 with per-slide before/after and reasons.
        dump_json(os.path.join(work, "version_history.json"),
                  [{"version": "v1", "what": "执行 Agent 基于逐篇证据库撰写的完整汇报初稿",
                    "why": "先确保内容主线、结论先行表述与原图标注均由作者理解后组织，而非摘句拼接",
                    "rollback": "保留在 work/versions/v1/deck_spec.json；后续结构编辑可回退到本稿"}])
        cur = load_json(spec_path, {}) or {}
        cur_ver = "v1"

    cur = load_json(spec_path, {}) or {}
    cur_ver = str((cur.get("meta") or {}).get("version") or "")

    if a.redraft:
        for fn in ("version_history.json", "edit_log.json", "edit_summary.json"):
            fp = os.path.join(work, fn)
            if os.path.isfile(fp):
                os.remove(fp)
        shutil.rmtree(os.path.join(work, "versions"), ignore_errors=True)
        cur, cur_ver = {}, ""

    existing_v2 = (not authored_mode) and os.path.isfile(spec_path) and cur_ver == "v2"
    if existing_v2:
        print(f"\n=== [4/9 draft|import] ===\n已有 v2 交付版 {spec_path}，保留（如需重起草加 --redraft）")
        print("\n=== [5/9 edit_deck] ===\n已有 v2 交付版，跳过编辑")
    elif authored_mode:
        # edit_deck snapshots v1, applies --auto/Agent plan, and records v2.
        ec = [py, pys("edit_deck.py"), "--work", work, "--config", cfg]
        edits = a.edits or os.path.join(work, "edit_plan.json")
        ec += ["--edits", edits] if os.path.isfile(edits) else ["--auto"]
        run_step("5/9 edit_deck", ec, logdir, records)
    else:
        has_start = bool(str(inp.get("starting_deck") or "").strip())
        rc4 = 0
        mode = ""
        if has_start and (cur.get("meta") or {}).get("source") != "starting_deck_import":
            rc4 = run_step("4/9 import_deck", [py, pys("import_deck.py"), "--work", work], logdir, records)
            mode = "import"
        if not has_start or rc4 != 0 or not os.path.isfile(spec_path):
            if cur_ver != "v1" or not os.path.isfile(spec_path):
                rc4 = run_step("4/9 draft_spec", [py, pys("draft_spec.py"), "--work", work, "--config", cfg],
                               logdir, records)
                mode = "draft"
            # 若 draft 失败或未写出 spec → 最小诚实骨架
            s_now = load_json(spec_path, {}) or {}
            if not s_now.get("slides") or (a.redraft and rc4 != 0):
                print("[pipeline] draft_spec 未产出有效 spec，使用 fallback_spec 最小骨架")
                fallback_spec(work, inp)
                records.append({"step": "4b fallback_spec", "rc": 0, "duration_sec": 0, "log": ""})
        # 编辑（失败则至少保留 v1 spec，并在后面由自检/交付标记 partial）
        ec = [py, pys("edit_deck.py"), "--work", work, "--config", cfg]
        edits = a.edits or os.path.join(work, "edit_plan.json")
        ec += ["--edits", edits] if os.path.isfile(edits) else ["--auto"]
        rc5 = run_step("5/9 edit_deck", ec, logdir, records)
        if rc5 != 0 and os.path.isfile(spec_path):
            # 编辑失败时若提供过自定义 plan，再退回自动编辑一次（结构不适用时自动兜底）
            if os.path.isfile(edits):
                run_step("5b edit_deck_auto", [py, pys("edit_deck.py"), "--work", work, "--config", cfg, "--auto"],
                         logdir, records)

    template = a.template or inp.get("starting_deck") or inp.get("template") or ""
    deck = os.path.join(outdir, "deck.pptx")
    spec_ok = bool((load_json(spec_path, {}) or {}).get("slides"))
    deck_ok = False
    if spec_ok:
        rc6 = run_step("6/9 build_deck", [py, pys("build_deck.py"), "--spec", spec_path, "--template", template,
                                          "--out", deck, "--config", cfg,
                                          "--report", os.path.join(work, "build_report.json")], logdir, records)
        deck_ok = rc6 == 0 and os.path.isfile(deck)
    else:
        records.append({"step": "6/9 build_deck", "rc": -2, "duration_sec": 0, "log": "", "note": "无 deck_spec，跳过"})

    if deck_ok:
        run_step("7/9 render_preview", [py, pys("render_preview.py"), "--deck", deck, "--spec", spec_path,
                                        "--outdir", outdir, "--report", os.path.join(work, "render_log.json")],
                 logdir, records)
    else:
        records.append({"step": "7/9 render_preview", "rc": -2, "duration_sec": 0, "log": "", "note": "无 deck.pptx，跳过"})

    if deck_ok:
        rc8 = run_step("8/9 check_deck", [py, pys("check_deck.py"), "--deck", deck, "--spec", spec_path,
                                          "--work", work, "--config", cfg,
                                          "--render-log", os.path.join(work, "render_log.json"),
                                          "--out", os.path.join(work, "verification.json")], logdir, records)
        if rc8 not in (0, 3) or not os.path.isfile(os.path.join(work, "verification.json")):
            dump_json(os.path.join(work, "verification.json"), {
                "checks": [], "per_slide": [], "passed": 0, "total": 0, "critical_failed": ["check_deck_not_run"],
                "all_pass": False, "critical_all_pass": False,
                "summary": f"check_deck 执行异常 rc={rc8}，未产生有效自检；status 应标 partial",
                "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat()})
    else:
        dump_json(os.path.join(work, "verification.json"), {
            "checks": [], "per_slide": [], "passed": 0, "total": 0, "critical_failed": ["deck_not_built"],
            "all_pass": False, "critical_all_pass": False,
            "summary": "deck 未生成（上游步骤失败），无有效自检；status 应标 partial",
            "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat()})
        records.append({"step": "8/9 check_deck", "rc": -2, "duration_sec": 0, "log": "", "note": "无 deck.pptx，跳过"})

    # ---- 8b 只读模板保真审计（v5 新增；只观测，不修改 deck/模板，也不作为 critical 门）----
    fidelity_path = os.path.join(work, "template_fidelity.json")
    try:
        if os.path.isfile(fidelity_path):
            os.remove(fidelity_path)
    except OSError:
        pass
    if deck_ok:
        rcf = run_step("8b/9 template_fidelity",
                       [py, pys("template_fidelity.py"), "--template", template, "--deck", deck,
                        "--out", fidelity_path], logdir, records, timeout=120)
        if not os.path.isfile(fidelity_path):
            dump_json(fidelity_path, {
                "schema": "q9-template-fidelity/v1",
                "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
                "status": "unverifiable", "reason": f"template_fidelity.py 未产出报告 rc={rcf}；不表示保真通过。"})
    else:
        dump_json(fidelity_path, {
            "schema": "q9-template-fidelity/v1",
            "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
            "status": "not_applicable", "reason": "deck 未生成，无法比较模板保真。"})
        records.append({"step": "8b/9 template_fidelity", "rc": -2, "duration_sec": 0, "log": "", "note": "无 deck.pptx，跳过只读审计"})

    # ---- pipeline_log（在 finalize 之前写，finalize 会收进 result.run_log 与 run_log.json）----
    failed = [r["step"] for r in records if r.get("rc", 0) not in (0, 3)]
    plog = {"schema": "q9-pipeline-log/v2", "case": os.path.abspath(a.case) if a.case else "",
            "skill_version": (load_json(cfg, {}) or {}).get("skill_version", "q9-academic-deck-edit-v5"),
            "python": sys.version.split()[0], "platform": os.name,
            "started_at": datetime.fromtimestamp(t_start).astimezone().replace(microsecond=0).isoformat(),
            "duration_sec": None, "steps": records, "failed_steps": failed,
            "spec_version": str(((load_json(spec_path, {}) or {}).get("meta") or {}).get("version", "")),
            "deck_built": bool(deck_ok)}
    plog["duration_sec"] = round(time.time() - t_start, 2)
    dump_json(os.path.join(work, "pipeline_log.json"), plog)

    # ---- 9 finalize（永远执行；即使前序失败也产出诚实 result.json）----
    fin = [py, pys("finalize_result.py"), "--work", work, "--outdir", outdir, "--spec", spec_path]
    if a.no_bundle:
        fin.append("--no-bundle")
    rc9 = run_step("9/9 finalize_result", fin, logdir, records)
    plog["steps"] = records
    plog["duration_sec"] = round(time.time() - t_start, 2)
    plog["failed_steps"] = [r["step"] for r in records if r.get("rc", 0) not in (0, 3)]
    dump_json(os.path.join(work, "pipeline_log.json"), plog)
    # run_log.json 同步最终版（finalize 在写 result 时读到的是上面的版本；此处补写一次确保 steps 完整）
    try:
        rl = load_json(os.path.join(outdir, "run_log.json"), {}) or {}
        if rl:
            rl["steps"] = records
            rl["failed_steps"] = plog["failed_steps"]
            rl["duration_sec"] = plog["duration_sec"]
            dump_json(os.path.join(outdir, "run_log.json"), rl)
        rp = os.path.join(outdir, "result.json")
        rj = load_json(rp, {}) or {}
        if rj:
            rj["run_log"] = dict(rl or plog)
            dump_json(rp, rj)
    except OSError:
        pass

    print(f"\n[done] deck={deck}\n[done] result={os.path.join(outdir, 'result.json')}")
    if failed or rc9 != 0:
        print(f"[note] 失败步骤: {failed}；result.status 以 finalize 输出为准（partial 表示需复核）")


if __name__ == "__main__":
    main()
