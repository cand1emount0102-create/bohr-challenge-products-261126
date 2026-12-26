# -*- coding: utf-8 -*-
"""Q9 v4 editorial pipeline.

Two authoring modes share the same deterministic build/audit/render tail:
  auto/prepare -> evidence pack + machine-validated story template (needs author)
  finish       -> materialize authored story -> native deck -> render -> audit -> package

No network, no bundled secrets, and no synthetic-number autofill.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def dump(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2)


def script(name):
    return os.path.join(HERE, name)


def main():
    ap = argparse.ArgumentParser(description="Q9 v4: evidence-driven editorial PPT pipeline")
    ap.add_argument("--case", default=None, help="case.json (otherwise auto-discovered by inspect_inputs)")
    ap.add_argument("--work", default="work")
    ap.add_argument("--outdir", default="output")
    ap.add_argument("--config", default=os.path.join(HERE, "..", "assets", "deck_config.json"))
    ap.add_argument("--template", default=None)
    ap.add_argument("--paper", default=None)
    ap.add_argument("--story", default=None, help="authored story JSON; default <work>/story.json")
    ap.add_argument("--phase", choices=("auto", "prepare", "finish"), default="auto")
    ap.add_argument("--refresh", action="store_true", help="rerun input inspection/analysis/extraction")
    ap.add_argument("--no-bundle", action="store_true")
    args = ap.parse_args()
    for label, value in (("--case", args.case), ("--paper", args.paper), ("--template", args.template), ("--story", args.story)):
        if value and not os.path.isfile(os.path.abspath(value)):
            print(f"[pipeline] {label} path not found: {os.path.abspath(value)}", file=sys.stderr)
            return 2
    work, outdir = os.path.abspath(args.work), os.path.abspath(args.outdir)
    logdir = os.path.join(work, "logs")
    os.makedirs(logdir, exist_ok=True)
    os.makedirs(outdir, exist_ok=True)
    story_path = os.path.abspath(args.story) if args.story else os.path.join(work, "story.json")
    pipe_path = os.path.join(work, "pipeline_log.json")
    previous = load(pipe_path, {}) or {}
    records = []
    started = time.time()

    def run_step(name, cmd, timeout=600):
        t0 = time.time()
        try:
            proc = subprocess.run([PY, "-B"] + cmd, cwd=HERE, env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
            rc, output = proc.returncode, proc.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired as exc:
            rc, output = 124, f"TIMEOUT after {timeout}s\n" + (exc.stdout or b"").decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else f"TIMEOUT after {timeout}s"
        dt = round(time.time() - t0, 2)
        with open(os.path.join(logdir, name + ".log"), "w", encoding="utf-8") as f:
            f.write(output)
        rec = {"step": name, "cmd": cmd, "rc": rc, "duration_sec": dt,
               "log": os.path.relpath(os.path.join(logdir, name + ".log"), work)}
        records.append(rec)
        print(f"[{name}] rc={rc} time={dt:.2f}s")
        if rc != 0 or output.strip():
            for line in output.strip().splitlines()[-8:]:
                print("   " + line)
        return rc

    def persist(status, **extra):
        now = datetime.now().astimezone().replace(microsecond=0).isoformat()
        payload = {"engine": "q9-editorial-pipeline-v4", "phase": args.phase, "status": status,
                   "started_at": previous.get("started_at") if previous.get("phase") == args.phase else now,
                   "updated_at": now, "duration_sec_this_run": round(time.time() - started, 2),
                   "case": os.path.abspath(args.case) if args.case else None, "work": work, "outdir": outdir,
                   "story": story_path, "steps": records,
                   "notes": ["作者路径：先 --phase prepare，按 editorial_brief 写 story.json；随后 --phase finish。",
                             "确定性路径：不需要任何 API 凭据；渲染使用本机 PowerPoint/LibreOffice/兼容后端。"]}
        payload.update(extra)
        dump(pipe_path, payload)
        return payload

    def fail(msg, code=1, status="failed"):
        persist(status, error=msg)
        print("[pipeline] " + msg, file=sys.stderr)
        return code

    # ---- evidence spine (reuse iff already present and valid enough) ----
    inp_path, ana_path = os.path.join(work, "01_inputs.json"), os.path.join(work, "paper_analysis.json")
    map_path, paper_path = os.path.join(work, "figures_map.json"), os.path.join(work, "paper.txt")
    if args.refresh or not all(os.path.isfile(x) for x in (inp_path, ana_path, map_path, paper_path)):
        cmd = [script("inspect_inputs.py"), "--work", work, "--config", os.path.abspath(args.config)]
        for opt, val in (("--case", args.case), ("--paper", args.paper), ("--template", args.template)):
            if val:
                cmd += [opt, os.path.abspath(val)]
        rc = run_step("1_inspect_inputs", cmd)
        if rc != 0:
            return fail("input inspection failed; the pipeline did not fabricate content", rc)
    else:
        records.append({"step": "1_inspect_inputs", "rc": 0, "duration_sec": 0, "log": "", "note": "reused existing evidence inputs"})

    if args.refresh or not os.path.isfile(ana_path):
        rc = run_step("2_analyze_paper", [script("analyze_paper.py"), "--work", work])
        if rc != 0:
            return fail("paper analysis failed", rc)
    else:
        records.append({"step": "2_analyze_paper", "rc": 0, "duration_sec": 0, "log": "", "note": "reused paper_analysis.json"})

    if args.refresh or not os.path.isfile(map_path):
        rc = run_step("3_extract_figures", [script("extract_figures.py"), "--work", work])
        if rc != 0:
            return fail("figure extraction failed", rc)
    else:
        records.append({"step": "3_extract_figures", "rc": 0, "duration_sec": 0, "log": "", "note": "reused figures_map.json"})

    # ---- authoring gate ----
    need_prepare = args.phase == "prepare" or not os.path.isfile(story_path)
    if need_prepare:
        rc = run_step("4_prepare_story", [script("editorial_studio.py"), "prepare", "--work", work])
        if rc != 0:
            return fail("editorial story preparation failed", rc)
        if args.phase == "prepare" or not os.path.isfile(story_path):
            persist("prepared", next_action="Author work/story.json from editorial_brief.md/json; then rerun --phase finish.")
            print("[pipeline] PREPARED — now author story.json; the scaffold is not a finished presentation.")
            print("[pipeline] next: python scripts/run_pipeline.py --phase finish --work work --outdir output")
            return 0
    elif args.phase == "finish":
        records.append({"step": "4_prepare_story", "rc": 0, "duration_sec": 0, "log": "", "note": "authored story supplied; evidence brief untouched"})

    # ---- deterministic finish ----
    if not os.path.isfile(story_path):
        return fail("story.json missing — author it before --phase finish", 2)
    if os.path.abspath(story_path) != os.path.abspath(os.path.join(work, "story.json")):
        shutil.copyfile(story_path, os.path.join(work, "story.json"))
    rc = run_step("5_materialize_story", [script("editorial_studio.py"), "materialize", "--work", work, "--story", story_path])
    if rc != 0:
        return fail("story validation/materialize failed; fix the reported content errors", rc)
    validation = load(os.path.join(work, "editorial_validation.json"), {}) or {}
    if not validation.get("ok"):
        return fail("editorial validation did not pass: " + str(validation.get("errors")), 90)

    deck = os.path.join(outdir, "deck.pptx")
    rc = run_step("6_build_editorial", [script("build_editorial.py"), "--spec", os.path.join(work, "editorial_spec.json"),
                                        "--work", work, "--out", deck, "--report", os.path.join(work, "build_report.json")])
    if rc != 0 or not os.path.isfile(deck):
        return fail("deck build failed", rc or 91)

    rc_render = run_step("7_render_preview", [script("render_preview.py"), "--deck", deck, "--spec", os.path.join(work, "editorial_spec.json"),
                                              "--outdir", outdir, "--report", os.path.join(work, "render_log.json")], timeout=300)
    render = load(os.path.join(work, "render_log.json"), {}) or {}
    if rc_render != 0 or render.get("status") != "success":
        # Finalize even a render-incomplete deliverable as honest partial.
        fin = run_step("8_check_editorial", [script("check_editorial.py"), "--deck", deck, "--spec", os.path.join(work, "editorial_spec.json"), "--work", work], timeout=120)
        rc_fin = run_step("9_finalize_result", [script("finalize_editorial.py"), "--work", work, "--outdir", outdir] + (["--no-bundle"] if args.no_bundle else []), timeout=120)
        return fail("rendering did not complete successfully; packaged as partial for diagnosis", rc_render or 92, "partial")

    rc_check = run_step("8_check_editorial", [script("check_editorial.py"), "--deck", deck, "--spec", os.path.join(work, "editorial_spec.json"), "--work", work], timeout=120)
    rc_fin = run_step("9_finalize_result", [script("finalize_editorial.py"), "--work", work, "--outdir", outdir] + (["--no-bundle"] if args.no_bundle else []), timeout=120)
    vv = load(os.path.join(work, "verification.json"), {}) or {}
    final = persist("success" if rc_check == 0 and rc_fin == 0 else "partial",
                    deck_sha256=vv.get("deck_sha256"), verification_summary=vv.get("summary"))
    result_path = os.path.join(outdir, "result.json")
    if os.path.isfile(result_path):
        res = load(result_path, {}) or {}
        res["run_log"] = final
        dump(result_path, res)
        dump(os.path.join(outdir, "run_log.json"), final)
    print(f"[pipeline] {final['status']} — deck={deck}")
    print(f"[pipeline] result={result_path}")
    return 0 if rc_check == 0 and rc_fin == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
