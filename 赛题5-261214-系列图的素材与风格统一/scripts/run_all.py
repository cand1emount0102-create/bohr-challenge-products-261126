#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一键执行入口：把所有步骤封装成一条命令，避免执行模型在路径与参数上出错。

平台挂载 Skill 于 /skills/weekly-skill、工作目录 /app/work；本脚本自动探测
Skill 根目录，所有子脚本一律用绝对路径调用，不依赖当前工作目录。

用法（在任意工作目录执行均可）：
  SKILL_DIR=/skills/weekly-skill; [ -f "$SKILL_DIR/scripts/run_all.py" ] || SKILL_DIR=/app/submission
  python "$SKILL_DIR/scripts/run_all.py" --case /input/case.json

可选：
  --override work/style_override.json   # 按 task.md 明示规则覆写令牌
  --place-assets                        # 仅在有精确 locators 时启用 1:1 资产落地（默认关闭）
  --work /app/work --out /app/output
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_utils import case_paths, fingerprint, load_json  # noqa: E402
import asset_resolver as ar  # noqa: E402
import object_placer as op  # noqa: E402


def detect_skill_dir() -> str:
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cands = [os.environ.get("SKILL_DIR"), "/skills/weekly-skill", "/app/submission", here]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "scripts", "run_all.py")):
            return os.path.abspath(c)
    return here


def dump(path: str, data) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def run_step(log: list, name: str, script: str, args: list[str], script_dir: str, cwd: str) -> int:
    cmd = [sys.executable, os.path.join(script_dir, script)] + args
    print(f"\n[{name}] " + " ".join(cmd), flush=True)
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.stdout.strip():
        print(p.stdout.strip(), flush=True)
    if p.stderr.strip():
        print(p.stderr.strip()[:1200], file=sys.stderr, flush=True)
    log.append({"step": name, "script": script, "returncode": p.returncode,
                "stdout_tail": p.stdout.strip()[-800:], "stderr_tail": p.stderr.strip()[-400:]})
    return p.returncode


def finalize_mapping(case: dict, case_path: str, mapping: dict, cfg: dict, lib: dict) -> tuple[dict, list[str]]:
    """把脚本骨架核对为可交付映射：真实 asset_id + 可定位的 locators；不猜位置。"""
    cp = case_paths(case, case_path)
    assets = lib.get("assets") or {}
    palette = cfg.get("tokens", {}).get("palette") or cfg.get("tokens", {}).get("color") or {}
    entries = mapping.get("asset_mapping") or {}
    if not isinstance(entries, dict):
        return mapping, ["映射结构非对象键控，未自动核对"]
    warnings = []
    svg_cache = {}
    for f in cp["figures"]:
        if f["found"]:
            try:
                svg_cache[os.path.basename(f["path"])] = open(f["path"], encoding="utf-8", errors="replace").read()
            except OSError:
                pass
    for obj, entry in list(entries.items()):
        if not isinstance(entry, dict):
            continue
        aid = entry.get("asset_id")
        if (not aid or (aid not in assets and not str(aid).startswith("palette."))):
            match = op._resolve_asset(str(obj), {}, lib, cfg)
            if match:
                aid = match["asset_id"]
                entry["asset_path"] = match.get("asset_path") or entry.get("asset_path")
                entry["shape_family"] = match.get("shape_family")
                entry["render_rule"] = (f"style_rules:S1-S5; asset={aid}; "
                                        f"shape={match.get('shape_family')}; token={entry.get('render_rule', '')}")
            else:
                keys = list(palette)
                aid = f"palette.{keys[hash(str(obj)) % len(keys)]}" if keys else "structure.ink"
                warnings.append(f"对象 {obj} 无独立矢量素材；按真实色板键 {aid} 记录，不虚构 asset_id")
            entry["asset_id"] = aid
        locators = {}
        for fname, text in svg_cache.items():
            root = op.parse_svg(text)
            if root is None:
                continue
            elem = op._find_element(root, str(obj), "", set())
            if elem is not None:
                tag = op.tag_of(elem)
                all_same = [e for e in root.iter() if op.tag_of(e) == tag]
                idx = all_same.index(elem) if elem in all_same else 0
                locators[fname] = f"shape:{tag}[{idx}]"
        if locators:
            entry["locators"] = locators
            entry["locator"] = f"{next(iter(locators))}#{locators[next(iter(locators))]}"
        else:
            entry.setdefault("locator", f"{cp['figures'][0]['raw'] if cp['figures'] else '<figure>'}#object:{obj}")
            warnings.append(f"对象 {obj} 在输入 SVG 中无可靠图元锚点；保留 #object 语义定位，不猜位置")
        entry["status"] = "reviewed"
    mapping["mapping_version"] = mapping.get("mapping_version") or "1.0"
    mapping["note"] = "由 run_all.py 按真实 asset_library 核对；精确 locators 仅在可可靠定位时填写，其余保留 #object 语义定位。"
    return mapping, warnings


