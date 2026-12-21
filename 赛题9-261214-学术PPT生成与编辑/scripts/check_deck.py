# -*- coding: utf-8 -*-
"""Step 7 自检（Q9）：模板继承/字号/越界/备注/主线/数值/引用/证据 + 叙事角色/版本/diff/回退/真实图表。

输出 work/verification.json（同时供 result.json 的 verification 字段与报告引用）。
不自欺：任何读不到/测不到的项都记为 fail 并写明原因；不修改 deck。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite as pl  # noqa: E402

# ---- 主线要素：通用判据（不绑定具体论文主题/数值；按页结构、角色与内容判定）----
ELEMENT_ALIASES = {
    "background gap": "background_gap", "research gap": "background_gap",
    "background": "background_gap", "gap": "background_gap",
    "research question": "question_approach", "question": "question_approach",
    "research question and approach": "question_approach", "approach": "question_approach",
    "methods": "methods", "method": "methods", "methodology": "methods",
    "key results with figures/tables": "results", "key results": "results",
    "results": "results", "results with figures/tables": "results",
    "results_structure": "results", "results_performance": "results",
    "results_mechanism": "results", "results_stability": "results", "results_other": "results",
    "limitations": "limitations", "limitation": "limitations", "outlook": "limitations",
    "conclusion": "conclusion", "conclusions": "conclusion", "summary": "conclusion",
    "title": "title",
}
MAINLINE_KW = {
    "background_gap": ("background", "gap", "challenge", "bottleneck", "limited", "limitation",
                        "背景", "问题", "挑战", "瓶颈", "局限", "难点"),
    "question_approach": ("research question", "question", "aim", "approach", "strategy", "we therefore",
                           "here we", "研究问题", "问题", "思路", "策略", "方法"),
    "methods": ("method", "experiment", "protocol", "setup", "synthesis", "characteri",
                "方法", "实验", "表征", "制备", "流程"),
    "limitations": ("limitation", "limitations", "future", "outlook", "remaining", "further work",
                    "局限", "不足", "展望", "未来", "有待"),
    "conclusion": ("conclusion", "conclusions", "summary", "in summary", "结论", "总结", "总之"),
}


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def check(cid, item, required, measured, passed, detail="", critical=False):
    return {"id": cid, "item": item, "required": required, "measured": measured,
            "pass": bool(passed), "detail": detail, "critical": bool(critical)}


def main():
    ap = argparse.ArgumentParser(description="Q9 Step8：deck 自检（26 项，含版本记录/逐页 diff/叙事角色/嵌图绑定）")
    ap.add_argument("--deck", default="output/deck.pptx")
    ap.add_argument("--spec", default="work/deck_spec.json")
    ap.add_argument("--work", default="work")
    ap.add_argument("--config", default=None)
    ap.add_argument("--render-log", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    cfg = load_json(a.config or os.path.join(HERE, "..", "assets", "deck_config.json"), {})
    spec = load_json(a.spec, {}) or {}
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    fmap = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    pages_data = load_json(os.path.join(work, "paper_pages.json"), {}) or {}
    paper_text = "\n".join(pages_data.get("pages") or [])
    deck = pl.parse_pptx(a.deck)
    slides_spec = spec.get("slides") or []
    const = inp.get("constraints") or {}
    limit = int(const.get("slide_limit") or cfg.get("default_slide_limit", 14))
    min_slides = min(int(cfg.get("min_slides", 8)), limit)
    min_body = int(const.get("min_body_pt") or cfg.get("min_body_pt", 16))
    min_title = int(const.get("min_title_pt") or cfg.get("min_title_pt", 26))
    checks = []
    slides_n = deck.get("slide_count", 0) if deck.get("valid") else 0
    checks.append(check("deck_valid", "可打开、可解析的可编辑 .pptx", "valid pptx", slides_n,
                        bool(deck.get("valid")), f"valid={deck.get('valid')} slides={slides_n} err={deck.get('error')}", True))
    checks.append(check("slide_count", "页数在约束内且足以承载主线", f"{min_slides}..{limit}",
                        slides_n, min_slides <= slides_n <= limit))
    if slides_spec:
        checks.append(check("spec_match", "deck 页数与 deck_spec 一致", len(slides_spec), slides_n,
                            len(slides_spec) == slides_n))

    # ---- 模板继承 ----
    tpl = inp.get("template") or ""
    if tpl and os.path.isfile(tpl):
        tf = pl.template_info(tpl)
        audit = pl.template_audit(deck, tf)
        asp = audit.get("aspects", {})
        ok_tpl = all(asp.get(k) for k in ("footer", "layouts", "theme_fonts", "theme_colors", "slide_size") if k in asp)
        checks.append(check("template_inherit", "继承模板（母版页脚/版式/主题字体/主题色/页面尺寸）",
                            "5/5", json.dumps(asp, ensure_ascii=False), ok_tpl,
                            "; ".join(audit.get("details", [])), True))
    else:
        checks.append(check("template_inherit", "继承模板", "模板可用", "模板缺失", False, "template 文件不存在"))

    # ---- 占位符 / 字号 / 溢出 ----
    slides = deck.get("slides", [])
    ph_titles = sum(1 for s in slides if s.get("placeholder_title"))
    checks.append(check("placeholder_title", "每页标题走版式占位符", slides_n, ph_titles,
                        slides_n > 0 and ph_titles == slides_n))
    body_sizes, title_sizes, oob = [], [], []
    for s in slides:
        for sh in s.get("shapes", []):
            szs = [x for x in sh.get("sizes", []) if x]
            if not szs:
                continue
            if sh.get("ph_type") in pl.TITLE_PH:
                title_sizes.append(min(szs))
            else:
                body_sizes.append(min(szs))
        if s.get("out_of_bounds"):
            oob.append((s["index"], s["out_of_bounds"]))
    min_b = min(body_sizes) if body_sizes else 0
    min_t = min(title_sizes) if title_sizes else 0
    checks.append(check("font_body", f"正文字号 ≥ {min_body}pt", f">={min_body}", min_b,
                        (not body_sizes) or min_b >= min_body,
                        f"body min={min_b}, sizes={sorted(set(body_sizes))}"))
    checks.append(check("font_title", f"标题字号 ≥ {min_title}pt", f">={min_title}", min_t,
                        (not title_sizes) or min_t >= min_title,
                        f"title min={min_t}, sizes={sorted(set(title_sizes))}"))
    checks.append(check("no_overflow", "无形状越出页面边界", "0", len(oob), not oob, str(oob[:4])))

    # ---- 备注 ----
    notes_missing, notes_rep = [], []
    for s in slides:
        nt = (s.get("notes") or "").strip()
        if len(nt) < 8:
            notes_missing.append(s["index"])
            continue
        sim = pl.jaccard_text(" ".join(s.get("texts", [])), nt)
        if sim >= float(cfg.get("notes_jaccard_max", 0.55)):
            notes_rep.append((s["index"], round(sim, 2)))
    notes_ok = sum(1 for s in slides if len((s.get("notes") or "").strip()) >= 8)
    checks.append(check("notes_complete", "逐页讲解备注 ≥8 字", slides_n, notes_ok,
                        slides_n > 0 and notes_ok == slides_n, f"缺: {notes_missing[:5]}"))
    checks.append(check("notes_separation", "备注不复述页面文字（Jaccard < 阈值）",
                        f"<{cfg.get('notes_jaccard_max', 0.55)}", f"复述页: {notes_rep}",
                        not notes_rep))

    # ---- 主线要素 ----
    slides_text = deck.get("all_text", "") if deck.get("valid") else ""
    plan = [{"slide": s.get("slide", i + 1), "title": s.get("title", ""), "claim": s.get("claim", ""),
             "role": s.get("role", ""), "evidence": s.get("evidence", "")} for i, s in enumerate(slides_spec)]
    ev_map = [{"slide": s.get("slide", i + 1), "locator": s.get("evidence", ""),
               "claim": s.get("claim", "")} for i, s in enumerate(slides_spec)]
    content_text = slides_text + "\n" + json.dumps(plan, ensure_ascii=False) + "\n" + json.dumps(ev_map, ensure_ascii=False)
    req = const.get("required_elements") or []
    req_canon = []
    for el in req:
        key = ELEMENT_ALIASES.get(str(el).strip().lower())
        if not key:
            key = re.sub(r"\s+", "_", str(el).strip().lower())
        if key not in req_canon:
            req_canon.append(key)
    # 无论案例是否给全，都核对通用的主线骨架（不绑定具体学科或论文）
    for k in ("title", "background_gap", "question_approach", "methods", "results",
              "limitations", "conclusion"):
        if k not in req_canon:
            req_canon.append(k)
    roles_present = [str(s.get("role") or "") for s in slides_spec]
    corpus = (content_text).lower()

    def _has_any(kws):
        return any(str(k).lower() in corpus for k in kws)

    def _has_role(*names):
        return any(r == n or r.startswith(n) for r in roles_present for n in names)

    res_ok = any(r.startswith("results_") for r in roles_present)
    first_sl = slides_spec[0] if slides_spec else {}
    first_title = str(first_sl.get("title") or "").strip()

    def _element_ok(el):
        if el == "title":
            return bool(slides_spec) and bool(first_title) and (
                str(first_sl.get("role") or "") == "title" or "title" in str(first_sl.get("role") or ""))
        if el == "background_gap":
            return _has_role("background", "question") or _has_any(MAINLINE_KW["background_gap"])
        if el == "question_approach":
            return _has_role("question", "background", "methods") or _has_any(MAINLINE_KW["question_approach"])
        if el == "methods":
            return _has_role("methods", "schematic") or _has_any(MAINLINE_KW["methods"])
        if el == "results":
            return res_ok or _has_any(("results_", "result", "结果", "finding", "数据备查"))
        if el == "limitations":
            return _has_role("limitations") or _has_any(MAINLINE_KW["limitations"])
        if el == "conclusion":
            return _has_role("conclusion") or _has_any(MAINLINE_KW["conclusion"])
        # 案例自定义要素：按要素词是否出现在页面/计划中判定（不猜学科语义）
        words = [w for w in re.split(r"[_\s]+", str(el)) if len(w) >= 3]
        return (not words) or _has_any(words)

    hit, miss = [], []
    for el in req_canon:
        (hit if _element_ok(el) else miss).append(el)
    checks.append(check("mainline", "论文主线必需要素齐全（按页结构/角色/内容通用判定）",
                        f"{len(req_canon)}/{len(req_canon)}",
                        f"{len(hit)}/{len(req_canon)}", not miss, f"缺: {miss}", True))

    # ---- 关键数值 ----
    hp = ana.get("high_priority_numbers") or []
    key_nums, seen = [], set()
    for n in hp:
        v = str(n["value"])
        is_key = ("." in v or str(n.get("unit", "")).strip() in ("%", "％"))
        if is_key and v not in seen:
            seen.add(v)
            key_nums.append(n)
    miss_nums = [n["value"] for n in key_nums if not pl.number_present(slides_text, n["value"])]
    ratio = (len(key_nums) - len(miss_nums)) / len(key_nums) if key_nums else 1.0
    checks.append(check("key_numbers", "关键数值（小数/百分数）覆盖达标（阈值可调，缺项如实报告）",
                        f">={cfg.get('key_number_coverage_min', 0.85)}",
                        f"{len(key_nums) - len(miss_nums)}/{len(key_nums)}", ratio >= float(cfg.get("key_number_coverage_min", 0.85)),
                        f"缺: {miss_nums}", True))

    # ---- 可疑数值（论文里没有的数） ----
    paper_nums = set(pl.numbers_in(paper_text))
    susp = []
    for tok in pl.numbers_in(slides_text):
        try:
            f = float(tok)
        except ValueError:
            continue
        if not ("." in tok or f >= 100):
            continue
        if tok in paper_nums or tok.lstrip("-") in paper_nums:
            continue
        if re.fullmatch(r"20\d{2}", tok) or tok in ("100.0", "16.0"):
            continue
        if any(abs(f - float(x)) < 1e-9 for x in paper_nums if re.fullmatch(r"-?\d+(?:\.\d+)?", x)):
            continue
        susp.append(tok)
    checks.append(check("no_suspicious_numbers", "页面无来源不明数值", "0", len(set(susp)),
                        not susp, f"可疑: {sorted(set(susp))[:6]}"))

    # ---- 图表引用 ----
    max_fig = len(ana.get("figures") or []) or 99
    max_tbl = len(ana.get("tables") or []) or 99
    cited = pl.refs_in(content_text)
    fab = sorted(r for r in cited if (r.startswith("Fig.") and int(r.split()[1]) > max_fig) or
                 (r.startswith("Table") and int(r.split()[1]) > max_tbl))
    existing = {f["ref"] for f in (ana.get("figures") or [])} | {t["ref"] for t in (ana.get("tables") or [])}
    need_refs = sorted(existing)
    ref_cov = len(cited & existing) / len(need_refs) if need_refs else 1.0
    refs_thr = float(cfg.get("refs_coverage_min", 0.7))
    checks.append(check("refs_valid", "图表引用真实存在、不张冠李戴", f"0 编造且覆盖≥{refs_thr}",
                        f"cited={len(cited & existing)}/{len(need_refs)}, fabricated={fab}",
                        not fab and ref_cov >= refs_thr, f"缺引: {sorted(set(need_refs) - cited)}", True))

    # ---- 证据映射 / 计划 ----
    bad_ev = []
    for e in ev_map:
        loc = e.get("locator", "")
        has_ref = bool(re.search(r"(Fig|Figure|图|Table|表|Section|Sec\.|§|Abstract|Introduction|"
                                 r"Methods|Results|Limitations|Conclusion|摘要|引言|方法|结果|结论)", loc, re.I))
        has_page = bool(re.search(r"\b(p\.|page|pp\.|第\s*\d+\s*页)", loc, re.I))
        if not (loc.strip() and (has_ref or has_page)):
            bad_ev.append(e.get("slide"))
    checks.append(check("evidence_map", "每页都有论文定位（图表/章节/页码）", slides_n,
                        f"{slides_n - len(bad_ev)}/{slides_n}", not bad_ev, f"缺定位页: {bad_ev[:5]}"))
    bad_plan = [p["slide"] for p in plan if not (p.get("claim") and p.get("role") and p.get("evidence"))]
    checks.append(check("slide_plan", "slide_plan 逐页含 claim/role/evidence", slides_n,
                        f"{slides_n - len(bad_plan)}/{slides_n}", not bad_plan, f"缺字段页: {bad_plan[:5]}"))
    # 证据与本页内容对齐：evidence 里点名的图/表应在本页标题/要点/主张中出现（避免图号挂在页面但不支撑内容）
    wrong_ref_pages = []
    for i, s in enumerate(slides_spec, 1):
        ev = str(s.get("evidence") or "")
        ev_refs = pl.refs_in(ev)
        if not ev_refs:
            continue
        page_txt = (str(s.get("title") or "") + " " + " ".join(s.get("bullets") or []) + " " +
                    str(s.get("claim") or "") + " " +
                    " ".join(fg.get("ref", "") for fg in (s.get("figures") or [])))
        page_refs = pl.refs_in(page_txt)
        missing_on_page = sorted(r for r in ev_refs if r not in page_refs)
        if missing_on_page:
            wrong_ref_pages.append((i, missing_on_page))
    checks.append(check("evidence_support", "证据定位点名的图表在本页上屏", slides_n,
                        f"{slides_n - len(wrong_ref_pages)}/{slides_n}", not wrong_ref_pages,
                        f"evidence 引了但本页未出现: {wrong_ref_pages[:4]}"))

    # ---- 示意图标注 ----
    sch_refs = [f["ref"] for f in (ana.get("figures") or []) if f.get("type") == "schematic"]
    qual_kw = ("示意", "schematic", "not to scale", "非实验", "模型")
    unqualified = [r for r in sch_refs if re.search(r"(?<![A-Za-z])" + re.escape(r).replace(r"\ ", r"\s*") + r"(?!\d)", content_text, re.I)
                   and not any(k in content_text.lower() for k in qual_kw)]
    fig1_flag = ("fig. 1" in content_text.lower() or "图 1" in content_text or "图1" in content_text)
    f1_ok = (not fig1_flag) or any(k in content_text.lower() for k in qual_kw)
    checks.append(check("schematic_qualified", "示意图注明示意/模型性质", "0 未标注",
                        len(unqualified), not unqualified,
                        f"schematic={sch_refs}; Fig.1提到且含限定词={f1_ok}"))
    if sch_refs:
        # 只有把 schematic 图真正嵌进 deck 时才要求出现示意限定词；删掉示意图页不强制
        deck_sch = sorted({f.get("ref") for s in slides_spec for f in (s.get("figures") or [])
                           if f.get("ref") in sch_refs})
        has_qual = any(k in content_text.lower() for k in qual_kw)
        sw_ok = (not deck_sch) or has_qual
        checks.append(check("schematic_word", "嵌入示意图时正文含示意/模型限定词", "True",
                            f"embedded={deck_sch}", sw_ok,
                            f"qualifier keywords={[k for k in qual_kw if k in content_text.lower()]}"))
    else:
        checks.append(check("schematic_word", "论文无示意图时不强制示意限定词", "n/a", "no_schematic", True,
                            "论文未识别到示意图；Fig. 引用均为数据图表"))

    # ---- 图片 ----
    media = deck.get("media", {})
    pics = [p for s in slides for p in s.get("pictures", [])]
    dims_ok = 0
    for p in pics:
        m = p.get("media")
        if m and m in deck.get("media_dims", {}):
            dims_ok += 1
    no_figs = not (ana.get("figures") or [])
    pics_pass = (no_figs and not pics) or (bool(pics) and dims_ok >= 1 and dims_ok == len(pics))
    checks.append(check("pictures_embedded", "论文插图真实嵌入（媒体存在且可读尺寸）", "≥1 张且尺寸可读",
                        f"pics={len(pics)} dims_ok={dims_ok}", pics_pass, f"media={len(media)}"))

    # ---- 渲染预览（若提供 render_log） ----
    rl = load_json(a.render_log, {}) if a.render_log else None
    if rl:
        pages = rl.get("pdf_pages", 0)
        checks.append(check("preview_pages", "渲染 PDF 页数与幻灯片一致", slides_n, pages,
                            pages == slides_n, f"backend={rl.get('backend')} status={rl.get('status')}"))
    # ---- Q9：叙事角色 / 版本记录 / 逐页 diff / 回退 / 真实嵌图 ----
    ROLE_KW = ("标题", "封面", "背景", "问题", "方法", "结果", "讨论", "机制", "局限", "结论",
               "过渡", "总结", "title", "background", "question", "method", "result",
               "discussion", "limitation", "conclusion", "overview", "outline")
    roles_zh = load_json(os.path.join(HERE, "..", "assets", "slide_roles.json"), {}) or {}
    role_map = roles_zh.get("roles") or {}
    lang_meta = str((spec.get("meta") or {}).get("language") or "").lower()
    use_en_role = lang_meta.startswith("en")
    covered = 0
    for s in slides_spec:
        role_code = str(s.get("role") or "")
        rinfo = role_map.get(role_code) or {}
        plan_role = str((rinfo.get("plan_role_en") if use_en_role else rinfo.get("plan_role")) or
                        rinfo.get("plan_role") or s.get("plan_role") or role_code)
        blob = plan_role + " " + str(s.get("title") or "")
        if any(k.lower() in blob.lower() for k in ROLE_KW):
            covered += 1
    checks.append(check("narrative_roles", "slide_plan 逐页标明叙事角色（角色/标题含角色词）",
                        slides_n, f"{covered}/{slides_n}", slides_n > 0 and covered == slides_n,
                        "角色映射来源 assets/slide_roles.json"))

    hist = load_json(os.path.join(work, "version_history.json"), []) or []
    er = cfg.get("edit_rules") or {}
    min_v = int(er.get("min_versions", 2))
    good_v = sum(1 for r in hist if isinstance(r, dict) and
                 any(str(r.get(k) or "").strip() for k in ("what", "changed", "changes", "summary", "改动", "内容")) and
                 any(str(r.get(k) or "").strip() for k in ("why", "reason", "purpose", "rationale", "原因", "目的")))
    rollback_note = any("回退" in json.dumps(r, ensure_ascii=False) or "rollback" in json.dumps(r, ensure_ascii=False).lower()
                        for r in hist if isinstance(r, dict))
    checks.append(check("version_history", "多轮版本记录（≥2 条，含改了什么+为什么+回退说明）",
                        f">={min_v} 条且含 what/why/回退", f"{len(hist)} 条（有效 {good_v} 条）rollback={rollback_note}",
                        len(hist) >= min_v and good_v >= min_v and (rollback_note or not er.get("require_rollback_note", True)),
                        f"versions={[r.get('version') for r in hist if isinstance(r, dict)]}", True))

    elog = load_json(os.path.join(work, "edit_log.json"), []) or []
    valid_edit = [e for e in elog if isinstance(e, dict) and e.get("slide") and
                  any(str(e.get(k) or "").strip() for k in ("before", "after", "change", "diff", "summary", "what"))]
    valid_with_reason = [e for e in valid_edit if str(e.get("reason") or "").strip()]
    min_e = int(er.get("min_edit_log_entries", 2))
    checks.append(check("edit_diff", "逐页 diff（slide + before/after/change + reason）",
                        f">={min_e} 条有效", f"{len(valid_edit)} 条有效（含原因 {len(valid_with_reason)} 条）",
                        len(valid_edit) >= min_e and len(valid_with_reason) >= min(min_e, len(valid_edit)),
                        f"actions={sorted({e.get('action') for e in elog if isinstance(e, dict)})}", True))

    esum = load_json(os.path.join(work, "edit_summary.json"), {}) or {}
    inv = esum.get("invariants") or {}
    lost = inv.get("decimal_or_percent_lost") or []
    refs_lost = inv.get("refs_lost") or []
    checks.append(check("edit_invariants", "编辑不丢关键数值/图表引用（v1→v2）", "0 丢失",
                        f"lost_numbers={lost}, refs_lost={refs_lost}",
                        not lost and not refs_lost, f"slides {esum.get('slides_before')}→{esum.get('slides_after')}", True))

    real_pics, bound = 0, 0
    min_bytes = int(er.get("min_chart_bytes", 1024))
    for i, s in enumerate(slides_spec, 1):
        deck_sl = slides[i - 1] if i - 1 < len(slides) else {}
        pics_sl = deck_sl.get("pictures", [])
        for p in pics_sl:
            media = p.get("media")
            size = deck.get("media", {}).get(media, 0) if media else 0
            if media and size >= min_bytes:
                real_pics += 1
                fig_refs = [f.get("ref") for f in (s.get("figures") or []) if f.get("ref")]
                ev_txt = str(s.get("evidence") or "")
                if (fig_refs and any(r in ev_txt or r in " ".join(s.get("bullets") or []) for r in fig_refs)) \
                        or (not fig_refs and ev_txt.strip()):
                    bound += 1
    n_fig_files = sum(1 for f in (fmap.get("figures") or []) if f.get("file"))
    min_charts = int(er.get("min_real_charts", 3))
    expected_charts = min(min_charts, n_fig_files) if n_fig_files > 0 else 0
    chart_ok = (expected_charts == 0 and real_pics == 0 and bound == 0) or \
               (expected_charts > 0 and real_pics >= expected_charts and bound == real_pics)
    if expected_charts == 0 and real_pics > 0:
        chart_ok = bound == real_pics  # 无外抽图文件但既有 deck 自带图：仍要求图源绑定
    checks.append(check("chart_binding", "图表真实嵌入并绑定论文图源（非占位图）",
                        f">={expected_charts} 张且绑定图源", f"real={real_pics} bound={bound} expected={expected_charts}",
                        chart_ok,
                        f"media files={len(deck.get('media', {}))}, fig_files={n_fig_files}", True))

    # ---- 页级审计（支撑"页级金标准/逐页复核"）----
    per_slide = []
    for i, s in enumerate(slides_spec):
        ds = slides[i] if i < len(slides) else {}
        nt = (ds.get("notes") or "").strip()
        sim = round(pl.jaccard_text(" ".join(ds.get("texts", [])), nt), 3) if nt else 1.0
        szs = [x for sh in (ds.get("shapes") or []) for x in (sh.get("sizes") or []) if x]
        per_slide.append({
            "slide": s.get("slide", i + 1),
            "title": s.get("title", ""),
            "role_code": s.get("role", ""),
            "claim": s.get("claim", ""),
            "evidence": s.get("evidence", ""),
            "checks": {
                "title_placeholder": bool(ds.get("placeholder_title")),
                "min_font_pt": min(szs) if szs else None,
                "no_overflow": not bool(ds.get("out_of_bounds")),
                "notes_ok": len(nt) >= 8,
                "notes_similarity": sim,
                "pictures": len(ds.get("pictures") or []),
                "evidence_refs": sorted(pl.refs_in(str(s.get("evidence") or ""))),
            },
        })

    # ---- 小结 ----
    total = len(checks)
    passed = sum(1 for c in checks if c["pass"])
    crit_fail = [c["id"] for c in checks if c["critical"] and not c["pass"]]
    out = {
        "deck": os.path.abspath(a.deck).replace("\\", "/"),
        "deck_sha256": hashlib.sha256(open(a.deck, "rb").read()).hexdigest() if os.path.isfile(a.deck) else "",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "checks": checks,
        "per_slide": per_slide,
        "passed": passed, "total": total,
        "critical_failed": crit_fail,
        "all_pass": passed == total,
        "critical_all_pass": not crit_fail,
        "summary": f"{passed}/{total} passed; critical_failed={crit_fail}",
    }
    op = a.out or os.path.join(work, "verification.json")
    json.dump(out, open(op, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[check_deck] {passed}/{total} passed, critical_failed={crit_fail}")
    for c in checks:
        if not c["pass"]:
            print(f"   FAIL {c['id']}: {c['detail']}")
    if crit_fail:
        sys.exit(3)


if __name__ == "__main__":
    main()
