# -*- coding: utf-8 -*-
"""Q9 v4 editorial studio: compact storyboard contract -> editorial build inputs.

The executing Agent authors only a small storyboard (claims + evidence + layout
choice + speaker notes).  This module validates that contract and materialises
the metadata consumed by the editorial compiler and the result packager.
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

ARCHETYPES = {
    "cover": {"role": "title", "label": "标题 / 一句话主张"},
    "problem_cards": {"role": "background", "label": "问题景观 / 三重瓶颈"},
    "process_route": {"role": "schematic", "label": "研究设计 / 原生流程图"},
    "experiment_design": {"role": "methods", "label": "实验设计 / 对照与证据链"},
    "evidence_bento": {"role": "results_structure", "label": "结构证据 / 数值看板"},
    "signal_dashboard": {"role": "results_optical", "label": "光物理证据 / 指标仪表盘"},
    "performance_bar": {"role": "results_performance", "label": "性能 / 原生数据图 + 大字结论"},
    "mechanism_board": {"role": "results_mechanism", "label": "机理 / 中间体链与能垒条"},
    "stability_cycle": {"role": "results_stability", "label": "稳定性与碳源 / 循环 + 同位素"},
    "boundary_cards": {"role": "limitations", "label": "边界 / 四道验证门槛"},
    "closing": {"role": "conclusion", "label": "结论 / 结构—性能—机理—下一步"},
}


def load_json(p, default=None):
    try:
        return json.load(open(p, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def dump_json(p, obj):
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def _all_strings(obj, skip_keys=()):
    out = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, list):
        for v in obj:
            out.extend(_all_strings(v, skip_keys))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k in skip_keys:
                continue
            out.extend(_all_strings(v, skip_keys))
    return out


def visible_texts(slide):
    skip = {"archetype", "evidence", "notes", "claim", "role", "source_numbers",
            "derived_numbers", "no_figure_note", "color", "tone", "figure_path"}
    return [s.strip() for s in _all_strings(slide, skip) if s.strip()]


def validate_story(story):
    errors, warnings = [], []
    if not isinstance(story, dict):
        return ["story 顶层必须是 JSON 对象"], warnings
    slides = story.get("slides")
    if not isinstance(slides, list) or not slides:
        return ["story.slides 必须是非空数组"], warnings
    if len(slides) > 16:
        errors.append("story.slides 超过 16 页保护上限")
    seen = set()
    for i, s in enumerate(slides, 1):
        if not isinstance(s, dict):
            errors.append(f"第{i}页必须是对象")
            continue
        a = s.get("archetype")
        if a not in ARCHETYPES:
            errors.append(f"第{i}页 archetype={a!r} 不支持; 可用={list(ARCHETYPES)}")
    for i, s in enumerate(slides, 1):
        if not isinstance(s, dict):
            continue
        a = s.get("archetype")
        tag = f"第{i}页({a})"
        for key in ("title", "notes", "evidence", "claim"):
            if not str(s.get(key) or "").strip():
                errors.append(f"{tag} 缺少非空 {key}")
        notes = str(s.get("notes") or "")
        if len(notes) < 45:
            warnings.append(f"{tag} notes 偏短({len(notes)}字)")
        if a == "cover":
            for key in ("title_lines", "authors", "affiliation"):
                if not s.get(key):
                    errors.append(f"{tag} 缺少 {key}")
            if not (isinstance(s.get("title_lines"), list) and 1 <= len(s.get("title_lines", [])) <= 3):
                errors.append(f"{tag}.title_lines 应为1–3行数组")
        elif a in ("problem_cards", "boundary_cards", "closing"):
            arrkey = "cards" if a in ("problem_cards", "boundary_cards") else "pillars"
            arr = s.get(arrkey)
            if not isinstance(arr, list) or len(arr) < 2:
                errors.append(f"{tag}.{arrkey} 至少2项")
            elif a == "problem_cards" and len(arr) > 4:
                errors.append(f"{tag}.cards 最多4项")
            elif a == "boundary_cards" and len(arr) != 4:
                warnings.append(f"{tag}.cards 设计为2×2四卡，当前{len(arr)}项")
        elif a == "process_route":
            if not isinstance(s.get("steps"), list) or not 3 <= len(s.get("steps", [])) <= 5:
                errors.append(f"{tag}.steps 应为3–5步")
        elif a == "experiment_design":
            if not isinstance(s.get("samples"), list) or not 2 <= len(s.get("samples", [])) <= 5:
                errors.append(f"{tag}.samples 应为2–5项")
            if not isinstance(s.get("methods"), list) or not 2 <= len(s.get("methods", [])) <= 4:
                errors.append(f"{tag}.methods 应为2–4项")
        elif a in ("evidence_bento", "signal_dashboard", "mechanism_board"):
            if not s.get("figure_path") and a in ("evidence_bento", "signal_dashboard"):
                errors.append(f"{tag} 需要 figure_path 指向已抽取原图")
            if not isinstance(s.get("metrics"), list) or not s.get("metrics"):
                errors.append(f"{tag}.metrics 不能为空")
        elif a == "stability_cycle":
            if not s.get("hero") or not isinstance(s.get("cycles"), list) or not s.get("cycles"):
                errors.append(f"{tag} 需要 hero 与 cycles")
        elif a == "performance_bar":
            for key in ("series", "groups", "hero"):
                if key not in s:
                    errors.append(f"{tag} 缺少 {key}")
            if isinstance(s.get("groups"), list) and not 2 <= len(s["groups"]) <= 4:
                errors.append(f"{tag}.groups 应为2–4组")
        # Optional prose density guards.
        for key in ("bullets", "takeaways"):
            if key in s and not isinstance(s[key], list):
                errors.append(f"{tag}.{key} 应为字符串数组")
        if a == "cover":
            continue
        if len(str(s.get("title") or "")) > 42:
            warnings.append(f"{tag}.title 较长，可能换行")
    if len(story.get("sources") or []) > 0:
        pass
    return errors, warnings


def prepare(work):
    work = os.path.abspath(work)
    brief = load_json(os.path.join(work, "authoring_brief.json"), {}) or {}
    base = load_json(os.path.join(work, "deck_spec.json"), {}) or {}
    meta = brief.get("meta") or (base.get("meta") or {})
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    figmap = load_json(os.path.join(work, "figures_map.json"), {}) or {}
    const = inp.get("constraints") or {}
    fig_lines = []
    for f in figmap.get("figures") or []:
        item = {k: f.get(k) for k in ("ref", "page", "caption") if f.get(k) not in (None, "")}
        path = f.get("path") or f.get("file")
        if path:
            item["path"] = path
        if f.get("width") and f.get("height"):
            item["size"] = f"{f['width']}x{f['height']}"
        fig_lines.append(item)
    template = {
        "schema": "q9-editorial-story/v4",
        "meta": {
            "language": brief.get("language") or const.get("language") or "zh-CN",
            "audience": brief.get("audience") or const.get("audience") or "学术同行",
            "duration_minutes": brief.get("duration_minutes") or const.get("duration_minutes") or 20,
            "slide_limit": brief.get("slide_limit") or const.get("slide_limit") or 14,
            "title": meta.get("title") or base.get("meta", {}).get("title") or "",
            "authors": meta.get("authors") or "",
            "affiliation": meta.get("affiliation") or "",
        },
        "story": {"central_claim": "", "evidence_ids": [], "roadmap": []},
        "slides": [],
    }
    # Copy an unattractive but valid legacy draft as content seed only; it is
    # never rendered as the v4 deliverable when story.json is absent.
    seed = {
        "schema": "q9-editorial-content-seed/v4",
        "note": "以下是旧版确定性初稿，仅作事实与措辞种子；v4 需要你重新选择版式并写成 story.json。",
        "slides": base.get("slides") or [],
    }
    dump_json(os.path.join(work, "story_template.json"), template)
    dump_json(os.path.join(work, "content_seed.json"), seed)
    brief_md = f"""# Q9 v4 · 编辑叙事任务单（给执行 Agent）

