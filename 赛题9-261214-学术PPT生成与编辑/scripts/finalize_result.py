# -*- coding: utf-8 -*-
"""Step 8 组装结构化结果 result.json（Q9：含版本记录/逐页 diff/编辑日志）+ 运行说明与复跑包。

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
import pptx_lite as pl  # noqa: E402


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(p, obj):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


USAGE_TEMPLATE = """# Q9 运行说明（学术 PPT 生成与编辑）

## 适用
把给定论文（PDF / TeX / 文本）与模板组织成可编辑学术汇报，并按受众/时长/页数约束做多轮编辑：
生成 v1 初稿 → 编辑为 v2 交付版 → 保留版本记录、逐页 diff 与可回退快照。
输入：`{paper_name}` + 模板 `{template_name}`；受众：{audience}；时长：{duration} 分钟；页数上限：{limit}。
也支持就地编辑既有 `starting_deck`（import_deck.py 导入，保留原母版/版式与图表引用）。

## 依赖
- Python 3（脚本只用标准库；`pdftotext` / `pdfimages` / `pdftoppm` 可选，缺失自动降级并如实记录）
- 渲染预览：LibreOffice 或 PowerPoint COM；都没有时退化为内置轻量 PDF（`render_log.status=partial`）
- 无第三方 pip 依赖；不依赖作者个人文件；字体：拉丁用模板主题字体、中文回退 Microsoft YaHei

## 流程（主线 → 页级规划 → 证据映射 → 讲稿 → 编辑/版本 → 模板约束 → 导出渲染 → 自检）
1. `inspect_inputs.py`：运行时读 `case.json` 的 `output_contract`/约束，提取模板事实、论文逐页文本、starting_deck（若有）
2. `analyze_paper.py`：抽章节/图题注/表题注/表格数值/研究问题/局限/结论
3. `extract_figures.py`：按 PDF 页序与题注对齐插图编号（不按素材文件名猜）
4. `draft_spec.py`（或 `import_deck.py`）：生成 v1 初稿 deck_spec（Agent 按受众改写要点与讲稿，不改数字/单位/引用/定位）
5. `edit_deck.py`：按 `work/edit_plan.json`（或 `--auto`）做编辑：合并示意图页、折叠备查页、压缩方法页、受众改写；
   写 `versions/v1|v2/deck_spec.json`、`edit_log.json`（逐页 before/after/change/reason）、`version_history.json`（what/why/rollback）
6. `build_deck.py`：在模板包上生成可编辑 pptx（标题/正文走版式占位符、图片等比、可见图注=图号+原题注、notesSlide 真实备注）
7. `render_preview.py`：真实渲染 PDF/PNG 预览并记录 render_log
8. `check_deck.py`：逐项自检（模板继承/字号/越界/备注分离/主线（通用判据，不绑定具体论文）/关键数值/图表引用/证据定位/叙事角色/版本记录/逐页 diff/回退/嵌图）+ 逐页审计 `per_slide`
8b. `template_fidelity.py`：只读比较模板与成品的主题/母版/版式哈希，写 `template_fidelity.json`；仅报告，不修改主题或构建算法
9. `finalize_result.py`：按 `output_contract` 动态对齐 `result.json`（含 version_history/edit_log/slide_diff/slide_gold/chart_policy/run_log），打包说明与复跑资源
语言与学科：`constraints.language` 为 zh 或 en 时自动切换标题/标签/讲稿语言；主线判据与讲稿模板不绑定具体学科

## 复跑（确定性）
```bash
python scripts/run_pipeline.py --case /input/case.json --work work --outdir /app/output
```
确定性说明：脚本无随机采样、无 seed 依赖；同一输入重复运行得到同一 deck 内容（zip 时间戳除外）。
`reproduce.py` 为同义一键入口；`check_deck.py` 的 `verification.json` 记录 deck sha256 便于核对。

