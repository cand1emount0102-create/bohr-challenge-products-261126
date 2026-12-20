# -*- coding: utf-8 -*-
"""Step 8 组装结构化结果 result.json（契约字段动态对齐）+ 运行说明与复跑包。

输入：work/{00_contract,01_inputs,02_template,paper_analysis,figures_map,build_report,render_log,verification}.json + deck_spec.json
输出：<outdir>/result.json、_contract_report.json、speaker_notes.md、evidence_map.json、slide_plan.json、
      usage_notes.md、reproduce.py、scripts/*、assets/*

契约字段来自 work/00_contract.json（运行时从 case.json 读取），绝不写死字段名；
缺失的契约字段由 contract_adapter 按类型补默认值并记入 _contract_report.json，同时 status 降级为 partial。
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
- Python 3（脚本只用标准库；`pdftotext` / `pdfimages` / `pdftoppm` 可选，缺失时自动降级并记录）
- 渲染预览：LibreOffice 或 PowerPoint COM；两者都没有时退化为内置轻量 PDF（`render_log.status=partial`）
- 无第三方 pip 依赖；不依赖作者个人文件

## 流程（主线 → 页级规划 → 证据映射 → 讲稿 → 模板约束 → 导出渲染）
1. `inspect_inputs.py`：读 `case.json` 的 `output_contract` 与输入约束，提取模板事实与论文逐页文本
2. `analyze_paper.py`：抽章节/图题注/表题注/数值事实/研究问题/局限/结论
3. `extract_figures.py`：按 PDF 页序与题注对齐插图编号（不按文件名猜）
4. `draft_spec.py`：生成 `deck_spec.json` 草稿（含原生表格页；Agent 必须审阅改写要点与讲稿，保持数字/单位/图表编号/定位不变）
4b. `polish_spec.py`：保守清理（去截断省略号/悬空词/去重/示意图限定语/表格行列裁剪，不改事实与定位）
5. `build_deck.py`：在模板包上生成可编辑 pptx（继承母版/版式/主题，写 notesSlide，图片等比，原生表格）
6. `render_preview.py`：导出真实 PDF/PNG 预览并记录 render_log
7. `check_deck.py`：逐项自检（页数/字号/越界/备注分离/关键数值/图表引用/证据定位）
8. `finalize_result.py`：按 `output_contract` 动态对齐 `result.json`，并打包本说明与复跑脚本

## 复跑（确定性）
```bash
python scripts/run_pipeline.py --case /input/case.json --work work --outdir /app/output
```
确定性说明：脚本无随机数、无时间依赖评分逻辑；同一输入重复运行得到同一 `deck.pptx`（zip 时间戳除外）。
`seed` 不适用（无采样）。`reproduce.py` 提供同义入口。

## 最小示例（示意，非正式案例结果）
```bash
python scripts/inspect_inputs.py --case demo/case.json --work work
python scripts/analyze_paper.py --work work
python scripts/extract_figures.py --work work
python scripts/draft_spec.py --work work
python scripts/build_deck.py --spec work/deck_spec.json --template demo/template.pptx --out output/deck.pptx
python scripts/render_preview.py --deck output/deck.pptx --outdir output
python scripts/check_deck.py --deck output/deck.pptx --work work
python scripts/finalize_result.py --work work --outdir output
```
示例输出（示例，不是得分）：`{{"case_id": "demo", "status": "success", "editable_deck": "deck.pptx", "slide_plan": [...], "evidence_map": [...]}}`

## 限制与边界
- 不生成论文精读结论、不重绘论文插图、不润色论文写作；只负责"论文 → 可讲的页级 deck + 证据映射"
- 不杜撰数值或引用：页面数字来自论文原文；找不到图时保留文字引用并在 uncertainty 说明
- 草稿由规则生成，语言/措辞需要 Agent 按受众改写；改写不得改变数字、单位、图表编号与定位
- 版面观感（配色美观、动画）不在本 Skill 范围；模板主题/母版不做覆盖

## 异常处理
- 缺图/位图为矢量：`extract_figures.py` 先按 `pdftotext -bbox` 题注行坐标 + `pdftoppm` 裁切图区；仍失败才保留文字引用
- 扫描件：`pdftoppm+tesseract` OCR 前 12 页兜底，误差写入 uncertainty
- 无模板：内置空白 16:9 模板兜底（warnings 写明非组织方模板）
- 模板缺版式/占位符不足：回退到 `Title and Content` 并在 build_report.warnings 记录
- 标题过长/正文溢出/页数超限：自动降字号（不低于正文 {min_body}pt）、裁剪页序或合并备查页，并写入自检
- 字体缺失/字体替换：拉丁用模板主题字体、中文用 Microsoft YaHei；渲染后由查看器回退并记录在 render_log
- 导出失败/PDF 加密/渲染失败：保留 pptx 源文件，render_log 记 backend 与 warnings，status=partial
- 缺图、图表编号错位、模板占位符缺失、导出失败均逐项写进 `result.json.uncertainty`

## 维护与版本
- 版本：{version}（配置 `assets/deck_config.json` 可调字号下限、页数上限、备注相似度阈值、图片版位）
- 关键决策记录：模板继承不做覆盖；数值必须原文抽取；备注独立于页面文字；证据映射用 `图表, Section, p.N`
- 修改流程：先改 `assets/*.json` 参数，再改脚本，最后重跑 `check_deck.py` 与本地测评器对照

## 本次运行摘要
- 幻灯片 {slides} 页；渲染后端 `{backend}`；自检 {passed}/{total} 通过；缺失关键数值：{miss_nums}
"""