## 你要做的唯一写作任务
阅读本任务单、`content_seed.json`（旧版初稿）、以及需要时的 `authoring_brief.md`（原文证据库），
然后写一个 **紧凑的 `story.json`**。不要写完整 pptx，不要手写 XML，不要输出整页项目符号稿。
排版、字号、配色、原生图表、备注页、证据映射和 result.json 由编译器生成。

## 核心创作要求
- **先有论证，再有页面**：用一句话说明全篇中心论点，再安排 11 页左右的论证角色。页数不得超过 {template['meta']['slide_limit']}；建议 10–13。
- **一页一个行动标题**：标题直接写这页要让听众相信的结论，避免“结果讨论”“方法介绍”这类空标题；中文标题尽量 ≤30 字，一行放得下。
- **不是把旧 bullet 抄进新 JSON**：把内容压缩成数字、对照、因果链和可讲的结论。详细解释放 notes，不放满页面。
- **忠于证据**：所有数字、单位、样本名、图号/表号/章节、方法条件必须来自原文或 `content_seed.json`；推算值在 `derived_numbers` 标出来源。没有原文数据就不编造，写进 uncertainties。
- **notes 是真正的逐页讲稿**：每页约 120–220 个中文字符，解释“这页为何重要、证据如何支持结论、边界是什么、如何过渡”。不要逐字复述页面大数字。
- 语言：{template['meta']['language']}；受众：{template['meta']['audience']}；时长：{template['meta']['duration_minutes']} 分钟。

