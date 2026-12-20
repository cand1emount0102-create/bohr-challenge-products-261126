# -*- coding: utf-8 -*-
"""Step 2 论文证据抽取：从真实论文逐页文本里抽主线材料。

输入：work/paper_pages.json（inspect_inputs 产出）
输出：work/paper_analysis.json
  - 标题/作者/单位
  - 章节树（编号、标题、页码、角色：abstract/intro/methods/results/limitations/conclusion）
  - 图/表题注（编号、页码、题注、是否示意图）
  - 逐句语料（带页码与章节）
  - 数值事实（value/unit/context/page/section）与高优先级数值清单
  - 研究问题句、背景缺口句、局限句、结论句

只抽取原文，不改写事实、不补造数字；识别不到就留空并写 warnings。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

HEAD_NUM_RE = re.compile(r"^\s{0,16}(\d{1,2}(?:\.\d{1,2}){0,2})\s{1,10}([A-Z][A-Za-z][A-Za-z0-9 ,\-:&/]{2,68}?)\s*$")
HEAD_STD_RE = re.compile(
    r"^\s{0,80}(Abstract|Introduction|Background|Methods|Materials and Methods|"
    r"Experimental(?: Section)?|Results|Results and Discussion|Discussion|"
    r"Limitations?|Conclusions?|Summary|References|Acknowledg(?:e)?ments?|"
    r"摘要|引言|前言|背景|材料与方法|方法|实验|结果与讨论|结果|讨论|局限性?|结论|总结|参考文献|致谢)\s*$",
    re.I)
CAPTION_RE = re.compile(r"^\s*(Figure|Fig\.?|Table|图|表)\s*(\d+)\s*[:：.|｜]\s+(\S.*)$")
CAPTION_CN_RE = re.compile(r"^\s*(图|表)\s*(\d+)\s+(\S.*)$")


def match_caption(line):
    """题注匹配：英文/带标点题注优先；中文图/表题注允许编号后无标点（排除'图 1 显示…'类正文行）。"""
    m = CAPTION_RE.match(line)
    if m:
        return m
    m2 = CAPTION_CN_RE.match(line)
    if m2 and not m2.group(3).startswith(("所", "显", "给", "中", "为", "的", "是", "与", "和", "及", "展", "示", "归")):
        return m2
    return None
ABBREV = re.compile(r"\b(Fig|Eq|vs|No|Ref|al|approx|ca|cf|Prof|Dr|e\.g|i\.e|et|resp|min|max)\.", re.I)
NUM_TOKEN = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])")
UNIT_AFTER = re.compile(
    r"^\s*(?:-\s*fold|fold\b|%|％|eV\b|ns\b|(?:μmol|µmol)\s*g\s*[-−]?1(?:\s*h\s*[-−]?1)?|"
    r"mmol\s*g\s*[-−]?1|wt\s*%|Å|nm\b|ppm\b|mW\s*cm\s*[-−]?2|cycles?\b|h\b|K\b|°C|bar\b|mV\b|"
    r"cm-?1|cm−1)")
REF_FIG_RE = re.compile(r"(?:Figure|Fig\.?)\s*(\d+)", re.I)
REF_TAB_RE = re.compile(r"(?:Table)\s*(\d+)", re.I)


def split_sentences(text):
    prot = ABBREV.sub(lambda m: m.group(1).replace(".", "@") + "@", text)
    parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9(\[\u4e00-\u9fff])", prot)
    out = []
    for p in parts:
        p = p.replace("@", ".").strip()
        if len(p) >= 8:
            out.append(p)
    return out


def match_heading(line):
    s = line.strip()
    if not s or len(s) > 80:
        return None
    if ":" in s or "：" in s or s.endswith((",", "，", ";")):
        return None
    if any(k in s for k in ("μmol", "µmol", "wt%", "eV", "±", "=", "×", "，", "。")):
        return None
    m = HEAD_STD_RE.match(line)
    if m:
        title = m.group(1).strip()
        return {"number": "", "title": title, "level": 1, "raw": s}
    m = HEAD_NUM_RE.match(line)
    if m:
        num, title = m.group(1), m.group(2).strip()
        if not re.search(r"[A-Za-z\u4e00-\u9fff]{3,}", title):
            return None
        if title.lower().startswith(("figure", "table")):
            return None
        level = num.count(".") + 1
        return {"number": num, "title": title, "level": level, "raw": s}
    return None


def classify_role(title, number="", parent_role=None):
    t = (title or "").lower()
    if any(k in t for k in ("reference", "bibliograph", "参考文献")):
        return "references"
    if any(k in t for k in ("acknowledg", "致谢", "appendix", "supplementary")):
        return "backmatter"
    if any(k in t for k in ("abstract", "摘要")):
        return "abstract"
    if any(k in t for k in ("limitation", "局限", "不足")):
        return "limitations"
    if any(k in t for k in ("conclusion", "concluding", "summary", "结论", "总结")):
        return "conclusion"
    if any(k in t for k in ("introduction", "background", "motivation", "引言", "前言", "背景", "绪论")):
        return "intro"
    if any(k in t for k in ("method", "material", "experimental", "characteri", "synthesis", "计算", "方法", "实验", "表征")):
        return "methods"
    if any(k in t for k in ("result", "discussion", "结果", "讨论")):
        return "results"
    if parent_role:
        return parent_role
    return "other"


def filter_page_lines(lines):
    """去掉题注块、表格数据行与页码，只保留正文行（避免浮动体污染章节文本）。"""
    out, i, n = [], 0, len(lines)
    while i < n:
        line = lines[i]
        st = line.strip()
        if not st or re.fullmatch(r"\d{1,3}", st):
            i += 1
            continue
        m = CAPTION_RE.match(line)
        if m:
            is_tab = m.group(1).lower().startswith("tab") or m.group(1) == "表"
            j = i + 1
            if not st.endswith((".", "。")) and j < n and lines[j].strip():
                while j < n and lines[j].strip() and not match_caption(lines[j]) and not match_heading(lines[j]):
                    j += 1
                    if lines[j - 1].strip().endswith((".", "。")):
                        break
            if is_tab:
                while j < n:
                    nxt = lines[j].strip()
                    if not nxt:
                        j += 1
                        continue
                    if match_caption(lines[j]) or match_heading(lines[j]):
                        break
                    nums = len(re.findall(r"-?\d+(?:\.\d+)?", nxt))
                    looks_row = (nums >= 2 or bool(re.search(r"\S\s{2,}\S", nxt))
                                 or (nxt.endswith(("%", ")")) and nums >= 1))
                    if nxt[0].islower() or not looks_row:
                        break
                    j += 1
            i = j
            continue
        out.append(line)
        i += 1
    return out


def sections_from_pages(pages):
    """按标题把逐页行切成章节（保持跨页延续）。"""
    sections = []
    stack = []  # [{level, section}]
    cur = {"id": "front", "number": "", "title": "(front matter)", "level": 0,
           "role": "front", "page": 1, "lines": [], "parent": None}
    sections.append(cur)
    for pno, page in enumerate(pages, 1):
        lines = filter_page_lines((page or "").splitlines())
        i = 0
        while i < len(lines):
            line = lines[i]
            h = match_heading(line)
            if h:
                if h["number"]:
                    sid = "sec" + h["number"]
                else:
                    slug = re.sub(r"[^a-z0-9]+", "", h["title"].lower())[:12]
                    sid = "sec_" + (slug or str(len(sections)))
                sec = {"id": sid, "number": h["number"],
                       "title": h["title"], "level": h["level"], "page": pno, "lines": [],
                       "parent": None, "role": ""}
                while stack and stack[-1]["level"] >= h["level"]:
                    stack.pop()
                if stack:
                    sec["parent"] = stack[-1]["id"]
                stack.append({"level": h["level"], "id": sec["id"], "role": sec["role"]})
                sections.append(sec)
                cur = sec
                i += 1
                continue
            if line.strip():
                cur["lines"].append((pno, line))
            i += 1
    # 角色（子节继承父节）
    by_id = {s["id"]: s for s in sections}
    for s in sections:
        if s["id"] == "front":
            s["role"] = "front"
            continue
        role = classify_role(s["title"], s["number"])
        if role == "other" and s.get("parent") and s["parent"] in by_id:
            prole = classify_role(by_id[s["parent"]]["title"], by_id[s["parent"]]["number"])
            if prole != "other":
                role = prole
        s["role"] = role
    # 拼正文：去行尾连字符、并空白
    for s in sections:
        buf = []
        for pno, ln in s["lines"]:
            buf.append(ln)
        raw = "\n".join(buf)
        raw = re.sub(r"([a-z])-\n([a-z])", r"\1\2", raw)
        raw = re.sub(r"\s*\n\s*", " ", raw)
        raw = re.sub(r"[ \t]+", " ", raw).strip()
        s["text"] = raw
        pages_used = sorted({p for p, _ in s["lines"]})
        s["pages"] = pages_used or [s["page"]]
    return sections


def detect_captions(pages, sections_by_page=None):
    figs, tabs = [], []
    for pno, page in enumerate(pages, 1):
        lines = (page or "").splitlines()
        i = 0
        while i < len(lines):
            m = match_caption(lines[i])
            if not m:
                i += 1
                continue
            label, num, rest = m.group(1), int(m.group(2)), m.group(3).strip()
            parts = [rest]
            j = i + 1
            while j < len(lines) and len(parts) < 4:
                nxt = lines[j].strip()
                if not nxt:
                    break
                if match_caption(lines[j]) or match_heading(lines[j]):
                    break
                if re.match(r"^\s*\d+\s*$", nxt):  # 页码
                    break
                parts.append(nxt)
                j += 1
            caption = " ".join(parts)
            caption = re.sub(r"\s+", " ", caption).strip()
            caption = re.sub(r"\s+([,.;:])", r"\1", caption)
            if len(caption) > 320:
                caption = caption[:317].rsplit(" ", 1)[0] + "..."
            low = caption.lower()
            is_fig = label.lower().startswith(("fig", "图"))
            rec = {
                "ref": (f"Fig. {num}" if is_fig else f"Table {num}"),
                "label": (f"Figure {num}" if is_fig else f"Table {num}"),
                "number": num, "page": pno, "caption": caption,
                "type": ("schematic" if any(k in low for k in (
                    "schematic", "illustration", "not to scale", "diagram", "示意", "流程图")) else "data"),
                "keywords": [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", caption)][:8],
            }
            (figs if is_fig else tabs).append(rec)
            i = j
    # 去重（同 ref 只留信息量更大的）
    def dedup(items):
        best = {}
        for it in items:
            k = it["number"]
            if k not in best or len(it["caption"]) > len(best[k]["caption"]):
                best[k] = it
        return [best[k] for k in sorted(best, key=int)]
    return dedup(figs), dedup(tabs)


def parse_table_blocks(pages):
    """从 PDF 页文本里抓表格块（题注后的表头与数据行），用于补充表格中的关键数值。"""
    blocks = []
    for pno, page in enumerate(pages, 1):
        lines = (page or "").splitlines()
        i = 0
        while i < len(lines):
            m = match_caption(lines[i])
            if not m or not (m.group(1).lower().startswith("tab") or m.group(1) == "表"):
                i += 1
                continue
            ref = f"Table {int(m.group(2))}"
            cap_parts = [m.group(3).strip()]
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            raw_rows = []
            while j < len(lines):
                nxt = lines[j].strip()
                if not nxt:
                    j += 1
                    if raw_rows:
                        break
                    continue
                if match_caption(lines[j]) or match_heading(lines[j]):
                    break
                if len(re.findall(r"-?\d+(?:\.\d+)?", nxt)) >= 2 or re.search(r"\S\s{2,}\S", nxt):
                    raw_rows.append(nxt)
                    j += 1
                else:
                    break
            if raw_rows:
                cols = [c.strip() for c in re.split(r"\s{2,}", raw_rows[0]) if c.strip()]
                rows = []
                for rr in raw_rows[1:]:
                    cells = [c.strip() for c in re.split(r"\s{2,}", rr) if c.strip()]
                    if len(cells) < 2:
                        cells = rr.split()
                    rows.append(cells)
                blocks.append({"ref": ref, "page": pno, "caption": " ".join(cap_parts)[:200],
                               "columns": cols, "rows": rows})
            i = max(j, i + 1)
    return blocks


def table_facts(blocks):
    """把表格块展开为 (表号, 行名, 列名, 数值, 单位, 页码) 事实，供关键数值覆盖使用。"""
    facts = []
    for b in blocks:
        cols = b.get("columns") or []
        for row in b.get("rows") or []:
            if not row:
                continue
            sample = row[0]
            cells = row[1:]
            for k, cell in enumerate(cells):
                cname = cols[k + 1] if k + 1 < len(cols) else f"col{k + 2}"
                munit = re.search(r"[（(]([^()（）]*)[)）]\s*$", cname)
                unit = munit.group(1).strip() if munit else ""
                label = re.sub(r"\s*[（(][^()（）]*[)）]\s*$", "", cname).strip()
                for nm in NUM_TOKEN.finditer(cell):
                    val = nm.group(1)
                    if nm.start() > 0 and cell[nm.start() - 1] in "-−" and nm.start() > 1 and cell[nm.start() - 2].isalnum():
                        continue
                    facts.append({"table_ref": b["ref"], "page": b["page"], "sample": sample,
                                  "column": label or cname, "unit": unit, "value": val,
                                  "cell": cell})
    return facts


def extract_numbers(sentences):
    nums = []
    for si, s in enumerate(sentences):
        text = s["text"]
        for m in NUM_TOKEN.finditer(text):
            val = m.group(1)
            # 跳过单位指数（如 g−1 h−1、cm−2、10^14）
            if m.start() > 0 and text[m.start() - 1] in "-−" and m.start() > 1 and text[m.start() - 2].isalnum():
                continue
            if m.start() > 0 and text[m.start() - 1] == "^":
                continue
            tail = text[m.end():m.end() + 30]
            um = UNIT_AFTER.match(tail)
            unit = um.group(0).strip() if um else ""
            unit = re.sub(r"\s+", " ", unit)
            # 简单过滤：纯章节号/引用号（前面是 Fig./Table/Section）
            pre = text[max(0, m.start() - 12):m.start()].lower()
            if re.search(r"(fig\.?|figure|table|section|sec\.|p\.|page|ref\.?|\[\s*)$", pre.strip() + " "):
                if not unit:
                    continue
            nums.append({"value": val, "unit": unit, "page": s["page"],
                         "section_id": s["section_id"], "role": s["role"],
                         "sentence_idx": si, "context": text})
    return nums


def main():
    ap = argparse.ArgumentParser(description="Q9 Step2：论文证据抽取（章节/题注/数值/语义句）")
    ap.add_argument("--work", default="work")
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    data = json.load(open(os.path.join(work, "paper_pages.json"), encoding="utf-8"))
    pages = data.get("pages") or []
    warnings = []
    if not pages:
        out = {"title": "", "authors": "", "affiliation": "", "page_count": 0, "sections": [],
               "figures": [], "tables": [], "sentences": [], "numbers": [],
               "high_priority_numbers": [], "warnings": ["论文文本为空（提取失败）"]}
        json.dump(out, open(os.path.join(work, "paper_analysis.json"), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
        print("[analyze_paper] 论文文本为空，已写出空分析")
        return

    sections = sections_from_pages(pages)
    front = sections[0]
    # ---- 标题/作者 ----
    flines = [ln.strip() for _, ln in front["lines"] if ln.strip()]
    title_lines, authors, affil = [], [], []
    stop_words = ("university", "school", "institute", "department", "college", "laboratory",
                  "@", "manuscript", "draft", "abstract", "preprint",
                  "大学", "学院", "研究所", "研究院", "实验室", "摘要")

    def looks_author(ln):
        # 允许姓名后带单位角标数字（Wei Zhang1, Mei Lin2）与 and / & 连接
        if len(ln) > 120:
            return False
        ln2 = re.sub(r"(?<=[A-Za-z\u4e00-\u9fff])[\d*†‡,，\s]+(?=[,，]|\band\b|&|$)", "", ln).strip()
        if re.search(r"\d", ln2):
            return False
        toks = [t.strip() for t in re.split(r",|，|\band\b|&", ln2) if t.strip()]
        if not toks or len(toks) > 10:
            return False
        if all(re.fullmatch(r"[A-Z][A-Za-z.\-']+(?:\s+[A-Z][A-Za-z.\-']+){1,3}", t) for t in toks):
            return True
        # 中文作者：2-4 字姓名，逗号/顿号分隔
        return all(re.fullmatch(r"[\u4e00-\u9fff]{2,4}", t) for t in toks)

    # 先截到 Abstract / 单位行之前
    head = []
    for ln in flines[:16]:
        low = ln.lower()
        if any(w in low for w in ("university", "school", "institute", "department", "college",
                                  "laboratory", "@", "abstract", "manuscript", "draft", "preprint")):
            if head and any(w in low for w in ("university", "school", "institute", "department",
                                               "college", "laboratory", "@", "大学", "学院", "研究所", "实验室")):
                affil.append(ln)
            break
        head.append(ln)
    for ln in head:
        if looks_author(ln) and title_lines:
            authors.append(ln)
        else:
            title_lines.append(ln)
    title = re.sub(r"\s+", " ", " ".join(title_lines[:3])).strip()
    if not title or len(title) < 12:
        first_page = [ln.strip() for ln in (pages[0] or "").splitlines() if ln.strip()][:3]
        title = re.sub(r"\s+", " ", " ".join(first_page)).strip()
        warnings.append("标题按首页前几行兜底提取，请人工核对")

    # ---- 句子与章节 ----
    sentences = []
    leaf_sections = []
    sections_meta = []
    for s in sections:
        if s["id"] == "front":
            continue
        if s["role"] in ("references", "backmatter"):
            continue
        sents = []
        if s["text"]:
            for st in split_sentences(s["text"]):
                rec = {"text": st, "page": s["pages"][0], "section_id": s["id"],
                       "role": s["role"], "section_title": s["title"]}
                sents.append(rec)
                sentences.append(rec)
        refs = sorted({f"Fig. {int(x)}" for x in REF_FIG_RE.findall(s["text"])} |
                      {f"Table {int(x)}" for x in REF_TAB_RE.findall(s["text"])})
        meta = {"id": s["id"], "number": s["number"], "title": s["title"], "level": s["level"],
                "role": s["role"], "page": s["page"], "pages": s["pages"], "chars": len(s["text"]),
                "refs": refs, "n_sentences": len(sents)}
        sections_meta.append(meta)
        # 叶子章节（不包含子节）或独立一级章节
        has_child = any(o.get("parent") == s["id"] for o in sections)
        if sents and (not has_child or s["role"] in ("abstract", "limitations", "conclusion")):
            leaf_sections.append({"id": s["id"], "number": s["number"], "title": s["title"],
                                  "role": s["role"], "page": s["page"], "pages": s["pages"],
                                  "refs": refs, "sentences": sents, "text": s["text"]})

    figures, tables = detect_captions(pages)
    tblocks = parse_table_blocks(pages)
    tfacts = table_facts(tblocks)
    nums = extract_numbers(sentences)
    # 高优先级数值：摘要/结论/局限里的全部带单位数值 + 结果里的小数/百分数
    hp, seen = [], {}
    for n in nums:
        v, unit = n["value"], n["unit"]
        is_dec = "." in v
        is_pct = unit.strip() in ("%", "％")
        keep = False
        if n["role"] in ("abstract", "conclusion", "limitations"):
            keep = bool(unit) or is_dec or is_pct
        elif n["role"] == "results":
            keep = is_dec or is_pct
        if keep:
            key = v
            if key not in seen:
                seen[key] = {"value": v, "unit": unit, "context": n["context"],
                             "page": n["page"], "section_id": n["section_id"], "role": n["role"]}
                hp.append(seen[key])
            elif not seen[key]["unit"] and unit:
                seen[key]["unit"] = unit

    # 表格里的数值/百分数也纳入关键数值（仅当正文未覆盖时补充，来源标记 table）
    have_vals = {str(x["value"]) for x in hp}
    for tf in tfacts:
        v = str(tf["value"])
        cell = tf.get("cell", "")
        is_key = ("." in v) or ("%" in cell)
        if not is_key or v in have_vals:
            continue
        unit = tf.get("unit", "")
        if "%" in cell and "%" not in unit:
            unit = "%"
        hp.append({"value": v, "unit": unit, "context": f"{tf['table_ref']} {tf['sample']} {tf['column']}: {tf['value']} {unit}".strip(),
                   "page": tf["page"], "section_id": tf["table_ref"], "role": "results", "source": "table"})
        have_vals.add(v)

    # ---- 语义句 ----
    def find_sents(roles, kws, limit=4):
        got = []
        for s in sentences:
            if roles and s["role"] not in roles:
                continue
            low = s["text"].lower()
            if any(k in low for k in kws):
                got.append({"text": s["text"], "page": s["page"], "section_id": s["section_id"],
                            "role": s["role"], "section_title": s["section_title"]})
            if len(got) >= limit:
                break
        return got

    rq_all = find_sents(("abstract", "intro", "other", "results"), (
        "key question", "research question", "we therefore", "here we", "aim to", "this study",
        "unresolved", "研究问题", "本文", "旨在", "如何", "remains unclear", "remains unknown",
        "whether ", "what is", "?"), 8)

    def _rq_prio(x):
        t = x["text"].lower()
        if "key question" in t or "research question" in t or "?" in t or "？" in t or "研究问题" in t:
            return 0
        if "whether" in t:
            return 1
        return 2
    rq_all.sort(key=lambda x: (_rq_prio(x), x["page"]))
    rq = rq_all[:4]
    gaps = find_sents(("abstract", "intro"), (
        "limited by", "bottleneck", "challenge", "poor ", "low ", "restrict", "hamper", "suffers",
        "unresolved", "remains", "瓶颈", "限制", "挑战", "不足", "难以"), 4)
    limits = [{"text": s["text"], "page": s["page"]} for s in sentences if s["role"] == "limitations"]
    concl = [{"text": s["text"], "page": s["page"]} for s in sentences if s["role"] == "conclusion"]

    analysis = {
        "title": title, "authors": " ".join(authors)[:200], "affiliation": " ".join(affil)[:200],
        "page_count": len(pages),
        "sections": sections_meta,
        "leaf_sections": leaf_sections,
        "figures": figures, "tables": tables,
        "table_blocks": tblocks, "table_facts": tfacts,
        "sentence_count": len(sentences),
        "sentences": sentences,
        "numbers": nums,
        "high_priority_numbers": hp,
        "research_questions": rq,
        "gap_sentences": gaps,
        "limitations": limits,
        "conclusion": concl,
        "abstract": next((s["text"] for s in sections if s["role"] == "abstract"), ""),
        "warnings": warnings,
    }
    json.dump(analysis, open(os.path.join(work, "paper_analysis.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print(f"[analyze_paper] title={title[:70]!r}")
    print(f"[analyze_paper] pages={len(pages)} sections={len(sections_meta)} "
          f"figures={len(figures)} tables={len(tables)} sentences={len(sentences)} "
          f"hp_numbers={len(hp)}")
    for s in sections_meta:
        print(f"   - {s['id']:<8} L{s['level']} p{s['page']} [{s['role']:<11}] {s['title'][:56]} "
              f"({s['chars']}c, refs={s['refs']})")
    print("   figures:", [(f["ref"], f["page"], f["type"]) for f in figures],
          "tables:", [(t["ref"], t["page"]) for t in tables])
    if warnings:
        print("   warnings:", warnings)


if __name__ == "__main__":
    main()
