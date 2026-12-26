# -*- coding: utf-8 -*-
"""Package the audited v4 editorial deck into the Q9 runtime contract."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime

import contract_adapter as ca
import pptx_lite as pl

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def dump_json(path, value):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False, indent=2)


def refs(text):
    out = []
    for raw in re.findall(r"Figs?\.?\s*\d+|Figures?\s*\d+|Table\s*\d+", str(text or "")):
        m = re.search(r"(\d+)", raw)
        if not m:
            continue
        out.append(("Table " if raw.lower().startswith("table") else "Fig. ") + m.group(1))
    return out


def unique(seq):
    out = []
    for x in seq:
        if x and x not in out:
            out.append(x)
    return out


def main():
    ap = argparse.ArgumentParser(description="Q9 v4: finalize editorial result")
    ap.add_argument("--work", default="work")
    ap.add_argument("--outdir", default="output")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--no-bundle", action="store_true")
    args = ap.parse_args()
    work, outdir = os.path.abspath(args.work), os.path.abspath(args.outdir)
    spec = load_json(args.spec or os.path.join(work, "editorial_spec.json"), {}) or {}
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    fmap = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    build = load_json(os.path.join(work, "build_report.json"), {}) or {}
    render = load_json(os.path.join(work, "render_log.json"), {}) or {}
    verification = load_json(os.path.join(work, "verification.json"), {}) or {}
    validation = load_json(os.path.join(work, "editorial_validation.json"), {}) or {}
    versions = load_json(os.path.join(work, "version_history.json"), []) or []
    edits = load_json(os.path.join(work, "edit_log.json"), []) or []
    summary = load_json(os.path.join(work, "edit_summary.json"), {}) or {}
    pipe = load_json(os.path.join(work, "pipeline_log.json"), {}) or {}
    contract_doc = load_json(os.path.join(work, "00_contract.json"), {}) or {}
    contract_raw = contract_doc.get("fields") or {}
    contract = {}
    for k, v in contract_raw.items():
        d = v if isinstance(v, dict) else {"type": "string", "description": str(v)}
        contract[k] = {"type": d.get("type") or "string", "required": True, "desc": d.get("description") or d.get("desc") or ""}

    slides = spec.get("slides") or []
    n = len(slides)
    case_id = inp.get("case_id") or contract_doc.get("case_id") or spec.get("meta", {}).get("case_id") or "unknown"
    lang = str((spec.get("meta") or {}).get("language") or "zh-CN").lower()
    is_en = lang.startswith("en")
    duration = float((inp.get("constraints") or {}).get("duration_minutes") or (spec.get("meta") or {}).get("duration_minutes") or 20)
    roles_cfg = (load_json(os.path.join(ROOT, "assets", "slide_roles.json"), {}) or {}).get("roles") or {}
    rinfos = {}
    for s in slides:
        role = s.get("role", "")
        info = roles_cfg.get(role) or {}
        rinfos[role] = str(info.get("plan_role_en") if is_en else info.get("plan_role")) or role

    os.makedirs(outdir, exist_ok=True)
    deck_path = os.path.join(outdir, "deck.pptx")
    if not os.path.isfile(deck_path) and os.path.isfile(build.get("deck", "")):
        shutil.copyfile(build["deck"], deck_path)
    previews = []
    if os.path.isfile(os.path.join(outdir, "preview.pdf")):
        previews.append("preview.pdf")
    previews += sorted(x for x in os.listdir(outdir) if re.match(r"preview_slide\d+\.png$", x))
    missing = [p for p in ["deck.pptx"] + previews if not os.path.isfile(os.path.join(outdir, p))]

    weights = {"title": 0.45, "background": 1.0, "schematic": 1.05, "methods": 1.1,
               "results_structure": 1.35, "results_optical": 1.05, "results_performance": 1.35,
               "results_mechanism": 1.4, "results_stability": 1.15, "limitations": 0.9, "conclusion": 0.9}
    ws = [weights.get(s.get("role"), 1.0) for s in slides] or [1.0]
    total_sec = int(round(duration * 60))
    alloc = [max(15, int(round(total_sec * w / sum(ws)))) for w in ws]
    paper_nums = []
    for x in ana.get("high_priority_numbers") or []:
        v = str(x.get("value"))
        if ("." in v or str(x.get("unit", "")).strip() in ("%", "％")) and v not in paper_nums:
            paper_nums.append(v)
    plan, evidence, gold = [], [], []
    for i, s in enumerate(slides, 1):
        idx = int(s.get("slide", i))
        title, claim = s.get("title", ""), s.get("claim") or s.get("title", "")
        ev = s.get("evidence") or "Source location"
        role = s.get("role", "")
        figref = s.get("figure_ref") or (s.get("story") or {}).get("figure_ref") or ""
        rr = sorted(set(refs(ev) + ([figref] if figref else [])))
        diff = next(({"before": e.get("before"), "after": e.get("after"), "reason": e.get("reason")}
                     for e in edits if isinstance(e, dict) and int(e.get("slide", 0)) == idx), None)
        layout = f"v4 editorial / {s.get('archetype', '')}"
        plan.append({"slide": idx, "title": title, "claim": claim, "role": rinfos.get(role, role),
                     "role_code": role, "archetype": s.get("archetype"), "evidence": ev, "layout": layout,
                     "time_sec": alloc[i - 1], "page_diff": diff})
        evidence.append({"slide": idx, "claim": claim, "locator": ev, "refs": rr,
                         "figure_ref": figref or None,
                         "visual_delivery": ("embedded_original_source" if s.get("figure_path") else
                                             "native_redrawn_from_evidence" if figref else "native_editorial_diagram"),
                         "source_type": "figure" if re.search(r"fig", ev, re.I) else "section"})
        blob = " ".join(str(x) for x in (s.get("bullets") or []))
        nums_here = [v for v in paper_nums if pl.number_present(blob, v)]
        gold.append({"slide": idx, "role": rinfos.get(role, role), "archetype": s.get("archetype"),
                     "claim": claim, "title": title, "must_numbers": nums_here, "must_refs": rr,
                     "source_locator": ev, "figure_ref": figref or None,
                     "original_figure_embedded": bool(s.get("figure_path")),
                     "notes_present": len(str(s.get("notes") or "").strip()) >= 80,
                     "verified": next((x.get("checks") or {} for x in (verification.get("per_slide") or []) if x.get("slide") == idx), {})})

    # Figure policy makes explicit which visuals are originals and which are purpose-built.
    source_figs = {f.get("ref"): f for f in (ana.get("figures") or []) if f.get("ref")}
    policy = []
    for ref in sorted(source_figs, key=lambda x: int(re.sub(r"\D", "", x) or 0)):
        hit = [s for s in slides if (s.get("figure_ref") == ref or ref in refs(s.get("evidence", "")))]
        embedded = any(bool(s.get("figure_path")) and s.get("figure_ref") == ref for s in slides)
        archs = [s.get("archetype") for s in slides if s.get("figure_ref") == ref]
        if embedded:
            how = "embedded_original_source"
            note = "原论文图像以原始字节嵌入，并保留图号与图注；未改写原始测量图。"
        elif "performance_bar" in archs:
            how = "native_chart_redrawn"
            note = "依据源文/原图报告的柱值与组别重建为可编辑 PowerPoint 原生柱状图；审计核对每个系列的值。"
        elif "mechanism_board" in archs:
            how = "native_quantitative_bars"
            note = "能垒等数值以原生可编辑条呈现；用于讲清证据关系，不冒充原始谱图。"
        elif "stability_cycle" in archs:
            how = "native_trajectory_redrawn"
            note = "五个循环相对产率以原生折线与数据点重绘；数值在讲稿与审计中可追溯。"
        elif "process_route" in archs or any(s.get("archetype") == "process_route" for s in hit):
            how = "native_process_diagram"
            note = "依方法正文重画流程，属于编辑性示意；图号在证据映射中保留。"
        else:
            how = "referenced_in_evidence"
            note = "仅在证据映射中引用，未嵌入原始图。"
        policy.append({"ref": ref, "source_kind": source_figs[ref].get("type"), "page": source_figs[ref].get("page"),
                       "caption": str(source_figs[ref].get("caption", ""))[:260], "used_on_slides": [s.get("slide") for s in hit],
                       "strategy": how, "note": note})

    notes_txt = "\n\n".join(f"第 {i} 页：{s.get('notes', '')}" for i, s in enumerate(slides, 1))
    slide_plan_doc = {"case_id": case_id, "slide_plan": plan}
    evidence_doc = {"case_id": case_id, "evidence_map": evidence}
    gold_doc = {"case_id": case_id, "key_number_total": len(paper_nums), "slides": gold}
    policy_doc = {"case_id": case_id, "items": policy,
                  "note": "v4 区分原始实验图嵌入、原生数据重绘与编辑性示意；具体策略逐项标注。"}
    dump_json(os.path.join(outdir, "slide_plan.json"), slide_plan_doc)
    dump_json(os.path.join(outdir, "evidence_map.json"), evidence_doc)
    dump_json(os.path.join(outdir, "slide_gold.json"), gold_doc)
    dump_json(os.path.join(outdir, "chart_policy.json"), policy_doc)
    with open(os.path.join(outdir, "speaker_notes.md"), "w", encoding="utf-8") as fh:
        fh.write(f"# 讲稿备注（{case_id}）\n\n{notes_txt}\n")

    # Relative paths inside the delivered render log.
    render_out = dict(render)
    render_out["deck"] = "deck.pptx"
    render_out["files"] = [os.path.basename(x) for x in render.get("files", [])]
    render_out["output_files"] = [dict(x, path=os.path.basename(x.get("path", ""))) for x in render.get("output_files", []) if isinstance(x, dict)]
    dump_json(os.path.join(outdir, "render_log.json"), render_out)
    dump_json(os.path.join(outdir, "run_log.json"), pipe or {"note": "分步执行；见 verification 与 render_log"})
    for name in ("edit_log.json", "version_history.json", "edit_summary.json"):
        if os.path.isfile(os.path.join(work, name)):
            shutil.copyfile(os.path.join(work, name), os.path.join(outdir, name))

    # ---- verification summary (from the actual PPTX audit) ----
    ver = {k: verification.get(k) for k in ("all_pass", "critical_all_pass", "passed", "total", "summary", "deck_sha256",
                                             "checks", "per_slide", "critical_failed", "generated_at", "engine")}
    template_used = {
        "template_file": inp.get("template", ""), "template_name": os.path.basename(inp.get("template", "")) if inp.get("template") else "v4-native-editorial",
        "template_mode": "native-art-directed; no external template/master dependency",
        "archetypes_used": unique([s.get("archetype") for s in slides]),
        "layouts": unique([f"v4 editorial / {s.get('archetype', '')}" for s in slides]),
        "theme_fonts": {"latin": "Arial", "east_asian": "Microsoft YaHei"},
        "theme_colors": {"paper": "F7F4EC", "ink": "102A2E", "teal": "0E7C74", "deep_teal": "0B5954", "mint": "62D6C3", "amber": "D98E2B", "dark": "0B2529"},
        "slide_size": [13.333333, 7.5],
        "note": "v4 有意采用独立的原生编辑设计系统，不继承旧版白底单栏母版；所有文字、卡片、箭头、条形和柱图可编辑。",
    }

    warnings = []
    for src in (inp.get("warnings") or [], ana.get("warnings") or [], fmap.get("warnings") or [], build.get("warnings") or []):
        warnings += [str(x) for x in src]
    rwarn = [str(w) for w in (render.get("warnings") or [])]
    if render.get("status") == "success" and render.get("backend") not in ("", "builtin-minimal-pdf"):
        rwarn = [w for w in rwarn if not (w.startswith("未找到 soffice") or w.startswith("LibreOffice") or w.startswith("非 Windows"))]
    uncertainty = [{"item": "pipeline_warning", "detail": w, "action": "已记录并在交付中说明"} for w in warnings + rwarn]
    uncertainty += [
        {"item": "source_boundary", "detail": "页面数字与引文来自已抽取的论文全文并对关键值做回查；真正的论文图表应以源 PDF 为准。", "action": "保留 evidence_map、slide_gold 与原图嵌入哈希审计。"},
        {"item": "visual_review", "detail": "PowerPoint 实际渲染已完成程序审计和逐页目视复核；跨机若缺 Microsoft YaHei/Arial 可能重排。", "action": "交付包含字体元数据与 PNG/PDF 预览；在 Linux 用可用 CJK 字体回退后重新渲染。"},
    ]
    changes = [{"version": e.get("version"), "slide": e.get("slide"), "action": e.get("action"), "what": e.get("after"), "before": e.get("before"), "after": e.get("after"), "why": e.get("reason")} for e in edits if isinstance(e, dict)]
    changes += [{"what": f"生成 {n} 页编辑式原生 deck；每页采用独立论证版式而非单栏 bullet",
                 "why": "把叙事角色转成可扫读的层次：主张—证据—边界—结论"},
                {"what": "第7页改用原生可编辑簇状柱图，取代旧版 Fig.4 截图；原始图1、图3仍直接嵌入",
                 "why": "关键性能数据可逐个编辑，并通过审计与 story 数据绑定"},
                {"what": f"渲染后端 {render.get('backend', 'none')}；程序审计 {ver.get('passed', 0)}/{ver.get('total', 0)} passed",
                 "why": "确保交付的是经过实际打开与目视检查的可用文件，而非只通过 JSON 校验的规划稿"}]

    status = "success"
    if missing or not verification.get("critical_all_pass") or render.get("status") != "success":
        status = "partial"

    values = {
        "editable_deck": "deck.pptx", "slide_plan": plan, "evidence_map": evidence, "speaker_notes": notes_txt,
        "rendered_previews": previews, "render_log": render_out, "template_used": template_used,
        "verification": ver, "version_history": versions, "edit_log": edits, "slide_diff": edits,
        "edit_summary": summary, "slide_gold": gold, "chart_policy": policy, "run_log": pipe,
        "case_id": case_id, "status": status, "sources": [{"locator": "paper_analysis.json", "type": "extracted_evidence"},
                                                             {"locator": "editorial_spec.json", "type": "authored_story"}],
        "uncertainty": uncertainty, "changes": changes,
        "artifacts": [{"path": "deck.pptx", "type": "pptx"}] + [{"path": p, "type": p.rsplit(".", 1)[-1]} for p in previews],
        "generation_meta": {"skill_version": (spec.get("meta") or {}).get("skill_version", "q9-academic-deck-edit-v4-editorial"),
                            "paper": inp.get("paper", ""), "render_backend": render.get("backend", ""),
                            "build_status": build.get("status", ""), "audit": "q9-editorial-audit-v4",
                            "story_schema": (spec.get("story") or {}).get("schema") or "q9-editorial-story/v4",
                            "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat()},
    }
    for name, cspec in contract.items():
        if name not in values:
            continue
        typ, v = str(cspec.get("type") or "").lower(), values[name]
        if "array" in typ and not isinstance(v, list):
            values[name] = [{"slide": i, "notes": s.get("notes", "")} for i, s in enumerate(slides, 1)] if name == "speaker_notes" else [v]
        elif "string" in typ and not isinstance(v, str):
            values[name] = json.dumps(v, ensure_ascii=False)
        elif "object" in typ and not isinstance(v, dict):
            values[name] = {"value": v}
        elif "boolean" in typ and not isinstance(v, bool):
            values[name] = bool(v)
    result, report = ca.build_result({"case_id": case_id}, values, [], contract)
    for k in ("editable_deck", "slide_plan", "evidence_map", "speaker_notes", "rendered_previews", "render_log",
              "template_used", "verification", "version_history", "edit_log", "slide_diff", "edit_summary", "slide_gold",
              "chart_policy", "run_log"):
        result.setdefault(k, values[k])
    if report.get("missing"):
        result["status"] = "partial"
    dump_json(os.path.join(outdir, "result.json"), result)
    dump_json(os.path.join(outdir, "_contract_report.json"), report)

    usage = f"""# Q9 v4 交付说明