## 输出文件
`{os.path.join(work, 'story.json')}`，schema=`q9-editorial-story/v4`，顶层 `meta`、`story`、`slides`。
每页必填 `archetype/title/claim/evidence/notes`。`evidence` 用原文定位，例如 `Fig.4, Table 2, Section 3.2, p.6`。
`claim` 是用一句完整句表达的本页结论，不是标题的复制。

## 11 种版式（从原文事实选择，不要机械固定页序）
| archetype | 用途 | 主要字段 |
|---|---|---|
| `cover` | 深色开场，主标题两行 | `title_lines`(1–3行), `eyebrow`, `authors`, `affiliation`, `venue`, `hero` |
| `problem_cards` | 3–4 个瓶颈或对照点 | `cards:[{{tag,title,detail}}]`, `lens`(底部一句话) |
| `process_route` | 3–5 步设计/合成，原生可编辑流程 | `steps:[{{tag,title,detail}}]`, `principle` |
| `experiment_design` | 样本/对照矩阵 + 3 条证据链 + 条件 | `samples:[{{tag,name,tags,role,highlight?}}]`, `methods:[{{title,methods,detail}}]`, `conditions` |
| `evidence_bento` | 右原图 + 左 4 个数值证据卡 | `figure_path`, `figure_ref`, `figure_caption`, `metrics:[{{value,label,detail,tone?}}]`, 可选 `footnote` |
| `signal_dashboard` | 右原图 + 左 4 个信号仪表卡 + 底部结论条 | `figure_path`, `figure_ref`, `figure_caption`, `metrics:[{{value,label,detail,tone?}}]`, `takeaway` |
| `performance_bar` | 原生分组柱状图 + 右侧 hero 数字面板 + 对照脚注 | `series:[{{name,color}}]` 两序列, `groups:[{{label,values:[CH4,CO],selectivity}}]`, `unit`, `hero:[{{value,label,detail?}}]`, `footnote`, `figure_ref` |
| `mechanism_board` | 吸附数字 + 中间体证据 + 三个原生比例能垒条 | `metrics:[{{value,label,detail}}]`, `chain:[{{label,detail}}]` 3项, `bars:[{{label,value,unit,tone?}}]`, `takeaway`, `footnote`, `figure_ref` |
| `stability_cycle` | 稳定性 hero + 循环折线点图 + 同位素深色卡 | `hero:[{{value,label,detail}}]`, `cycles:[{{label,value}}]`, `checks:[str]`, `isotope:{{title,source,products:[str],conclusion}}`, `footnote`, `figure_ref` |
| `boundary_cards` | 恰好 4 张边界/验证卡 | `cards:[{{tag,title,evidence,detail}}]`, 可选 `lens` |
| `closing` | 深色收束：两行结论 + 三根柱子 + 下一步 | `title_lines`, `pillars:[{{label,title,detail}}]`, `next`, `eyebrow` |