def main():
    ap = argparse.ArgumentParser(description="Q8 Step8：组装 result.json 与运行说明")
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
    brep_layouts = {int(x.get("slide", 0)): x.get("layout", "") for x in (brep.get("slides") or []) if x.get("layout")}
    for i, s in enumerate(slides, 1):
        idx = s.get("slide", i)
        refs = sorted({r for r in _refs(s.get("evidence", ""))} | set(s.get("refs") or []) |
                      {fg.get("ref") for fg in (s.get("figures") or []) if fg.get("ref")})
        title = s.get("title", "")
        claim = s.get("claim") or _short(title, 60)
        ev = s.get("evidence") or "Section, p.1"
        actual_layout = brep_layouts.get(i) or s.get("layout") or ("Title Slide" if idx == 1 else "Title and Content")
        plan.append({"slide": idx, "title": title, "claim": claim, "role": s.get("role", ""),
                     "evidence": ev, "layout": actual_layout})
        evidence.append({"slide": idx, "claim": claim, "locator": ev,
                         "refs": refs, "source_type": _source_type(ev)})
    notes_txt = "\n\n".join(f"第 {i} 页：{s.get('notes', '')}" for i, s in enumerate(slides, 1))
    dump_json(os.path.join(outdir, "slide_plan.json"), {"case_id": case_id, "slide_plan": plan})
    dump_json(os.path.join(outdir, "evidence_map.json"), {"case_id": case_id, "evidence_map": evidence})
    with open(os.path.join(outdir, "speaker_notes.md"), "w", encoding="utf-8") as f:
        f.write(f"# 讲稿备注（{case_id}）\n\n" + notes_txt + "\n")

    # ---- template_used ----
    used_layouts = []
    for i, s in enumerate(slides, 1):
        lay = brep_layouts.get(i) or s.get("layout") or ("Title Slide" if s.get("slide", 1) == 1 else "Title and Content")
        if lay not in used_layouts:
            used_layouts.append(lay)
    audit = {}
    if ver:
        audit = {c["id"]: c["pass"] for c in ver.get("checks", []) if c.get("id") == "template_inherit"}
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
        "inherited": audit or {"note": "见 verification.template_inherit"},
        "overrides": [],
    }

    # ---- render_log（路径相对化，便于跨机复核） ----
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
    if rlog.get("status") != "success":
        uncertainty.append({"item": "rendered_previews", "detail": f"渲染后端={rlog.get('backend')}，预览为降级产物",
                            "action": "保留 pptx 源文件；如需精确预览请在装有 Office/LibreOffice 的环境重新导出"})
    if missing_artifacts:
        uncertainty.append({"item": "missing_artifacts", "detail": ", ".join(missing_artifacts),
                            "action": "对应契约字段已按类型占位，status 标 partial"})
    uncertainty.append({"item": "extraction_boundaries",
                        "detail": "页面数值与图表编号由脚本从论文文本/PDF 抽取并经自检核对；"
                                  "图文观感与讲解语气需人工复核",
                        "action": "保留自检报告，便于按评语修订"})
    changes = [
        {"what": f"在模板上生成 {len(slides)} 页可编辑 deck（移除模板 {tpl.get('sample_slides', 0)} 张样例页）",
         "why": "交付符合模板页脚/版式/主题/尺寸的源文件"},
        {"what": "按论文原文抽取页级主张、数值与图表定位，写入 slide_plan 与 evidence_map"
                 + ("；论文表格以原生可编辑表格呈现" if any(isinstance(s.get('table'), dict) for s in slides) else ""),
         "why": "保证页页可回溯、数字不失真；大表格页内可读而非长篇罗列"},
        {"what": f"抽取并嵌入 {sum(1 for s in slides if s.get('figures'))} 张论文插图（按 PDF 页序对齐编号）",
         "why": "避免按文件名映射导致的图表张冠李戴"},
        {"what": "逐页写讲解备注（notesSlide），并校验与页面文字的 Jaccard 相似度",
         "why": "避免备注复述页面文字"},
        {"what": f"渲染预览 backend={rlog.get('backend', 'none')}；自检 {ver.get('passed', 0)}/{ver.get('total', 0)} 通过",
         "why": "提供可核验的导出与自检证据"},
    ]

    # ---- contract adapter ----
    status = "success"
    if missing_artifacts or not verification.get("critical_all_pass") or rlog.get("status") != "success":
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
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "changes": changes,
        "artifacts": [{"path": deck_name, "type": "pptx"}] + [{"path": p, "type": p.rsplit(".", 1)[-1]} for p in previews],
        "generation_meta": {
            "skill_version": "q8-paper-to-deck-v4",
            "paper": inp.get("paper", ""),
            "paper_extract_backend": inp.get("paper_extract", {}).get("backend", ""),
            "figure_mapping": fmap.get("method", ""),
            "render_backend": rlog.get("backend", ""),
            "build_status": brep.get("status", ""),
            "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        },
    }
    # 按运行时契约声明的类型做形状适配（同一字段不同案例可能是 string 或 array/object）
    for name, spec in contract.items():
        if name not in values:
            continue
        t = str(spec.get("type") or "").lower()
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
              "render_log", "template_used", "verification"):
        result.setdefault(k, values[k])
    if report.get("missing"):
        result["status"] = "partial"
    # 交付前把按类型补的默认值替换检查写进 uncertainty（诚实）
    if report.get("defaulted_by_type"):
        result["status"] = "partial"
        result.setdefault("uncertainty", []).append(
            {"item": "contract_defaulted_fields", "detail": ", ".join(report["defaulted_by_type"]),
             "action": "契约含未识别字段，已按类型占位并把 status 降级为 partial，需补真实值后再交付"})
    dump_json(os.path.join(outdir, "result.json"), result)
    dump_json(os.path.join(outdir, "_contract_report.json"), report)

    # ---- 运行说明 + 复跑包 ----
    if a.bundle:
        write_bundle(work, outdir, spec, inp, ana, rlog, ver, result, contract_doc)
    print(f"[finalize_result] status={result.get('status')} contract_fields={len(contract)} "
          f"filled={len(report.get('filled_from_values', []))} defaulted={report.get('defaulted_by_type')} "
          f"missing={report.get('missing')} previews={len(previews)}")


def _short(t, n):
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    return t if len(t) <= n else t[: n - 1] + "…"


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


def write_bundle(work, outdir, spec, inp, ana, rlog, ver, result, contract_doc):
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
    usage = USAGE_TEMPLATE.format(
        paper_name=os.path.basename(inp.get("paper", "")) or "(未找到)",
        template_name=os.path.basename(inp.get("template", "")) or "(未找到)",
        audience=const.get("audience") or "学术汇报听众",
        duration=const.get("duration_minutes"),
        limit=const.get("slide_limit"),
        min_body=const.get("min_body_pt") or 16,
        version="q8-paper-to-deck-v4",
        slides=len(spec.get("slides") or []),
        backend=rlog.get("backend", "none"),
        passed=ver.get("passed", 0), total=ver.get("total", 0),
        miss_nums=miss_nums or "无",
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