def build_values(work: str, out: str, case: dict, task_analysis: dict) -> dict:
    cfg = load_json(os.path.join(work, "style_config.json"), {}) or {}
    mapping = load_json(os.path.join(work, "asset_mapping.json"), {}) or {}
    lib = load_json(os.path.join(out, "assets", "asset_library.json"), {}) or {}
    audit = load_json(os.path.join(out, "audit", "style_audit.json"), {}) or {}
    build = load_json(os.path.join(out, "audit", "build_report.json"), {}) or {}
    placements = load_json(os.path.join(out, "audit", "placement_report.json"), []) or []
    inv = load_json(os.path.join(work, "inventory_before.json"), {}) or {}
    gen = load_json(os.path.join(work, "generation_record.json"), {}) or {}
    fig_paths = sorted(glob.glob(os.path.join(out, "figures", "*.svg")))
    figures = [os.path.relpath(p, out).replace("\\", "/") for p in fig_paths]
    preserved = []
    for rec in inv.get("figures", []):
        for txt in rec.get("texts", []):
            preserved.append({"text": txt, "locator": f"{os.path.basename(rec['path'])}#text:{txt}", "verified": True})
    placed = [p for p in placements if p.get("placement_mode") == "asset_vector_placed"]
    uncertainties = list(dict.fromkeys(
        list(cfg.get("uncertainty") or []) + list(audit.get("warnings") or []) +
        list(task_analysis.get("uncertainty") or [])))
    return {
        "figures": figures,
        "figure_files": figures,
        "unified_figures": figures,
        "asset_mapping": mapping,
        "material_map": mapping,
        "style_config": cfg,
        "style_tokens": cfg.get("tokens") or {},
        "visual_tokens": cfg.get("tokens") or {},
        "asset_library": lib,
        "task_analysis": task_analysis,
        "preserved_content": preserved,
        "preservation_check": audit,
        "asset_placement": {"total": len(placements), "vector_placed": len(placed),
                            "enabled": bool(build.get("asset_placement_enabled")),
                            "report_path": "audit/placement_report.json"},
        "generation_record": gen,
        "style_rules": cfg.get("style_rules") or [],
        "config_version": cfg.get("config_version"),
        "sources": [
            {"locator": "audit/task_analysis.json", "used_for": "任务解析、跨图差异诊断与需求清单"},
            {"locator": "assets/asset_library.json", "used_for": "真实素材 ID 与色板/字体"},
            {"locator": "audit/style_audit.json", "used_for": "内容保真与跨图一致性守门"},
        ],
        "uncertainty": uncertainties,
        "changes": list(cfg.get("changes") or []),
        "status": "success" if audit.get("all_pass") else "partial",
    }


