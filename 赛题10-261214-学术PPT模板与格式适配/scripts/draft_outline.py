# -*- coding: utf-8 -*-
"""Step 2：从抽取的论文结构起草页级大纲 work/outline.json（可被 Agent 改写后再构建）。

产出 outline.json 包含：
  meta（case_id/title/subtitle/footer/language/limits）
  slides[]：role / title / claim / bullets / figure（素材文件名，可为 null）/ evidence（locator+quote）/ notes
证据全部来自 extract_paper.py 产出的章节页号、图题注页号与原文句子（不编造数值）。

用法:
    python scripts/draft_outline.py --structure work/01_inputs.json.sections.json \
        --figures-dir input/figures --constraints work/constraints.json \
        --config work/plan_config.json --out work/outline.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

NUM_RE = re.compile(r"\d+(?:\.\d+)?")
FIG_REF_RE = re.compile(r"(?:Figure|Fig\.?)\s*(\d+)", re.I)
TAB_REF_RE = re.compile(r"Table\s*(\d+)", re.I)


def clean_text(s: str) -> str:
    s = s.replace("Å", "Å").replace("\u2212", "−")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"\(\s+", "(", s)
    s = re.sub(r"\s+\)", ")", s)
    s = re.sub(r"\s+([,.;:%])", r"\1", s)
    s = re.sub(r"(?<=[A-Za-z0-9)\]])\s*/\s*(?=[A-Za-z0-9(])", "/", s)
    s = re.sub(r"(?<=[A-Za-z0-9])\s+-(?=[A-Z0-9])", "-", s)
    s = re.sub(r"(?<=[A-Za-z0-9])\s+([µμ]mol|mmol|nm|eV|ns|wt%)", r" \1", s)
    return s


def split_sentences(text: str) -> list:
    t = re.sub(r"\s+", " ", text or "").strip()
    if not t:
        return []
    t = t.replace("e.g.", "eg").replace("i.e.", "ie").replace("et al.", "et al")
    t = re.sub(r"(Fig(?:ure)?\.)\s+(\d)", r"\1\2", t)
    parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9(\u4e00-\u9fff])", t)
    out = []
    for p in parts:
        p = clean_text(p)
        if 25 <= len(p) <= 320 and p.count(" ") >= 3:
            out.append(p)
    return out


def is_caption_noise(s: str) -> bool:
    return bool(re.match(r"^(Figure|Fig\.?|Table)\s*\d+\s*[:.]", s)) or \
        bool(re.search(r"\b(μm|µmol)\s*g.*\bTiO2\s+\d", s))


def has_number(s: str) -> bool:
    return bool(re.search(r"\d+(?:\.\d+)?\s*(%|wt%|eV|ns|Å|ppm|nm|μmol|µmol|mmol|m/z|K|h\b|min|°)", s)) or \
        bool(re.search(r"\d+\.\d+", s))


def score_sentence(s: str) -> float:
    if is_caption_noise(s):
        return -99
    sc = 0.0
    sc += 1.5 * min(4, len(NUM_RE.findall(s)))
    for kw in ("yield", "selectivity", "band gap", "coordination", "lifetime", "barrier",
               "retain", "quantum", "adsorption", "loading", "eV", "wt%", "ns", "Å",
               "ppm", "μmol", "µmol", "mmol", "fold", "selectivity", "shift", "mechanism"):
        if kw.lower() in s.lower():
            sc += 0.6
    if 50 <= len(s) <= 190:
        sc += 1.0
    if len(s) > 230:
        sc -= 1.2
    if s.endswith(":"):
        sc -= 1.0
    return sc


def pick_sentences(sentences: list, k: int, must: str | None = None, exclude: set | None = None) -> list:
    exclude = exclude or set()
    cands = [s for s in sentences if s not in exclude and not is_caption_noise(s)]
    if must:
        low = must.lower()
        hit = [s for s in cands if low in s.lower()]
        rest = sorted([s for s in cands if s not in hit], key=score_sentence, reverse=True)
        picked = hit[:k - 1] + rest
    else:
        picked = sorted(cands, key=score_sentence, reverse=True)
    out = []
    for s in picked:
        if len(out) >= k:
            break
        if s in out:
            continue
        out.append(s)
    return out


def short_title(cap: str, max_len: int = 62) -> str:
    cap = clean_text(cap)
    cap = re.split(r"(?<=[a-z])\.\s", cap)[0]
    if len(cap) > max_len:
        cap = (cap[:max_len].rsplit(" ", 1)[0] if " " in cap[:max_len] else cap[:max_len]) + "…"
    return cap


FIG_LABELS = (
    (("schematic", "illustration", "not to scale", "synthesis route"), "合成路线与原子构型示意"),
    (("atomic dispersion", "exafs", "xps", "coordination"), "单原子分散表征"),
    (("optical", "uv-vis", "absorption", "band gap", "carrier", "lifetime"), "光学吸收与载流子动力学"),
    (("performance", "yield", "selectivity", "activity", "production rate"), "光催化还原性能"),
    (("pathway", "mechanism", "free energy", "barrier", "intermediate", "dft"), "反应路径与机理"),
    (("stability", "cycling", "isotope", "labelling", "durability"), "稳定性与同位素标记"),
)


def concise_figure_title(ref: str, cap: str, is_schematic: bool = False,
                         lang: str = "zh-CN", max_len: int = 44) -> str:
    """图表页标题：短标签（中文场景按题注语义取标签）+ 图号，保证标题框单行可读。

    以题注首句（到第一个句号/子图标记前）为主判据，按关键词命中数打分取最高组；
    首句无命中时再看整条题注，避免“稳定性图注里提到 yield”被误分到性能组。
    """
    full = clean_text(cap or "")
    head = re.split(r"(?<=[a-z])\.\s|\(a\)", full)[0]
    is_zh = str(lang).lower().startswith("zh")
    labels = FIG_LABELS if is_zh else FIG_LABELS_EN
    best, best_score = None, 0
    for kws, label in labels:
        score = sum(2 for k in kws if k in head.lower()) + \
            sum(1 for k in kws if k in full.lower())
        if score > best_score:
            best, best_score = label, score
    if best:
        if is_schematic and is_zh and "示意" not in best:
            best += "示意"
        return f"{ref} {best}"
    t = short_title(cap, max_len)
    return f"{ref} {t}"


def match_figure_file(caption: str, files: list, num: int | None = None) -> str | None:
    """按题注语义匹配素材文件名：文件命名与论文图号未必同序，按内容关键词打分。"""
    groups = {
        "schematic": ("schematic", "illustration", "synthesis", "workflow", "diagram", "示意图", "合成"),
        "structure": ("structure", "exafs", "xps", "coordination", "xrd", "tem", "sem", "raman",
                      "atomic dispersion", "ftir", "nmr", "结构", "表征"),
        "optical": ("optical", "uv-vis", "absorption", "band gap", "lifetime", "photocurrent",
                    "photoluminescence", "pl ", "光学", "吸收"),
        "performance": ("performance", "yield", "selectivity", "activity", "conversion", "rate",
                        "性能", "选择性", "产率"),
        "mechanism": ("mechanism", "pathway", "drifs", "dft", "barrier", "intermediate", "free energy",
                      "profil", "机理", "路径", "能垒"),
        "stability": ("stability", "cycling", "cycles", "isotope", "labelling", "durab",
                      "稳定", "循环", "同位素"),
        "summary": ("summary", "overview", "toc", "conclusion", "总结"),
    }
    cap_low = caption.lower()
    cap_tags = {g for g, kws in groups.items() if any(k in cap_low for k in kws)}
    best, best_s = None, 0
    for f in files:
        stem = os.path.splitext(os.path.basename(f))[0].lower()
        s = 0.0
        for g in cap_tags:
            if g in stem or any(k.strip() in stem for k in groups[g]):
                s += 3.0
        for tok in re.findall(r"[a-z]{4,}", cap_low):
            if tok in stem:
                s += 0.5
        if s > best_s:
            best, best_s = f, s
    if best is not None and best_s > 0:
        return best
    # 语义未命中：按题注图号匹配常见命名（fig3.png / figure_3.png / Fig-03.jpg）
    if num is not None:
        for f in files:
            stem = os.path.splitext(os.path.basename(f))[0].lower()
            if re.search(rf"(?:fig(?:ure)?)[_\- ]?0*{num}(?!\d)", stem):
                return f
        if 0 <= num - 1 < len(files):
            return files[num - 1]
    return None


def parse_table_rows(sec_pages: list, table: dict) -> list:
    """从原文表格区域抓取含 ≥3 个数值的数据行（保持原值，不重算）。"""
    rows = []
    for p in sec_pages:
        if (sec_pages.index(p) + 1) != table.get("page"):
            continue
        lines = p.splitlines()
        for i, ln in enumerate(lines):
            if re.search(rf"^\s*Table\s*{table['num']}\s*[:.]", ln) or \
                    re.search(rf"Table\s*{table['num']}\s*[:.]", ln):
                for nxt in lines[i + 1:i + 18]:
                    t = clean_text(nxt)
                    if not t:
                        continue
                    if re.match(r"^Table\s*\d", t):
                        break
                    if re.match(r"^(Sample|Catalyst)\b", t):
                        continue
                    if len(NUM_RE.findall(t)) >= 3 and len(t) < 160:
                        rows.append(t)
                    if len(rows) >= 4:
                        return rows
    return rows


def bullet_fit(s: str, max_len: int = 170) -> str:
    s = clean_text(s)
    if len(s) <= max_len:
        return s
    cut = s[:max_len]
    if ". " in cut:
        cut = cut[:cut.rfind(". ") + 1]
    else:
        cut = cut.rsplit(" ", 1)[0] + "…"
    return cut


NOTES = {
    "封面": "开场先把题目和整场节奏交代清楚，提醒大家这是跨方向的组会分享；用一句话点出这项工作最想回答的疑问，具体证据留到后面逐页展开，不在开头停留太久。",
    "背景与问题": "先用实际应用里的痛点把听众带进来，把现象和瓶颈连成一条因果链；最后抛出的核心疑问要刻意留白，让下一页的路线自然接上。",
    "方法": "这一页只讲清技术路线和关键处理条件，细节等提问时再补；重点说明每一步为什么必要，并提示对应参数汇总表的位置，避免把步骤念成流水账。",
    "结果-图表": "先带着大家看图形走势或谱峰位置，再回到它支撑的那句判断；提醒听众这张证据回应的是前面留下的哪个疑问，口头补一句单位与测试条件即可。",
    "结果-参数表": "把表格当成对照证据来读，只挑变化最明显的两列做对比；强调数值来自原文表格，没有重新拟合，若被追问细节可翻回原表核对。",
    "结果-要点": "把这一页的发现归成两三条要点，每条口头补一句证据位置；不要逐字念屏幕，留出半拍让听众跟上逻辑。",
    "局限": "主动把适用边界摆出来，比被追问更可信；逐项说明这些限制会影响哪些外推判断，哪些还需要后续验证，语气坦诚但不必自我否定。",
    "结论": "用三句话收束全篇：先给最重要的量化结论，再给一句话解释，最后指出下一步方向；留出提问时间，不要逐条念屏幕上的文字。",
}

FIG_LABELS_EN = (
    (("schematic", "illustration", "not to scale", "synthesis route"), "Synthesis Route and Atomic Model"),
    (("atomic dispersion", "exafs", "xps", "coordination"), "Single-Atom Dispersion"),
    (("optical", "uv-vis", "absorption", "band gap", "carrier", "lifetime"), "Optical Absorption and Carrier Dynamics"),
    (("performance", "yield", "selectivity", "activity", "production rate"), "Photocatalytic Performance"),
    (("pathway", "mechanism", "free energy", "barrier", "intermediate", "dft"), "Reaction Pathway and Mechanism"),
    (("stability", "cycling", "isotope", "labelling", "durability"), "Stability and Isotope Labelling"),
)

NOTES_EN = {
    "封面": "Open with the title and the overall arc of the talk in one sentence, and flag that the audience is interdisciplinary; pose the central question but do not unpack the evidence yet.",
    "背景与问题": "Start from the practical pain point, connect the phenomenon to the bottleneck as a causal chain, and leave the key question open so the next slide can pick it up naturally.",
    "方法": "Spend this slide only on the technical route and the critical conditions; explain why each step is needed and point the audience to the parameter table instead of reading procedures aloud.",
    "结果-图表": "Walk the audience through the trend or peak position first, then return to the single claim it supports; remind them which earlier question this evidence answers and add units or test conditions verbally.",
    "结果-参数表": "Treat the table as comparative evidence: pick the two columns with the clearest contrast, stress that the numbers are copied from the paper rather than refitted, and be ready to point back to the original table.",
    "结果-要点": "Group the findings into two or three takeaway points, give each point its evidence location orally, and avoid reading the slide text verbatim.",
    "局限": "State the boundaries proactively; explain which extrapolations each limitation affects and what still needs verification, in an honest but confident tone.",
    "结论": "Close in three sentences: the most important quantitative result, one sentence explaining it, and the next step; then leave time for questions.",
}

LANG_PACK = {
    "zh": {
        "cover_tag": "组会汇报", "sep": "；", "join": ("（", "）"), "colon": "：",
        "roles": {"cover": "封面", "bg": "背景与问题", "method": "方法", "fig": "结果-图表",
                  "table": "结果-参数表", "find": "结果-要点", "limits": "局限", "concl": "结论"},
        "titles": {"bg": "研究背景与科学问题", "method": "材料制备与表征方法",
                   "table": "关键参数汇总", "find": "主要发现（原文摘录）",
                   "limits": "局限与不确定性", "concl": "结论与展望"},
        "q_prefix": "研究问题：", "method_prefix": "方法路线：", "method_fallback": "见原文方法节",
        "table_claim": "表格关键参数与对照样品对比（原始数值照录）",
        "table_fallback": "表格摘录",
        "limits_claim": "研究边界需如实说明",
        "limits_fallback": ["原文未单列局限章节；跨样本外推与长期稳定性仍需核实"],
        "concl_claim": "结论与展望",
        "schematic_note": "示意图：仅说明合成路线与原子构型，不作为实验测量数据解读",
        "notes": NOTES,
    },
    "en": {
        "cover_tag": "Group Meeting", "sep": "; ", "join": (" (", ")"), "colon": ": ",
        "roles": {"cover": "Cover", "bg": "Background", "method": "Methods", "fig": "Result-Figure",
                  "table": "Result-Table", "find": "Result-Findings", "limits": "Limitations", "concl": "Conclusion"},
        "titles": {"bg": "Research Background and Question", "method": "Materials and Methods",
                   "table": "Key Parameters", "find": "Main Findings (Excerpts)",
                   "limits": "Limitations and Uncertainty", "concl": "Conclusions and Outlook"},
        "q_prefix": "Research question: ", "method_prefix": "Method route: ",
        "method_fallback": "see Methods section",
        "table_claim": "Key parameters compared across samples (values copied from the paper)",
        "table_fallback": "table excerpt",
        "limits_claim": "Scope boundaries stated explicitly",
        "limits_fallback": ["The paper has no dedicated limitations section; extrapolation and long-term stability still need verification."],
        "concl_claim": "Conclusions and Outlook",
        "schematic_note": "Schematic only: illustrates the synthesis route and atomic model; not an experimental measurement.",
        "notes": NOTES_EN,
    },
}


def lang_pack(lang: str) -> dict:
    return LANG_PACK["en"] if str(lang or "").lower().startswith("en") else LANG_PACK["zh"]


def build_outline(struct: dict, figures_dir: str, constraints: dict) -> dict:
    sections = struct.get("sections", [])
    pages = struct.get("pages", [])
    title = clean_text(struct.get("title") or "Academic Report")
    authors = clean_text(struct.get("authors") or "")
    lang = constraints.get("language", "zh-CN")
    slide_limit = int(constraints.get("slide_limit") or 14)
    P = lang_pack(lang)
    R, T = P["roles"], P["titles"]

    def find_sec(*kws):
        for s in sections:
            t = (s.get("title") or "").lower()
            if any(k in t for k in kws):
                return s
        return {"id": "", "title": "", "page": 1, "text": ""}

    abstract = next((s for s in sections if s.get("id") == "Abstract" or
                     s.get("title", "").lower() == "abstract"), None)
    intro = find_sec("introduction", "background", "引言", "背景")
    methods = find_sec("materials and methods", "methods", "method", "experimental", "方法")
    results = [s for s in sections if "result" in (s.get("title") or "").lower() or
               re.match(r"^3(\.\d+)?$", str(s.get("id", "")))]
    limitations = find_sec("limitation", "局限", "不足")
    conclusion = find_sec("conclusion", "summary", "结论", "总结")
    if not abstract and intro.get("text"):
        first = intro["text"].split("\n\n")[0]
        abstract = {"id": "Abstract", "title": "Abstract", "page": intro.get("page", 1), "text": first}
    abs_text = (abstract or {}).get("text", "")
    abs_sents = split_sentences(abs_text)

    def page_with(snippet: str, fallback: int = 1) -> int:
        s = clean_text(snippet)[:50].lower()
        for i, p in enumerate(pages, 1):
            if s and s in clean_text(p).lower():
                return i
        return fallback

    def sec_page(sec, snippet=""):
        if snippet:
            pg = page_with(snippet, 0)
            if pg:
                return pg
        return sec.get("page") or 1

    def locator(sec, snippet="", ref=""):
        bits = []
        if ref:
            bits.append(ref)
        if sec.get("id") and sec.get("title"):
            bits.append(f"Section {sec['id']} {sec['title']}")
        bits.append(f"p.{sec_page(sec, snippet)}")
        if snippet:
            bits.append(f"quote: \"{clean_text(snippet)[:90]}\"")
        return ", ".join(bits)

    slides = []

    # 1) 封面
    subtitle = " · ".join(x for x in [authors, clean_text(struct.get("affiliation", "")) or
                                      ("Lihua University" if pages and "Lihua" in pages[0] else ""),
                                      P["cover_tag"]] if x)
    slides.append({
        "role": R["cover"], "layout": "cover",
        "title": title,
        "subtitle": subtitle,
        "claim": short_title(title, 90),
        "bullets": [],
        "figure": None,
        "evidence": {"locator": "Title, p.1", "quote": title[:90]},
        "notes": P["notes"]["封面"],
    })

    # 2) 背景与科学问题
    intro_sents = split_sentences(intro.get("text", ""))
    q = next((s for s in intro_sents if "?" in s), None)
    bg = pick_sentences([s for s in intro_sents if s != q], 3)
    bg = [bullet_fit(s) for s in bg][:2]
    if q:
        bg.append(bullet_fit(P["q_prefix"] + clean_text(q), 230))
    bg = bg[:4]
    claim2 = bullet_fit(clean_text(q) if q else (bg[0] if bg else T["bg"]), 120)
    slides.append({
        "role": R["bg"], "layout": "content",
        "title": T["bg"],
        "claim": claim2,
        "bullets": bg,
        "figure": None,
        "evidence": {"locator": locator(intro, q or (bg[0] if bg else "")), "quote": claim2[:100]},
        "notes": P["notes"]["背景与问题"],
    })

    # 3) 方法（原文无独立方法节时：用引言/摘要末尾的步骤性句子兜底，并保留定位）
    if not (methods.get("text") or "").strip():
        _src = split_sentences(intro.get("text", "")) or abs_sents
        methods = {"id": methods.get("id") or "", "title": methods.get("title") or "Methods",
                   "page": (intro or abstract or {}).get("page", 1),
                   "text": " ".join(_src[-3:]) if _src else ""}
    method_sents = split_sentences(methods.get("text", ""))
    subsec_sents = []
    for s in sections:
        if methods.get("id") and str(s.get("id", "")).startswith(str(methods["id"]) + "."):
            subsec_sents.extend(split_sentences(s.get("text", "")))
    cand_m = subsec_sents or method_sents
    m_pick = []
    for s in cand_m:
        if sum(1 for x in m_pick if model_overlap(x, s) > 0.55) == 0:
            m_pick.append(s)
        if len(m_pick) >= 5:
            break
    if not m_pick:
        m_pick = pick_sentences(method_sents, 4)
    m_bullets = [bullet_fit(s) for s in m_pick[:5]]
    slides.append({
        "role": R["method"], "layout": "content",
        "title": T["method"],
        "claim": P["method_prefix"] + bullet_fit(m_bullets[0] if m_bullets else P["method_fallback"], 90),
        "bullets": m_bullets,
        "figure": None,
        "evidence": {"locator": locator(methods, m_bullets[0] if m_bullets else ""), "quote": ""},
        "notes": P["notes"]["方法"],
    })

    # 4) 结果页（按论文图题注逐图一页）
    figs = sorted(struct.get("figures", []), key=lambda x: x["num"])
    all_files = sorted(os.listdir(figures_dir)) if figures_dir and os.path.isdir(figures_dir) else []
    img_files = [f for f in all_files if f.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".bmp"))]
    res_sents = []
    for rs in (results or [results]):
        res_sents.extend(split_sentences(rs.get("text", "")))
    res_sents = [s for s in res_sents if not is_caption_noise(s)]
    max_result_slides = max(1, slide_limit - 6)  # 封面+背景+方法+表+局限+结论=6
    fig_slides = []
    used_bullets = set()
    STOP = {"figure", "shows", "results", "result", "using", "under", "with", "from", "that",
            "this", "their", "these", "those", "after", "before", "between", "during", "where"}
    for fg in figs:
        num, ref = fg["num"], fg["ref"]
        cap = clean_text(fg.get("caption", ""))
        is_schematic = bool(re.search(r"schematic|illustration|not to scale|示意图", cap, re.I))
        mention = sorted([s for s in res_sents if re.search(rf"(Figure|Fig\.?)\s*{num}(?![0-9])", s, re.I)],
                         key=score_sentence, reverse=True)
        keys = [w.lower() for w in re.findall(r"[A-Za-z]{5,}", cap) if w.lower() not in STOP]
        related = sorted([s for s in res_sents if any(k in s.lower() for k in keys[:5])
                          and s not in mention], key=score_sentence, reverse=True)
        picked = []
        if not is_schematic:
            for s in mention + related + [cap]:
                s2 = bullet_fit(s, 190)
                if s2 and len(s2) > 25 and s2 not in picked and s2 not in used_bullets:
                    picked.append(s2)
                if len(picked) >= 3:
                    break
        else:
            picked = [bullet_fit(cap, 190), P["schematic_note"]]
        for b in picked:
            used_bullets.add(b)
        # 结果页优先挂到对应 3.x 小节
        sec = results[0] if results else {"id": "3", "title": "Results", "page": fg.get("page", 1), "id": "3"}
        for rs in results:
            if mention and rs.get("id") and rs.get("page") and rs["page"] <= len(pages) and \
                    clean_text(mention[0])[:40] in clean_text(pages[rs["page"] - 1]):
                sec = rs
                break
            if any(k in (rs.get("title") or "").lower() for k in keys[:3]):
                sec = rs
                break
        fpath = match_figure_file(cap, img_files, num)
        title_fig = concise_figure_title(ref, cap, is_schematic, lang)
        loc = f"{ref}, p.{fg.get('page', 1)}"
        if sec.get("id"):
            loc += f", Section {sec['id']} {sec.get('title', '')}"
        loc += f", caption: \"{cap[:80]}\""
        fig_slides.append({
            "role": R["fig"], "layout": "figure",
            "title": title_fig,
            "claim": bullet_fit(picked[0] if picked else cap, 130),
            "bullets": picked[:3] if picked else [bullet_fit(cap)],
            "figure": fpath,
            "figure_ref": ref,
            "figure_type": "schematic" if is_schematic else "data",
            "figure_caption": cap[:200],
            "evidence": {"locator": loc, "section": sec.get("title", ""), "quote": cap[:100]},
            "notes": P["notes"]["结果-图表"],
        })
    if len(fig_slides) > max_result_slides:
        fig_slides = fig_slides[:max_result_slides]
    slides.extend(fig_slides)

    # 5) 表格页（把原文表格中的实测行作为对照）
    tables = sorted(struct.get("tables", []), key=lambda x: x["num"])
    t_bullets = []
    t_refs = []
    for tb in tables:
        rows = parse_table_rows(pages, tb)
        t_refs.append(f"{tb['ref']} (p.{tb.get('page', 1)})")
        if rows:
            body = P["sep"].join(rows[:3])
            t_bullets.append(bullet_fit(f"{tb['ref']}{P['colon']}{body}", 280))
        else:
            t_bullets.append(bullet_fit(f"{tb['ref']}{P['colon']}{short_title(tb.get('caption', ''), 110)}", 190))
    if t_bullets:
        slides.append({
            "role": R["table"], "layout": "content",
            "title": f"{T['table']}{P['join'][0]}{' / '.join(tb['ref'] for tb in tables)}{P['join'][1]}",
            "claim": P["table_claim"],
            "bullets": t_bullets[:4],
            "figure": None,
            "evidence": {"locator": ", ".join(t_refs) or "Table section",
                         "quote": t_bullets[0][:100] if t_bullets else ""},
            "notes": P["notes"]["结果-参数表"],
        })

    # 5b) 无图表素材/结果页过少时的兜底：从结果或摘要抽一页“主要发现”，保持主线完整
    if len(slides) < 6:
        pool = [s for s in (res_sents or abs_sents) if not is_caption_noise(s)]
        picked_find = [bullet_fit(s, 190) for s in pick_sentences(pool, 4)]
        if picked_find:
            sec_find = results[0] if results else (abstract or intro or {})
            slides.append({
                "role": R["find"], "layout": "content",
                "title": T["find"],
                "claim": bullet_fit(picked_find[0], 120),
                "bullets": picked_find[:4],
                "figure": None,
                "evidence": {"locator": locator(sec_find, picked_find[0]),
                             "quote": picked_find[0][:90]},
                "notes": P["notes"]["结果-要点"],
            })

    # 6) 局限
    lim_sents = split_sentences(limitations.get("text", ""))
    lim_bullets = [bullet_fit(s, 200) for s in pick_sentences(lim_sents, 4)]
    slides.append({
        "role": R["limits"], "layout": "content",
        "title": T["limits"],
        "claim": bullet_fit(lim_bullets[0] if lim_bullets else P["limits_claim"], 120),
        "bullets": lim_bullets or list(P["limits_fallback"]),
        "figure": None,
        "evidence": {"locator": locator(limitations, lim_bullets[0] if lim_bullets else ""),
                     "quote": lim_bullets[0][:90] if lim_bullets else ""},
        "notes": P["notes"]["局限"],
    })

    # 7) 结论
    con_sents = split_sentences(conclusion.get("text", ""))
    con_bullets = [bullet_fit(s, 200) for s in pick_sentences(con_sents, 4)]
    if not con_bullets and res_sents:
        con_bullets = [bullet_fit(s, 200) for s in pick_sentences(res_sents, 3)]
    if not con_bullets and abs_sents:
        con_bullets = [bullet_fit(s, 200) for s in abs_sents[-3:]]
    slides.append({
        "role": R["concl"], "layout": "content",
        "title": T["concl"],
        "claim": bullet_fit(con_bullets[0] if con_bullets else P["concl_claim"], 120),
        "bullets": con_bullets,
        "figure": None,
        "evidence": {"locator": locator(conclusion, con_bullets[0] if con_bullets else ""),
                     "quote": con_bullets[0][:90] if con_bullets else ""},
        "notes": P["notes"]["结论"],
    })

    # 页数上限：从尾部收敛（保留封面/背景/方法/局限/结论，删中间结果页）
    while len(slides) > slide_limit:
        idx = next((i for i, s in enumerate(slides) if s["role"] == R["fig"]), None)
        if idx is None:
            break
        slides.pop(idx)
    return {"meta": {"title": title, "subtitle": subtitle, "language": lang,
                     "slide_count": len(slides)},
            "slides": slides}


def model_overlap(a: str, b: str) -> float:
    A = set(re.findall(r"[a-z]{4,}", a.lower()))
    B = set(re.findall(r"[a-z]{4,}", b.lower()))
    return len(A & B) / len(A | B) if A and B else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structure", required=True)
    ap.add_argument("--figures-dir", default="")
    ap.add_argument("--constraints", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    struct = json.load(open(a.structure, encoding="utf-8"))
    cons = {}
    if a.constraints and os.path.isfile(a.constraints):
        cons = json.load(open(a.constraints, encoding="utf-8"))
    outline = build_outline(struct, a.figures_dir, cons)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(outline, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[draft_outline] {len(outline['slides'])} 页: " +
          " | ".join(f"{s['role']}:{s['title'][:28]}" for s in outline["slides"]))


if __name__ == "__main__":
    main()
