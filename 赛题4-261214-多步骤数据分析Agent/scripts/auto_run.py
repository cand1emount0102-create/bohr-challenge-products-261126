#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""零参数一键入口：Agent 只需运行 `python scripts/auto_run.py`。

自动完成：定位 case.json → 推断材料根目录 → 选输出目录 → 跑编排 pipeline →
生成标注图（SVG+PNG；matplotlib 不可用时纯标准库降级）→ 自检 → 落盘 result.json。
任何一步失败都写 partial/failed 产物并打印可读诊断，不静默退出。

用法（全部可选）：
  python scripts/auto_run.py
  python scripts/auto_run.py --case /input/case.json --out /app/output
受控环境可用 Q4_CASE、Q4_OUTPUT_DIR、Q4_WORK_DIR 指定前三者。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)


def _find_case(explicit: str) -> str:
    """按平台契约优先 /input/case.json，再退回常见位置。"""
    cands = []
    if explicit:
        cands.append(explicit)
    env_case = os.environ.get("Q4_CASE") or os.environ.get("CASE_JSON")
    if env_case:
        cands.append(env_case)
    cands += [
        "/input/case.json",
        os.path.join(os.getcwd(), "case.json"),
        os.path.join(os.getcwd(), "input", "case.json"),
        os.path.join(SKILL_ROOT, "case.json"),
    ]
    for p in cands:
        if p and os.path.isfile(p):
            return os.path.abspath(p)
    return ""


def _find_data_root(case_path: str) -> str:
    """从 case 的文件路径推断材料根目录，供相对路径解析。"""
    try:
        with open(case_path, encoding="utf-8") as f:
            case = json.load(f)
    except Exception:
        return ""
    hints = []
    def walk(node):
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
        elif isinstance(node, str) and any(node.lower().endswith(e) for e in
                                           (".csv", ".tsv", ".xlsx", ".xls", ".sqlite", ".sqlite3", ".db")):
            hints.append(node)
    walk(case.get("files", case))
    case_dir = os.path.dirname(os.path.abspath(case_path))
    for h in hints:
        # 绝对路径的直接试
        if os.path.isabs(h) and os.path.exists(h):
            return os.path.dirname(h)
        # 相对路径：case 目录、/input、工作区根
        for base in (case_dir, "/input", os.getcwd()):
            joined = os.path.abspath(os.path.join(base, h))
            if os.path.exists(joined):
                return os.path.dirname(joined) if os.path.isfile(joined) else joined
    return case_dir


def _choose_dirs(out: str, work: str) -> tuple[str, str]:
    """优先平台契约路径，无法写时退回工作区，保证一定落盘。"""
    home = os.path.expanduser("~")
    out = out or os.environ.get("Q4_OUTPUT_DIR") or ""
    work = work or os.environ.get("Q4_WORK_DIR") or ""
    if not out:
        for c in ("/app/output", os.path.join(home, "q4_output")):
            try:
                os.makedirs(c, exist_ok=True)
                out = c
                break
            except OSError:
                continue
        out = out or os.path.join(os.getcwd(), "output")
    if not work:
        for c in ("/app/work", os.path.join(home, "q4_work")):
            try:
                os.makedirs(c, exist_ok=True)
                work = c
                break
            except OSError:
                continue
        work = work or os.path.join(os.getcwd(), "work")
    return os.path.abspath(out), os.path.abspath(work)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--work", default="")
    ap.add_argument("--seed", type=int, default=20261214)
    a = ap.parse_args()

    case_path = _find_case(a.case)
    if not case_path:
        msg = {"status": "failed", "error": "case.json not found",
               "hint": "把 case.json 放到 /input/case.json，或用 --case 指定，或设 CASE_JSON 环境变量"}
        print(json.dumps(msg, ensure_ascii=False, indent=2))
        sys.exit(2)
    out, work = _choose_dirs(a.out, a.work)
    data_root = _find_data_root(case_path)
    cfg = os.path.join(SKILL_ROOT, "configs", "defaults.yaml")
    print(f"[auto_run] case={case_path}\n[auto_run] data_root={data_root}\n"
          f"[auto_run] out={out}\n[auto_run] work={work}", flush=True)

    cmd = [sys.executable, os.path.join(HERE, "pipeline.py"),
           "--case", case_path, "--out", out, "--work", work,
           "--config", cfg, "--data-root", data_root, "--seed", str(a.seed)]
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)
    print(proc.stdout)
    if proc.stderr:
        print(proc.stderr, file=sys.stderr)

    result_path = os.path.join(out, "result.json")
    if not os.path.isfile(result_path):
        fallback = {"status": "failed", "error": "pipeline 未产出 result.json",
                    "stderr": proc.stderr[-1000:], "case": case_path}
        with open(result_path, "w", encoding="utf-8") as f:
            json.dump(fallback, f, ensure_ascii=False, indent=2)
        print(json.dumps(fallback, ensure_ascii=False))
        sys.exit(1)

    with open(result_path, encoding="utf-8") as f:
        result = json.load(f)
    figures = []
    for value in result.values():
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.lower().endswith((".svg", ".png", ".jpg", ".jpeg", ".webp", ".pdf", ".html", ".gif")) and item not in figures:
                    figures.append(item)
    step_list = next((value for value in result.values()
                      if isinstance(value, list) and value
                      and all(isinstance(s, dict) and "step_id" in s for s in value)), [])
    summary = {"case": case_path, "out": out, "work": work,
               "status": result.get("status"), "result": result_path,
               "figures": figures, "steps": len(step_list)}
    print("[auto_run] DONE " + json.dumps(summary, ensure_ascii=False))
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
