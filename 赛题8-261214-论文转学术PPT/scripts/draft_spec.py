# -*- coding: utf-8 -*-
"""Step 4 起草 deck_spec.json（确定性草稿，供 Agent 审阅改写）。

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
import evidence_gate as eg  # noqa: E402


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


def build_notes(patterns, role, slide_text):
    roles = patterns.get("roles", {})
    base = (roles.get(role) or roles.get("results_other") or {}).get("notes", "")
    if not base:
        base = "这一页只讲一个结论：先给听众指图或对照，再落到支撑它的关键事实，最后用一句话过渡到下一页。"
    if pptx_lite.jaccard_text(slide_text, base) >= 0.5:
        base = base + " 讲的时候先抛结论再补依据，不要逐字念页面上的句子。"
    return base


def role_for_results(title):
    t = (title or "").lower()
    if any(k in t for k in ("optical", "absorp", "uv-vis", "band gap", "carrier", "charge", "pl ")):
        return "results_optical"
    if any(k in t for k in ("perform", "yield", "selectiv", "activ", "photocatal")):
        return "results_performance"
    if any(k in t for k in ("mechanis", "dft", "drifts", "pathway", "kinetic", "energy")):
        return "results_mechanism"
    if any(k in t for k in ("stabil", "cycle", "isotop", "durab", "recycl")):
        return "results_stability"
    if any(k in t for k in ("structure", "exafs", "xps", "xrd", "coordination", "morpholog", "character")):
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


def _pick_indices(sents, max_n, max_chars, must_values=(), refs_boost=()):
    """按'覆盖关键数值 > 提到图表 > 句中有数字 > 句序靠前'挑句子；返回 (bullets, covered, indices)。"""
    raw = [clean(s) for s in sents]
    keep = [i for i, t in enumerate(raw) if t]
    picked, covered = [], set()

    def tokens(s):
        return num_tokens(s)

    remaining = list(keep)
    # 第一轮：优先覆盖 must_values
    while remaining and len(picked) < max_n:
        best, best_gain = None, 0
        need = set(must_values) - covered
        if need:
            for i in remaining:
                gain = len(tokens(raw[i]) & need)
                if gain > best_gain:
                    best, best_gain = i, gain
            if best is not None:
                picked.append(best)
                covered |= tokens(raw[best])
                remaining.remove(best)
                continue
        # 第二轮：按分数补足
        def score(i):
            t = raw[i]
            sc = 0.0
            if has_key_number(t):
                sc += 2.0
            if pptx_lite.refs_in(t):
                sc += 1.5
            if any(r and r in t for r in refs_boost):
                sc += 0.8
            sc -= 0.08 * i
            return sc
        best = max(remaining, key=score)
        picked.append(best)
        covered |= tokens(raw[best])
        remaining.remove(best)
    bullets = [shorten_keep(raw[i], max_chars, must_values) for i in picked]
    return bullets, covered, picked


def pick_sentences(sents, max_n, max_chars, must_values=(), refs_boost=()):
    bullets, covered, _ = _pick_indices(sents, max_n, max_chars, must_values, refs_boost)
    return bullets, covered


def pick_sentences_ex(records, max_n, max_chars, must_values=(), refs_boost=()):
    """records: [{'text':..., 'page':...}] -> (bullets, covered, picked_records)"""
    recs = [r if isinstance(r, dict) else {"text": str(r), "page": 1} for r in (records or [])]
    texts = [clean(r.get("text")) for r in recs]
    bullets, covered, idxs = _pick_indices(texts, max_n, max_chars, must_values, refs_boost)
    return bullets, covered, [recs[i] for i in idxs]


# ---------------- 逐字引文（quotes）构建 ----------------

def _quote_obj(text, qtype, locator, pages_norm, page_hint=None):
    """把候选文本变成可验证的逐字引文；不能逐字命中就返回 None（不伪造）。"""
    raw = str(text or "").strip()
    if len(clean(raw)) < 8:
        return None
    cand = eg.normalize_quote(raw)
    pg, st = eg.verify_quote(cand, pages_norm)
    if st != "verified":
        parts = [p.strip() for p in re.split(r"\s*[;；]\s*|\s+[—–]\s+", raw) if len(clean(p)) >= 20]
        parts.sort(key=len, reverse=True)
        for pt in parts:
            pg, st = eg.verify_quote(pt, pages_norm)
            if st == "verified":
                cand = eg.normalize_quote(pt)
                break
    if st != "verified":
        return None
    return {"type": qtype, "locator": locator, "quote": cand, "page": pg or page_hint or 1}


def _dedup_quotes(qs):
    out, seen = [], set()
    for q in qs or []:
        if not q:
            continue
        k = q.get("quote")
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(q)
    return out


def _quotes_from_records(recs, pages_norm, prefix=""):
    out = []
    for r in recs or []:
        if not isinstance(r, dict):
            continue
        pg = r.get("page", 1)
        loc = f"{prefix}, p.{pg}" if prefix else f"Section, p.{pg}"
        q = _quote_obj(r.get("text", ""), "quote", loc, pages_norm, pg)
        if q:
            out.append(q)
    return out


def _quote_around_number(val, pages_norm):
    """在归一化论文文本里取数字所在的句子/窗口（本身就是原文子串，必可验证）。"""
    pat = re.compile(r"(?<![\d.])" + re.escape(str(val).rstrip("%")) + r"(?![\d.])")
    for i, p in enumerate(pages_norm or [], 1):
        m = pat.search(p)
        if not m:
            continue
        s, e = m.start(), m.end()
        start = p.rfind(". ", 0, s)
        start = 0 if start < 0 or s - start > 220 else start + 2
        end = p.find(". ", e)
        end = len(p) if end < 0 or end - e > 220 else end + 1
        snip = p[start:end].strip()
        if len(snip) > 320:
            lo = max(0, s - 130)
            hi = min(len(p), e + 130)
            sp = p.find(" ", lo)
            snip = p[(sp + 1) if sp >= 0 else lo:hi].strip()
        return snip, i
    return None, None


def _augment_numeric_quotes(sl, pages_norm):
    """页面上出现但本页 quotes 未覆盖的数字 → 从论文原文补一条逐字引文（不编造）。"""
    vis = " ".join([str(sl.get("title") or ""), str(sl.get("subtitle") or "")] +
                   [str(b) for b in (sl.get("bullets") or [])])
    nums = eg.slide_numbers(vis)
    if not nums:
        return
    sl.setdefault("quotes", [])
    joined = " ".join(eg.normalize_quote(q.get("quote", "")) for q in sl["quotes"])
    for n in [x for x in nums if not eg.num_in_text(x, joined)]:
        snip, pg = _quote_around_number(n, pages_norm)
        if not snip:
            continue
        q = _quote_obj(snip, "quote", f"Section, p.{pg}", pages_norm, pg)
        if q:
            sl["quotes"].append(q)
            joined = " ".join(eg.normalize_quote(x.get("quote", "")) for x in sl["quotes"])
    sl["quotes"] = _dedup_quotes(sl["quotes"])


def _table_row_quotes(values, tblocks, pages_norm):
    out = []
    vals = {str(v).rstrip("%") for v in values}
    for tb in tblocks or []:
        ref, page = tb.get("ref", ""), tb.get("page", 1)
        cap = tb.get("caption", "")
        if cap:
            q = _quote_obj(cap, "table", f"{ref}, p.{page}", pages_norm, page)
            if q:
                out.append(q)
        for row in tb.get("rows") or []:
            cells = {str(c).strip() for c in row}
            if not any(any(v == c or v in re.findall(r"\d+(?:\.\d+)?", c) for c in cells) for v in vals):
                continue
            q = _quote_obj(" ".join(str(c) for c in row), "table", f"{ref}, p.{page}", pages_norm, page)
            if q:
                out.append(q)
    return out


def main():
    ap = argparse.ArgumentParser(description="Q8 Step4：起草 deck_spec.json（含逐字引文 quotes）")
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
    pages_data = load_json(os.path.join(work, "paper_pages.json"), {}) or {}
    pages_norm = [eg.normalize_quote(p) for p in (pages_data.get("pages") or [])]
    const = inp.get("constraints") or {}
    limit = int(const.get("slide_limit") or cfg.get("default_slide_limit", 14))
    max_b = int(cfg.get("max_bullets_per_slide", 4))
    max_c = int(cfg.get("bullet_max_chars", 88))
    glossary = pat.get("title_glossary") or []
    roles = pat.get("roles", {})
    slides = []
    warnings = []

    figs = {f["ref"]: f for f in (ana.get("figures") or [])}
    tabs = {t["ref"]: t for t in (ana.get("tables") or [])}
    tblocks = ana.get("table_blocks") or []
    fig_files = {r["ref"]: r for r in (fmap.get("figures") or []) if r.get("file")}
    leafs = ana.get("leaf_sections") or []
    hp = ana.get("high_priority_numbers") or []
    key_nums = [n for n in hp if ("." in str(n["value"]) or n.get("unit", "").strip() in ("%", "％"))]
    key_values = []
    for n in key_nums:
        if str(n["value"]) not in key_values:
            key_values.append(str(n["value"]))

    def add(role, title, bullets, notes, claim, evidence, figures=None, subtitle=None, layout=None, quotes=None):
        sl = {"slide": len(slides) + 1, "role": role, "title": clean(title),
              "bullets": [b for b in bullets if b], "notes": "", "claim": clean(claim) or clean(title),
              "evidence": evidence, "quotes": _dedup_quotes(quotes or [])}
        if subtitle:
            sl["subtitle"] = clean(subtitle)
        if layout:
            sl["layout"] = layout
        if figures:
            sl["figures"] = figures
        txt = sl["title"] + " " + " ".join(sl["bullets"])
        sl["notes"] = notes or build_notes(pat, role, txt)
        if figures and any(f.get("type") == "schematic" for f in figures):
            if "示意" not in txt and "schematic" not in txt.lower():
                sl["bullets"].append("说明：本页为示意图（not to scale），不是实验数据")
        slides.append(sl)
        return sl

    # ---------- 1 封面 ----------
    title = shorten_title(ana.get("title") or "Academic Presentation", int(cfg.get("max_title_chars", 92)))
    authors = clean(ana.get("authors"))
    affil = clean(ana.get("affiliation"))
    sub_parts = [x for x in (authors, affil) if x]
    duration = const.get("duration_minutes")
    sub_parts.append(f"{duration} 分钟学术汇报" if duration else "学术汇报")
    t_quotes = []
    q = _quote_obj(ana.get("title") or title, "section", "Title, p.1", pages_norm, 1)
    if q:
        t_quotes.append(q)
    for st in re.split(r"(?<=[.!?。！？])\s+", clean(ana.get("abstract") or "")):
        if len(st) >= 30:
            q2 = _quote_obj(st, "section", "Abstract, p.1", pages_norm, 1)
            if q2:
                t_quotes.append(q2)
                break
    add("title", title, [], "", claim=shorten(ana.get("abstract") or title, 70),
        evidence="Title, Abstract, p.1", subtitle=" · ".join(sub_parts),
        layout=cfg.get("layout", {}).get("title", "Title Slide"), quotes=t_quotes)

    # ---------- 2 背景与问题 ----------
    gaps = ana.get("gap_sentences") or []
    rq = ana.get("research_questions") or []
    intro = next((s for s in leafs if s["role"] == "intro"), None)
    intro_recs = [{"text": x["text"], "page": x.get("page", 1)} for x in (intro["sentences"] if intro else [])]
    intro_sents = [x["text"] for x in intro_recs]
    bg_recs = ([{"text": g["text"], "page": g.get("page", 1)} for g in gaps] or intro_recs[:3])
    bg_bullets, _, bg_picked = pick_sentences_ex(bg_recs, max(2, max_b - 2), max_c)
    bg_quotes = _quotes_from_records(bg_picked, pages_norm, "Abstract/Introduction")
    rq_extra_recs = []
    rq_best = None
    for cand in rq:
        if re.search(r"key question|research question|\?|？|研究问题", cand["text"], re.I):
            rq_best = cand
            break
    rq_best = rq_best or (rq[-1] if rq else None)
    rq_text = clean(rq_best["text"]) if rq_best else ""
    if rq_text:
        rq_clean = re.sub(
            r"^(the key question of this study is|our research question is|this study asks)\s*[:：]?\s*",
            "", rq_text, flags=re.I)
        rq_short = shorten(rq_clean, max_c - 5)
        bg_bullets.append("研究问题：" + rq_short)
        rq_extra_recs.append({"text": rq_best["text"], "page": rq_best.get("page", 1)})
        for cand in rq:
            if cand["text"] != rq_best["text"] and ("whether" in cand["text"].lower() or "aim" in cand["text"].lower()):
                b_s = shorten(cand["text"], max_c)
                if len(bg_bullets) < max_b + 1 and not any(b_s[:30] in x for x in bg_bullets):
                    bg_bullets.insert(len(bg_bullets) - 1, b_s)
                    rq_extra_recs.append({"text": cand["text"], "page": cand.get("page", 1)})
                break
    bg_quotes += _quotes_from_records(rq_extra_recs, pages_norm, "Section 1 Introduction")
    bg_bullets = bg_bullets[: max_b + 1]
    add("background", (roles.get("background") or {}).get("default_title", "研究背景与科学问题"),
        bg_bullets, "", "背景瓶颈引出研究问题", "Abstract, p.1; Section 1 Introduction, p.1",
        quotes=bg_quotes)

    # ---------- 3 方法 ----------
    method_secs = [s for s in leafs if s["role"] == "methods"]
    m_bullets, m_recs = [], []
    for s in method_secs[:5]:
        if s.get("sentences"):
            rec = s["sentences"][0]
            m_bullets.append(shorten(rec["text"], max_c))
            m_recs.append(rec)
    m_quotes = _quotes_from_records(m_recs, pages_norm, "Section 2 Materials and Methods")
    if tabs.get("Table 1") and not any("Table 1" in b for b in m_bullets):
        if m_bullets:
            m_bullets[0] = m_bullets[0] + "（Table 1）"
        else:
            m_bullets.append("样品结构与参数汇总见 Table 1")
    if tabs.get("Table 1"):
        td = tabs["Table 1"]
        qt = _quote_obj(td.get("caption", ""), "table", f"Table 1, p.{td.get('page', 1)}", pages_norm, td.get("page"))
        if qt:
            m_quotes.append(qt)
    m_bullets = m_bullets[:max_b]
    method_pages = [s["page"] for s in method_secs] or [1]
    m_sec = next((s for s in (ana.get("sections") or []) if s["role"] == "methods" and s.get("number")), None)
    add("methods", (roles.get("methods") or {}).get("default_title", "材料与方法"), m_bullets, "",
        "合成—表征—性能—理论计算的方法链",
        f"Section {m_sec['number'] if m_sec else 2} Materials and Methods, p.{min(method_pages)}",
        quotes=m_quotes)

    # ---------- 4 示意图（若存在） ----------
    sch = next((f for f in figs.values() if f.get("type") == "schematic"), None)
    if sch and sch["ref"] in fig_files:
        ff = fig_files[sch["ref"]]
        s_bullets, s_quotes = [], []
        intro_pick = next((x for x in intro_recs if "we therefore" in x["text"].lower() or "here we" in x["text"].lower()),
                          intro_recs[-1] if intro_recs else None)
        if intro_pick:
            s_bullets.append(shorten(intro_pick["text"], max_c))
            s_quotes += _quotes_from_records([intro_pick], pages_norm, "Section 1 Introduction")
        cap = clean(sch.get("caption", ""))
        if cap:
            s_bullets.append("图注：" + shorten(cap, max_c - 16))
            qc = _quote_obj(cap, "figure", f"{sch['ref']}, p.{sch.get('page', 1)}", pages_norm, sch.get("page"))
            if qc:
                s_quotes.append(qc)
        add("schematic",
            f"{sch['ref']} {translate_title((roles.get('schematic') or {}).get('default_title', '研究思路与结构设计'), glossary)}",
            s_bullets[:2], "", f"研究设计与合成路线总览（{sch['ref']} 为示意图）",
            f"{sch['ref']}, p.{sch['page']}",
            figures=[{"ref": sch["ref"], "path": ff["file"], "caption": cap, "type": "schematic"}],
            quotes=s_quotes)

    # ---------- 5 结果页 ----------
    res_secs = [s for s in leafs if s["role"] == "results"]
    for sec in res_secs:
        sec_recs = [r for r in (sec.get("sentences") or []) if clean(r.get("text"))]
        if not sec_recs:
            continue
        refs = list(sec.get("refs") or [])
        figs_in = [r for r in refs if r in figs]
        groups = []
        if len(figs_in) >= 2 and len(sec.get("text", "")) > 600:
            # 按提到的图编号分簇；未提及的句子跟随最近的图
            buckets = {f: [] for f in figs_in}
            cur = None
            for rec in sec_recs:
                sent = rec["text"]
                found = [r for r in figs_in if re.search(ref_regex(r), sent, re.I)]
                if found:
                    cur = found[0]
                elif cur is None:
                    cur = figs_in[0]
                buckets[cur].append(rec)
            groups = [(f, buckets[f]) for f in figs_in if buckets[f]]
        if not groups:
            groups = [(figs_in[0] if figs_in else None, sec_recs)]
        title_parts = re.split(r"\s+and\s+", sec["title"])
        for gi, (fig_ref, grecs) in enumerate(groups):
            gsents = [r["text"] for r in grecs]
            if len(groups) > 1 and len(title_parts) == len(groups):
                base_title = title_parts[gi]
            elif len(groups) > 1:
                base_title = f"{sec['title']}（{fig_ref}）"
            else:
                base_title = sec["title"]
            role = role_for_results(base_title)
            tt = translate_title(base_title, glossary)
            title_str = f"{fig_ref}｜{tt}" if fig_ref else tt
            must_vals = key_values
            bullets, cov, picked = pick_sentences_ex(grecs, max_b, max_c, must_values=must_vals,
                                                    refs_boost=[fig_ref or ""])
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
            # 逐字引文：被选中的原句 + 图题注 + 引用到的表题注
            p_quotes = _quotes_from_records(picked, pages_norm, f"Section {sec['number']}")
            if fig_ref and fig_ref in figs:
                fd = figs[fig_ref]
                qf = _quote_obj(fd.get("caption", ""), "figure", f"{fig_ref}, p.{fd.get('page', 1)}", pages_norm, fd.get("page"))
                if qf:
                    p_quotes.append(qf)
            for tref in sorted(local_refs):
                if tref in tabs:
                    td = tabs[tref]
                    qt = _quote_obj(td.get("caption", ""), "table", f"{tref}, p.{td.get('page', 1)}", pages_norm, td.get("page"))
                    if qt:
                        p_quotes.append(qt)
            claim = shorten(bullets[0] if bullets else tt, 70)
            add(role, title_str, bullets, "", claim, ev, figures=pics, quotes=p_quotes)

    # ---------- 6 局限 ----------
    lim_recs = [{"text": x["text"], "page": x.get("page", 1)} for x in (ana.get("limitations") or [])]
    lim_sents = [x["text"] for x in lim_recs]
    lim_sec = next((s for s in (ana.get("sections") or []) if s["role"] == "limitations"), None)
    lim_bullets, _, lim_picked = pick_sentences_ex(lim_recs, max_b + 1, max_c, must_values=key_values)
    if lim_sents:
        add("limitations", (roles.get("limitations") or {}).get("default_title", "局限与不确定性"),
            lim_bullets[: max_b + 1], "", "适用范围与未解决问题",
            f"Section {lim_sec['number'] if lim_sec else 4} Limitations, p.{lim_sec['page'] if lim_sec else 1}",
            quotes=_quotes_from_records(lim_picked, pages_norm, "Section 4 Limitations"))

    # ---------- 7 结论 ----------
    con_recs = [{"text": x["text"], "page": x.get("page", 1)} for x in (ana.get("conclusion") or [])]
    con_sents = [x["text"] for x in con_recs]
    con_sec = next((s for s in (ana.get("sections") or []) if s["role"] == "conclusion"), None)
    con_bullets, _, con_picked = pick_sentences_ex(con_recs, max_b, max_c, must_values=key_values)
    if con_sents:
        add("conclusion", (roles.get("conclusion") or {}).get("default_title", "结论与展望"),
            con_bullets, "", "性能—结构—机理闭环结论",
            f"Section {con_sec['number'] if con_sec else 5} Conclusion, p.{con_sec['page'] if con_sec else 1}",
            quotes=_quotes_from_records(con_picked, pages_norm, "Section 5 Conclusion"))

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
        ds_quotes = []
        for tref in sorted({tf["table_ref"] for g in groups.values() for tf in g}):
            vals = [str(tf["value"]) for g in groups.values() for tf in g if tf["table_ref"] == tref]
            ds_quotes += _table_row_quotes(vals, tblocks, pages_norm)
        add("data_summary", (roles.get("data_summary") or {}).get("default_title", "关键数据备查"),
            m_bullets, "", "关键数值备查（均取自论文正文）",
            f"Abstract / Section 3 Results and Discussion, p.{ctx_pages[0] if ctx_pages else 1}",
            quotes=ds_quotes)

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
                                    add_n = "补充数据：" + "、".join(nums)
                                    if add_n not in cs["bullets"]:
                                        cs["bullets"].append(add_n)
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
                    slides[a]["bullets"] = (slides[a]["bullets"] + slides[b]["bullets"])[: max_b + 1]
                    slides[a]["evidence"] = slides[a]["evidence"] + "; " + slides[b]["evidence"]
                    slides[a]["quotes"] = _dedup_quotes((slides[a].get("quotes") or []) + (slides[b].get("quotes") or []))
                    slides.pop(b)
                    changed = True
        if notes_cut:
            warnings.append(f"页数超出上限 {limit}，已裁剪：{notes_cut}")
        if len(slides) < min_slides and rq_text:
            add("question", (roles.get("question") or {}).get("default_title", "科学问题与研究思路"),
                ["研究问题：" + shorten(rq_text, max_c)], "", "把研究问题单独成页强调",
                "Section 1 Introduction, p.1",
                quotes=_quotes_from_records([{"text": rq_text, "page": rq_best.get("page", 1) if rq_best else 1}],
                                            pages_norm, "Section 1 Introduction"))
        # 重新编号
        for i, s in enumerate(slides, 1):
            s["slide"] = i

    enforce_limit()

    # 页面数字兜底回证：仍未被本页 quotes 覆盖的数字 → 从原文取逐字窗口补引文
    for sl in slides:
        sl.setdefault("quotes", [])
        _augment_numeric_quotes(sl, pages_norm)

    spec = {
        "meta": {
            "case_id": inp.get("case_id", ""),
            "language": const.get("language", "zh-CN"),
            "audience": const.get("audience", ""),
            "duration_minutes": const.get("duration_minutes"),
            "slide_limit": limit,
            "title": ana.get("title", ""),
            "paper": inp.get("paper", ""),
            "template": inp.get("template", ""),
            "draft": "auto-draft-v2（含逐字引文 quotes；Agent 通过 work/narrative.json 改写要点与备注，不改数字/单位/图表编号/定位/quotes）",
            "warnings": warnings + (ana.get("warnings") or []),
        },
        "slides": slides,
    }
    out = a.out or os.path.join(work, "deck_spec.json")
    json.dump(spec, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    n_q = sum(len(s.get("quotes") or []) for s in slides)
    print(f"[draft_spec] wrote {out}: {len(slides)} slides, quotes={n_q} (limit {limit})")
    for s in slides:
        print(f"   {s['slide']:>2} [{s['role']:<19}] {s['title'][:46]:<46} pics={len(s.get('figures', []))} "
              f"bullets={len(s.get('bullets', []))} quotes={len(s.get('quotes', []))}")
    if warnings:
        print("   warnings:", warnings)


if __name__ == "__main__":
    main()
