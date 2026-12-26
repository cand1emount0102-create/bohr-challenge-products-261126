# -*- coding: utf-8 -*-
"""Q9 v5 content studio (stable v3 authoring path): evidence brief + model-authored deck validation.

This module deliberately does NOT write slide prose.  The deterministic
upstream stages extract evidence; the executing Agent authors the narrative in
``work/authored_deck.json``; this module validates that draft against the
extracted paper and resolves figure paths/captions into a deck_spec.json that
the existing Q9 builders, renderer, checker and contract adapter can reuse.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
SKILL_VERSION = "q9-academic-deck-edit-v5"
AUTHOR_SCHEMA = "q9-authored-deck/v1"


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def norm_space(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def norm_corpus(text):
    t = str(text or "")
    for a, b in {"\u00a0": " ", "\u2011": "-", "\u2010": "-", "\u2212": "-",
                 "\ufb01": "fi", "\ufb02": "fl", "\u2019": "'", "\u2013": "-"}.items():
        t = t.replace(a, b)
    return norm_space(t)


def number_signature(text):
    """Numbers on display slides, including integers with physical meaning.

    Exclude digits glued to an ASCII letter so catalyst labels (Cu1, CO2, C1)
    are not treated as quantitative claims.  A trailing percent sign is
    retained so a percentage cannot be invented from a unitless decimal.
    """
    t = str(text or "").replace("％", "%")
    vals = set()
    for m in re.finditer(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(%?)", t):
        vals.add((m.group(1), bool(m.group(2))))
    return vals


def paper_number_signatures(text):
    t = str(text or "").replace("％", "%")
    vals = set()
    # Use the same boundary as the slide-side extractor.  In particular,
    # instrument labels such as ``AM 1.5G`` contain a real, traceable value
    # even though the G is glued to it; requiring a trailing word boundary
    # here made the validator reject a number that the paper really reports.
    for m in re.finditer(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(%?)", t):
        vals.add((m.group(1), bool(m.group(2))))
    return vals


def quote_supported(quote, corpus_compact):
    q = norm_corpus(quote).lower()
    if len(q) < 26:
        return False
    # Compare without spacing: PDF extraction inserts spaces around charges and
    # around some dashes.  The author still has to quote a complete source span.
    return re.sub(r"\s+", "", q) in corpus_compact


def pick_lang(const):
    raw = str((const or {}).get("language") or "zh-CN")
    return "en" if raw.lower().startswith("en") else "zh"


def _section_index(ana):
    secs = {}
    for s in ana.get("leaf_sections") or []:
        secs[s.get("id")] = s
    for s in ana.get("sections") or []:
        secs[s.get("id")] = s
    return secs


def build_brief(work, cfg):
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    fmap = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    const = inp.get("constraints") or {}
    lang = pick_lang(const)
    zh = lang == "zh"
    secs = _section_index(ana)
    limit = int(const.get("slide_limit") or cfg.get("default_slide_limit", 14))
    dur = const.get("duration_minutes") or cfg.get("default_duration_minutes", 20)
    figs = {x.get("ref"): x for x in (ana.get("figures") or []) if x.get("ref")}
    fmapfigs = {x.get("ref"): x for x in (fmap.get("figures") or []) if x.get("file")}

    # A compact, numbered evidence bank.  Prefer extracted sentences with a
    # real page and section; the author cites these ids in source_quotes.
    bank = []
    for i, s in enumerate(ana.get("sentences") or [], 1):
        if not s.get("text"):
            continue
        sec = secs.get(s.get("section_id"), {})
        bank.append({"id": f"S{i:03d}", "section_id": s.get("section_id") or "",
                     "section": s.get("section_title") or sec.get("title") or "",
                     "page": s.get("page") or sec.get("page") or 1,
                     "text": norm_space(s.get("text"))})

    fig_rows = []
    for ref in sorted(figs, key=lambda x: (int(re.search(r"\d+", str(x)).group()) if re.search(r"\d+", str(x)) else 999, str(x))):
        a = figs.get(ref) or {}
        fm = fmapfigs.get(ref) or {}
        fig_rows.append({
            "ref": ref, "exists_as_file": bool(fm.get("file")),
            "type": a.get("type", "data"), "page": a.get("page"),
            "original_caption": norm_space(a.get("caption") or fm.get("caption") or ""),
            "file": fm.get("file") or "",
        })

    table_rows = []
    for ref in sorted({x.get("table_ref") for x in (ana.get("table_facts") or []) if x.get("table_ref")}):
        rows = [x for x in (ana.get("table_facts") or []) if x.get("table_ref") == ref]
        grouped = {}
        for r in rows:
            grouped.setdefault((r.get("column") or "", r.get("unit") or ""), []).append(
                f"{r.get('sample')}={r.get('value')}")
        t = next((x for x in (ana.get("tables") or []) if x.get("ref") == ref), {})
        table_rows.append({"ref": ref, "page": t.get("page"), "caption": norm_space(t.get("caption") or ""),
                           "columns": [{"column": c, "unit": u, "values": vals} for (c, u), vals in grouped.items()]})

    # Unique numeric facts with context; this is an audit aid, not prose to copy.
    hp_rows, seen = [], set()
    for n in ana.get("high_priority_numbers") or []:
        key = (str(n.get("value")), str(n.get("unit")), str(n.get("context"))[:120])
        if key in seen:
            continue
        seen.add(key)
        hp_rows.append({"value": n.get("value"), "unit": n.get("unit"), "page": n.get("page"),
                        "context": norm_space(n.get("context"))})

    allowed_roles = [r for r in ["title", "background", "question", "methods", "schematic",
                                 "results_structure", "results_optical", "results_performance",
                                 "results_mechanism", "results_stability", "results_other",
                                 "data_summary", "limitations", "conclusion"]]
    brief = {
        "schema": "q9-authoring-brief/v1", "skill_version": SKILL_VERSION,
        "case_id": inp.get("case_id") or "",
        "language": const.get("language") or ("en" if lang == "en" else "zh-CN"),
        "target_language": "English" if not zh else "简体中文（英文专有名词、化学式、单位可保留）",
        "audience": const.get("audience") or "", "duration_minutes": dur, "slide_limit": limit,
        "min_body_pt": cfg.get("min_body_pt", 16), "max_bullets": cfg.get("max_bullets_per_slide", 4),
        "meta": {k: norm_space(ana.get(k)) for k in ("title", "authors", "affiliation", "abstract")},
        "allowed_roles": allowed_roles,
        "evidence": {
            "sections": [{"id": s.get("id"), "number": s.get("number"), "title": s.get("title"),
                           "role": s.get("role"), "page": s.get("page")} for s in (ana.get("sections") or [])],
            "sentence_bank": bank,
            "figures": fig_rows, "tables": table_rows,
            "high_priority_numbers": hp_rows,
            "gaps": [norm_space(x.get("text")) for x in (ana.get("gap_sentences") or [])],
            "research_questions": [norm_space(x.get("text")) for x in (ana.get("research_questions") or [])],
            "limitations": [norm_space(x.get("text")) for x in (ana.get("limitations") or [])],
            "conclusions": [norm_space(x.get("text")) for x in (ana.get("conclusion") or [])],
        },
        "output_path": os.path.join(work, "authored_deck.json"),
        "output_schema": {
            "schema": AUTHOR_SCHEMA, "slides": [{
                "role": "enum from allowed_roles", "title": "audience-facing claim title",
                "bullets": ["2–4 short self-contained target-language bullets"],
                "notes": "speaker script: explanation, interpretation, transition; not a copy of bullets",
                "claim": "one takeaway sentence", "evidence": "locator(s) from this brief",
                "figures": [{"ref": "Fig. N", "caption": "target-language visible caption; concise and complete"}],
                "source_quotes": ["verbatim source span(s) from sentence_bank supporting this slide"],
            }],
        },
        "generated_at": datetime.now().astimezone().replace(microsecond=0).isoformat(),
    }
    dump_json(os.path.join(work, "authoring_brief.json"), brief)

    # Human-/Agent-readable guide.  The full sentence bank lives in JSON to
    # avoid a second divergent copy; this compact view shows section seams.
    L = []
    L.append("# Q9 v5 模型主笔任务（不是可选润色）\n")
    L.append("上游已完成抽取。**请以学术汇报作者身份直接写最终讲述文本；不要运行旧 draft_spec 自动拼句，不要原样复制英文长句或把省略号留在幻灯片上。**\n")
    L.append("## 本次约束\n")
    L.append(f"- 目标语言：{brief['target_language']}；听众：{brief['audience'] or '未指定'}；时长：{dur} 分钟；页数上限：{limit}；每页正文最多 {brief['max_bullets']} 条。")
    L.append(f"- 论文标题：{brief['meta']['title']}\n- 摘要（仅供理解）：{brief['meta']['abstract']}\n")
    L.append("## 必读证据\n")
    L.append("打开同目录 `authoring_brief.json`。`evidence.sentence_bank` 是带页码/章节的逐句证据库；`figures` 给出图号、类型、页、原题注；`tables` 给出表格按列事实；`high_priority_numbers` 给出数字、单位、上下文。**先理解整篇主线再写，引用以证据库为准。**\n")
    L.append("### 章节地图\n")
    for s in brief["evidence"]["sections"]:
        L.append(f"- `{s['role']}` / Section {s['number'] or '—'} {s['title']} / p.{s['page']} / id=`{s['id']}`")
    L.append("\n### 图与文件\n")
    for f in fig_rows:
        L.append(f"- {f['ref']} · {f['type']} · p.{f['page']} · 可嵌入={f['exists_as_file']} · 原题注：{f['original_caption']}")
    L.append("\n### 关键数值（写作后逐项回查）\n")
    L.append("；".join(f"{r['value']} {r['unit']}".strip() for r in hp_rows))
    L.append("\n\n## 叙事设计（必须做到）\n")
    L.append("1. **贯穿式论点**：先确定一句话主线（例如：材料为何有效、证据是什么、边界在哪里），各页标题连起来应能复述论证，而不是只列论文小标题。")
    L.append("2. **学术故事**：封面 → 背景痛点/已知与未知 → 清晰的研究问题与策略 → 方法（含必要成像/性能/理论判据）→ 关键结果页（结构/活性/性能/机理/稳定性按本文证据取舍）→ 局限 → 结论/展望。可以有示意图页和关键数据备查页，但不凑页面。")
    L.append("3. **结论先行标题**：内容页标题用本页的核心发现/判断（避免仅写‘结果讨论’‘方法’或原论文碎片标题）；疑问式背景标题可以。标题简洁，中文理想 ≤ 24 个汉字、英文理想 ≤ 72 字符。")
    L.append(f"4. **正文**：每页 1–{brief['max_bullets']} 条，每条只承载一个意思，自包含、可朗读；中文理想 ≤ 46 个汉字、英文混合理想 ≤ 92 字符；用短句/分号并列对照，不写残缺句，不用 `…`、`...`、‘此外’堆砌，不把整段原文搬上屏。保留关键数值、单位、比较对象/条件和必要图号。")
    L.append("5. **讲稿 notes 是你的主要增值**：每页 2–4 句、有信息量的目标语言口头讲稿（建议 90–240 字），说明‘为什么重要/如何解读证据/与上一页衔接/听众可能追问’。可补充原文中的机制解释，但不要杜撰新数据或论文没做的实验；不要逐条复述可见文字。")
    L.append("6. **图注**：有图页在 `figures` 里写 `ref` 和目标语言 `caption`。图注应完整、简洁地说明所画内容与关键条件（理想中文 ≤ 40 字/英文 ≤ 100 字符），不要照搬带抽取空格的超长原题注，不要把关键图注截成省略号。仅有真实文件才可放图；示意图必须明确标注‘示意图’/‘schematic, not data’。")
    L.append("7. **证据**：每页 `evidence` 用真实定位，如 `Fig. 4, Section 3.3 Photocatalytic performance and selectivity, p.3`、`Section 2.1 Catalyst synthesis, p.1`、`Abstract, p.1`。每张非封面页 `source_quotes` 从证据库逐字复制 1–2 个完整原句（可来自多个章节）；校验器会核对。可见文字里的所有数字必须能在论文找到，不能编造或把相关当因果。")
    L.append("\n## 输出文件（必须写完并用校验器验证）\n")
    L.append("把 UTF-8 JSON 写入 `" + str(os.path.join(work, "authored_deck.json")) + "`。不要改写 `deck_spec.json` 来绕过校验。格式：")
    L.append("```json\n" + json.dumps({
        "schema": AUTHOR_SCHEMA,
        "slides": [
            {"role": "title", "title": "目标语言报告标题", "subtitle": "作者 · 单位 · 报告场合（可省略自动生成）",
             "bullets": [], "notes": "开场讲稿，指出谜题和路线图", "claim": "核心论点",
             "evidence": "Title, Abstract, p.1", "source_quotes": []},
            {"role": "results_performance", "title": "本页核心结论标题",
             "bullets": ["中文/英文短句，含必要数值与比较", "第二条解释条件或机理", "第三条给出意义或过渡"],
             "notes": "口头讲稿，串联证据并解释含义。", "claim": "一句核心结论",
             "evidence": "Fig. 4, Section 3.3 …, p.3",
             "figures": [{"ref": "Fig. 4", "caption": "目标语言简洁图注"}],
             "source_quotes": ["从 sentence_bank 逐字复制的完整原句"]},
        ],
    }, ensure_ascii=False, indent=2) + "\n```")
    L.append("- 内容页建议封面后 7–11 页（总数通常 9–12，且不超过限制）；至少含 title/background/methods/关键 results/limitations/conclusion。每页 role 必须来自 `allowed_roles`。")
    L.append("- 可放入论文证据中确有出处的背景/机制解释，但不要添加论文没报告的实验、数值、优越性、应用效果或确定性因果。不要把原文的‘可能/相关/在检测产物中’写成无条件结论。")
    L.append("- 写完后运行 `python scripts/content_studio.py validate --work <work>` 修正 hard errors，再运行流水线 `--phase finish`。若渲染后有溢字警告，缩短对应正文/标题并重跑；宁可删字/拆页也不得把字号降到下限以下。")
    L.append("\n## 不要做\n")
    L.append("- 不把英文摘要按逗号切成项目符号；不保留 `…`、`...`、悬空 `and` 或半句。\n- 不用‘这一页说明…’等通用模板讲稿；不硬塞所有高优先数字到一页，而是组织到对应证据页与备查页。\n- 不虚构图号/表号/页码/章节；不改评测器/阈值。\n")
    brief_md = "\n".join(L) + "\n"
    with open(os.path.join(work, "authoring_brief.md"), "w", encoding="utf-8") as f:
        f.write(brief_md)
    return brief


def validate_authored(work, authored_path=None):
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    fmap = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    brief = load_json(os.path.join(work, "authoring_brief.json"), {}) or build_brief(
        work, load_json(os.path.join(ROOT, "assets", "deck_config.json"), {}) or {})
    const = inp.get("constraints") or {}
    lang = pick_lang(const)
    zh = lang == "zh"
    limit = int(const.get("slide_limit") or 14)
    min_slides = int((load_json(os.path.join(ROOT, "assets", "deck_config.json"), {}) or {}).get("min_slides", 8))
    authored_path = authored_path or os.path.join(work, "authored_deck.json")
    errors, warnings = [], []
    data = load_json(authored_path)
    if not isinstance(data, dict):
        return {"ok": False, "errors": [f"找不到或无法解析 authored JSON: {authored_path}"], "warnings": [], "stats": {}}
    if data.get("schema") != AUTHOR_SCHEMA:
        errors.append(f"schema 必须为 {AUTHOR_SCHEMA}")
    slides = data.get("slides")
    if not isinstance(slides, list) or not slides:
        return {"ok": False, "errors": errors + ["slides 必须是非空数组"], "warnings": [], "stats": {}}
    if not (min_slides <= len(slides) <= limit):
        errors.append(f"页数 {len(slides)} 不在 {min_slides}–{limit} 范围内")

    pages_obj = load_json(os.path.join(work, "paper_pages.json"), {}) or {}
    raw_pages = pages_obj.get("text") or ""
    if not raw_pages and isinstance(pages_obj.get("pages"), list):
        raw_pages = "\n".join(str(x) for x in pages_obj["pages"])
    corpus = norm_corpus(raw_pages)
    if not corpus:
        try:
            corpus = norm_corpus(open(os.path.join(work, "paper.txt"), encoding="utf-8").read())
        except OSError:
            corpus = norm_corpus(" ".join(x.get("text", "") for x in (ana.get("sentences") or [])))
    corpus_compact = re.sub(r"\s+", "", corpus.lower())
    # The evidence brief tells the author to copy complete sentences from the
    # cleaned sentence bank.  Raw two-column PDF text can contain soft hyphens
    # or page-break markers inside those very same sentences, so the quote
    # matcher must index BOTH the raw corpus and the cleaned bank.  Numbers
    # above remain grounded in the raw paper text.
    bank_compact = re.sub(r"\s+", "", norm_corpus(" ".join(
        str(x.get("text") or "") for x in (ana.get("sentences") or []))).lower())
    allowed_numbers = paper_number_signatures(corpus)
    for n in ana.get("high_priority_numbers") or []:
        allowed_numbers.add((str(n.get("value")), "%" in str(n.get("unit"))))
    allowed_roles = set(brief.get("allowed_roles") or [])
    fmap_figs = {x.get("ref"): x for x in (fmap.get("figures") or []) if x.get("file")}
    ana_figs = {x.get("ref"): x for x in (ana.get("figures") or []) if x.get("ref")}
    role_order = [str(x.get("role") or "") for x in slides if isinstance(x, dict)]
    for must in ("title", "background", "methods", "limitations", "conclusion"):
        if must not in role_order:
            errors.append(f"缺少必要叙事角色: {must}")
    if role_order.count("title") != 1 or (role_order and role_order[0] != "title"):
        errors.append("title 页必须存在且只能位于第 1 页")
    if not any(r.startswith("results_") or r in ("results_other", "data_summary", "schematic") for r in role_order):
        errors.append("缺少结果/示意图等证据页")
    covered_figs = set()
    stats = {"slides": len(slides), "bullets": 0, "notes_chars": 0, "figures": [], "roles": role_order}

    def text_bad(text, where, hard=True):
        t = str(text)
        target = errors if hard else warnings
        if not norm_space(t):
            target.append(f"{where}: 不能为空")
        if re.search(r"…|\.\.\.", t):
            target.append(f"{where}: 不允许残留省略号/截断符")
        if t.strip().lower().startswith(("and ", "or ", "therefore,", "while ")):
            target.append(f"{where}: 疑似从原句中间截断（以连词开头）")
        if zh and len(re.findall(r"[\u4e00-\u9fff]", t)) < 2:
            target.append(f"{where}: 目标语言为中文但正文缺少中文表达")
        return t

    for i, s in enumerate(slides, 1):
        if not isinstance(s, dict):
            errors.append(f"slide {i}: 必须是对象")
            continue
        role = s.get("role")
        if role not in allowed_roles:
            errors.append(f"slide {i}: 非法 role={role!r}")
        title = text_bad(s.get("title", ""), f"slide {i} title")
        if len(title) > 112:
            errors.append(f"slide {i} title: 超过 112 字符上限")
        elif len(title) > (42 if zh else 100):
            warnings.append(f"slide {i} title: 较长（{len(title)} 字符），确认标题可读且不压版")
        bullets = s.get("bullets") or []
        if role == "title":
            if bullets:
                errors.append("slide 1: 封面不建议放 bullets，可留空")
        else:
            if not isinstance(bullets, list) or not (1 <= len(bullets) <= 4):
                errors.append(f"slide {i}: bullets 必须为 1–4 条")
            for j, b in enumerate(bullets if isinstance(bullets, list) else [], 1):
                bt = text_bad(b, f"slide {i} bullet {j}")
                if not isinstance(b, str):
                    errors.append(f"slide {i} bullet {j}: 必须是字符串")
                if len(str(b)) > 110:
                    errors.append(f"slide {i} bullet {j}: {len(str(b))} 字符过长；请压成一条可朗读的短句，必要时拆页")
                elif len(str(b)) > (58 if zh else 100):
                    warnings.append(f"slide {i} bullet {j}: 偏长（{len(str(b))} 字符），注意渲染后可能折成多行")
                stats["bullets"] += 1
            if len(bullets) < 2:
                warnings.append(f"slide {i}: 只有 1 条正文，确认不是遗漏论证")
            if len(bullets) >= 3 and max((len(x) for x in bullets if isinstance(x, str)), default=0) > 85:
                warnings.append(f"slide {i}: 3–4 条正文中含长句，可能挤压版面")
        claim = text_bad(s.get("claim", ""), f"slide {i} claim")
        if role != "title" and len(claim) < 8:
            errors.append(f"slide {i} claim: 过短，须写一句完整核心结论")
        ev = norm_space(s.get("evidence"))
        if len(ev) < 4:
            errors.append(f"slide {i} evidence: 必须给真实定位")
        # An evidence locator must name an actual section, figure, table, or abstract.
        valid_refs = set(ana_figs) | {x.get("ref") for x in (ana.get("tables") or []) if x.get("ref")}
        section_words = [str(x.get("title") or "") for x in (ana.get("sections") or []) if x.get("title")]
        if role != "title" and not (any(r in ev for r in valid_refs) or any(t and t.lower() in ev.lower() for t in section_words)
                                    or re.search(r"abstract|摘要|title|标题", ev, re.I)):
            errors.append(f"slide {i} evidence: `{ev}` 未对应本论文的章节/图/表/摘要；请使用 authoring_brief 的定位")
        notes = text_bad(s.get("notes", ""), f"slide {i} notes")
        stats["notes_chars"] += len(notes)
        if len(notes) < (60 if zh else 120):
            errors.append(f"slide {i} notes: 讲稿过短/像模板；请写有信息量的 2–4 句（当前 {len(notes)} 字符）")
        if len(notes) > 700:
            warnings.append(f"slide {i} notes: {len(notes)} 字符偏长，建议控制为 2–4 句")
        # Notes must add interpretation beyond repeating visible bullets.
        if zh:
            # Character-bigram overlap is meaningful for Chinese prose.  An
            # ASCII token Jaccard is not: a handful of repeated formula names
            # can dominate the tiny union even when the notes add genuinely
            # new explanation.
            def _han_bigrams(txt):
                out = set()
                for run in re.findall(r"[\u4e00-\u9fff]+", txt):
                    out.update(run[k:k + 2] for k in range(max(0, len(run) - 1)))
                return out
            vis_b = _han_bigrams(title + " " + " ".join(str(x) for x in bullets))
            note_b = _han_bigrams(notes)
            overlap = len(vis_b & note_b) / max(1, len(vis_b | note_b))
            if len(note_b) >= 25 and overlap > 0.78:
                errors.append(f"slide {i} notes: 与页面可见文字重合过高（中文二元组重合 {overlap:.0%}），须改为解释/衔接而不是复述 bullets")
        else:
            vis_tokens = set(re.findall(r"[A-Za-z0-9]{3,}", (title + " " + " ".join(str(x) for x in bullets)).lower()))
            note_tokens = set(re.findall(r"[A-Za-z0-9]{3,}", notes.lower()))
            if vis_tokens and len(vis_tokens & note_tokens) / max(1, len(vis_tokens | note_tokens)) > 0.72 and len(note_tokens) < 45:
                errors.append(f"slide {i} notes: 与页面可见文字重合过高，须改为解释/衔接而不是复述 bullets")
        # Numeric traceability for visible prose (titles/bullets/claims/captions).
        for where, txt in [("title", title), ("claim", claim)] + [(f"bullet {j}", str(b)) for j, b in enumerate(bullets or [], 1)]:
            for num, pct in number_signature(txt):
                if (num, pct) not in allowed_numbers and (num, False) not in allowed_numbers:
                    errors.append(f"slide {i} {where}: 数值 `{num}{'%' if pct else ''}` 在论文文本中找不到，不能编造（请回查证据库）")
        figs_out = []
        figs = s.get("figures") or []
        if isinstance(figs, dict):
            figs = [figs]
        if figs and not isinstance(figs, list):
            errors.append(f"slide {i}: figures 必须是数组")
            figs = []
        seen_fig = set()
        for f in figs:
            if isinstance(f, str):
                f = {"ref": f}
            if not isinstance(f, dict):
                errors.append(f"slide {i}: figure 项必须为对象")
                continue
            ref = str(f.get("ref") or "").strip()
            if ref not in ana_figs:
                errors.append(f"slide {i}: 图号 `{ref}` 不存在；只允许 {sorted(ana_figs)}")
                continue
            if ref in seen_fig:
                errors.append(f"slide {i}: {ref} 重复")
                continue
            seen_fig.add(ref)
            if ref not in fmap_figs:
                errors.append(f"slide {i}: {ref} 没有抽取到真实图片文件，不能伪造嵌图（可保留文字引用）")
                continue
            if len(figs) > 1:
                warnings.append(f"slide {i}: 现有构建器每页只嵌入第一张真实图；建议一页一图或拆页（{ref} 可能未嵌入）")
            cap = norm_space(f.get("caption"))
            if len(cap) < 8:
                errors.append(f"slide {i} {ref} caption: 必须为目标语言的简洁完整图注")
            elif len(cap) > (72 if zh else 135):
                warnings.append(f"slide {i} {ref} caption: {len(cap)} 字符偏长，可能换成三行；请缩短到 1–2 行")
            for num, pct in number_signature(cap):
                if (num, pct) not in allowed_numbers and (num, False) not in allowed_numbers:
                    errors.append(f"slide {i} {ref} caption: 数值 `{num}{'%' if pct else ''}` 在论文中找不到")
            ftype = ana_figs.get(ref, {}).get("type", "data")
            vis = title + " " + " ".join(str(x) for x in bullets) + " " + cap + " " + claim
            if ftype == "schematic" and not re.search(r"示意|schematic|not to scale|非实验数据|not experimental", vis, re.I):
                errors.append(f"slide {i} {ref}: 示意图必须在可见文字或图注中标注‘示意图/schematic, not data’")
            covered_figs.add(ref)
            figs_out.append({"ref": ref, "path": fmap_figs[ref]["file"], "caption": cap, "type": ftype})
        # Exact source spans support the visible synthesis.
        quotes = s.get("source_quotes") or []
        if isinstance(quotes, str):
            quotes = [quotes]
        if not isinstance(quotes, list):
            errors.append(f"slide {i}: source_quotes 必须是字符串数组")
            quotes = []
        if role != "title":
            if not quotes:
                errors.append(f"slide {i}: 缺少 source_quotes（1–3 个原文逐字句）")
            for q in quotes:
                q_compact = re.sub(r"\s+", "", norm_corpus(q).lower())
                if not quote_supported(q, corpus_compact) and q_compact not in bank_compact:
                    errors.append(f"slide {i}: source_quote 不是论文中的完整原文片段: `{norm_space(str(q))[:90]}…`（请从 sentence_bank 逐字复制）")
        elif quotes and not all(quote_supported(q, corpus_compact) or
                                re.sub(r"\s+", "", norm_corpus(q).lower()) in bank_compact for q in quotes):
            warnings.append("slide 1: 封面 source_quotes 有未匹配片段（可留空）")

    result_figs = {x.get("ref") for x in ana_figs.values() if x.get("type") != "schematic"}
    present_real = {r for r in result_figs if r in fmap_figs}
    if present_real and not covered_figs:
        errors.append("没有任何真实数据图被作者选用；至少应把能支撑核心结论的真实图排入对应结果页")
    missing_data = sorted(present_real - covered_figs)
    if missing_data:
        warnings.append("未使用的真实数据图: " + ", ".join(missing_data) + "（若与主线无关可不放；不要为凑图硬塞）")
    stats["figures"] = sorted(covered_figs)
    stats["covered_numbers"] = [n for n in sorted({v for v, _ in allowed_numbers}) if any(n in norm_corpus(s.get("title", "")) + " " + " ".join(s.get("bullets") or []) for s in slides if isinstance(s, dict))]
    out = {"ok": not errors, "errors": errors, "warnings": warnings, "stats": stats,
           "schema": AUTHOR_SCHEMA, "authored_path": os.path.abspath(authored_path),
           "checked_at": datetime.now().astimezone().replace(microsecond=0).isoformat()}
    return out


def assemble(work, authored_path=None):
    """Validate authored JSON and write v1 deck_spec.json with real figure paths."""
    cfg = load_json(os.path.join(ROOT, "assets", "deck_config.json"), {}) or {}
    report = validate_authored(work, authored_path)
    dump_json(os.path.join(work, "authored_validation.json"), report)
    if not report["ok"]:
        return None, report
    authored_path = report["authored_path"]
    data = load_json(authored_path)
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    fmap = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    const = inp.get("constraints") or {}
    lang = pick_lang(const)
    fm = {x.get("ref"): x for x in (fmap.get("figures") or []) if x.get("file")}
    af = {x.get("ref"): x for x in (ana.get("figures") or []) if x.get("ref")}
    slides = []
    for i, s in enumerate(data["slides"], 1):
        sl = {"slide": i, "role": s.get("role"), "title": norm_space(s.get("title")),
              "bullets": [norm_space(x) for x in (s.get("bullets") or [])],
              "notes": norm_space(s.get("notes")), "claim": norm_space(s.get("claim")),
              "evidence": norm_space(s.get("evidence"))}
        if s.get("subtitle"):
            sl["subtitle"] = norm_space(s.get("subtitle"))
        elif s.get("role") == "title":
            parts = [norm_space(ana.get("authors")), norm_space(ana.get("affiliation"))]
            dur = const.get("duration_minutes")
            parts.append((f"{dur} 分钟学术汇报" if lang == "zh" else f"{dur}-minute academic talk") if dur
                         else ("学术汇报" if lang == "zh" else "Academic talk"))
            sl["subtitle"] = " · ".join(x for x in parts if x)
        if s.get("role") == "title":
            sl["layout"] = (cfg.get("layout") or {}).get("title", "Title Slide")
        figs = s.get("figures") or []
        if isinstance(figs, dict):
            figs = [figs]
        if figs:
            resolved = []
            for f in figs:
                if isinstance(f, str):
                    f = {"ref": f}
                ref = str(f.get("ref") or "").strip()
                if ref not in fm:
                    continue
                resolved.append({"ref": ref, "path": fm[ref]["file"], "caption": norm_space(f.get("caption")),
                                 "type": (af.get(ref) or {}).get("type", "data")})
            if resolved:
                sl["figures"] = resolved
        slides.append(sl)
    spec = {"meta": {"case_id": inp.get("case_id") or "case", "language": const.get("language", "zh-CN"),
                     "lang": lang, "audience": const.get("audience") or "",
                     "duration_minutes": const.get("duration_minutes") or 20,
                     "slide_limit": const.get("slide_limit") or cfg.get("default_slide_limit", 14),
                     "title": norm_space(ana.get("title")), "authors": norm_space(ana.get("authors")),
                     "affiliation": norm_space(ana.get("affiliation")),
                     "paper": inp.get("paper") or "", "template": inp.get("template") or inp.get("starting_deck") or "",
                     "source": "model-authored", "draft": "model-authored-v1", "skill_version": SKILL_VERSION,
                     "version": "v1", "content_origin": "executing-agent-authored",
                     "authored_schema": AUTHOR_SCHEMA, "warnings": []},
            "slides": slides}
    dump_json(os.path.join(work, "deck_spec.json"), spec)
    # Keep an immutable record of the prose the Agent actually submitted.
    dump_json(os.path.join(work, "authored_deck.accepted.json"), data)
    return spec, report


def main():
    ap = argparse.ArgumentParser(description="Q9 v5 内容工作台（v3 稳定作者路径）：生成逐篇证据 brief / 校验模型主笔稿 / 组装 spec")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for cmd in ("prepare", "validate", "assemble"):
        p = sub.add_parser(cmd)
        p.add_argument("--work", default="work")
        if cmd != "prepare":
            p.add_argument("--authored", default=None)
        if cmd == "prepare":
            p.add_argument("--config", default=None)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    if a.cmd == "prepare":
        cfg = load_json(a.config or os.path.join(ROOT, "assets", "deck_config.json"), {}) or {}
        brief = build_brief(work, cfg)
        print(f"[content_studio] brief: {os.path.join(work, 'authoring_brief.md')}")
        print(f"[content_studio] evidence bank: {os.path.join(work, 'authoring_brief.json')}")
        print(f"[content_studio] 现在必须由模型作者写 {brief['output_path']}；脚本不会代写正文。")
        return 0
    if a.cmd == "validate":
        r = validate_authored(work, a.authored)
        dump_json(os.path.join(work, "authored_validation.json"), r)
        for e in r["errors"]:
            print("ERROR:", e)
        for w in r["warnings"]:
            print("WARNING:", w)
        print(json.dumps({"ok": r["ok"], "errors": len(r["errors"]), "warnings": len(r["warnings"]), "stats": r["stats"]}, ensure_ascii=False))
        return 0 if r["ok"] else 2
    spec, r = assemble(work, a.authored)
    if spec is None:
        for e in r["errors"]:
            print("ERROR:", e)
        return 2
    for w in r["warnings"]:
        print("WARNING:", w)
    print(f"[content_studio] accepted {len(spec['slides'])} authored slides -> {os.path.join(work, 'deck_spec.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
