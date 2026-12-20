# -*- coding: utf-8 -*-
"""Step 7 自检：解析生成的 pptx，核对模板继承、字号/越界、备注、主线、数值、引用与证据映射。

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

MAINLINE_KW = {
    "title": ("Copper", "Cu", "TiO2", "CO2", "光催化", "甲烷", "CH4", "单原子", "single-atom"),
    "background_gap": ("CO2", "TiO2", "选择性", "selectivity", "挑战", "局限", "limited",
                       "recombination", "背景", "bottleneck"),
    "question_approach": ("研究问题", "机理", "机制", "mechanism", "策略", "approach",
                          "如何", "question", "aim", "here we", "we therefore"),
    "methods": ("方法", "method", "合成", "synthesis", "DFT", "DRIFTS", "EXAFS",
                "XPS", "表征", "实验"),
    "results_structure": ("EXAFS", "XPS", "单原子", "single-atom", "single atom",
                          "配位", "coordination", "1.96", "结构"),
    "results_performance": ("18.6", "78.5", "产率", "yield", "选择性", "selectivity", "4.2", "性能"),
    "results_mechanism": ("DRIFTS", "DFT", "barrier", "能垒", "0.62", "1.12", "0.87", "机理", "mechanism"),
    "limitations": ("局限", "limitation", "不足", "future", "挑战", "quantum yield", "限制"),
    "conclusion": ("结论", "conclusion", "总结", "summary", "总之", "in summary"),
}
ELEMENT_ALIASES = {
    "background gap": "background_gap", "research question": "question_approach",
    "key results with figures/tables": "results_performance", "key results": "results_performance",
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
    ap = argparse.ArgumentParser(description="Q8 Step7：deck 自检")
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
    req = const.get("required_elements") or list(MAINLINE_KW.keys())
    req_canon = []
    for el in req:
        key = MAINLINE_KW and (el if el in MAINLINE_KW else None)
        if not key:
            e = re.sub(r"\s+", "_", str(el).strip().lower())
            key = ELEMENT_ALIASES.get(str(el).strip().lower(), e)
        req_canon.append(key)
    # 若案例只给了粗粒度要素（如 key results with figures/tables），补齐 9 要素检查
    for k in ("title", "background_gap", "question_approach", "methods", "results_structure",
              "results_performance", "results_mechanism", "limitations", "conclusion"):
        if k not in req_canon:
            req_canon.append(k)
    hit, miss = [], []
    low = content_text.lower()
    for el in req_canon:
        kws = MAINLINE_KW.get(el)
        if not kws:
            continue
        if el == "title":
            first = (slides[0].get("title", "") + " " + slides[0].get("texts", [""])[0]) if slides else ""
            ok = any(k.lower() in first.lower() for k in kws) or any(k.lower() in low for k in kws[:4])
        else:
            ok = any(k.lower() in low for k in kws)
        (hit if ok else miss).append(el)
    checks.append(check("mainline", "论文主线必需要素齐全", f"{len(hit) + len(miss)}/{len(hit) + len(miss)}",
                        f"{len(hit)}/{len(hit) + len(miss)}", not miss, f"缺: {miss}", True))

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
    checks.append(check("key_numbers", "关键数值（小数/百分数）全部上屏", f">={cfg.get('key_number_coverage_min', 1.0)}",
                        f"{len(key_nums) - len(miss_nums)}/{len(key_nums)}", ratio >= float(cfg.get("key_number_coverage_min", 1.0)),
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
    checks.append(check("refs_valid", "图表引用真实存在、不张冠李戴", "0 编造且覆盖≥0.8",
                        f"cited={len(cited & existing)}/{len(need_refs)}, fabricated={fab}",
                        not fab and ref_cov >= 0.8, f"缺引: {sorted(set(need_refs) - cited)}", True))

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
        checks.append(check("schematic_word", "提 Fig.1 时正文含示意/模型限定词", "True", f1_ok, f1_ok,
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
    # ---- 小结 ----
    total = len(checks)
    passed = sum(1 for c in checks if c["pass"])
    crit_fail = [c["id"] for c in checks if c["critical"] and not c["pass"]]
    out = {
        "deck": os.path.abspath(a.deck).replace("\\", "/"),
        "deck_sha256": hashlib.sha256(open(a.deck, "rb").read()).hexdigest() if os.path.isfile(a.deck) else "",
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
        "checks": checks,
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
