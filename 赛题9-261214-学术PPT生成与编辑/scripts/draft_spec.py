# -*- coding: utf-8 -*-
"""Step 4 起草 deck_spec.json（v1 初稿，供 Agent 审阅改写 + Step 5 编辑）。

输入：work/01_inputs.json、work/paper_analysis.json、work/figures_map.json
输出：work/deck_spec.json（结构见 assets/evidence_schema.json）

原则：
  · 所有文字都从论文抽取/压缩，不新增事实、不改数值与单位；
  · 每页挂 claim + evidence 定位 + speaker notes（角色化讲解提示，不复述页面）；
  · 关键小数/百分数必须上屏（缺的进"数据备查"页）；
  · 图表引用只用论文真实存在的编号；示意图页明确标注"示意图，非实验数据"；
  · 页数超过约束时按优先级裁剪并记录。

Agent 可以（也应该）在此基础上把要点改写为听众语言、润色备注；但不得改动数字、单位、
图表编号与引用定位。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pptx_lite  # noqa: E402


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def clean(t):
    t = re.sub(r"\s+", " ", t or "").strip()
    return t


def shorten(text, max_chars):
    text = clean(text)
    if len(text) <= max_chars:
        return text
    cuts = [m.end() for m in re.finditer(r"(?<=[;；,，])\s+|(?<=[—–])\s+|\s+(?=(?:and|while|whereas|which)\b)", text)]
    best = 0
    for c in cuts:
        if c <= max_chars and c > best:
            best = c
    if best < max_chars * 0.45:
        c = text.rfind(" ", 0, max_chars)
        if c > 12:
            best = c
    if best <= 0:
        best = max_chars
    # 不要切断数字/单位/引用
    while best < len(text) and re.search(r"[0-9.]$", text[:best]) and re.match(r"[0-9.]", text[best]):
        best += 1
    cut = text[:best].rstrip(" ,;—–-")
    return cut + "…"


def has_key_number(txt):
    for m in re.finditer(r"(?<![\w.])(\d+\.\d+|\d+%)", txt or ""):
        return True
    return False


def ref_regex(ref):
    m = re.match(r"Fig\.\s*(\d+)", ref or "")
    if m:
        return r"Fig(?:ure)?\.?\s*" + m.group(1) + r"(?!\d)"
    m = re.match(r"Table\s*(\d+)", ref or "")
    if m:
        return r"(?:Table|表)\s*" + m.group(1) + r"(?!\d)"
    return re.escape(ref or "__none__")


def num_tokens(text):
    return set(re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])", text or ""))


def translate_title(title, glossary):
    low = clean(title).lower()
    for k, v in glossary:
        if k in low or low in k:
            return v
    # 部分匹配
    for k, v in sorted(glossary, key=lambda x: -len(x[0])):
        words = [w for w in k.split() if len(w) > 3]
        if words and all(w in low for w in words):
            return v
    return clean(title)


def shorten_title(title, max_chars):
    title = clean(title)
    if len(title) <= max_chars:
        return title
    cut = title[:max_chars]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:-")


def pick_lang(const):
    """目标语言：由 constraints.language 决定（zh* → zh，en* → en）。"""
    lang = str((const or {}).get("language") or "zh-CN").strip().lower()
    if lang.startswith("en") or "英文" in lang:
        return "en"
    return "zh"


def T(zh_text, en_text, lang):
    return en_text if lang == "en" else zh_text


def role_text(patterns, role, key, lang, default=""):
    r = (patterns.get("roles") or {}).get(role) or {}
    if lang == "en":
        return r.get(key + "_en") or r.get(key) or default
    return r.get(key) or default


def build_notes(patterns, role, slide_text, lang="zh"):
    roles = patterns.get("roles", {})
    r = roles.get(role) or roles.get("results_other") or {}
    base = (r.get("notes_en") if lang == "en" else r.get("notes")) or r.get("notes") or ""
    if not base:
        base = T("这一页只讲一个结论：先给听众指图或对照，再落到支撑它的关键事实，最后用一句话过渡到下一页。",
                 "One conclusion per page: point to the figure or comparison, land on the key evidence, then lead into the next page.",
                 lang)
    addon = T(" 讲的时候先抛结论再补依据，不要逐字念页面上的句子。",
              " Lead with the conclusion, then the evidence; do not read the slide aloud.", lang)
    if pptx_lite.jaccard_text(slide_text, base) >= float(patterns.get("notes_jaccard_max", 0.5)):
        base = base + addon
    return base


def role_for_results(title):
    t = (title or "").lower()
    if any(k in t for k in ("optical", "absorp", "uv-vis", "uv–vis", "band gap", "carrier", "charge", "photolum",
                            "emission", "fluorescence", "spectro", "reflect", "光学", "光谱", "荧光", "吸收", "发光")):
        return "results_optical"
    if any(k in t for k in ("perform", "yield", "selectiv", "activ", "efficien", "accuracy", "precision", "recall",
                            "f1", "auc", "speedup", "throughput", "capacity", "conductiv", "strength", "thermal",
                            "current", "voltage", "sensitivity", "performance", "性能", "效率", "准确", "产率",
                            "强度", "容量", "导电", "敏感", "活性")):
        return "results_performance"
    if any(k in t for k in ("mechanis", "dft", "drifts", "pathway", "kinetic", "energy barrier", "barrier",
                            "dynamics", "simulat", "comput", "ablation", "attention", "attribution", "interpret",
                            "机理", "机制", "动力学", "模拟", "计算", "归因", "消融")):
        return "results_mechanism"
    if any(k in t for k in ("stabil", "cycle", "durab", "recycl", "robust", "repeatab", "reproduc", "tolerance",
                            "resistance", "long-term", "稳定", "循环", "耐久", "鲁棒", "重复", "耐受")):
        return "results_stability"
    if any(k in t for k in ("structure", "exafs", "xps", "xrd", "coordination", "morpholog", "characteri",
                            "microscop", "spectr", "crystal", "phase", "nanoparticle", "surface", "composition",
                            "结构", "表征", "形貌", "晶相", "谱", "配位", "组分")):
        return "results_structure"
    return "results_other"


def shorten_keep(text, max_chars, keep_vals=()):
    """压缩长句时，保证 keep_vals 里在句中出现的数值一个都不丢。"""
    text = clean(text)
    if len(text) <= max_chars:
        return text
    need = [str(v) for v in keep_vals if pptx_lite.number_present(text, v)]
    base = shorten(text, max_chars)
    if all(pptx_lite.number_present(base, v) for v in need):
        return base
    clauses = re.split(r"\s*[;；]\s*|\s+[—–]\s+|,\s+(?=(?:and|while|corresponding|which|where|whereas)\b)", text)
    chosen = [c.strip(" ,;—–") for c in clauses if any(pptx_lite.number_present(c, v) for v in need)]
    if chosen:
        out = "; ".join(chosen)
        if len(out) <= max_chars + 18:
            return out
        # 仍太长：对包含缺数的分句做局部窗口
        parts = []
        for c in chosen:
            if len(c) <= max_chars - 2:
                parts.append(c)
                continue
            pos = min([m.start() for v in need for m in re.finditer(re.escape(v), c)] or [0])
            start = max(0, pos - max(10, (max_chars - 2) // 3))
            end = min(len(c), start + max_chars - 2)
            if start > 0:
                sp = c.find(" ", start, pos)
                if 0 <= sp < pos - 4:
                    start = sp + 1
            if end < len(c):
                sp = c.rfind(" ", pos + 8, end)
                end = sp if sp > pos + 8 else end
            snip = c[start:end].strip(" ,;")
            parts.append(("…" if start > 0 else "") + snip + ("…" if end < len(c) else ""))
        out = "; ".join(parts)
        if all(pptx_lite.number_present(out, v) for v in need):
            return out
    # 兜底：数值 + 单位原样列出
    return base + "（" + "、".join(need) + "）"


def pick_sentences(sents, max_n, max_chars, must_values=(), refs_boost=()):
    """按'覆盖关键数值 > 提到图表 > 句中有数字 > 句序靠前'挑句子做要点。"""
    sents = [clean(s) for s in sents if clean(s)]
    picked, picked_idx, covered = [], [], set()

    def tokens(s):
        return num_tokens(s)

    remaining = list(range(len(sents)))
    # 第一轮：优先覆盖 must_values
    while remaining and len(picked_idx) < max_n:
        best, best_gain = None, 0
        need = set(must_values) - covered
        if need:
            for i in remaining:
                gain = len(tokens(sents[i]) & need)
                if gain > best_gain:
                    best, best_gain = i, gain
            if best is not None:
                picked_idx.append(best)
                covered |= tokens(sents[best])
                remaining.remove(best)
                continue
        # 第二轮：按分数补足
        def score(i):
            s = sents[i]
            sc = 0.0
            if has_key_number(s):
                sc += 2.0
            if pptx_lite.refs_in(s):
                sc += 1.5
            if any(r and r in s for r in refs_boost):
                sc += 0.8
            sc -= 0.08 * i
            return sc
        best = max(remaining, key=score)
        picked_idx.append(best)
        covered |= tokens(sents[best])
        remaining.remove(best)
    # 保持原文句序，避免页内要点读起来跳序（如 Second 出现在 First 之前）
    picked = [sents[i] for i in sorted(picked_idx)]
    return [shorten_keep(s, max_chars, must_values) for s in picked], covered


def main():
    ap = argparse.ArgumentParser(description="Q9 Step4：起草 deck_spec.json（v1）")
    ap.add_argument("--work", default="work")
    ap.add_argument("--config", default=None)
    ap.add_argument("--patterns", default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    cfg = load_json(a.config or os.path.join(HERE, "..", "assets", "deck_config.json"), {})
    pat = load_json(a.patterns or os.path.join(HERE, "..", "assets", "slide_patterns.json"), {})
    inp = load_json(os.path.join(work, "01_inputs.json"), {})
    ana = load_json(os.path.join(work, "paper_analysis.json"), {})
    fmap = load_json(os.path.join(work, "figures_map.json"), {})
    const = inp.get("constraints") or {}
    limit = int(const.get("slide_limit") or cfg.get("default_slide_limit", 14))
    max_b = int(cfg.get("max_bullets_per_slide", 4))
    max_c = int(cfg.get("bullet_max_chars", 88))
    glossary = pat.get("title_glossary") or []
    roles = pat.get("roles", {})
    lang = pick_lang(const)
    slides = []
    warnings = []

    def tt_title(title):
        # 仅在中文目标语言下查术语表翻译；英文目标保留论文原标题，避免中英混排
        return translate_title(title, glossary) if lang == "zh" else clean(title)

    def role_default_title(role, fallback_zh, fallback_en):
        return role_text(pat, role, "default_title", lang, T(fallback_zh, fallback_en, lang))

    intro_meta = next((s for s in (ana.get("sections") or []) if s.get("role") == "intro"), None)

    def sec_loc(sec, fallback_en="Section", fallback_zh="章节"):
        """按真实章节对象生成定位（不写死章节号/页码）。"""
        if not sec:
            return ""
        title = clean(sec.get("title") or "")
        num = str(sec.get("number") or "").strip()
        head = (T(f"Section {num} {title}", f"Section {num} {title}", lang) if num else title).strip()
        page = sec.get("page")
        if page:
            head += f", p.{page}"
        return head

    intro_ev = "Abstract, p.1"
    if intro_meta:
        iloc = sec_loc(intro_meta)
        if iloc:
            intro_ev += "; " + iloc

    figs = {f["ref"]: f for f in (ana.get("figures") or [])}
    tabs = {t["ref"]: t for t in (ana.get("tables") or [])}
    fig_files = {r["ref"]: r for r in (fmap.get("figures") or []) if r.get("file")}
    leafs = ana.get("leaf_sections") or []
    sentences = ana.get("sentences") or []
    hp = ana.get("high_priority_numbers") or []
    key_nums = [n for n in hp if ("." in str(n["value"]) or n.get("unit", "").strip() in ("%", "％"))]
    key_values = []
    for n in key_nums:
        if str(n["value"]) not in key_values:
            key_values.append(str(n["value"]))

    def add(role, title, bullets, notes, claim, evidence, figures=None, subtitle=None, layout=None):
        sl = {"slide": len(slides) + 1, "role": role, "title": clean(title),
              "bullets": [b for b in bullets if b], "notes": "", "claim": clean(claim) or clean(title),
              "evidence": evidence}
        if subtitle:
            sl["subtitle"] = clean(subtitle)
        if layout:
            sl["layout"] = layout
        if figures:
            sl["figures"] = figures
        txt = sl["title"] + " " + " ".join(sl["bullets"])
        sl["notes"] = notes or build_notes(pat, role, txt, lang)
        if figures and any(f.get("type") == "schematic" for f in figures):
            if "示意" not in txt and "schematic" not in txt.lower():
                sl["bullets"].append(T("说明：本页为示意图（not to scale），不是实验数据",
                                       "Note: this figure is a schematic (not to scale), not experimental data", lang))
        slides.append(sl)

    # ---------- 1 封面 ----------
    title = shorten_title(ana.get("title") or "Academic Presentation", int(cfg.get("max_title_chars", 92)))
    authors = clean(ana.get("authors"))
    affil = clean(ana.get("affiliation"))
    sub_parts = [x for x in (authors, affil) if x]
    duration = const.get("duration_minutes")
    sub_parts.append((f"{duration} 分钟学术汇报" if duration else "学术汇报") if lang == "zh"
                     else (f"{duration}-minute academic talk" if duration else "Academic talk"))
    add("title", title, [], "", claim=shorten(ana.get("abstract") or title, 70),
        evidence="Title, Abstract, p.1", subtitle=" · ".join(sub_parts),
        layout=cfg.get("layout", {}).get("title", "Title Slide"))

    # ---------- 2 背景与问题 ----------
    gaps = ana.get("gap_sentences") or []
    rq = ana.get("research_questions") or []
    intro = next((s for s in leafs if s["role"] == "intro"), None)
    intro_sents = [x["text"] for x in (intro["sentences"] if intro else [])]
    bg_sents = [g["text"] for g in gaps] or intro_sents[:3]
    bg_bullets, _ = pick_sentences(bg_sents, max(2, max_b - 2), max_c)
    rq_best = None
    for cand in rq:
        if re.search(r"key question|research question|\?|？|研究问题", cand["text"], re.I):
            rq_best = cand
            break
    rq_best = rq_best or (rq[-1] if rq else None)
    rq_text = clean(rq_best["text"]) if rq_best else ""
    rq_clean = ""
    if rq_text:
        rq_clean = re.sub(
            r"^(the key question of this study is|our research question is|this study asks|"
            r"the key question is|this work asks)\s*[:：]?\s*",
            "", rq_text, flags=re.I)
        rq_short = shorten(rq_clean, max_c - 5)
        bg_bullets.append(T("研究问题：", "Research question: ", lang) + rq_short)
        for cand in rq:
            if cand["text"] != rq_best["text"] and ("whether" in cand["text"].lower() or "aim" in cand["text"].lower()):
                b_s = shorten(cand["text"], max_c)
                if len(bg_bullets) < max_b + 1 and not any(b_s[:30] in x for x in bg_bullets):
                    bg_bullets.insert(len(bg_bullets) - 1, b_s)
                break
    bg_bullets = bg_bullets[: max_b + 1]
    bg_claim = shorten(rq_clean, 70) if rq_clean else (shorten(bg_bullets[0], 70) if bg_bullets
                                                       else role_default_title("background", "研究背景与科学问题", "Background and Research Question"))
    add("background", role_default_title("background", "研究背景与科学问题", "Background and Research Question"),
        bg_bullets, "", bg_claim, intro_ev)

    # ---------- 3 方法 ----------
    method_secs = [s for s in leafs if s["role"] == "methods"]
    m_bullets, m_cov = [], set()
    for s in method_secs[:5]:
        if s.get("sentences"):
            m_bullets.append(shorten(s["sentences"][0]["text"], max_c))
    if tabs.get("Table 1") and not any("Table 1" in b for b in m_bullets):
        if m_bullets:
            m_bullets[0] = m_bullets[0] + "（Table 1）"
        else:
            m_bullets.append(T("关键参数与条件汇总见 Table 1", "Key parameters and conditions are summarized in Table 1", lang))
    m_bullets = m_bullets[: int(cfg.get("methods_max_bullets_before_edit", max_b + 1))]
    method_pages = [s["page"] for s in method_secs] or [1]
    m_sec = next((s for s in (ana.get("sections") or []) if s["role"] == "methods"), None)
    m_ev = sec_loc(m_sec) or (f"Methods, p.{min(method_pages)}" if lang == "en" else f"方法, p.{min(method_pages)}")
    m_claim = shorten(m_bullets[0], 70) if m_bullets else role_default_title("methods", "方法与实验设计", "Methods and Experimental Design")
    add("methods", role_default_title("methods", "方法与实验设计", "Methods and Experimental Design"), m_bullets, "",
        m_claim, m_ev)

    # ---------- 4 示意图（若存在） ----------
    sch = next((f for f in figs.values() if f.get("type") == "schematic"), None)
    if sch and sch["ref"] in fig_files:
        ff = fig_files[sch["ref"]]
        s_bullets = []
        if intro_sents:
            s_bullets.append(shorten(next((x for x in intro_sents if "we therefore" in x.lower() or "here we" in x.lower()), intro_sents[-1]), max_c))
        cap = clean(sch.get("caption", ""))
        if cap:
            s_bullets.append(T("图注：", "Caption: ", lang) + shorten(cap, max_c - 16))
        sch_default = role_default_title("schematic", "研究思路与方案示意", "Study Design Overview (Schematic)")
        add("schematic",
            f"{sch['ref']} {tt_title(sch_default)}",
            s_bullets[:2], "",
            T(f"研究设计与技术路线总览（{sch['ref']} 为示意图，非实验数据）",
              f"Overview of the study design and workflow ({sch['ref']} is a schematic, not experimental data)", lang),
            f"{sch['ref']}, p.{sch['page']}",
            figures=[{"ref": sch["ref"], "path": ff["file"], "caption": cap, "type": "schematic"}])

    # ---------- 5 结果页 ----------
    res_secs = [s for s in leafs if s["role"] == "results"]
    for sec in res_secs:
        sents = [x["text"] for x in sec.get("sentences", [])]
        if not sents:
            continue
        refs = list(sec.get("refs") or [])
        figs_in = [r for r in refs if r in figs]
        groups = []
        if len(figs_in) >= 2 and len(sec.get("text", "")) > 600:
            # 按提到的图编号分簇；未提及的句子跟随最近的图
            buckets = {f: [] for f in figs_in}
            cur = None
            for sent in sents:
                found = [r for r in figs_in if re.search(ref_regex(r), sent, re.I)]
                if found:
                    cur = found[0]
                elif cur is None:
                    cur = figs_in[0]
                buckets[cur].append(sent)
            groups = [(f, buckets[f]) for f in figs_in if buckets[f]]
        if not groups:
            groups = [(figs_in[0] if figs_in else None, sents)]
        title_parts = re.split(r"\s+and\s+", sec["title"])
        for gi, (fig_ref, gsents) in enumerate(groups):
            if len(groups) > 1 and len(title_parts) == len(groups):
                base_title = title_parts[gi]
            elif len(groups) > 1:
                base_title = f"{sec['title']}（{fig_ref}）"
            else:
                base_title = sec["title"]
            role = role_for_results(base_title)
            tt = tt_title(base_title)
            title_str = f"{fig_ref}｜{tt}" if fig_ref else tt
            must_vals = key_values
            bullets, cov = pick_sentences(gsents, max_b, max_c, must_values=must_vals, refs_boost=[fig_ref or ""])
            # 把本节引用的表编号补进要点，避免漏引
            for tref in refs:
                if tref.startswith("Table") and not any(tref in b for b in bullets):
                    bullets[-1] = bullets[-1] + f"（{tref}）"
            pics = []
            if fig_ref and fig_ref in fig_files and figs.get(fig_ref, {}).get("type") != "schematic":
                pics.append({"ref": fig_ref, "path": fig_files[fig_ref]["file"],
                             "caption": figs[fig_ref].get("caption", ""), "type": "data"})
            # 本页引用：该组句子真实提到的图表 + 本组图
            local_refs = set()
            for sent in gsents:
                for r in refs:
                    if re.search(ref_regex(r), sent, re.I):
                        local_refs.add(r)
            if fig_ref:
                local_refs.add(fig_ref)
            loc_refs = ([fig_ref] if fig_ref else []) + sorted(r for r in local_refs if r != fig_ref)
            ev = ", ".join(loc_refs) + f", Section {sec['number']} {sec['title']}, p.{sec['page']}" if loc_refs else \
                f"Section {sec['number']} {sec['title']}, p.{sec['page']}"
            claim = shorten(bullets[0] if bullets else tt, 70)
            add(role, title_str, bullets, "", claim, ev, figures=pics)

    # ---------- 6 局限 ----------
    lim_sents = [x["text"] for x in (ana.get("limitations") or [])]
    lim_sec = next((s for s in (ana.get("sections") or []) if s["role"] == "limitations"), None)
    if not lim_sents:
        # 论文没有独立 Limitations 章节时，从全文里挑"未来/仍需/边界"类句子（找不到就不建此页，不编造）
        kw_lim = ("future", "further", "remains", "remain", "limited", "limitation", "need to", "should be",
                  "尚未", "未来", "仍需", "有待", "局限", "不足", "进一步")
        lim_sents = [s["text"] for s in sentences if any(k in s["text"].lower() for k in kw_lim)][:4]
    lim_bullets, _ = pick_sentences(lim_sents, max_b + 1, max_c, must_values=key_values)
    if lim_sents:
        lim_ev = sec_loc(lim_sec) or (f"Outlook and limitations, p.{ana.get('page_count', 1)}" if lang == "en"
                                      else f"展望与局限, p.{ana.get('page_count', 1)}")
        lim_claim = shorten(lim_bullets[0], 70) if lim_bullets else role_default_title("limitations", "局限与不确定性", "Limitations and Outlook")
        add("limitations", role_default_title("limitations", "局限与不确定性", "Limitations and Outlook"),
            lim_bullets[: max_b + 1], "", lim_claim, lim_ev)

    # ---------- 7 结论 ----------
    con_sents = [x["text"] for x in (ana.get("conclusion") or [])]
    con_sec = next((s for s in (ana.get("sections") or []) if s["role"] == "conclusion"), None)
    if not con_sents:
        # 无独立 Conclusion 章节时，用摘要末句/高优先级数值所在的结果句兜底（仍取原文句子，不改写）
        abs_sents = [s["text"] for s in sentences if s["role"] == "abstract"]
        cand = [s["text"] for s in sentences if s["role"] == "results" and has_key_number(s["text"])]
        con_sents = ([abs_sents[-1]] if abs_sents else []) + cand[:3]
    con_bullets, _ = pick_sentences(con_sents, max_b, max_c, must_values=key_values)
    if con_bullets:
        con_ev = sec_loc(con_sec) or (f"Abstract; Conclusions, p.{ana.get('page_count', 1)}" if lang == "en"
                                      else f"摘要；结论, p.{ana.get('page_count', 1)}")
        con_claim = shorten(con_bullets[0], 70)
        add("conclusion", role_default_title("conclusion", "结论与展望", "Conclusions and Outlook"),
            con_bullets, "", con_claim, con_ev)

    # ---------- 8 关键数据备查（补缺） ----------
    def deck_text():
        return "\n".join(s["title"] + " " + " ".join(s.get("bullets", [])) + " " +
                         (s.get("subtitle", "") or "") for s in slides)

    missing_vals = [v for v in key_values if not pptx_lite.number_present(deck_text(), v)]
    if missing_vals:
        m_bullets, used_sents = [], set()
        # 先按表格列归并缺数（表 1/表 2 的参数成组出现，成组上屏更可读）
        tfacts = ana.get("table_facts") or []
        groups = {}
        for tf in tfacts:
            if str(tf.get("value")) in missing_vals:
                groups.setdefault((tf["table_ref"], tf["column"], tf.get("unit", "")), []).append(tf)
        for (tref, col, unit), items in groups.items():
            seen_rows, row_parts = set(), []
            for tf in items:
                v = str(tf["value"])
                if v in seen_rows:
                    continue
                seen_rows.add(v)
                row_parts.append(f"{tf['sample'].strip()} {v}")
            if row_parts:
                m_bullets.append(f"{tref} {col}: " + "；".join(row_parts) + (f" ({unit})" if unit else ""))
        covered_by_table = {str(tf["value"]) for g in groups.values() for tf in g}
        # 再按论文原句归并（同一句里的多个缺数合成一条，保留原句上下文）
        for v in missing_vals:
            if v in covered_by_table:
                continue
            rec = next((n for n in key_nums if str(n["value"]) == v), None)
            if not rec:
                continue
            ctx = re.sub(r"\s+", " ", rec.get("context", "")).strip()
            if ctx in used_sents:
                continue
            used_sents.add(ctx)
            snip = shorten_keep(ctx, 96, missing_vals)
            if not pptx_lite.number_present(snip, v):
                snip = f"{v} {rec.get('unit', '')}".strip()
            m_bullets.append(snip)
        if not m_bullets:
            m_bullets = ["、".join(missing_vals)]
        # 合并到不超过 max_b 条
        while len(m_bullets) > max_b and len(m_bullets) >= 2:
            m_bullets[-2] = m_bullets[-2].rstrip("…") + "；" + m_bullets[-1]
            m_bullets.pop()
        ctx_pages = sorted({n.get("page", 1) for n in key_nums if str(n["value"]) in missing_vals})
        res_sec0 = next((s for s in (ana.get("sections") or []) if s.get("role") == "results"), None)
        p0 = ctx_pages[0] if ctx_pages else (res_sec0 or {}).get("page", 1)
        ds_ev = ("Abstract; " + (sec_loc(res_sec0) or f"p.{p0}")) if res_sec0 else f"Abstract; p.{p0}"
        ds_claim = shorten(m_bullets[0], 70) if m_bullets else role_default_title("data_summary", "关键数据备查", "Key Data Reference")
        add("data_summary", role_default_title("data_summary", "关键数据备查", "Key Data Reference"),
            m_bullets, "", ds_claim, ds_ev)

    # ---------- 未被正文页引用的图表：挂到方法/背景页，保证引用覆盖与可回溯（不伪造编号） ----------
    def attach_uncited_refs():
        all_items = [("fig", f) for f in (ana.get("figures") or []) if f.get("ref")] + \
                    [("tab", t) for t in (ana.get("tables") or []) if t.get("ref")]
        if not all_items:
            return
        cited = pptx_lite.refs_in("\n".join(
            str(s.get("title") or "") + " " + " ".join(str(b) for b in (s.get("bullets") or [])) + " " +
            str(s.get("evidence") or "") + " " + " ".join(str(f.get("ref") or "") for f in (s.get("figures") or []))
            for s in slides))
        missing = [(k, r) for k, r in all_items if r["ref"] not in cited]
        if not missing:
            return
        target = next((s for s in slides if s.get("role") == "methods"), None) or \
            next((s for s in slides if s.get("role") == "background"), None) or (slides[0] if slides else None)
        if not target:
            return
        for kind, r in missing:
            ref = r["ref"]
            cap = clean(r.get("caption") or "")
            piece = T("另见 ", "See also ", lang) + ref + \
                (T("（", " (", lang) + shorten(cap, 32) + T("）", ")", lang) if cap else "")
            if len(target.get("bullets") or []) < max_b + 2:
                target.setdefault("bullets", []).append(piece)
            if ref not in str(target.get("evidence") or ""):
                cur_ev = str(target.get("evidence") or "").strip().strip(",")
                target["evidence"] = (cur_ev + f", {ref}").strip(", ")
            if kind == "fig":
                ff = fig_files.get(ref)
                if ff and not target.get("figures") and r.get("type") != "schematic":
                    target["figures"] = [{"ref": ref, "path": ff["file"], "caption": cap, "type": "data"}]
            warnings.append(f"图表 {ref} 未在正文页被引用，已挂到「{target.get('title')}」页并在 evidence 记录定位")

    attach_uncited_refs()

    # ---------- 页数约束 ----------
    def enforce_limit():
        nonlocal slides
        min_slides = int(cfg.get("min_slides", 8))
        changed = True
        notes_cut = []
        while len(slides) > limit and changed:
            changed = False
            for role in ("data_summary", "schematic"):
                for i, s in enumerate(slides):
                    if s.get("role") == role:
                        # 把备查页的关键数值并入结论页，避免丢数字
                        if role == "data_summary":
                            nums = sorted(set(re.findall(r"\d+(?:\.\d+)?%?", " ".join(s.get("bullets", [])))))
                            for cs in slides:
                                if cs.get("role") == "conclusion":
                                    add_n = T("补充数据：", "Additional data: ", lang) + \
                                        ("、" if lang == "zh" else ", ").join(nums)
                                    if add_n not in cs["bullets"]:
                                        cs["bullets"].append(add_n)
                        elif role == "schematic":
                            # 删掉示意图页时，把图号与"示意"限定词挂到方法页，引用链不断
                            for m in slides:
                                if m.get("role") == "methods":
                                    sch = [f.get("ref") for f in (s.get("figures") or []) if f.get("ref")]
                                    for r in sch:
                                        note = T(f"研究思路见 {r}（示意图，非实验数据）",
                                                 f"See {r} for the study design (schematic, not experimental data)", lang)
                                        if note not in m["bullets"]:
                                            m["bullets"].append(note)
                                            if r not in str(m.get("evidence") or ""):
                                                m["evidence"] = str(m.get("evidence") or "") + f", {r}"
                                    break
                        notes_cut.append(role)
                        slides.pop(i)
                        changed = True
                        break
                if changed:
                    break
            if not changed and len(slides) > limit:
                # 合并最后两页结果
                ridx = [i for i, s in enumerate(slides) if str(s.get("role", "")).startswith("results_")]
                if len(ridx) >= 2:
                    a, b = ridx[-2], ridx[-1]
                    sa, sb = slides[a], slides[b]
                    combined = list(sa.get("bullets") or []) + list(sb.get("bullets") or [])
                    kept = combined[: max_b + 1]
                    dropped = combined[max_b + 1:]
                    if dropped:
                        page_txt = " ".join(kept)
                        lost = []
                        for n in pptx_lite.numbers_in(" ".join(dropped)):
                            n = str(n)
                            if ("." in n or n.endswith("%")) and not pptx_lite.number_present(page_txt, n):
                                if n not in lost:
                                    lost.append(n)
                        if lost:
                            kept.append(T("补充数据：", "Additional data: ", lang) +
                                        ("、" if lang == "zh" else ", ").join(lost))
                    # 合并证据时只保留合并页仍能看到的图/表引用；被并页的图表以"另见"保留引用链
                    keep_fig_refs = {f.get("ref") for f in (sa.get("figures") or []) if f.get("ref")}
                    page_txt_all = " ".join(kept) + " " + " ".join(sorted(keep_fig_refs))
                    sb_refs = pptx_lite.refs_in(str(sb.get("evidence") or "") + " " +
                                                 " ".join(f.get("ref", "") for f in (sb.get("figures") or [])))
                    dropped_refs = sorted(r for r in sb_refs if r not in page_txt_all)
                    if dropped_refs:
                        kept.append(T("另见 ", "See also ", lang) + ("、" if lang == "zh" else ", ").join(dropped_refs))
                    sa["bullets"] = kept
                    ev_parts = []
                    for piece in re.split(r"[;,]", str(sa.get("evidence") or "") + ", " + str(sb.get("evidence") or "")):
                        piece = piece.strip()
                        if not piece:
                            continue
                        piece_refs = pptx_lite.refs_in(piece)
                        if piece_refs and any(r not in page_txt_all and r not in dropped_refs for r in piece_refs):
                            continue
                        if piece not in ev_parts:
                            ev_parts.append(piece)
                    sa["evidence"] = ", ".join(ev_parts) or str(sa.get("evidence") or "")
                    slides.pop(b)
                    changed = True
        if notes_cut:
            warnings.append(f"页数超出上限 {limit}，已裁剪：{notes_cut}")
        if len(slides) < min_slides and rq_text:
            add("question", role_default_title("question", "科学问题与研究思路", "Research Question and Approach"),
                [T("研究问题：", "Research question: ", lang) + shorten(rq_clean or rq_text, max_c)], "",
                shorten(rq_clean or rq_text, 70),
                intro_ev)
        # 重新编号
        for i, s in enumerate(slides, 1):
            s["slide"] = i

    enforce_limit()

    spec = {
        "meta": {
            "case_id": inp.get("case_id", ""),
            "language": const.get("language", "zh-CN"),
            "lang": lang,
            "audience": const.get("audience", ""),
            "duration_minutes": const.get("duration_minutes"),
            "slide_limit": limit,
            "title": ana.get("title", ""),
            "paper": inp.get("paper", ""),
            "template": inp.get("template", ""),
            "draft": "auto-draft-v1（v1 初稿；Step 5 通过 edit_deck.py 做压缩/合并/受众改写并记录 version_history 与 diff）",
            "skill_version": cfg.get("skill_version", "q9-academic-deck-edit-v1"),
            "version": "v1",
            "warnings": warnings + (ana.get("warnings") or []),
        },
        "slides": slides,
    }
    out = a.out or os.path.join(work, "deck_spec.json")
    json.dump(spec, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[draft_spec] wrote {out}: {len(slides)} slides (limit {limit})")
    for s in slides:
        print(f"   {s['slide']:>2} [{s['role']:<19}] {s['title'][:52]:<52} pics={len(s.get('figures', []))} bullets={len(s.get('bullets', []))}")
    if warnings:
        print("   warnings:", warnings)


if __name__ == "__main__":
    main()
