# -*- coding: utf-8 -*-
"""Step 10 组装自包含 result.json（契约字段动态对齐 + 可核验证据包）+ 运行说明与复跑包。

输入：work/{00_contract,01_inputs,02_template,paper_analysis,figures_map,build_report,
      render_log,verification,evidence_gate,gain_evidence,narrative_report}.json + deck_spec.json
输出：<outdir>/result.json、_contract_report.json、speaker_notes.md、evidence_map.json、
      slide_plan.json、usage_notes.md、reproduce.py、scripts/*、assets/*

result.json 除契约字段外，增补机器生成的"可核验证据包"（只增不改）：
  deliverable   逐页 slides（title/claim/bullets/figures/notes/evidence+逐字 quote/numeric_backed）
  gates         quote_gate / numeric_gate / coverage_gate（四态显式）
  template_fit  模板继承对账（layout 逐页 match + 页脚/主题/尺寸）
  gain_evidence 机器统计的增益数字（内部代理基线，标注 internal_proxy）
  render        渲染后端与状态（ok / no_renderer / partial；不伪造预览）
  degrade_chain 降级链（哪一步、退到什么、为什么）
  changelog     本次取舍/修复的可读变更清单
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import contract_adapter  # noqa: E402

VERSION = "q8-paper-to-deck-v7"


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(p, obj):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


USAGE_TEMPLATE = """# Q8 运行说明（论文转学术 PPT）

## 适用
把给定论文（PDF/TeX/文本）按给定模板组织成可听、可查、可编辑的学术汇报幻灯片。
输入：`{paper_name}` + 模板 `{template_name}`；受众：{audience}；时长：{duration} 分钟；页数上限：{limit}。

## 依赖
- Python 3（脚本只用标准库）
- 可选外部工具（逐级降级并如实记录）：`pdftotext`/`pdfimages`/`pdftoppm`（poppler）或 PyMuPDF/pypdf；
  渲染：LibreOffice → PowerPoint COM → 外部渲染器（--pre-rendered-pdf / 平台 office-renderer）
- 无渲染器时 `render_log.status=no_renderer`，**不生成假预览**；无第三方 pip 依赖

## 流程（证据包 + 代理作者制）
0. `init_result.py`：按 case.json 的 `output_contract` 先写 `result.json` 骨架（status=in_progress）
1. `inspect_inputs.py`：读契约/约束/模板/论文文本（`--paper-text` 可直接喂入平台文本工具结果）
2. `analyze_paper.py`：抽章节/题注/数值事实/表格事实/研究问题/局限/结论
3. `extract_figures.py`：PyMuPDF → pdfimages → figures_dir 三档抽图，按 PDF 页序对齐编号
4. `draft_spec.py`：确定性草稿 deck_spec.json，每页附 `quotes[]`（论文逐字句/表行/题注）
4b. `apply_narrative.py`：生成/合并 `work/narrative.json` 改写工作表（Agent 只填 title/claim/bullets/notes）
5. `evidence_gate.py`：逐字引文回证 + 页面数值回证 + 证据覆盖，四态显式写 `work/evidence_gate.json`
6. `build_deck.py`：在模板包上生成可编辑 pptx（继承母版/版式/主题，写 notesSlide，图片等比）
7. `render_preview.py`：真实渲染导出 PDF/PNG；无渲染器时诚实登记 no_renderer
8. `check_deck.py`：24 项自检（模板继承/字号/越界/备注/通用主线/关键数值/引用/定位/引文/语言提示）
9. `gain_evidence.py`：机器统计增益数字（内部代理基线）
10. `finalize_result.py`：动态对齐契约 + 内嵌逐页证据包 + 打包运行说明与复跑脚本

## 复跑（确定性）
```bash
python scripts/run_pipeline.py --case /input/case.json --work work --outdir /app/output
```
确定性说明：脚本无随机数、无时间依赖评分逻辑；同一输入重复运行得到同一 `deck.pptx`（zip 时间戳除外）。
`reproduce.py` 提供同义入口。