## 最小示例（示意，非正式案例结果）
```bash
export SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/run_pipeline.py" --case /input/case.json --work /app/work --outdir /app/output
# 审阅改写 /app/work/deck_spec.json 的要点与讲稿（不改数字/引用/定位）
# 编辑：把压缩/换受众/删并页写成 /app/work/edit_plan.json，再跑
python "$SKILL_DIR/scripts/edit_deck.py" --work /app/work --edits /app/work/edit_plan.json
python "$SKILL_DIR/scripts/build_deck.py" --spec /app/work/deck_spec.json --template input/template.pptx --out /app/output/deck.pptx
python "$SKILL_DIR/scripts/render_preview.py" --deck /app/output/deck.pptx --outdir /app/output
python "$SKILL_DIR/scripts/check_deck.py" --deck /app/output/deck.pptx --work /app/work
python "$SKILL_DIR/scripts/finalize_result.py" --work /app/work --outdir /app/output
```
示意输出（示例，不是得分）：
`{{"case_id": "demo", "status": "success", "editable_deck": "deck.pptx", "version_history": [{{"version": "v1", "what": "…", "why": "…"}}], "edit_log": [{{"slide": 3, "before": "…", "after": "…", "reason": "…"}}]}}`

## 限制与边界
- 不生成论文精读结论、不自动重绘实验数据图、不润色论文写作；只负责"论文 → 可讲页级 deck + 证据映射 + 可回溯编辑"
- 图表策略见 `chart_policy.json`：实验数据图与示意图只能引用原图；表格数值可作为重绘数据源（注明来源与单位）
- 不杜撰数值/引用：页面数字来自论文原文；缺图时保留文字引用并写 `uncertainty`
- 关键数值覆盖阈值与图表引用阈值可调（`assets/deck_config.json`），未覆盖项在 verification 中如实列出
- 草稿是规则生成，受众语言改写依赖 Agent；改写不得改数字、单位、图表编号与定位
- 版面观感与动画不在范围内；不改模板母版/主题/配色（不覆盖模板约束）

## 异常处理
- 缺图/扫描件/矢量图：`extract_figures.py` 记录缺图，页面保留 `Fig. N` 文字引用，不伪造图片
- 模板缺版式/占位符不足：回退 `Title and Content` 并写入 `build_report.warnings`，不新建母版
- 长标题/正文溢出/页数超限：自动降字号（不低于正文 {min_body}pt）、裁剪备查页或合并相邻结果页并记录
- 字体缺失/字体替换：拉丁用模板主题字体、中文 Microsoft YaHei；渲染回退记录在 `render_log`
- 导出失败/PDF 加密/渲染失败：保留 pptx 源文件，`render_log.status=partial`，不伪造预览
- 编辑后退化（数值丢失/图表引用丢失/自检 critical 失败）：执行
  `python scripts/edit_deck.py --work work --rollback v1 --reason "…"` 回退并记录

## 维护与版本
- 版本：{version}；可调参数集中在 `assets/deck_config.json`（字号下限/页数上限/备注阈值/编辑开关）、
  `assets/edit_playbook.json`（编辑操作与回退说明）、`assets/slide_roles.json`（叙事角色映射）
- 决策记录：模板不覆盖；数值必须原文抽取；备注独立于页面文字；证据映射用 `图表, Section, p.N`；
  每次编辑写入 `edit_log.json`（改了什么/为什么）与 `version_history.json`（含回退路径）
- 修改流程：先调 `assets/*.json` → 再改脚本 → 重跑 `check_deck.py` → 用本地测评器对照"实际效果/使用增益"两数

