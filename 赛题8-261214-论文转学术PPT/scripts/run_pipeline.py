# -*- coding: utf-8 -*-
"""Q8 一键流水线：inspect → analyze → figures → (draft) → narrative(init/apply) → build → render → check → finalize。

默认不覆盖已有的 work/deck_spec.json（保护 Agent 审阅改写后的版本）；需要重新起草时加 --redraft。
每一步都把真实 stdout/stderr 透传；任何关键步骤失败立即停止并给出原因。

用法:
  python scripts/run_pipeline.py --case /input/case.json --work work --outdir /app/output
  python scripts/run_pipeline.py --case input/case.json --work work --outdir output --template input/template.pptx
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))


def step(name, cmd, cwd=None):
    print(f"\n=== [{name}] ===\n$ " + " ".join(str(c) for c in cmd))
    r = subprocess.run(cmd)
    print(f"--- [{name}] exit={r.returncode}")
    return r.returncode


def main():
    ap = argparse.ArgumentParser(description="Q8 论文转学术 PPT 一键流水线")
    ap.add_argument("--case", default=None)
    ap.add_argument("--input-dir", default=None)
    ap.add_argument("--work", default="work")
    ap.add_argument("--outdir", default="output")
    ap.add_argument("--config", default=os.path.join(ROOT, "assets", "deck_config.json"))
    ap.add_argument("--template", default=None)
    ap.add_argument("--paper", default=None)
    ap.add_argument("--redraft", action="store_true")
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
    if step("1/9 inspect_inputs", cmd) != 0:
        sys.exit("inspect_inputs 失败")
    for name, script in (("2/9 analyze_paper", "analyze_paper.py"),
                         ("3/9 extract_figures", "extract_figures.py")):
        if step(name, [py, os.path.join(HERE, script), "--work", work]) != 0:
            sys.exit(f"{script} 失败")
    spec = os.path.join(work, "deck_spec.json")
    redraft = a.redraft or not os.path.isfile(spec)
    if os.path.isfile(spec) and not redraft:
        try:
            import json as _json
            import shutil as _shutil
            old = _json.load(open(spec, encoding="utf-8"))
            old_cid = str((old.get("meta") or {}).get("case_id") or "")
            new_cid = str(_json.load(open(os.path.join(work, "01_inputs.json"), encoding="utf-8")).get("case_id") or "")
            if old_cid and new_cid and old_cid != new_cid:
                bak = spec + ".prev_case.json"
                _shutil.copyfile(spec, bak)
                print(f"[guard] 已有 deck_spec.case_id={old_cid!r} 与当前 case={new_cid!r} 不一致，"
                      f"已备份为 {os.path.basename(bak)} 并重新起草")
                redraft = True
        except Exception as e:  # noqa: BLE001
            print(f"[guard] deck_spec.json 无法解析（{e}），重新起草")
            redraft = True
    if redraft:
        if step("4/9 draft_spec", [py, os.path.join(HERE, "draft_spec.py"), "--work", work,
                                   "--config", cfg]) != 0:
            sys.exit("draft_spec 失败")
    else:
        print(f"\n=== [4/9 draft_spec] ===\n已有 {spec}，保留 Agent 版本（如需重起草加 --redraft）")
    # 4b/9 narrative 工作表：首次生成（之后 Agent 填写并重跑本命令）；已填写则合并回 deck_spec
    nar = os.path.join(work, "narrative.json")
    if not os.path.isfile(nar):
        step("4b/9 narrative_init", [py, os.path.join(HERE, "apply_narrative.py"), "--work", work,
                                     "--config", cfg, "--init"])
    else:
        step("4b/9 apply_narrative", [py, os.path.join(HERE, "apply_narrative.py"), "--work", work,
                                      "--config", cfg])
    inputs = {}
    try:
        import json
        inputs = json.load(open(os.path.join(work, "01_inputs.json"), encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    template = a.template or inputs.get("template") or ""
    deck = os.path.join(outdir, "deck.pptx")
    if step("5/9 build_deck", [py, os.path.join(HERE, "build_deck.py"), "--spec", spec,
                               "--template", template, "--out", deck, "--config", cfg,
                               "--report", os.path.join(work, "build_report.json")]) != 0:
        sys.exit("build_deck 失败")
    if step("6/9 render_preview", [py, os.path.join(HERE, "render_preview.py"), "--deck", deck,
                                   "--spec", spec, "--outdir", outdir,
                                   "--report", os.path.join(work, "render_log.json")]) not in (0,):
        sys.exit("render_preview 失败")
    rc = step("7/9 check_deck", [py, os.path.join(HERE, "check_deck.py"), "--deck", deck,
                                 "--spec", spec, "--work", work, "--config", cfg,
                                 "--render-log", os.path.join(work, "render_log.json"),
                                 "--out", os.path.join(work, "verification.json")])
    # check_deck 返回 3 表示有 critical 未过：仍然产出 result.json（status=partial），不中断交付
    if rc not in (0, 3):
        sys.exit("check_deck 执行异常")
    fin = [py, os.path.join(HERE, "finalize_result.py"), "--work", work, "--outdir", outdir, "--spec", spec]
    if a.no_bundle:
        fin.append("--no-bundle")
    if step("8/9 finalize_result", fin) != 0:
        sys.exit("finalize_result 失败")
    print(f"\n[done] deck={deck}\n[done] result={os.path.join(outdir, 'result.json')}")
    if rc == 3:
        print("[note] 自检存在 critical 未过项：status 已标 partial，请查看 work/verification.json")


if __name__ == "__main__":
    main()