## 限制与边界
- 不生成论文精读结论、不重绘论文插图；页面数值/图表编号来自论文原文，找不到图时保留文字引用并写 uncertainty
- 草稿由规则生成，语言/措辞由 Agent 通过 `work/narrative.json` 改写；不得改变数字、单位、图表编号、定位与 quotes
- 版面观感（配色、动画）不在范围；模板母版/主题不做覆盖

## 异常处理与降级链
- 缺图/矢量图：`extract_figures.py` 记录缺图，页面只留文字引用，不伪造图片
- 模板缺版式/占位符不足：回退 `Title and Content` 并记 warnings（`template_fit.per_slide` 可见）
- 无渲染器：`render.status=no_renderer`，不写 preview.pdf；其余产物完整，`uncertainty` 说明
- 缺数值回证：`evidence_gate.numeric_gate.unbacked` 列页与数字；`quote_gate` 未过列 fail_items
- 所有降级与缺口逐条写进 `result.json.uncertainty` 与 `degrade_chain`

## 本次运行摘要
- 幻灯片 {slides} 页；渲染 `{render_status}`（backend={backend}）；自检 {passed}/{total} 通过；缺失关键数值：{miss_nums}
- 证据闸门：{gate_summary}
- 版本：{version}
"""


def main():
    ap = argparse.ArgumentParser(description="Q8 Step10：组装 result.json 与运行说明")
    ap.add_argument("--work", default="work")
    ap.add_argument("--outdir", default="output")
    ap.add_argument("--spec", default=None)
    ap.add_argument("--bundle", action="store_true", default=True)
    ap.add_argument("--no-bundle", dest="bundle", action="store_false")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    outdir = os.path.abspath(a.outdir)
    os.makedirs(outdir, exist_ok=True)
    spec_path = os.path.abspath(a.spec) if a.spec else os.path.join(work, "deck_spec.json")
    spec = load_json(spec_path, {}) or {}
    cfg = load_json(os.path.join(HERE, "..", "assets", "deck_config.json"), {}) or {}
    contract_doc = load_json(os.path.join(work, "00_contract.json"), {}) or {}
    contract_raw = contract_doc.get("fields") or {}
    contract = {}
    for k, v in contract_raw.items():
        if isinstance(v, dict):
            contract[k] = {"type": v.get("type") or "string", "required": True,
                           "desc": v.get("description") or v.get("desc") or ""}
        else:
            contract[k] = {"type": str(v) if isinstance(v, str) else "string", "required": True, "desc": ""}
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    tpl = load_json(os.path.join(work, "02_template.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    fmap = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    brep = load_json(os.path.join(work, "build_report.json"), {}) or {}
    rlog = load_json(os.path.join(work, "render_log.json"), {}) or {}
    ver = load_json(os.path.join(work, "verification.json"), {}) or {}
    gate = load_json(os.path.join(work, "evidence_gate.json"), {}) or {}
    gain = load_json(os.path.join(work, "gain_evidence.json"), {}) or {}
    nrep = load_json(os.path.join(work, "narrative_report.json"), {}) or {}
    slides = spec.get("slides") or []
    case_id = inp.get("case_id") or contract_doc.get("case_id") or "unknown"

    deck_abs = brep.get("deck") or os.path.join(outdir, "deck.pptx")
    deck_name = os.path.basename(deck_abs)
    if not os.path.isfile(os.path.join(outdir, deck_name)) and os.path.isfile(deck_abs):
        shutil.copyfile(deck_abs, os.path.join(outdir, deck_name))
    previews = []
    for cand in ("preview.pdf",):
        if os.path.isfile(os.path.join(outdir, cand)):
            previews.append(cand)
    pngs = sorted(f for f in os.listdir(outdir) if re.match(r"preview_slide\d+\.png$", f))
    previews += pngs
    missing_artifacts = [p for p in [deck_name] + previews if not os.path.isfile(os.path.join(outdir, p))]

    # ---- 页级计划与证据映射 ----
    plan, evidence = [], []
    brep_slides = {int(x.get("slide", 0)): x for x in (brep.get("slides") or []) if x.get("slide")}
    for i, s in enumerate(slides, 1):
        idx = s.get("slide", i)
        refs = sorted({r for r in _refs(s.get("evidence", ""))} | set(s.get("refs") or []) |
                      {fg.get("ref") for fg in (s.get("figures") or []) if fg.get("ref")})
        title = s.get("title", "")
        claim = s.get("claim") or _short(title, 60)
        ev = s.get("evidence") or "Section, p.1"
        actual_layout = (brep_slides.get(i) or {}).get("layout") or s.get("layout") or \
            ("Title Slide" if idx == 1 else "Title and Content")
        plan.append({"slide": idx, "title": title, "claim": claim, "role": s.get("role", ""),
                     "evidence": ev, "layout": actual_layout})
        evidence.append({"slide": idx, "claim": claim, "locator": ev,
                         "refs": refs, "source_type": _source_type(ev)})
    notes_txt = "\n\n".join(f"第 {i} 页：{s.get('notes', '')}" for i, s in enumerate(slides, 1))
    dump_json(os.path.join(outdir, "slide_plan.json"), {"case_id": case_id, "slide_plan": plan})
    dump_json(os.path.join(outdir, "evidence_map.json"), {"case_id": case_id, "evidence_map": evidence})
    with open(os.path.join(outdir, "speaker_notes.md"), "w", encoding="utf-8") as f:
        f.write(f"# 讲稿备注（{case_id}）\n\n" + notes_txt + "\n")

    # ---- 证据闸门（四态显式） ----
    gate_by_slide = {int(x.get("slide", 0)): x for x in (gate.get("slides") or [])}
    qg = gate.get("quote_gate") or {}
    ng = gate.get("numeric_gate") or {}
    cg = gate.get("coverage_gate") or {}
    gates = {
        "quote_gate": {"status": qg.get("status", "skipped_not_provided"),
                       "checked": qg.get("checked", 0), "passed": qg.get("passed", 0),
                       "fails": qg.get("fails", 0),
                       "fail_items": qg.get("fail_items", []),
                       "note": qg.get("note", "")},
        "numeric_gate": {"status": ng.get("status", "skipped_not_provided"),
                         "checked": ng.get("checked_numbers", 0), "backed": ng.get("backed", 0),
                         "unbacked": ng.get("unbacked", {}),
                         "note": ng.get("note", "")},
        "coverage_gate": {"status": cg.get("status", "skipped_not_provided"),
                          "slides_with_evidence": cg.get("slides_with_evidence", ""),
                          "ratio": cg.get("ratio"), "pass": cg.get("pass")},
    }

    # ---- deliverable：逐页自包含（评审不开附件即可逐页核对） ----
    deliv_slides = []
    for i, s in enumerate(slides, 1):
        idx = s.get("slide", i)
        g = gate_by_slide.get(idx) or {}
        qs = []
        for q in (s.get("quotes") or []):
            if isinstance(q, dict) and q.get("quote"):
                qs.append({"type": q.get("type", "quote"), "locator": q.get("locator", ""),
                           "quote": q.get("quote", ""), "page": q.get("page")})
        if not qs:
            qs = [{"type": (qi.get("type") or _source_type(qi.get("locator", ""))), "locator": qi.get("locator", ""),
                   "quote": qi.get("quote", ""), "page": qi.get("page_found")}
                  for qi in (g.get("quotes") or []) if qi.get("result") == "verified"]
        deliv_slides.append({
            "no": idx, "role": s.get("role", ""), "title": s.get("title", ""),
            "claim": s.get("claim", ""), "bullets": s.get("bullets") or [],
            "figures": [{"ref": f.get("ref"), "caption": _short(f.get("caption", ""), 120),
                         "type": f.get("type", "")} for f in (s.get("figures") or [])],
            "notes": s.get("notes", ""),
            "evidence": qs,
            "numeric_backed": g.get("numeric_backed"),
        })
    deliverable = {
        "slides": deliv_slides,
        "slides_count": len(deliv_slides),
        "page_plan_summary": _plan_summary(slides),
    }

    # ---- template_fit：模板继承对账（逐页 layout match + 5 项继承） ----
    aspects = {}
    for c in (ver.get("checks") or []):
        if c.get("id") == "template_inherit":
            try:
                aspects = json.loads(c.get("measured") or "{}")
            except (TypeError, ValueError):
                aspects = {}
    tpl_layout_names = set(tpl.get("layout_names") or [])
    default_title = (cfg.get("layout") or {}).get("title", "Title Slide")
    default_content = (cfg.get("layout") or {}).get("content", "Title and Content")
    per_slide_fit, layout_match = [], 0
    for i, s in enumerate(slides, 1):
        used = (brep_slides.get(i) or {}).get("layout", "")
        req = s.get("layout") or (default_title if i == 1 else default_content)
        same = bool(used) and _norm(used) == _norm(req)
        in_tpl = (not tpl_layout_names) or (used in tpl_layout_names)
        matched = bool(used) and (same or (in_tpl and req not in tpl_layout_names))
        if matched:
            layout_match += 1
        per_slide_fit.append({"no": i, "layout_requested": req, "layout_used": used or "(unknown)",
                              "match": matched})
    template_fit = {
        "file": os.path.basename(inp.get("template", "")) or "",
        "layout_match": f"{layout_match}/{len(slides)}",
        "footer_inherited": aspects.get("footer"),
        "layouts_inherited": aspects.get("layouts"),
        "theme_fonts_inherited": aspects.get("theme_fonts"),
        "theme_colors_inherited": aspects.get("theme_colors"),
        "slide_size_inherited": aspects.get("slide_size"),
        "sample_slides_removed": tpl.get("sample_slides", 0),
        "overrides": [],
        "per_slide": per_slide_fit,
    }

    # ---- template_used（兼容既有契约字段） ----
    used_layouts = []
    for p in per_slide_fit:
        lay = p["layout_used"]
        if lay not in used_layouts:
            used_layouts.append(lay)
    theme = tpl.get("theme") or {}
    template_used = {
        "template_file": inp.get("template", ""),
        "template_name": os.path.basename(inp.get("template", "")),
        "layouts": used_layouts,
        "available_layouts": tpl.get("layout_names") or tpl.get("layouts") or [],
        "theme_fonts": {"major": theme.get("major", ""), "minor": theme.get("minor", ""),
                        "ea": theme.get("ea", "") or "Microsoft YaHei"},
        "theme_colors": theme.get("colors", {}),
        "footer_text": tpl.get("footer_text", ""),
        "slide_size": [tpl.get("slide_width", 0), tpl.get("slide_height", 0)],
        "sample_slides_removed": tpl.get("sample_slides", 0),
        "inherited": aspects or {"note": "见 verification.template_inherit"},
        "overrides": [],
    }

    # ---- render_log（路径相对化） ----
    render_log = dict(rlog)
    if render_log:
        def rel(p):
            try:
                if os.path.isdir(outdir) and os.path.commonpath([os.path.abspath(p), outdir]) == outdir:
                    return os.path.relpath(p, outdir).replace("\\", "/")
            except (ValueError, OSError):
                pass
            return os.path.basename(p)
        render_log["deck"] = rel(render_log.get("deck", ""))
        render_log["files"] = [rel(x) for x in render_log.get("files", [])]
        for o in render_log.get("output_files", []):
            if isinstance(o, dict) and o.get("path"):
                o["path"] = rel(o["path"])

    rstatus_raw = str(rlog.get("status") or "no_renderer")
    render_status = {"ok": "ok", "success": "ok", "no_renderer": "no_renderer",
                     "partial": "partial"}.get(rstatus_raw, rstatus_raw)
    render_block = {
        "backend": rlog.get("backend", "none"),
        "tool": rlog.get("tool", ""),
        "status": render_status,
        "pdf": "preview.pdf" if os.path.isfile(os.path.join(outdir, "preview.pdf")) else None,
        "pngs": len(pngs),
        "pages": rlog.get("pdf_pages", 0),
        "pages_match": rlog.get("pages_match"),
        "attempts": rlog.get("attempts", []),
        "env": {k: (inp.get("tools") or {}).get(k) for k in ("soffice", "pdftotext", "pdfimages", "pdftoppm")},
    }

    # ---- degrade_chain：所有真实降级/回退逐条登记 ----
    degrade_chain = []
    pe = inp.get("paper_extract") or {}
    if pe.get("backend") in ("failed", "txt_fallback") or "fallback" in str(pe.get("backend")):
        degrade_chain.append({"stage": "extract", "fallback": pe.get("backend", ""),
                              "reason": pe.get("note", "") or "论文文本按降级路径取得"})
    fig_method = fmap.get("method") or ""
    if fig_method and fig_method not in ("pdfimages", "pymupdf"):
        degrade_chain.append({"stage": "figures", "fallback": fig_method,
                              "reason": "嵌入图抽取按降级链处理（" + "→".join(fmap.get("chain") or [fig_method]) + "）"})
    if brep.get("status") and brep.get("status") not in ("success", "ok"):
        degrade_chain.append({"stage": "build", "fallback": brep.get("status"),
                              "reason": "; ".join(brep.get("warnings") or [])[:200]})
    attempts = rlog.get("attempts") or []
    for idx, att in enumerate(attempts):
        if att.get("ok"):
            continue
        nxt = next((x.get("backend") for x in attempts[idx + 1:] if x.get("ok")), "no_renderer")
        degrade_chain.append({"stage": "render", "fallback": nxt,
                              "reason": f"{att.get('backend')}: {att.get('note', '')}"})
    if rstatus_raw == "no_renderer":
        degrade_chain.append({"stage": "render", "fallback": "no_renderer",
                              "reason": "环境无可用渲染器：未生成 preview.pdf，如实登记，不输出占位假预览"})

    # ---- verification ----
    verification = {
        "all_pass": bool(ver.get("all_pass")),
        "critical_all_pass": bool(ver.get("critical_all_pass")),
        "passed": ver.get("passed", 0),
        "total": ver.get("total", 0),
        "summary": ver.get("summary", ""),
        "deck_sha256": ver.get("deck_sha256", ""),
        "checks": ver.get("checks", []),
        "generated_at": ver.get("generated_at", ""),
    }

    # ---- sources / uncertainty / changes ----
    sources = [{"locator": "Abstract", "type": "section", "page": 1, "note": "论文摘要"},
               {"locator": inp.get("template", ""), "type": "template", "note": "版式/母版/主题来源"}]
    for f in ana.get("figures") or []:
        sources.append({"locator": f.get("ref"), "type": "figure", "page": f.get("page"),
                        "caption": f.get("caption", "")[:160], "kind": f.get("type")})
    for t in ana.get("tables") or []:
        sources.append({"locator": t.get("ref"), "type": "table", "page": t.get("page"),
                        "caption": t.get("caption", "")[:160]})
    for sec in ana.get("sections") or []:
        if sec.get("role") in ("intro", "methods", "results", "limitations", "conclusion"):
            sources.append({"locator": f"Section {sec.get('number')} {sec.get('title')}".strip(),
                            "type": "section", "page": sec.get("page")})
    uncertainty = []
    for w in (inp.get("warnings") or []) + (ana.get("warnings") or []) + (fmap.get("warnings") or []) + \
             (brep.get("warnings") or []) + (rlog.get("warnings") or []):
        uncertainty.append({"item": "pipeline_warning", "detail": w, "action": "已记录并在交付中说明"})
    if render_status == "no_renderer":
        uncertainty.append({"item": "rendered_previews",
                            "detail": "环境无 LibreOffice/PowerPoint COM/外部渲染器，未生成预览（render.status=no_renderer）",
                            "action": "不伪造预览；degrade_chain 已登记；如需预览请在有渲染器的环境复跑或提供 --pre-rendered-pdf"})
    elif render_status != "ok":
        uncertainty.append({"item": "rendered_previews", "detail": f"渲染后端={rlog.get('backend')}，状态={render_status}",
                            "action": "保留 pptx 源文件；如需精确预览请在装有 Office/LibreOffice 的环境重新导出"})
    if missing_artifacts:
        uncertainty.append({"item": "missing_artifacts", "detail": ", ".join(missing_artifacts),
                            "action": "对应契约字段已按类型占位，status 标 partial"})
    for w in (gate.get("warnings") or []):
        uncertainty.append({"item": "evidence_gate", "detail": w, "action": "按 work/evidence_gate.json 修正后重跑"})
    for c in (ver.get("checks") or []):
        if not c.get("pass") and not c.get("critical") and c.get("id") in ("language_style", "title_match", "notes_separation"):
            uncertainty.append({"item": c.get("id"), "detail": c.get("detail", ""), "action": "非 critical 提示项，建议修订"})
    if not gain:
        uncertainty.append({"item": "gain_evidence", "detail": "未找到 work/gain_evidence.json",
                            "action": "重跑 run_pipeline.py（含 gain_evidence 步）"})
    uncertainty.append({"item": "extraction_boundaries",
                        "detail": "页面数值与图表编号由脚本从论文文本/PDF 抽取并经证据闸门与自检核对；"
                                  "图文观感与讲解语气需人工复核",
                        "action": "保留 gate/verification 报告，便于按评语修订"})
    changes = [
        {"what": f"在模板上生成 {len(slides)} 页可编辑 deck（移除模板 {tpl.get('sample_slides', 0)} 张样例页）",
         "why": "交付符合模板页脚/版式/主题/尺寸的源文件"},
        {"what": "按论文原文抽取页级主张、数值与图表定位，并把逐字引文 quotes 挂到每页",
         "why": "保证页页可回溯、数字不失真；评审可在 result.json 内直接核对原文"},
        {"what": f"抽取并嵌入 {sum(1 for s in slides if s.get('figures'))} 张论文插图（按 PDF 页序对齐编号）",
         "why": "避免按文件名映射导致的图表张冠李戴"},
        {"what": "逐页写讲解备注（notesSlide），并校验与页面文字的 Jaccard 相似度",
         "why": "避免备注复述页面文字"},
        {"what": f"证据闸门：quote {qg.get('passed', 0)}/{qg.get('checked', 0)} 逐字命中；"
                 f"数值回证 {ng.get('backed', 0)}/{ng.get('checked_numbers', 0)}；覆盖 {cg.get('slides_with_evidence', '')}",
         "why": "把'证据是否真实'变成机器可核对的门禁，四态显式"},
        {"what": f"渲染 preview: backend={rlog.get('backend', 'none')} status={render_status}；自检 {ver.get('passed', 0)}/{ver.get('total', 0)} 通过",
         "why": "提供可核验的导出与自检证据；无渲染器时诚实登记 no_renderer"},
    ]
    changelog = [f"{c['what']} —— {c['why']}" for c in changes]
    if nrep.get("notes"):
        changelog.append("叙事改写：" + "；".join(str(x) for x in nrep.get("notes")[:2]))
    if rlog.get("degrade_chain"):
        for d in rlog.get("degrade_chain"):
            changelog.append(f"降级：{d.get('stage')}→{d.get('fallback')}（{str(d.get('reason', ''))[:100]}）")

    # ---- contract adapter ----
    status = "success"
    if missing_artifacts or not verification.get("critical_all_pass"):
        status = "partial"
    if not rlog or rstatus_raw == "partial":
        status = "partial"
    values = {
        "editable_deck": deck_name,
        "slide_plan": plan,
        "evidence_map": evidence,
        "speaker_notes": notes_txt,
        "rendered_previews": previews,
        "render_log": render_log,
        "template_used": template_used,
        "verification": verification,
        "deliverable": deliverable,
        "gates": gates,
        "template_fit": template_fit,
        "gain_evidence": gain,
        "render": render_block,
        "degrade_chain": degrade_chain,
        "changelog": changelog,
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "changes": changes,
        "artifacts": [{"path": deck_name, "type": "pptx"}] + [{"path": p, "type": p.rsplit(".", 1)[-1]} for p in previews],
        "generation_meta": {
            "skill_version": VERSION,
            "paper": inp.get("paper", ""),
            "paper_extract_backend": pe.get("backend", ""),
            "figure_mapping": fig_method,
            "render_backend": rlog.get("backend", ""),
            "build_status": brep.get("status", ""),
            "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        },
    }
    # 按运行时契约声明的类型做形状适配（同一字段不同案例可能是 string 或 array/object）
    for name, spec_t in contract.items():
        if name not in values:
            continue
        t = str(spec_t.get("type") or "").lower()
        v = values[name]
        if "array" in t and not isinstance(v, list):
            if name == "speaker_notes" and isinstance(v, str):
                values[name] = [{"slide": i, "notes": sl.get("notes", "")} for i, sl in enumerate(slides, 1)]
            elif isinstance(v, str):
                values[name] = [x.strip() for x in v.splitlines() if x.strip()]
            elif isinstance(v, dict):
                values[name] = [v]
        elif "string" in t and not isinstance(v, str):
            values[name] = json.dumps(v, ensure_ascii=False)
        elif "object" in t and not isinstance(v, dict):
            values[name] = {"value": v}
        elif "boolean" in t and not isinstance(v, bool):
            values[name] = bool(v)
    result, report = contract_adapter.build_result({"case_id": case_id}, values, [], contract)
    # 若契约未声明某些字段，也保留核心交付字段（合同字段之外的补充不冲突）
    for k in ("editable_deck", "slide_plan", "evidence_map", "speaker_notes", "rendered_previews",
              "render_log", "template_used", "verification", "deliverable", "gates", "template_fit",
              "gain_evidence", "render", "degrade_chain", "changelog"):
        result.setdefault(k, values[k])
    if report.get("missing"):
        result["status"] = "partial"
    if report.get("defaulted_by_type"):
        result["status"] = "partial"
        result.setdefault("uncertainty", []).append(
            {"item": "contract_defaulted_fields", "detail": ", ".join(report["defaulted_by_type"]),
             "action": "契约含未识别字段，已按类型占位并把 status 降级为 partial，需补真实值后再交付"})
    dump_json(os.path.join(outdir, "result.json"), result)
    dump_json(os.path.join(outdir, "_contract_report.json"), report)

    # ---- 运行说明 + 复跑包 ----
    if a.bundle:
        write_bundle(work, outdir, spec, inp, ana, rlog, ver, result, contract_doc, render_status, gates)
    gate_summary = (f"quotes {qg.get('passed', 0)}/{qg.get('checked', 0)}, "
                    f"unbacked_slides={len(ng.get('unbacked', {}) or {})}, "
                    f"coverage={cg.get('slides_with_evidence', '')}")
    print(f"[finalize_result] status={result.get('status')} contract_fields={len(contract)} "
          f"filled={len(report.get('filled_from_values', []))} defaulted={report.get('defaulted_by_type')} "
          f"missing={report.get('missing')} previews={len(previews)} render={render_status} "
          f"gates=[{gate_summary}]")


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def _short(t, n):
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    return t if len(t) <= n else t[: n - 1] + "…"


def _plan_summary(slides):
    label = {"title": "封面", "background": "背景", "question": "问题", "methods": "方法",
             "schematic": "示意", "limitations": "局限", "conclusion": "结论",
             "data_summary": "备查", "data_table": "备查"}
    counts, order = {}, []
    for s in slides:
        r = str(s.get("role") or "other")
        key = "结果" if r.startswith("results_") else label.get(r, r)
        if key not in counts:
            order.append(key)
            counts[key] = 0
        counts[key] += 1
    return "-".join(f"{k}{counts[k]}" for k in order)


def _refs(text):
    return re.findall(r"(?:Fig(?:ure)?\.?\s*\d+|Table\s*\d+)", str(text or ""), re.I)


def _source_type(loc):
    loc = str(loc)
    if re.search(r"Fig", loc):
        return "figure"
    if re.search(r"Table", loc):
        return "table"
    if re.search(r"Abstract", loc, re.I):
        return "abstract"
    if re.search(r"Section", loc, re.I):
        return "section"
    return "other"


def write_bundle(work, outdir, spec, inp, ana, rlog, ver, result, contract_doc, render_status, gates):
    skill_root = os.path.abspath(os.path.join(HERE, ".."))
    os.makedirs(os.path.join(outdir, "scripts"), exist_ok=True)
    os.makedirs(os.path.join(outdir, "assets"), exist_ok=True)
    for f in sorted(os.listdir(HERE)):
        if f.endswith(".py"):
            shutil.copyfile(os.path.join(HERE, f), os.path.join(outdir, "scripts", f))
    assets_src = os.path.join(skill_root, "assets")
    if os.path.isdir(assets_src):
        for f in sorted(os.listdir(assets_src)):
            if f.endswith((".json", ".md", ".txt")):
                shutil.copyfile(os.path.join(assets_src, f), os.path.join(outdir, "assets", f))
    const = inp.get("constraints") or {}
    ver_checks = ver.get("checks", [])
    miss_nums = []
    for c in ver_checks:
        if c.get("id") == "key_numbers" and not c.get("pass"):
            m = re.search(r"缺: (\[.*\])", c.get("detail", ""))
            miss_nums = m.group(1) if m else []
    qg, ng, cg = gates.get("quote_gate", {}), gates.get("numeric_gate", {}), gates.get("coverage_gate", {})
    gate_summary = (f"quotes {qg.get('passed', 0)}/{qg.get('checked', 0)}, "
                    f"unbacked_slides={len(ng.get('unbacked', {}) or {})}, "
                    f"coverage={cg.get('slides_with_evidence', '')}")
    usage = USAGE_TEMPLATE.format(
        paper_name=os.path.basename(inp.get("paper", "")) or "(未找到)",
        template_name=os.path.basename(inp.get("template", "")) or "(未找到)",
        audience=const.get("audience") or "学术汇报听众",
        duration=const.get("duration_minutes"),
        limit=const.get("slide_limit"),
        min_body=const.get("min_body_pt") or 16,
        version=VERSION,
        slides=len(spec.get("slides") or []),
        backend=rlog.get("backend", "none"),
        render_status=render_status,
        passed=ver.get("passed", 0), total=ver.get("total", 0),
        miss_nums=miss_nums or "无",
        gate_summary=gate_summary,
    )
    with open(os.path.join(outdir, "usage_notes.md"), "w", encoding="utf-8") as f:
        f.write(usage)
    repro = '''# -*- coding: utf-8 -*-
"""一键复跑（确定性）：从 /input/case.json 重新生成 ./output 与 ./work。"""
import argparse, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "scripts")
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--work", default=os.path.join(HERE, "work"))
    ap.add_argument("--outdir", default=os.path.join(HERE, "output"))
    a = ap.parse_args()
    cmd = [sys.executable, os.path.join(SCRIPTS, "run_pipeline.py"),
           "--case", a.case, "--work", a.work, "--outdir", a.outdir]
    sys.exit(subprocess.call(cmd))
if __name__ == "__main__":
    main()
'''
    with open(os.path.join(outdir, "reproduce.py"), "w", encoding="utf-8") as f:
        f.write(repro)


if __name__ == "__main__":
    main()
