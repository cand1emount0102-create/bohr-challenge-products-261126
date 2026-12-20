# -*- coding: utf-8 -*-
"""Q9 一键流水线：inspect → analyze → figures → (import|draft) → edit/version → build → render → check → finalize。

编辑与版本化是 Q9 的核心步骤：
  · v1 初稿（12 页）自动快照到 work/versions/v1/；
  · edit_deck.py 按 work/edit_plan.json（若存在）或 --auto 执行编辑，产出 v2 交付版：
    versions/v2/、edit_log.json（逐页 before/after/change/reason）、version_history.json（what/why/rollback）；
  · 若已有 v2 的 deck_spec.json 且未指定 --redraft，则保留 Agent 审阅改写后的版本，不覆盖；
  · 自检发现 critical 未过时仍产出 result.json（status=partial），并提示可用 --rollback v1 回退。

用法:
  python scripts/run_pipeline.py --case /input/case.json --work work --outdir /app/output
  python scripts/run_pipeline.py --case input/case.json --work work --outdir output --edits work/edit_plan.json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))


def step(name, cmd, cwd=None):
    print(f"\n=== [{name}] ===\n$ " + " ".join(str(c) for c in cmd))
    r = subprocess.run(cmd)
    print(f"--- [{name}] exit={r.returncode}")
    return r.returncode


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def main():
    ap = argparse.ArgumentParser(description="Q9 学术 PPT 生成与编辑一键流水线")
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
    a = ap.parse_args()
    py = sys.executable
    work = os.path.abspath(a.work)
    outdir = os.path.abspath(a.outdir)
    os.makedirs(work, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)
    cfg = os.path.abspath(a.config)

    cmd = [py, os.path.join(HERE, "inspect_inputs.py"), "--work", work, "--config", cfg]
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
    if step("1/9 inspect_inputs", cmd) != 0:
        sys.exit("inspect_inputs 失败")
    for name, script in (("2/9 analyze_paper", "analyze_paper.py"),
                         ("3/9 extract_figures", "extract_figures.py")):
        if step(name, [py, os.path.join(HERE, script), "--work", work]) != 0:
            sys.exit(f"{script} 失败")

    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    spec = os.path.join(work, "deck_spec.json")
    cur = load_json(spec, {}) or {}
    cur_ver = str((cur.get("meta") or {}).get("version") or "")
    existing_v2 = os.path.isfile(spec) and cur_ver == "v2" and not a.redraft
    if a.redraft and os.path.isdir(os.path.join(work, "versions")):
        # 重新起草：清理旧快照与日志，避免旧版本记录混入新案例
        for fn in ("version_history.json", "edit_log.json", "edit_summary.json"):
            fp = os.path.join(work, fn)
            if os.path.isfile(fp):
                os.remove(fp)
        shutil.rmtree(os.path.join(work, "versions"), ignore_errors=True)

    if existing_v2:
        print(f"\n=== [4/9 draft|import] ===\n已有 v2 交付版 {spec}，保留（如需重起草加 --redraft）")
        print("\n=== [5/9 edit_deck] ===\n已有 v2 交付版，跳过编辑（版本记录在 version_history.json）")
    else:
        has_start = bool(str(inp.get("starting_deck") or "").strip())
        if has_start and (a.redraft or not os.path.isfile(spec) or cur_ver == "v1") \
                and (cur.get("meta") or {}).get("source") != "starting_deck_import":
            if step("4/9 import_deck", [py, os.path.join(HERE, "import_deck.py"), "--work", work]) != 0:
                sys.exit("import_deck 失败")
        elif a.redraft or not os.path.isfile(spec):
            if step("4/9 draft_spec", [py, os.path.join(HERE, "draft_spec.py"), "--work", work,
                                       "--config", cfg]) != 0:
                sys.exit("draft_spec 失败")
        else:
            print(f"\n=== [4/9 draft_spec] ===\n已有 v1 初稿 {spec}（未编辑），继续进入编辑")
        edits = a.edits or os.path.join(work, "edit_plan.json")
        ec = [py, os.path.join(HERE, "edit_deck.py"), "--work", work, "--config", cfg]
        if os.path.isfile(edits):
            ec += ["--edits", edits]
        else:
            ec += ["--auto"]
        if step("5/9 edit_deck", ec) != 0:
            sys.exit("edit_deck 失败")

    template = a.template or inp.get("starting_deck") or inp.get("template") or ""
    deck = os.path.join(outdir, "deck.pptx")
    if step("6/9 build_deck", [py, os.path.join(HERE, "build_deck.py"), "--spec", spec,
                                "--template", template, "--out", deck, "--config", cfg,
                                "--report", os.path.join(work, "build_report.json")]) != 0:
        sys.exit("build_deck 失败")
    if step("7/9 render_preview", [py, os.path.join(HERE, "render_preview.py"), "--deck", deck,
                                   "--spec", spec, "--outdir", outdir,
                                   "--report", os.path.join(work, "render_log.json")]) != 0:
        sys.exit("render_preview 失败")
    rc = step("8/9 check_deck", [py, os.path.join(HERE, "check_deck.py"), "--deck", deck,
                                  "--spec", spec, "--work", work, "--config", cfg,
                                  "--render-log", os.path.join(work, "render_log.json"),
                                  "--out", os.path.join(work, "verification.json")])
    if rc not in (0, 3):
        sys.exit("check_deck 执行异常")
    fin = [py, os.path.join(HERE, "finalize_result.py"), "--work", work, "--outdir", outdir, "--spec", spec]
    if a.no_bundle:
        fin.append("--no-bundle")
    if step("9/9 finalize_result", fin) != 0:
        sys.exit("finalize_result 失败")
    print(f"\n[done] deck={deck}\n[done] result={os.path.join(outdir, 'result.json')}")
    if rc == 3:
        print("[note] 自检存在 critical 未过项：status 已标 partial，请查看 work/verification.json"
              "；必要时 python scripts/edit_deck.py --work work --rollback v1")


if __name__ == "__main__":
    main()