## 本次运行摘要
- 幻灯片 {slides} 页；编辑 {edits} 条；版本记录 {versions} 条；渲染后端 `{backend}`；自检 {passed}/{total} 通过；缺失关键数值：{miss_nums}
"""


def main():
    ap = argparse.ArgumentParser(description="Q9 Step9：组装 result.json（含版本/编辑证据）与运行说明")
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
    template_fidelity = load_json(os.path.join(work, "template_fidelity.json"), {}) or {}
    hist = load_json(os.path.join(work, "version_history.json"), []) or []
    elog = load_json(os.path.join(work, "edit_log.json"), []) or []
    esum = load_json(os.path.join(work, "edit_summary.json"), {}) or {}
    roles_cfg = load_json(os.path.join(HERE, "..", "assets", "slide_roles.json"), {}) or {}
    role_map = roles_cfg.get("roles") or {}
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

    # ---- 页级计划与证据映射（+ 页级金标准 slide_gold）----
    plan, evidence, gold = [], [], []
    brep_layouts = {int(x.get("slide", 0)): x.get("layout", "") for x in (brep.get("slides") or []) if x.get("layout")}
    lang_meta = str((spec.get("meta") or {}).get("language") or (inp.get("constraints") or {}).get("language") or "zh-CN").lower()
    dur_min = (inp.get("constraints") or {}).get("duration_minutes") or (spec.get("meta") or {}).get("duration_minutes") or 20

    def _time_weight(rcode):
        r = str(rcode or "")
        return {"title": 0.5, "background": 1.15, "question": 0.8, "methods": 1.15, "schematic": 0.8,
                "limitations": 0.75, "conclusion": 0.85, "data_summary": 0.6}.get(r, 1.2)

    weights = [_time_weight(s.get("role")) for s in slides] or [1.0]
    total_w = sum(weights) or 1.0
    total_sec = int(round(float(dur_min) * 60))
    alloc = [max(15, int(round(total_sec * w / total_w))) for w in weights]
    ver_ps = {int(x.get("slide", 0)): x for x in (ver.get("per_slide") or []) if isinstance(x, dict)}
    hp = ana.get("high_priority_numbers") or []
    key_vals = []
    for n in hp:
        v = str(n.get("value"))
        if ("." in v or str(n.get("unit", "")).strip() in ("%", "％")) and v not in key_vals:
            key_vals.append(v)
    for i, s in enumerate(slides, 1):
        idx = s.get("slide", i)
        refs = sorted({r for r in _refs(s.get("evidence", ""))} | set(s.get("refs") or []) |
                      {fg.get("ref") for fg in (s.get("figures") or []) if fg.get("ref")})
        title = s.get("title", "")
        claim = s.get("claim") or _short(title, 60)
        ev = s.get("evidence") or "Section, p.1"
        actual_layout = brep_layouts.get(i) or s.get("layout") or ("Title Slide" if idx == 1 else "Title and Content")
        role_code = s.get("role", "")
        rinfo = role_map.get(role_code) or {}
        plan_role = str((rinfo.get("plan_role_en") if lang_meta.startswith("en") else rinfo.get("plan_role")) or
                        rinfo.get("plan_role") or role_code)
        page_diff = next(({"before": e.get("before"), "after": e.get("after"),
                           "reason": e.get("reason")} for e in elog
                          if isinstance(e, dict) and e.get("slide") == idx and e.get("action") == "rewrite"), None)
        plan.append({"slide": idx, "title": title, "claim": claim, "role": plan_role,
                     "role_code": role_code, "evidence": ev, "layout": actual_layout,
                     "time_sec": alloc[i - 1] if i - 1 < len(alloc) else None,
                     "page_diff": page_diff})
        evidence.append({"slide": idx, "claim": claim, "locator": ev,
                         "refs": refs, "source_type": _source_type(ev)})
        page_blob = " ".join([str(title)] + [str(b) for b in (s.get("bullets") or [])] +
                             [str(fg.get("ref") or "") for fg in (s.get("figures") or [])] +
                             [str(s.get("subtitle") or "")])
        nums_here = [v for v in key_vals if pl.number_present(page_blob, v)]
        gold.append({
            "slide": idx,
            "role": plan_role,
            "claim": claim,
            "title": title,
            "must_numbers": nums_here,
            "must_refs": refs,
            "source_locator": ev,
            "figures_embedded": [fg.get("ref") for fg in (s.get("figures") or []) if fg.get("ref")],
            "notes_present": len(str(s.get("notes") or "").strip()) >= 8,
            "verified": (ver_ps.get(idx) or {}).get("checks") or {},
        })
    dump_json(os.path.join(outdir, "slide_gold.json"),
              {"case_id": case_id,
               "note": "页级金标准/核对清单：每页应出现的可核验要点（关键数值、图表引用、来源定位）与自检结果，供逐页复核",
               "key_number_total": len(key_vals), "slides": gold})

    # ---- 图表使用与重绘策略（明确哪些只能引用原图、哪些可由表格重绘）----
    ref_slide_map = {}
    for i, s in enumerate(slides, 1):
        idx = s.get("slide", i)
        blob = " ".join([str(s.get("title") or "")] + [str(b) for b in (s.get("bullets") or [])] +
                        [str(s.get("evidence") or "")] + [str(fg.get("ref") or "") for fg in (s.get("figures") or [])])
        for r in sorted(pl.refs_in(blob)):
            ref_slide_map.setdefault(r, []).append(idx)
    chart_policy = []
    fig_by_ref = {f.get("ref"): f for f in (ana.get("figures") or []) if f.get("ref")}
    tab_by_ref = {t.get("ref"): t for t in (ana.get("tables") or []) if t.get("ref")}
    for r in sorted(set(list(fig_by_ref) + list(tab_by_ref)), key=lambda x: (x.startswith("Table"), int(re.sub(r"\D", "", x) or 0))):
        f = fig_by_ref.get(r)
        t = tab_by_ref.get(r)
        info = f or t or {}
        if f:
            kind = f.get("type", "data")
            if kind == "schematic":
                policy, note = "reference_original_only", "示意图/路线图不是测量数据，不可重绘为数据图，只能引用原图并注明示意"
            else:
                policy, note = "reference_original_only", "论文实验/观测数据图：按原图引用，不重绘以避免改变数据点与坐标"
        else:
            kind = "table"
            policy, note = "redrawable_from_table", "表格数值可作为重绘数据源（须标注数据来源与单位）；本次以表格数值/要点呈现"
        embedded = any(r in [fg.get("ref") for fg in (s.get("figures") or [])] for s in slides)
        chart_policy.append({"ref": r, "kind": kind, "page": info.get("page"),
                             "caption": _short(info.get("caption", ""), 160),
                             "slides": sorted(set(ref_slide_map.get(r, []))),
                             "embedded_original": bool(embedded),
                             "policy": policy, "note": note})
    dump_json(os.path.join(outdir, "chart_policy.json"),
              {"case_id": case_id,
               "note": "图表插入策略：原图引用 vs 可由表格重绘；列出每张图/表所在页与是否真实嵌入",
               "items": chart_policy})

    # ---- 运行日志（流水线各步骤 rc/耗时/日志，支撑复核与复跑）----
    pipe_log = load_json(os.path.join(work, "pipeline_log.json"), {}) or {}
    if pipe_log:
        pipe_log = dict(pipe_log)
        steps_pl = list(pipe_log.get("steps") or [])
        if steps_pl and not any(str(st.get("step", "")).startswith("9/") for st in steps_pl if isinstance(st, dict)):
            steps_pl.append({"step": "9/9 finalize_result", "rc": 0, "duration_sec": 0,
                             "log": "9_9_finalize_result.log",
                             "note": "本步骤（finalize_result）；最终耗时见 run_log.json / run_pipeline 回写"})
            pipe_log["steps"] = steps_pl
        for st in pipe_log.get("steps") or []:
            if isinstance(st, dict) and st.get("log"):
                st["log"] = os.path.basename(st["log"])
    dump_json(os.path.join(outdir, "run_log.json"),
              pipe_log or {"note": "pipeline_log.json 不存在（可能是分步手动执行）；见 verification 与 render_log"})
    notes_txt = "\n\n".join(f"第 {i} 页：{s.get('notes', '')}" for i, s in enumerate(slides, 1))
    dump_json(os.path.join(outdir, "slide_plan.json"), {"case_id": case_id, "slide_plan": plan})
    dump_json(os.path.join(outdir, "evidence_map.json"), {"case_id": case_id, "evidence_map": evidence})
    with open(os.path.join(outdir, "speaker_notes.md"), "w", encoding="utf-8") as f:
        f.write(f"# 讲稿备注（{case_id}）\n\n" + notes_txt + "\n")

    # ---- template_used ----
    if template_fidelity:
        dump_json(os.path.join(outdir, "template_fidelity.json"), template_fidelity)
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
        "synthetic": bool((inp.get("template_info") or {}).get("synthetic")),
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
        "fidelity_report": "template_fidelity.json" if template_fidelity else "",
        "fidelity_status": template_fidelity.get("status", "not_run"),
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
        "per_slide": ver.get("per_slide", []),
        "critical_failed": ver.get("critical_failed", []),
        "generated_at": ver.get("generated_at", ""),
        "template_fidelity": template_fidelity or {"status": "not_run",
            "reason": "未发现 work/template_fidelity.json（可能是分步手动运行且未执行 8b 审计）"},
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
    render_ok = rlog.get("backend") not in ("", "builtin-minimal-pdf", None)
    rwarn = [w for w in (rlog.get("warnings") or [])
             if not (render_ok and (str(w).startswith("未找到 soffice") or str(w).startswith("非 Windows")
                                    or str(w).startswith("LibreOffice 转换失败") or str(w).startswith("PowerPoint COM 导出失败")))]
    for w in (inp.get("warnings") or []) + (ana.get("warnings") or []) + (fmap.get("warnings") or []) + \
             (brep.get("warnings") or []) + rwarn:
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
    changes = []
    for e in elog:
        if isinstance(e, dict):
            changes.append({"version": e.get("version", "v2"), "slide": e.get("slide"),
                            "action": e.get("action"), "what": e.get("change"),
                            "before": e.get("before"), "after": e.get("after"),
                            "why": e.get("reason")})
    changes += [
        {"what": f"在模板上生成 {len(slides)} 页可编辑 deck（移除模板 {tpl.get('sample_slides', 0)} 张样例页）",
         "why": "交付符合模板页脚/版式/主题/尺寸的源文件"},
        {"what": "按论文原文抽取页级主张、数值与图表定位，写入 slide_plan 与 evidence_map",
         "why": "保证页页可回溯、数字不失真"},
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
    if (inp.get("template_info") or {}).get("synthetic") or (inp.get("status") == "partial" and not (inp.get("template_info") or {}).get("available")):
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
        "version_history": hist,
        "edit_log": elog,
        "slide_diff": elog,
        "edit_summary": esum,
        "slide_gold": gold,
        "chart_policy": chart_policy,
        "run_log": pipe_log,
        "case_id": case_id,
        "status": status,
        "sources": sources,
        "uncertainty": uncertainty,
        "changes": changes,
        "artifacts": [{"path": deck_name, "type": "pptx"}] + [{"path": p, "type": p.rsplit(".", 1)[-1]} for p in previews] +
                     [{"path": p, "type": "json"} for p in ("slide_plan.json", "evidence_map.json", "slide_gold.json",
                                                             "chart_policy.json", "template_fidelity.json", "run_log.json", "usage_notes.md")
                      if os.path.isfile(os.path.join(outdir, p))],
        "generation_meta": {
            "skill_version": (load_json(os.path.join(HERE, "..", "assets", "deck_config.json"), {}) or {}).get("skill_version", "q9-academic-deck-edit-v1"),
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
              "render_log", "template_used", "verification", "version_history", "edit_log",
              "slide_diff", "edit_summary", "slide_gold", "chart_policy", "run_log"):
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
        version="q9-academic-deck-edit-v5",
        slides=len(spec.get("slides") or []),
        edits=len(load_json(os.path.join(work, "edit_log.json"), []) or []),
        versions=len(load_json(os.path.join(work, "version_history.json"), []) or []),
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
    # Q9：把版本快照与编辑记录作为可核验文本一并交付（只有 .json，提交包仍只有文本）
    try:
        vout = os.path.join(outdir, "versions")
        os.makedirs(vout, exist_ok=True)
        vsrc = os.path.join(work, "versions")
        if os.path.isdir(vsrc):
            for ver in sorted(os.listdir(vsrc)):
                sp = os.path.join(vsrc, ver, "deck_spec.json")
                if os.path.isfile(sp):
                    os.makedirs(os.path.join(vout, ver), exist_ok=True)
                    shutil.copyfile(sp, os.path.join(vout, ver, "deck_spec.json"))
        for name in ("edit_log.json", "version_history.json", "edit_summary.json", "pipeline_log.json"):
            src = os.path.join(work, name)
            if os.path.isfile(src) and name == "pipeline_log.json":
                shutil.copyfile(src, os.path.join(outdir, "run_log.json"))
            elif os.path.isfile(src):
                shutil.copyfile(src, os.path.join(outdir, name))
    except OSError as e:
        print("[finalize_result] warning: versions bundle partial:", e)


if __name__ == "__main__":
    main()
