# -*- coding: utf-8 -*-
"""端到端流水线：模板检查 -> 论文抽取 -> 大纲 -> 套模板建 deck -> 渲染预览 -> 独立审计 -> 契约 result.json。

用法（工作目录任意，路径显式给出）:
    python scripts/run_pipeline.py --case /input/case.json --input /input \
        --out /app/output --work /app/work
可选:
    --outline work/outline.json   # 使用 Agent 改写后的大纲（缺省则自动起草）
    --template/--paper/--figures-dir 覆盖自动发现的输入
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lib as pl  # noqa: E402
import extract_paper as ep  # noqa: E402
import draft_outline as do  # noqa: E402
import build_deck as bd  # noqa: E402
import render_preview as rp  # noqa: E402
import audit_deck as ad  # noqa: E402
import contract_adapter as ca  # noqa: E402


def _wjson(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    json.dump(obj, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


BUNDLE_ITEMS = ("SKILL.md", "GITHUB_URL.txt", "references", "assets", "scripts", "run.sh")


def bundle_skill_materials(out_dir: str, skill_dir: str) -> list:
    """把本次运行所依赖的 Skill 文本材料（说明/规则/脚本）复制进产物目录，形成自包含可复核包。

    仅复制文本文件（.md/.json/.py/.txt），跳过 __pycache__ 与 .pyc；不复制二进制产物。
    """
    copied = []
    if not skill_dir or not os.path.isdir(skill_dir):
        return copied
    for name in BUNDLE_ITEMS:
        src = os.path.join(skill_dir, name)
        if os.path.isfile(src):
            dst = os.path.join(out_dir, name)
            if os.path.abspath(src) != os.path.abspath(dst):
                shutil.copyfile(src, dst)
                copied.append(name)
        elif os.path.isdir(src):
            for base, dirs, files in os.walk(src):
                dirs[:] = [d for d in dirs if d != "__pycache__"]
                for fn in sorted(files):
                    if fn.endswith(".pyc"):
                        continue
                    s = os.path.join(base, fn)
                    rel = os.path.relpath(s, skill_dir)
                    dst = os.path.join(out_dir, rel)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    if os.path.abspath(s) != os.path.abspath(dst):
                        shutil.copyfile(s, dst)
                    copied.append(rel.replace("\\", "/"))
    return copied


def resolve_inputs(case: dict, input_dir: str, args) -> dict:
    inputs = (case or {}).get("inputs") or {}

    def resolve(p):
        if not p or not isinstance(p, str):
            return ""
        if os.path.isabs(p):
            return p if os.path.exists(p) else ""
        cand = os.path.join(input_dir, p)
        if os.path.exists(cand):
            return cand
        cand2 = os.path.join(os.path.dirname(input_dir), p)
        return cand2 if os.path.exists(cand2) else ""

    template = getattr(args, "template", "") or resolve(inputs.get("template"))
    paper = getattr(args, "paper", "") or resolve(inputs.get("paper"))
    figures = getattr(args, "figures_dir", "") or resolve(inputs.get("figures_dir"))
    starting = resolve(inputs.get("starting_deck")) if inputs.get("starting_deck") else ""
    if os.path.isdir(input_dir):
        files = sorted(os.listdir(input_dir))
        if not template:
            cands = [f for f in files if f.lower().endswith(".pptx")]
            pref = [f for f in cands if "template" in f.lower() or "模板" in f]
            template = os.path.join(input_dir, (pref or cands or [""])[0]) if cands else ""
        if not paper:
            cands = [f for f in files if f.lower().endswith((".pdf", ".txt", ".md"))]
            pref = [f for f in cands if "paper" in f.lower() or not f.lower().startswith("task")]
            paper = os.path.join(input_dir, (pref or cands or [""])[0]) if cands else ""
        if not figures:
            cand = os.path.join(input_dir, "figures")
            figures = cand if os.path.isdir(cand) else ""
    return {"template": template, "paper": paper, "figures_dir": figures or "",
            "starting_deck": starting}


def run(case_path: str, input_dir: str, out_dir: str, work_dir: str, outline_path: str = "",
        overrides: dict | None = None, bundle_files: list | None = None,
        skill_dir: str = "") -> dict:
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(work_dir, exist_ok=True)
    case = {}
    contract_src = ""
    if case_path and os.path.isfile(case_path):
        try:
            case = json.load(open(case_path, encoding="utf-8"))
            case["__path__"] = os.path.abspath(case_path)
        except (OSError, json.JSONDecodeError) as e:
            case = {"_error": f"case.json 解析失败: {e}"}
    contract, contract_src = ca.find_contract(case) if case else (None, "")
    _wjson(os.path.join(work_dir, "00_contract.json"),
           {"source": contract_src, "fields": contract or {}, "case_id": case.get("case_id", "")})

    class _A:
        template = (overrides or {}).get("template", "")
        paper = (overrides or {}).get("paper", "")
        figures_dir = (overrides or {}).get("figures_dir", "")
    paths = resolve_inputs(case, input_dir, _A)
    cons0 = case.get("constraints") or {}
    constraints = dict(cons0)
    status = "success"
    uncertainty, changes = [], []

    # ---- Step 1 模板
    if not paths["template"] or not os.path.isfile(paths["template"]):
        raise RuntimeError(f"未找到模板文件 (inputs.template={paths['template']!r})")
    tf = pl.inspect_template_file(paths["template"])
    _wjson(os.path.join(work_dir, "02_template.json"), tf)
    if not tf.get("valid"):
        raise RuntimeError(f"模板不可解析: {tf.get('error')}")
    min_body = float(constraints.get("min_body_pt") or 16)
    min_title = float(constraints.get("min_title_pt") or 26)
    slide_limit = int(constraints.get("slide_limit") or 14)
    cons = {"language": constraints.get("language", "zh-CN"), "slide_limit": slide_limit,
            "min_body_pt": min_body, "min_title_pt": min_title,
            "footer_text": constraints.get("footer_text") or tf.get("footer_text", "")}
    _wjson(os.path.join(work_dir, "constraints.json"), cons)

    # ---- Step 2 论文
    raw, tool, tried = ep.extract_text(paths["paper"]) if paths["paper"] else ("", "", ["no paper path"])
    if raw.strip():
        struct = ep.parse_structure(raw)
        open(os.path.join(work_dir, "paper.txt"), "w", encoding="utf-8").write(raw)
        meta = {"paper": paths["paper"], "tool_used": tool, "tool_missing": False, "tried": tried,
                "page_count": struct["page_count"], "title": struct["title"],
                "authors": struct["authors"],
                "sections": [{k: v for k, v in s.items() if k != "lines"} for s in struct["sections"]],
                "figures": struct["figures"], "tables": struct["tables"],
                "numbers": struct["numbers"][:30]}
        _wjson(os.path.join(work_dir, "01_inputs.json"), meta)
        struct_slim = {"title": struct["title"], "authors": struct["authors"],
                       "page_count": struct["page_count"],
                       "sections": [{"id": s["id"], "title": s["title"], "page": s["page"],
                                     "text": ep.clean_section_lines(s["lines"])} for s in struct["sections"]],
                       "figures": struct["figures"], "tables": struct["tables"],
                       "numbers": struct["numbers"], "pages": struct["pages"]}
    else:
        status = "partial"
        uncertainty.append({"item": "paper_text_unavailable", "reason": f"PDF 文本抽取失败: {tried}",
                            "action": "仅交付模板与空白结构，需人工补充内容或提供 paper.txt"})
        struct = {"title": os.path.splitext(os.path.basename(paths["paper"]))[0] or "Academic Report",
                  "authors": "", "page_count": 0, "sections": [], "figures": [], "tables": [],
                  "numbers": [], "pages": []}
        struct_slim = {"title": struct["title"], "authors": "", "page_count": 0,
                       "sections": [], "figures": [], "tables": [], "numbers": [], "pages": []}
        meta = {"paper": paths["paper"], "tool_used": "", "tool_missing": True, "tried": tried}
        _wjson(os.path.join(work_dir, "01_inputs.json"), meta)
    _wjson(os.path.join(work_dir, "01_inputs.json.sections.json"), struct_slim)

    # ---- Step 3 大纲
    outline_file = outline_path if outline_path and os.path.isfile(outline_path) else \
        (os.path.join(work_dir, "outline.json") if os.path.isfile(os.path.join(work_dir, "outline.json"))
         and not getattr(run, "_force_draft", False) else "")
    if outline_file:
        outline = json.load(open(outline_file, encoding="utf-8"))
        outline_source = outline_file
    else:
        outline = do.build_outline(struct_slim, paths["figures_dir"], cons)
        outline["meta"]["case_id"] = case.get("case_id", "")
        outline_source = os.path.join(work_dir, "outline.json")
        _wjson(outline_source, outline)

    # ---- Step 4 建 deck / 渲染 / 审计
    deck_path = os.path.join(out_dir, "deck.pptx")
    figure_abs = paths["figures_dir"]
    build_rep = bd.build(paths["template"], outline, figure_abs, deck_path, body_pt=max(18, min_body),
                         title_pt=max(28, min_title))
    _wjson(os.path.join(work_dir, "build_report.json"), build_rep)
    for w in build_rep.get("warnings", []):
        uncertainty.append({"item": "build_warning", "reason": w, "action": "已按降级方案构建并保留记录"})
        status = "partial"

    rlog = rp.render(deck_path, out_dir, work_dir)
    if rlog.get("tool_missing"):
        status = "partial"
        uncertainty.append({"item": "render_tool_unavailable",
                            "reason": f"未找到可用渲染器: {rlog.get('tried')}",
                            "action": "仅交付可编辑 pptx；未生成预览，不伪造 PDF/PNG"})

    audit_res = ad.audit(deck_path, paths["template"], min_body, min_title, slide_limit,
                         expect_figures=any(bool(s.get("figure")) for s in outline.get("slides", [])))

    # ---- Step 5 组装 values
    slides = outline.get("slides", [])
    slide_plan, evidence_map, speaker_notes = [], [], {}
    for i, s in enumerate(slides, 1):
        ev = s.get("evidence") or {}
        loc = ev.get("locator") if isinstance(ev, dict) else str(ev)
        claim = s.get("claim") or s.get("title") or ""
        bullets = s.get("bullets") or []
        slide_plan.append({"slide": i, "title": s.get("title", ""), "claim": claim,
                           "role": s.get("role", ""), "points": len(bullets),
                           "evidence": loc or ""})
        item = {"slide": i, "claim": claim[:160], "locator": loc or "Title, p.1"}
        if isinstance(ev, dict) and ev.get("section"):
            item["section"] = ev["section"]
        if s.get("figure_ref"):
            item["figure"] = s["figure_ref"]
        if isinstance(ev, dict) and ev.get("quote"):
            item["quote"] = ev["quote"][:120]
        evidence_map.append(item)
        speaker_notes[str(i)] = s.get("notes", "")

    previews = [f for f in rlog.get("output_files", [])
                if os.path.isfile(os.path.join(out_dir, f))]
    if not previews:
        status = "partial"
    template_used = {
        "template_file": os.path.basename(paths["template"]),
        "layouts": build_rep.get("layouts_used", []),
        "theme_fonts": {"major": tf.get("theme", {}).get("major"),
                        "minor": tf.get("theme", {}).get("minor"),
                        "ea": tf.get("theme", {}).get("ea", "")},
        "theme_colors": tf.get("theme", {}).get("colors", {}),
        "footer_text": cons["footer_text"],
        "slide_size_emu": [tf.get("slide_width"), tf.get("slide_height")],
        "placeholder_policy": "标题/正文写入版式占位符 <p:ph>，整册正文字号>=%gpt" % max(18, min_body),
    }
    verification = {
        "checks": audit_res.get("checks", []),
        "summary": audit_res.get("summary", {}),
        "all_pass": bool(audit_res.get("all_pass")),
        "method": "audit_deck.py 直接解析产物 OOXML 实测（页数/字号/占位符/越界/主题继承/图片宽高比/备注相似度）",
    }
    if not audit_res.get("all_pass"):
        status = "partial"
        uncertainty.append({"item": "audit_not_all_pass", "reason": "; ".join(audit_res.get("defects", [])[:6]),
                            "action": "已如实记录未过项，按 partial 交付"})

    schematic_refs = [s.get("figure_ref") for s in slides if s.get("figure_type") == "schematic"]
    if schematic_refs:
        uncertainty.append({"item": "schematic_figure", "reason": f"{schematic_refs} 为示意图（题注含 schematic/illustration）",
                            "action": "页面注明示意图、不作为实验测量数据解读"})
    uncertainty.append({"item": "content_provenance",
                        "reason": "要点句为原文/表格摘录（保留原数值与单位），讲稿为讲解提示模板",
                        "action": "如需改写措辞请在 work/outline.json 修改后重跑 build 步骤"})
    if not paths["figures_dir"] or not os.path.isdir(paths["figures_dir"]):
        uncertainty.append({"item": "figures_dir_missing", "reason": "未找到 figures 目录",
                            "action": "图表页仅保留文字要点，不补造图片"})
    if paths["starting_deck"]:
        uncertainty.append({"item": "starting_deck_present",
                            "reason": f"检测到起始 deck: {os.path.basename(paths['starting_deck'])}；当前版本以论文抽取为内容源，未逐页迁移原 deck 文本",
                            "action": "如需保留原 deck 段落请提供 work/outline.json 或人工合并"})
        status = "partial"

    changes = [
        {"what": f"删除模板自带 {tf.get('sample_slides', 0)} 张样例页，仅保留母版/版式/主题",
         "why": "避免样例占位文字进入交付物，确保页面均来自论文内容"},
        {"what": f"写入 {len(slides)} 页：封面版式『{(build_rep['layouts_used'] or ['-'])[0]}』与正文版式『{build_rep['layouts_used'][-1] if build_rep['layouts_used'] else '-'}』",
         "why": "按占位符结构挑选版式，标题/正文走版式占位符以保持可编辑继承"},
        {"what": f"正文字号 {max(18, min_body):g}pt、标题 {max(28, min_title):g}pt；图片按原宽高比缩放",
         "why": "满足字号下限并防止图表拉伸"},
        {"what": f"写入 {len(slides)} 页备注页与主题独立 theme2.xml 的 notesMaster",
         "why": "讲稿与页面文字分离，且避免备注母版与幻灯片母版共用主题导致文件损坏"},
        {"what": f"渲染后端: {rlog.get('backend')}；输出 {previews}",
         "why": "提供与 pptx 同源的真实预览（不可用时如实留空）"},
        {"what": "标题与要点按容器宽高估算换行（fit_text_lines/fit_bullets），超限只裁剪文本不缩字号",
         "why": "防止文本框溢出页面或压到页脚，同时守住正文≥min_body_pt 的字号下限"},
        {"what": f"版心矩形按模板页面 {build_rep.get('params', {}).get('slide_in')} 英寸等比计算（支持 4:3 / 16:9，中文版式名），语言={cons.get('language')}",
         "why": "不同比例模板与中/英案例下标题、正文、图表框均不越界，标题与讲稿语言跟随 constraints.language"},
    ]
    for fit in (build_rep.get("fit_adjusted") or []):
        changes.append({"what": fit, "why": "容器估算超限：保留前文、截断/丢弃末尾要点，字号不变"})

    sources = []
    for p, tag in ((paths["paper"], "paper"), (paths["template"], "template")):
        if p:
            detail = (meta.get("tool_used") or "n/a") if tag == "paper" else f"{len(tf.get('layouts', []))} layouts"
            sources.append({"file": os.path.basename(p), "role": tag, "detail": detail})
    sources.append({"file": "evidence_map", "role": "page-level locators",
                    "detail": f"{len(evidence_map)} 条，逐页可回查论文图题注/章节/页号"})

    values = {
        "case_id": case.get("case_id", "unknown") or "unknown",
        "status": status,
        "editable_deck": "deck.pptx",
        "slide_plan": slide_plan,
        "evidence_map": evidence_map,
        "speaker_notes": speaker_notes,
        "rendered_previews": previews,
        "render_log": {k: v for k, v in rlog.items() if k not in ("output_files",)} | {
            "output_files": rlog.get("output_files", [])},
        "template_used": template_used,
        "template_audit": audit_res,
        "verification": verification,
        "summary": (f"{len(slides)} 页学术汇报（{outline.get('meta', {}).get('title', '')[:60]}）："
                    f"模板 {os.path.basename(paths['template'])} 的母版/版式/主题/页面尺寸继承，"
                    f"占位符标题 {audit_res.get('summary', {}).get('slides', 0)} 页，"
                    f"正文实测最小 {audit_res.get('summary', {}).get('min_body_pt')}pt，"
                    f"图片 {audit_res.get('summary', {}).get('pictures')} 张等比缩放。"),
        "sources": sources,
        "uncertainty": uncertainty,
        "changes": changes,
        "artifacts": ["deck.pptx"] + previews,
    }
    _wjson(os.path.join(work_dir, "values.json"), values)
    result, rep = ca.build_result(case, values, ["deck.pptx"] + previews, contract or {})
    _wjson(os.path.join(out_dir, "result.json"), result)
    _wjson(os.path.join(out_dir, "_contract_report.json"), rep)
    bundled = bundle_skill_materials(out_dir, skill_dir)

    summary = {"ok": True, "status": result.get("status"), "slides": len(slides),
               "deck": deck_path, "previews": previews, "render_backend": rlog.get("backend"),
               "audit_all_pass": audit_res.get("all_pass"),
               "contract_filled": len(rep["filled_from_values"]),
               "contract_defaulted": rep["defaulted_by_type"],
               "contract_missing": rep["missing"],
               "outline_source": outline_source,
               "bundled": len(bundled)}
    print(f"[run_pipeline] status={summary['status']} slides={len(slides)} "
          f"render={summary['render_backend']} audit_pass={summary['audit_all_pass']} "
          f"contract_filled={summary['contract_filled']} defaulted={summary['contract_defaulted']} "
          f"bundled={summary['bundled']}")
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--outline", default="")
    ap.add_argument("--template", default="")
    ap.add_argument("--paper", default="")
    ap.add_argument("--figures-dir", default="")
    ap.add_argument("--skill-dir", default=os.path.dirname(HERE),
                    help="Skill 根目录（含 SKILL.md/references/assets）；默认取 scripts 的上级目录")
    a = ap.parse_args()
    if a.outline and os.path.isfile(a.outline) and os.path.abspath(a.outline) != \
            os.path.abspath(os.path.join(a.work, "outline.json")):
        # 显式大纲优先：复制到 work 并以其为准
        os.makedirs(a.work, exist_ok=True)
        shutil.copyfile(a.outline, os.path.join(a.work, "outline.json"))
        a.outline = os.path.join(a.work, "outline.json")
    try:
        run(a.case, a.input, a.out, a.work, a.outline,
            {"template": a.template, "paper": a.paper, "figures_dir": a.figures_dir},
            skill_dir=a.skill_dir)
    except Exception as e:  # noqa: BLE001
        # 失败也要留一份诚实的 partial result.json，方便定位与续做
        os.makedirs(a.out, exist_ok=True)
        res = {"case_id": (json.load(open(a.case, encoding="utf-8")).get("case_id")
                           if os.path.isfile(a.case) else "unknown") or "unknown",
               "status": "failed", "summary": f"流水线失败: {e}",
               "sources": [], "uncertainty": [{"item": "pipeline_error", "reason": str(e)}],
               "changes": [], "artifacts": []}
        json.dump(res, open(os.path.join(a.out, "result.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print(f"[run_pipeline] 失败: {e}")
        sys.exit(3)


if __name__ == "__main__":
    main()