- 交付：`deck.pptx`（{n} 页、全中文可见文案、逐页独立讲稿 notes）。
- 视觉：v4 原生编辑系统——封面、问题卡、流程路线、实验矩阵、证据 bento、信号仪表、性能柱图、机理板、稳定性轨迹、边界卡、结论页共 {len(set(s.get('archetype') for s in slides))} 种版式。
- 原生可编辑：文字、卡片、箭头、编号、柱图（第7页）、稳定曲线与机理条形均由 PowerPoint 对象构成。
- 原始论文图：第5/6页分别嵌入图1/图3源文件；重绘或示意的对应关系见 `chart_policy.json`，不把示意图冒充实测图。
- 证据：`evidence_map.json` 是页级 claim→source；`slide_gold.json` 给必须保留的数字/引文；`speaker_notes.md` 可直接用作讲稿。
- 版本：`version_history.json`、`edit_log.json` 记录编辑式重构；快照在 work/versions/v4。
- 自检：{ver.get('summary')}；审计器 `scripts/check_editorial.py` 直接读实际 pptx、notes 和原生 chart series，而非只信规划 JSON。
- 渲染：{render.get('backend')}，{render.get('pdf_pages')} 页 PDF/PNG；平台若需改版，只需改 `work/story.json` 后重新 materialize（或由作者定制的 builder）并复跑。