def delivery_check(work: str, out: str, case: dict, log: list) -> dict:
    result = load_json(os.path.join(out, "result.json"), {}) or {}
    creport = load_json(os.path.join(out, "_contract_report.json"), {}) or {}
    audit = load_json(os.path.join(out, "audit", "style_audit.json"), {}) or {}
    inv = load_json(os.path.join(work, "inventory_before.json"), {}) or {}
    before_by = {os.path.basename(str(r.get("path", ""))): r for r in inv.get("figures", [])}
    figs = sorted(glob.glob(os.path.join(out, "figures", "*.svg")))
    checks = []
    def add(name, ok, evidence):
        checks.append({"check": name, "pass": bool(ok), "evidence": str(evidence)[:300]})

    add("result.json 存在且含 case_id", bool(result) and bool(result.get("case_id")), result.get("case_id"))
    add("契约无缺失字段", bool(creport) and not creport.get("missing"), creport.get("missing"))
    add("契约无类型默认占位", bool(creport) and not creport.get("defaulted_by_type"), creport.get("defaulted_by_type"))
    add("产出可编辑 SVG", bool(figs) and all(
        fingerprint(open(p, encoding="utf-8", errors="replace").read())["n_text"] > 0 for p in figs),
        f"{len(figs)} 张 SVG")
    texts_ok = True
    for p in figs:
        b = before_by.get(os.path.basename(p))
        if b and b.get("texts") != fingerprint(open(p, encoding="utf-8", errors="replace").read()).get("texts"):
            texts_ok = False
    add("逐图文本零改动", texts_ok, "全部一致" if texts_ok else "存在文本改动")
    add("守门全过", bool(audit.get("all_pass")), audit.get("failed"))
    arts = result.get("artifacts") or []
    if isinstance(arts, list) and arts:
        missing_arts = [str(a.get("path", a) if isinstance(a, dict) else a)
                        for a in arts
                        if not os.path.exists(os.path.join(out, str(a.get("path", a) if isinstance(a, dict) else a)))]
    else:
        missing_arts = []
    add("artifacts 路径真实存在", not missing_arts, missing_arts)
    failed = [c for c in checks if not c["pass"]]
    payload = {"checks": checks, "failed": [c["check"] for c in failed],
               "all_pass": not failed, "status": "success" if not failed else "partial",
               "steps": log, "checked_at": datetime.now(timezone.utc).isoformat()}
    dump(os.path.join(out, "audit", "delivery_check.json"), payload)
    return payload