原图路径优先写 `figures/figNN_data.png` 这类相对 work 的路径（优先取自下表的 `path`；不能凭空指向不存在图片）。
原生重绘的 `figure_ref` 仍要写原文 Fig./Table.；`chart_policy` 会区分嵌入原图、原生数据重绘、数量条与编辑性示意，不能把示意冒充实测图。

## 可用原文图片（由 extract_figures 对齐）
```json
{json.dumps(fig_lines, ensure_ascii=False, indent=2)}
```

## 最小示意（虚构内容，仅展示接口，不要当作本论文事实）
```json
{{"schema":"q9-editorial-story/v4","meta":{{"language":"zh-CN"}},"story":{{"central_claim":"一句话中心论点"}},"slides":[{{"archetype":"problem_cards","title":"一句有观点的中文行动标题","cards":[{{"tag":"01","title":"瓶颈一","detail":"一句解释"}},{{"tag":"02","title":"瓶颈二","detail":"一句解释"}},{{"tag":"03","title":"瓶颈三","detail":"一句解释"}}],"lens":"所以本研究要回答什么问题？","claim":"本页结论句","evidence":"Introduction, p.1","notes":"逐页讲稿：先讲……再讲……最后过渡。必须来自原文，不能照抄此示意。"}}]}}
```

