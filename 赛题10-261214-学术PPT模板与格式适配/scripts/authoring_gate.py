# -*- coding: utf-8 -*-
"""v5 作者稿门：证据 brief -> Agent 主笔 -> 硬校验 -> 规范化 outline。

主路径（平台 Harness 必须遵循）：
    python scripts/run_pipeline.py --phase prepare ...   # 产出 evidence_brief.json + author_template.json
    # Agent 阅读 brief / 论文 / 模板事实，亲笔写 work/authored_deck.json
    python scripts/authoring_gate.py validate --work /app/work
    python scripts/run_pipeline.py --phase finish ...    # 硬门通过才套版、渲染、审计、交付

本模块绝不替 Agent 生成正式答案：author_template.json 只是带占位符的空白骨架，
validate 对超长、伪数字、错图号、缺证据、讲稿复述一律报硬错误并阻止 finish。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import draft_outline as do  # noqa: E402

MEAS_RE = re.compile(
    r"(?<![\w.])\d+(?:[.,]\d+)?\s*(?:%|％|µmol|μmol|umol|mmol|mol|mg|kg|mL|"
    r"\bL\b|nm|µm|μm|mm|cm|eV|keV|mA|h\s*[−-]?1|s\s*[−-]?1|倍|fold|times|°C|K|MPa|Pa|ppm|ppb)",
    re.I,
)
LOCATOR_RE = re.compile(r"(?:Fig\.?|Figure|Table|Tab\.?|Section|Sec\.?|p\.?\s*\d|第\s*\d+\s*页|摘要|Abstract)", re.I)
TOK_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:%|％|µmol|μmol|mmol|mg|eV|ns|Å|h\s*[−-]?1|g\s*[−-]?1)"
    r"|[\u4e00-\u9fff]{2}|[A-Za-z0-9]+")


def _wjson(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    json.dump(obj, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def _rjson(path, default=None):
    if not os.path.isfile(path):
        return default
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _visible_len(s: str) -> float:
    """中文按 1、ASCII 按 0.55 折算，近似占位符宽度。"""
    s = str(s or "")
    return sum(1.0 if ord(c) > 127 else 0.55 for c in s)


def _tokens(s: str) -> set:
    return set(TOK_RE.findall(str(s or "").lower()))


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def detect_language(brief: dict) -> str:
    """语言以 case 约束为准；否则看模板页脚/版式名主语言；再退回论文主体语言。"""
    cons = brief.get("constraints") or {}
    lang = str(cons.get("language") or "").strip()
    if lang:
        return lang
    tpl_text = " ".join([
        str((brief.get("template") or {}).get("footer_text") or ""),
        " ".join(str(l.get("name") or "") for l in (brief.get("template") or {}).get("layouts", [])),
    ])
    if re.search(r"[\u4e00-\u9fff]", tpl_text):
        return "zh-CN"
    paper_text = " ".join(str(s.get("title") or "") for s in (brief.get("paper") or {}).get("sections", []))
    if paper_text and len(re.findall(r"[\u4e00-\u9fff]", paper_text)) > len(re.findall(r"[A-Za-z]", paper_text)):
        return "zh-CN"
    return "en"


def build_brief(work_dir: str, struct_slim: dict, template_facts: dict,
                constraints: dict, figures_dir: str) -> dict:
    """prepare 阶段：把模板事实、论文结构与素材清单整理成给 Agent 主笔的证据 brief。"""
    tw, th = template_facts.get("slide_width") or 12192000, template_facts.get("slide_height") or 6858000
    figures = []
    if figures_dir and os.path.isdir(figures_dir):
        for fn in sorted(os.listdir(figures_dir)):
            if fn.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".svg")):
                figures.append(fn)
    by_name = {f["ref"]: f for f in (struct_slim.get("figures") or []) if isinstance(f, dict)}
    fig_list = []
    for ref, f in sorted(by_name.items(), key=lambda kv: int(re.sub(r"\D", "", kv[0]) or 0)):
        cand = do.match_figure_file(f.get("caption", ""), figures)
        fig_list.append({"ref": ref, "page": f.get("page"), "caption": f.get("caption", ""),
                         "matched_file": cand})
    tables = [{"ref": t.get("ref"), "page": t.get("page"), "caption": t.get("caption", "")}
              for t in (struct_slim.get("tables") or []) if isinstance(t, dict)]
    sections = []
    for s in (struct_slim.get("sections") or []):
        sections.append({"id": s.get("id"), "title": s.get("title"), "page": s.get("page"),
                         "text_head": str(s.get("text") or "")[:900]})
    brief = {
        "case_id": (constraints.get("case_id") or ""),
        "constraints": {
            "language": constraints.get("language", ""),
            "slide_limit": int(constraints.get("slide_limit") or 14),
            "min_body_pt": float(constraints.get("min_body_pt") or 16),
            "min_title_pt": float(constraints.get("min_title_pt") or 26),
            "footer_text": constraints.get("footer_text") or template_facts.get("footer_text", ""),
        },
        "template": {
            "file": os.path.basename(template_facts.get("path") or ""),
            "slide_size_in": [round(tw / 914400, 2), round(th / 914400, 2)],
            "layouts": [{"name": l.get("name"), "part": l.get("part"),
                         "placeholders": [{"type": p.get("type"), "idx": p.get("idx")}
                                          for p in l.get("placeholders", [])]}
                        for l in (template_facts.get("layouts") or [])],
            "theme": template_facts.get("theme", {}),
            "footer_text": template_facts.get("footer_text", ""),
        },
        "paper": {
            "title": struct_slim.get("title", ""),
            "authors": struct_slim.get("authors", ""),
            "page_count": struct_slim.get("page_count", 0),
            "sections": sections,
            "figures": fig_list,
            "tables": tables,
            "key_numbers": (struct_slim.get("numbers") or [])[:30],
        },
        "figures_dir_files": figures,
        "authoring_rules": {
            "input": "work/authored_deck.json（Agent 亲笔主笔；不得把英文长句整段粘进 bullets）",
            "required_fields": ["role", "title", "claim", "bullets", "evidence", "notes"],
            "limits": {"max_slides": int(constraints.get("slide_limit") or 14),
                       "max_title_visible_chars": 36,
                       "max_bullet_visible_chars": 48,
                       "bullets_per_slide": [1, 4],
                       "notes_min_chars": 8,
                       "notes_jaccard_max": 0.62},
            "truth": "数字与单位必须照录原文；数值需命中 work/paper.txt；图表页 figure_ref 与 evidence.locator 图号一致且文件存在",
            "language": "以 constraints.language 为准；未指定时跟随模板主语言（中/英）",
        },
    }
    brief["recommended_language"] = detect_language(brief)
    _wjson(os.path.join(work_dir, "evidence_brief.json"), brief)
    # 空白骨架（明确标注为示例，不是答案）
    skel = {
        "_note": "空白骨架示例（非正式答案）：请 Agent 阅读 evidence_brief.json 与 work/paper.txt 后重写每一页；"
                 "role/title/claim/bullets/evidence/notes 必填，硬错误不清零将拒绝 finish。",
        "case_id": brief["case_id"],
        "language": brief["recommended_language"],
        "slides": [
            {"role": "封面", "layout": "cover", "title": "<论文标题>", "subtitle": "<作者 · 机构 · 汇报场合>",
             "claim": "<一句话概括研究>", "bullets": [],
             "evidence": {"locator": "Title, p.1", "quote": ""},
             "notes": "<开场：研究背景与汇报结构>"},
            {"role": "背景与问题", "layout": "content", "title": "<背景与科学问题>",
             "claim": "<一句话主张>", "bullets": ["<要点1：照录原文关键事实>", "<要点2>"],
             "evidence": {"locator": "Introduction, p.1", "quote": "<原文短句>"},
             "notes": "<讲解逻辑：为什么这个问题重要>"},
            {"role": "方法", "layout": "content", "title": "<方法路线>",
             "claim": "<一句话主张>", "bullets": ["<要点1>", "<要点2>"],
             "evidence": {"locator": "Methods, p.2", "quote": "<原文短句>"},
             "notes": "<讲清步骤与关键参数>"},
        ],
    }
    _wjson(os.path.join(work_dir, "author_template.json"), skel)
    return brief


def _num_in_paper(num_str: str, paper_text: str, known: set) -> bool:
    key = num_str.replace(",", "")
    if key in known:
        return True
    return key in paper_text or key.replace(".", ",") in paper_text


def validate(authored: dict, brief: dict, paper_text: str, figures_dir: str) -> dict:
    """作者稿硬校验：返回 {ok, hard_errors, warnings, checks, stats}。"""
    hard, warn, checks = [], [], []
    cons = (brief or {}).get("constraints") or {}
    rules = (brief or {}).get("authoring_rules") or {}
    lim = rules.get("limits") or {}
    max_slides = int(cons.get("slide_limit") or lim.get("max_slides") or 14)
    max_title = float(lim.get("max_title_visible_chars") or 36)
    max_bullet = float(lim.get("max_bullet_visible_chars") or 48)
    notes_jac = float(lim.get("notes_jaccard_max") or 0.62)
    min_notes = int(lim.get("notes_min_chars") or 8)
    slides = (authored or {}).get("slides")
    if not isinstance(slides, list) or not slides:
        hard.append("AUTHORING_REQUIRED: authored_deck.json 缺失或无 slides，必须由 Agent 主笔")
        return {"ok": False, "code": "AUTHORING_REQUIRED", "hard_errors": hard,
                "warnings": warn, "checks": checks, "stats": {}}

    known = set(str(x) for x in ((brief or {}).get("paper") or {}).get("key_numbers") or [])
    fig_map = {f["ref"]: f for f in ((brief or {}).get("paper") or {}).get("figures") or []}
    fig_files = set((brief or {}).get("figures_dir_files") or [])
    roles = []
    fig_refs_seen = set()
    long_bullets, bad_nums, missing_loc, similar_notes, bad_figs = 0, 0, 0, 0, 0
    total_bullets = 0

    if len(slides) > max_slides:
        hard.append(f"slide_limit_exceeded: {len(slides)} > {max_slides}")
    for i, s in enumerate(slides, 1):
        if not isinstance(s, dict):
            hard.append(f"slide {i}: 非对象结构")
            continue
        role = str(s.get("role") or "")
        title = str(s.get("title") or "")
        claim = str(s.get("claim") or "")
        bullets = s.get("bullets") or []
        notes = str(s.get("notes") or "")
        ev = s.get("evidence") or {}
        loc = ev.get("locator") if isinstance(ev, dict) else str(ev)
        roles.append(role)
        if not title.strip():
            hard.append(f"slide {i}: 标题为空")
        elif _visible_len(title) > (82 if i == 1 and "封面" in role else max_title):
            hard.append(f"slide {i}: 标题过长({_visible_len(title):.0f})，需精简而非依赖截断")
        if "封面" not in role and not claim.strip():
            hard.append(f"slide {i}: 缺少页级主张 claim")
        if not bullets and "封面" not in role and "过渡" not in role and "目录" not in role:
            hard.append(f"slide {i}: 缺少要点 bullets")
        if len(bullets) > int(lim.get("bullets_per_slide", [1, 4])[1]):
            hard.append(f"slide {i}: 要点 {len(bullets)} 条超过上限 4")
        for b in bullets:
            total_bullets += 1
            if _visible_len(b) > max_bullet:
                long_bullets += 1
                hard.append(f"slide {i}: 要点超长({_visible_len(b):.0f}>{max_bullet:.0f}): {str(b)[:40]}")
            for m in MEAS_RE.finditer(str(b)):
                num = re.match(r"\d+(?:[.,]\d+)?", m.group(0))
                if num and not _num_in_paper(num.group(0), paper_text, known):
                    bad_nums += 1
                    hard.append(f"slide {i}: 数值未在原文中找到: {m.group(0)}")
        if not LOCATOR_RE.search(str(loc or "")):
            missing_loc += 1
            hard.append(f"slide {i}: evidence.locator 缺少 Fig./Table/Section/页码定位")
        if len(notes.strip()) < min_notes:
            hard.append(f"slide {i}: 讲稿过短(<{min_notes}字)")
        else:
            slide_text = " ".join([title] + [str(x) for x in bullets])
            sim = _jaccard(notes, slide_text)
            sim_single = max([_jaccard(notes, str(x)) for x in bullets] or [0.0])
            if sim >= notes_jac or sim_single >= 0.50:
                similar_notes += 1
                hard.append(f"slide {i}: 讲稿与页面文字重复度过高(整页{sim:.2f}/单条{sim_single:.2f})，需另起讲解")
        fref = str(s.get("figure_ref") or "")
        fname = str(s.get("figure") or "")
        if fref:
            fig_refs_seen.add(fref)
            if not re.search(re.escape(fref).replace(r"\.", r"\.?\s*"), str(loc or ""), re.I):
                hard.append(f"slide {i}: 图号 {fref} 与 evidence.locator 不一致")
            if fref in fig_map:
                fm = fig_map[fref].get("matched_file")
                if fname and fname != fm:
                    warn.append(f"slide {i}: 素材 {fname} 与题注语义匹配 {fm} 不同")
            if fname:
                cand = fname if os.path.isabs(fname) else os.path.join(figures_dir or "", fname)
                if not os.path.isfile(cand) and fname not in fig_files:
                    bad_figs += 1
                    hard.append(f"slide {i}: 图表文件缺失 {fname}")

    if not any("封面" in r for r in roles):
        hard.append("cover_slide_missing: 缺少封面页")
    if not any("结论" in r or "总结" in r or "Conclusion" in r for r in roles):
        hard.append("conclusion_slide_missing: 缺少结论页")
    if not any("背景" in r or "问题" in r or "Introduction" in r for r in roles):
        hard.append("background_slide_missing: 缺少背景与问题页")
    if fig_map and not fig_refs_seen:
        warn.append("论文含图题注但作者稿未引用任何图号，可能遗漏图表证据")

    checks = [
        {"item": "authored_present", "pass": True, "measured": len(slides)},
        {"item": "slide_limit", "pass": len(slides) <= max_slides, "measured": f"{len(slides)}/{max_slides}"},
        {"item": "core_roles", "pass": not any("missing" in e for e in hard), "measured": "/".join(roles)},
        {"item": "title_length", "pass": not any("标题过长" in e for e in hard), "measured": max_title},
        {"item": "bullet_length", "pass": long_bullets == 0, "measured": f"{total_bullets} bullets, {long_bullets} too long"},
        {"item": "numbers_in_source", "pass": bad_nums == 0, "measured": bad_nums},
        {"item": "evidence_locator", "pass": missing_loc == 0, "measured": missing_loc},
        {"item": "figure_ref_consistency", "pass": bad_figs == 0, "measured": f"{len(fig_refs_seen)} refs, {bad_figs} missing"},
        {"item": "notes_separation", "pass": similar_notes == 0, "measured": similar_notes},
    ]
    return {
        "ok": len(hard) == 0,
        "code": "AUTHORING_VALIDATION_FAILED" if hard else "AUTHORING_VALIDATED",
        "hard_errors": hard,
        "warnings": warn,
        "checks": checks,
        "stats": {"slides": len(slides), "bullets": total_bullets,
                  "figure_refs": sorted(fig_refs_seen), "roles": roles},
    }


def quality_checks(outline: dict, brief: dict, paper_text: str, gate_report: dict | None = None) -> dict:
    """把内容质量审计并入 result.json.verification，弥补"模板全过但内容空洞"。"""
    slides = (outline or {}).get("slides") or []
    cons = (brief or {}).get("constraints") or {}
    checks = []
    evs = [s.get("evidence") or {} for s in slides]
    loc_ok = sum(1 for e in evs if LOCATOR_RE.search(str(e.get("locator") if isinstance(e, dict) else e or "")))
    quote_ok = sum(1 for e in evs if isinstance(e, dict) and str(e.get("quote") or "").strip())
    notes_ok = sum(1 for s in slides if len(str(s.get("notes") or "").strip()) >= 8)
    fig_slides = [s for s in slides if s.get("figure_ref")]
    fig_ok = sum(1 for s in fig_slides if LOCATOR_RE.search(str((s.get("evidence") or {}).get("locator") or "")))
    title_long = sum(1 for s in slides if _visible_len(s.get("title") or "") > 40)
    bullet_long = sum(1 for s in slides for b in (s.get("bullets") or []) if _visible_len(b) > 55)
    items = [
        ("all_pages_have_evidence_locator", f"{loc_ok}/{len(slides)}", loc_ok == len(slides)),
        ("source_quotes_present", f"{quote_ok}/{len(slides)}", quote_ok >= max(1, len(slides) - 2)),
        ("speaker_notes_per_slide", f"{notes_ok}/{len(slides)}", notes_ok == len(slides)),
        ("figure_refs_match_locator", f"{fig_ok}/{len(fig_slides)}", fig_ok == len(fig_slides)),
        ("titles_not_overflow", f"{title_long} long", title_long == 0),
        ("bullets_not_overflow", f"{bullet_long} long", bullet_long == 0),
        ("cover_and_conclusion", f"{len(slides)} slides",
         any("封面" in str(s.get("role") or "") for s in slides)
         and any("结论" in str(s.get("role") or "") or "总结" in str(s.get("role") or "") for s in slides)),
    ]
    if gate_report:
        items.append(("authoring_gate_validated", gate_report.get("code", "n/a"), bool(gate_report.get("ok"))))
    for name, measured, ok in items:
        checks.append({"item": name, "required": True, "measured": measured, "pass": bool(ok)})
    return {"checks": checks, "all_pass": all(c["pass"] for c in checks),
            "language": cons.get("language") or brief.get("recommended_language") or "",
            "method": "authoring_gate.py 内容质量审计（证据定位/原文引用/图号对应/讲稿分离/长度与页型）"}


def to_outline(authored: dict, brief: dict, work_dir: str) -> dict:
    """把合格作者稿规范化为 build_deck 需要的 outline.json（不改写内容语义）。"""
    rules = (brief or {}).get("authoring_rules") or {}
    cons = (brief or {}).get("constraints") or {}
    fig_map = {f["ref"]: f for f in ((brief or {}).get("paper") or {}).get("figures") or []}
    slides = []
    for s in authored.get("slides", []):
        role = str(s.get("role") or "")
        fref = str(s.get("figure_ref") or "")
        layout = str(s.get("layout") or "")
        if not layout:
            layout = "cover" if "封面" in role else ("figure" if fref else "content")
        ftype = s.get("figure_type")
        if not ftype and fref in fig_map:
            cap = str(fig_map[fref].get("caption") or "").lower()
            ftype = "schematic" if any(k in cap for k in ("schematic", "illustration", "示意图")) else "data"
        out = {
            "role": role, "layout": layout, "title": str(s.get("title") or ""),
            "claim": str(s.get("claim") or s.get("title") or ""),
            "bullets": [str(b) for b in (s.get("bullets") or [])],
            "figure": s.get("figure") or (fig_map.get(fref, {}).get("matched_file") if fref else None),
            "figure_ref": fref or None,
            "figure_type": ftype or "data",
            "figure_caption": s.get("figure_caption") or (fig_map.get(fref, {}).get("caption") or ""),
            "evidence": s.get("evidence") or {},
            "notes": str(s.get("notes") or ""),
        }
        if s.get("subtitle") is not None:
            out["subtitle"] = s.get("subtitle")
        slides.append(out)
    outline = {
        "meta": {"title": authored.get("title") or ((brief or {}).get("paper") or {}).get("title", ""),
                 "authors": authored.get("authors") or ((brief or {}).get("paper") or {}).get("authors", ""),
                 "case_id": authored.get("case_id") or brief.get("case_id") or "",
                 "language": authored.get("language") or brief.get("recommended_language") or cons.get("language") or "",
                 "source": "agent_authored", "version": "5.0"},
        "constraints": rules.get("limits") or {},
        "slides": slides,
    }
    _wjson(os.path.join(work_dir, "outline.json"), outline)
    return outline


def main():
    ap = argparse.ArgumentParser(description="v5 作者稿门校验 / 规范化")
    ap.add_argument("action", choices=["validate", "to-outline"])
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--authored", default="")
    a = ap.parse_args()
    work = a.work
    brief = _rjson(os.path.join(work, "evidence_brief.json"), {})
    authored = _rjson(a.authored or os.path.join(work, "authored_deck.json"))
    paper_text = ""
    p = os.path.join(work, "paper.txt")
    if os.path.isfile(p):
        paper_text = open(p, encoding="utf-8", errors="replace").read()
    figures_dir = ""
    cands = [os.path.join(work, "input_paths.json"), os.path.join(work, "constraints.json")]
    ip = _rjson(cands[0], {})
    figures_dir = ip.get("figures_dir", "")
    rep = validate(authored, brief, paper_text, figures_dir)
    _wjson(os.path.join(work, "authored_validation.json"), rep)
    if a.action == "validate":
        print(f"[authoring_gate] {rep['code']} hard_errors={len(rep['hard_errors'])} warnings={len(rep['warnings'])}")
        for e in rep["hard_errors"][:12]:
            print("  ERROR:", e)
        sys.exit(0 if rep["ok"] else 5)
    if not rep["ok"]:
        print(f"[authoring_gate] {rep['code']}: 不得组装 outline", file=sys.stderr)
        sys.exit(5)
    out = to_outline(authored, brief, work)
    print(f"[authoring_gate] outline 已生成，{len(out['slides'])} 页")


if __name__ == "__main__":
    main()