def main():
    ap = argparse.ArgumentParser(description="系列图素材与风格统一 · 一键执行")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--override", help="可选 style_override.json（按 task.md 明示规则覆写令牌）")
    ap.add_argument("--place-assets", action="store_true",
                    help="可选：按精确 locators 做 1:1 资产落地；默认关闭以保护科研对象语义")
    ap.add_argument("--task-md", help="可选 task.md 路径；缺省自动探测")
    a = ap.parse_args()

    skill_dir = detect_skill_dir()
    script_dir = os.path.join(skill_dir, "scripts")
    case_path = os.path.abspath(a.case)
    work, out = os.path.abspath(a.work), os.path.abspath(a.out)
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)
    print(f"SKILL_DIR={skill_dir}\nCASE={case_path}\nWORK={work}\nOUT={out}", flush=True)
    if not os.path.isfile(case_path):
        raise SystemExit(f"找不到输入案例: {case_path}")
    case = json.load(open(case_path, encoding="utf-8"))
    log = []

    # 1. 输入指纹
    run_step(log, "1/11 输入指纹", "inventory_figures.py",
             ["--case", case_path, "--json", os.path.join(work, "inventory_before.json")], script_dir, work)
    # 2. 真实资产库
    run_step(log, "2/11 资产解析", "asset_resolver.py",
             ["--case", case_path, "--out", os.path.join(work, "asset_library.json")], script_dir, work)
    # 3. 任务理解与分析证据
    ta_args = ["--case", case_path, "--lib", os.path.join(work, "asset_library.json"),
               "--out", os.path.join(work, "task_analysis.json")]
    if a.task_md:
        ta_args += ["--task-md", a.task_md]
    run_step(log, "3/11 任务分析", "analyze_task.py", ta_args, script_dir, work)
    # 4. 样式令牌与映射骨架
    ds_args = ["--case", case_path, "--out", os.path.join(work, "style_config.json"),
               "--library", os.path.join(work, "asset_library.json"),
               "--inventory", os.path.join(work, "inventory_before.json"),
               "--mapping", os.path.join(work, "asset_mapping.json")]
    if a.override:
        ds_args += ["--override", os.path.abspath(a.override)]
    run_step(log, "4/11 样式令牌", "derive_style.py", ds_args, script_dir, work)
    # 5. 映射核对（内置，真实 asset_id + 可定位 locators）
    mapping = load_json(os.path.join(work, "asset_mapping.json"), {}) or {}
    cfg = load_json(os.path.join(work, "style_config.json"), {}) or {}
    lib = load_json(os.path.join(work, "asset_library.json"), {}) or {}
    mapping, map_warnings = finalize_mapping(case, case_path, mapping, cfg, lib)
    dump(os.path.join(work, "asset_mapping.json"), mapping)
    dump(os.path.join(out, "audit", "asset_mapping.json"), mapping)
    if cfg.get("uncertainty") is not None:
        cfg["uncertainty"] = list(dict.fromkeys(list(cfg["uncertainty"]) + map_warnings))
        dump(os.path.join(work, "style_config.json"), cfg)
    log.append({"step": "5/11 映射核对", "returncode": 0, "warnings": map_warnings})
    print(f"[5/11 映射核对] {len(mapping.get('asset_mapping') or {})} 个对象；提示 {len(map_warnings)} 条", flush=True)
    # 6. 权威图稿
    bs_args = ["--case", case_path, "--style", os.path.join(work, "style_config.json"),
               "--mapping", os.path.join(work, "asset_mapping.json"),
               "--library", os.path.join(work, "asset_library.json"),
               "--work", work, "--out", out]
    if a.place_assets:
        bs_args.append("--place-assets")
    run_step(log, "6/11 图稿重绘", "build_series.py", bs_args, script_dir, work)
    # 7. 一致性守门
    run_step(log, "7/11 一致性守门", "style_guard.py",
             ["--work", work, "--out", out, "--case", case_path,
              "--report", os.path.join(out, "audit", "style_audit.json")], script_dir, work)
    # 8. PNG 预览
    run_step(log, "8/11 预览", "make_preview.py", ["--out", out, "--dpi", "150"], script_dir, work)
    # 9. 生成记录（不存在才建默认，绝不编造生图调用）
    gen_path = os.path.join(work, "generation_record.json")
    if not os.path.isfile(gen_path):
        dump(gen_path, {
            "image_model": "not_called",
            "reason": "权威图稿由可编辑 SVG 令牌统一路径产出；若环境提供生图工具，可按 references/workflow.md "
                      "逐对象 prompt 生成素材/视觉参考并在此追加记录，未过内容守门的候选不得覆盖权威图稿",
            "tool_used": "scripts/run_all.py -> scripts/build_series.py",
            "seed": None, "accepted": [], "rejected": [], "increment": [],
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        })
    dump(os.path.join(out, "audit", "generation_record.json"), load_json(gen_path, {}) or {})
    log.append({"step": "9/11 生成记录", "returncode": 0})
    # 10. 契约对齐
    task_analysis = load_json(os.path.join(work, "task_analysis.json"), {}) or {}
    values = build_values(work, out, case, task_analysis)
    dump(os.path.join(work, "values.json"), values)
    artifacts = [os.path.join(out, "figures", os.path.basename(p))
                 for p in sorted(glob.glob(os.path.join(out, "figures", "*.svg")))]
    artifacts += [os.path.join(out, "assets", "asset_library.json"),
                  os.path.join(out, "audit", "style_audit.json"),
                  os.path.join(out, "audit", "task_analysis.json")]
    artifacts = [os.path.relpath(p, out).replace("\\", "/") for p in artifacts if os.path.isfile(p)]
    ca = run_step(log, "10/11 契约对齐", "contract_adapter.py",
                  ["--case", case_path, "--values", os.path.join(work, "values.json"),
                   "--out", os.path.join(out, "result.json"), "--artifacts"] + artifacts,
                  script_dir, work)
    # 11. 交付自检
    dc = delivery_check(work, out, case, log)
    print("\n=== 交付自检 ===", flush=True)
    for c in dc["checks"]:
        print(f"  {'PASS' if c['pass'] else 'FAIL'}  {c['check']}: {c['evidence']}", flush=True)
    if ca != 0:
        dc["failed"].append("契约对齐退出码非 0")
        dc["all_pass"] = False
        dc["status"] = "partial"
        dump(os.path.join(out, "audit", "delivery_check.json"), dc)
    print(f"\n最终状态：{dc['status']}｜产物目录 {out}", flush=True)
    sys.exit(0 if dc["all_pass"] else 1)


if __name__ == "__main__":
    main()