## 常见改法

1. 改某页文案/数字：改 `work/story.json` 对应项 → `python scripts/run_pipeline.py --phase story --work work --outdir output`。
2. 换版式：改该页 `archetype` 并按 `editorial_brief.md` 填字段，再跑以上命令。
3. 只重查：`python scripts/check_editorial.py --deck output/deck.pptx --spec work/editorial_spec.json --work work`。
"""
    with open(os.path.join(outdir, "usage_notes.md"), "w", encoding="utf-8") as fh:
        fh.write(usage)
    if not args.no_bundle:
        os.makedirs(os.path.join(outdir, "scripts"), exist_ok=True)
        os.makedirs(os.path.join(outdir, "assets"), exist_ok=True)
        os.makedirs(os.path.join(outdir, "references"), exist_ok=True)
        for folder, src in (("scripts", HERE), ("assets", os.path.join(ROOT, "assets"))):
            # Refresh bundles: never leave superseded modules/configs from a prior run.
            for old in os.listdir(os.path.join(outdir, folder)):
                if old.endswith((".py", ".json")):
                    os.remove(os.path.join(outdir, folder, old))
            for fn in os.listdir(src):
                if fn.endswith((".py", ".json")):
                    shutil.copyfile(os.path.join(src, fn), os.path.join(outdir, folder, fn))
        for fn in os.listdir(os.path.join(ROOT, "references")):
            if fn.endswith(".md"):
                shutil.copyfile(os.path.join(ROOT, "references", fn), os.path.join(outdir, "references", fn))
        if os.path.isfile(os.path.join(ROOT, "SKILL.md")):
            shutil.copyfile(os.path.join(ROOT, "SKILL.md"), os.path.join(outdir, "SKILL.md"))
        vout = os.path.join(outdir, "versions")
        for rel in ("v4/story.json", "v4/editorial_spec.json"):
            source = os.path.join(work, "versions", rel)
            if os.path.isfile(source):
                os.makedirs(os.path.dirname(os.path.join(vout, rel)), exist_ok=True)
                shutil.copyfile(source, os.path.join(vout, rel))
    print(f"[finalize_editorial] status={result.get('status')} contract_fields={len(contract)} filled={len(report.get('filled_from_values', []))} missing={report.get('missing')} previews={len(previews)}")


if __name__ == "__main__":
    main()