## 字数预算与失败处置
- 故事脚本目标 5–9KB；单页标题 ≤30 中文字符，卡片 title ≤10 字，卡片 detail ≤42 字，metric value ≤18 字，metric detail ≤30 字。页面文字只放证据骨架，完整解释写 notes。
- 写完后运行 `run_pipeline.py ... --phase finish`。若校验报错，只修 `story.json` 后重跑；**不要通过改原始论文、证据文件或检查脚本来消除报错**。
- 若 `--phase finish` 校验失败，程序会停在材料化门口并报告错误，不会把旧版 bullet 草稿冒充 v4 成品，也不会编造数字。修正 story.json 后重跑即可。
"""
    with open(os.path.join(work, "editorial_brief.md"), "w", encoding="utf-8") as f:
        f.write(brief_md)
    dump_json(os.path.join(work, "editorial_gate.json"),
              {"schema": "q9-editorial-gate/v4", "required": True, "ok": False,
               "brief_md": os.path.join(work, "editorial_brief.md"),
               "story_template": os.path.join(work, "story_template.json"),
               "story_path": os.path.join(work, "story.json"),
               "archetypes": ARCHETYPES,
               "instruction": "读取 editorial_brief.md 与 content_seed.json，写 story.json，然后 --phase finish。"})
    print(f"[editorial_studio] prepare -> {os.path.join(work, 'editorial_brief.md')}")
    print(f"[editorial_studio] compact story target -> {os.path.join(work, 'story.json')}")
    return 0


def _figure_lookup(work, ref_or_path):
    """Resolve a provided path, or locate an extracted figure by its ref."""
    if not ref_or_path:
        return ""
    raw = str(ref_or_path).strip()
    candidates = [raw, os.path.join(work, raw), os.path.join(work, "figures", raw)]
    for c in candidates:
        if os.path.isfile(c):
            return os.path.abspath(c)
    m = re.search(r"(\d+)", raw)
    if m:
        base = os.path.join(work, "figures")
        if os.path.isdir(base):
            for fn in sorted(os.listdir(base)):
                if re.search(rf"(?:fig|figure)[_\-]?0*{m.group(1)}(?:\D|$)", fn, re.I):
                    return os.path.abspath(os.path.join(base, fn))
    return ""


def _evidence_refs(text):
    return sorted(set(re.findall(r"(?:Fig(?:ure)?\.?\s*\d+|Table\s*\d+)", str(text or ""), re.I)))


def materialize(story, work):
    """Validate + build deck_spec/edit/version metadata for the v4 compiler."""
    errors, warnings = validate_story(story)
    src = load_json(os.path.join(work, "paper_pages.json"), {}) or {}
    paper_text = "\n".join(src.get("pages") or []) if isinstance(src.get("pages"), list) else str(src)
    inp = load_json(os.path.join(work, "01_inputs.json"), {}) or {}
    ana = load_json(os.path.join(work, "paper_analysis.json"), {}) or {}
    if not paper_text and isinstance(ana, dict):
        paper_text = json.dumps(ana, ensure_ascii=False)
    # Normalise unicode minus/dashes and whitespace for numeric provenance warnings.
    norm_src = re.sub(r"\s+", "", paper_text).replace("−", "-").replace("–", "-").replace("−", "-")
    numeric_checks = []
    for i, s in enumerate(story.get("slides") or [], 1) if isinstance(story, dict) else []:
        if not isinstance(s, dict):
            continue
        for v in _all_strings(s, {"archetype", "evidence", "notes", "claim", "role", "eyebrow", "footer", "footer_right", "color", "tone", "figure_path"}):
            for num in re.findall(r"(?<![A-Za-z])\d+(?:\.\d+)?", v):
                if num in ("1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "13", "14", "15", "16"):
                    continue  # small integers usually labels/page/figure numbers
                declared_derived = any(num in str(x) for x in (s.get("derived_numbers") or []))
                found = num in norm_src
                numeric_checks.append({"slide": i, "value": num, "in_paper_text": bool(found),
                                       "declared_derived": declared_derived})
    missing_nums = sorted({x["value"] for x in numeric_checks if not x["in_paper_text"] and not x["declared_derived"]})
    if missing_nums:
        warnings.append(f"原文抽取文本中未直接找到的数字（可能来自图表/单位/推算）：{missing_nums}")
    if errors:
        dump_json(os.path.join(work, "editorial_validation.json"),
                  {"ok": False, "errors": errors, "warnings": warnings, "numeric_checks": numeric_checks})
        return None, errors, warnings
    meta = story.get("meta") or {}
    now = datetime.now().astimezone().replace(microsecond=0).isoformat()
    slides, edit_log = [], []
    for i, s in enumerate(story["slides"], 1):
        a = s["archetype"]
        role = ARCHETYPES[a]["role"]
        title = str(s.get("title") or (" / ".join(map(str, s.get("title_lines") or []))))
        if a == "cover":
            title = " · ".join(str(x) for x in (s.get("title_lines") or []))
        # Normalise image path + collect facts used by evidence/result packager.
        fig_abs = ""
        if s.get("figure_path"):
            fig_abs = _figure_lookup(work, s.get("figure_path"))
            if not fig_abs:
                errors.append(f"第{i}页 figure_path 无法解析: {s.get('figure_path')!r}")
        bullets = visible_texts(s)
        slides.append({
            "slide": i, "role": role, "archetype": a, "layout": f"v4:{a}",
            "title": title, "claim": str(s.get("claim") or title), "bullets": bullets,
            "evidence": str(s.get("evidence") or "Section, p.1"),
            "notes": str(s.get("notes") or ""),
            "figure_path": fig_abs.replace("\\", "/"),
            "figure_ref": s.get("figure_ref") or "",
            "story": s,
        })
        edit_log.append({
            "version": "v4", "slide": i, "action": "editorial_rewrite",
            "before": "旧版单栏 bullet + 原文截图（或自动摘句初稿）",
            "after": f"v4 编辑器版式 {a}；行动标题：{title}",
            "reason": "将学术论证角色映射到高信息密度版式/原生图，使主张、关键数字和证据关系可一眼读取",
            "developer": "editorial_studio.materialize",
        })
    if errors:
        dump_json(os.path.join(work, "editorial_validation.json"),
                  {"ok": False, "errors": errors, "warnings": warnings, "numeric_checks": numeric_checks})
        return None, errors, warnings
    spec = {"meta": {"case_id": inp.get("case_id") or "unknown", "language": meta.get("language") or "zh-CN",
                     "audience": meta.get("audience") or "", "duration_minutes": meta.get("duration_minutes") or 20,
                     "skill_version": "q9-academic-deck-edit-v4-editorial", "version": "v4",
                     "archetype_engine": "editorial-compiler-v4", "warnings": warnings},
            "story": story.get("story") or {}, "slides": slides}
    dump_json(os.path.join(work, "editorial_spec.json"), spec)
    dump_json(os.path.join(work, "deck_spec.json"), spec)
    snap = os.path.join(work, "versions", "v4")
    os.makedirs(snap, exist_ok=True)
    dump_json(os.path.join(snap, "story.json"), story)
    dump_json(os.path.join(snap, "editorial_spec.json"), spec)
    hist = [
        {"version": "v4", "timestamp": now,
         "what": f"编辑式重排：{len(slides)}页；{len(set(x['archetype'] for x in slides))}种论证版式；主张、数字与notes由story驱动",
         "why": "将论证角色映射为不同的原生视觉结构，让主张、证据和讲稿由同一份内容源编译，兼顾可读性与可编辑性",
         "rollback": "把 work/versions/v4/story.json 复制为 work/story.json 后重新 materialize 即可重建此版本",
         "slide_count": len(slides), "story_schema": story.get("schema"), "edit_count": len(edit_log),
         "snapshot": "versions/v4/story.json"},
    ]
    dump_json(os.path.join(work, "version_history.json"), hist)
    dump_json(os.path.join(work, "edit_log.json"), edit_log)
    dump_json(os.path.join(work, "edit_summary.json"),
              {"from_version": "previous-editorial-source", "to_version": "v4-editorial", "slide_count": len(slides),
               "edited": len(edit_log), "editor": "story.json + editorial compiler",
               "policy": "visual/editorial re-composition; all factual claims traceable to source"})
    dump_json(os.path.join(work, "editorial_validation.json"),
              {"ok": True, "errors": [], "warnings": warnings, "numeric_checks": numeric_checks,
               "missing_untraced_numbers": missing_nums})
    gate = load_json(os.path.join(work, "editorial_gate.json"), {}) or {"schema": "q9-editorial-gate/v4"}
    gate.update({"ok": True, "required": False, "validated_at": now, "errors": []})
    dump_json(os.path.join(work, "editorial_gate.json"), gate)
    print(f"[editorial_studio] validated {len(slides)} slides; warnings={len(warnings)}")
    for w in warnings:
        print("   warn:", w)
    return spec, [], warnings


def main():
    ap = argparse.ArgumentParser(description="Q9 v4 editorial story contract")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--work", default="work")
    m = sub.add_parser("materialize")
    m.add_argument("--work", default="work")
    m.add_argument("--story", default=None)
    a = ap.parse_args()
    work = os.path.abspath(a.work)
    if a.cmd == "prepare":
        sys.exit(prepare(work))
    path = os.path.abspath(a.story) if a.story else os.path.join(work, "story.json")
    story = load_json(path)
    if story is None:
        print(f"[editorial_studio] story missing or invalid JSON: {path}")
        sys.exit(2)
    spec, errors, _ = materialize(story, work)
    if spec is None:
        for e in errors:
            print("ERROR:", e)
        sys.exit(2)


if __name__ == "__main__":
    main()
