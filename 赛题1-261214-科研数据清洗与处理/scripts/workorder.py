#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""清洗工单逐项核对 —— "工单要求的每一条，都要能指到证据"。

题面要求"任务项全部必须逐项回应，做不了要写明原因"。靠自然语言复述不算回应：
本模块把工单切成条目，按语义归类，再回到**实际产物**找证据：

    条目 → 类别（缺失/重复/单位/异常/报告/交付） → 对应规则与产物计数 → 状态

状态只有四种，宁可写"未触发"也不许写"已完成"：
    covered     有规则且本次运行有非空证据
    not_triggered 有规则但本案例数据没触发（事实如此，不是缺陷）
    unmapped    工单提到但管线没有对应规则（真正的缺口，进 uncertainty）
    no_evidence 有规则声明但产物缺失
"""
from __future__ import annotations

import os
import re

CATEGORY_KEYWORDS = {
    "missing": ("缺失", "未检测", "未测", "检出限", "blank", "nd", "lod", "插补", "空值",
                "missing"),
    "duplicate": ("重复", "去重", "主键", "duplicate", "dedup"),
    "unit": ("单位", "换算", "格式", "编码", "精度", "千分", "科学计数", "unit", "format"),
    "outlier": ("异常", "离群", "上下限", "越界", "盖帽", "outlier", "cap"),
    "report": ("报告", "清单", "缺失率", "一致性", "行数", "report", "profile"),
    "deliverable": ("交付", "产物", "输出", "result", "deliverable"),
}

CATEGORY_RULES = {
    "missing": ["R03", "R04", "R05", "R11"],
    "duplicate": ["R01"],
    "unit": ["R06", "R07"],
    "outlier": ["R08", "R09"],
    "report": [],
    "deliverable": [],
}


def parse_items(text: str) -> list[dict]:
    """把工单切成条目（支持 `- ` / `* ` / `1. ` / `W1` 开头，以及小标题下的段落）。"""
    items, section = [], ""
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            section = line.lstrip("# ").strip()
            continue
        m = re.match(r"^\s*(?:[-*•]|\d+[.、)]|W\d+[:：]?)\s*(.+)$", line)
        if m and len(m.group(1).strip()) >= 6:
            items.append({"section": section, "text": m.group(1).strip()})
    return items


def classify(text: str) -> str:
    low = text.casefold()
    best, hits = "other", 0
    for cat, kws in CATEGORY_KEYWORDS.items():
        n = sum(1 for k in kws if k in low)
        if n > hits:
            best, hits = cat, n
    return best


def coverage(workorder_text: str, rules: list[dict], facts: dict) -> dict:
    """facts: 各类别的实际证据计数（来自产物）。"""
    items = parse_items(workorder_text)
    rule_ids = {str(r.get("rule_id")) for r in rules if isinstance(r, dict)}
    rows = []
    for it in items:
        cat = classify(it["text"])
        want = CATEGORY_RULES.get(cat, [])
        have = [r for r in want if r in rule_ids]
        fact = facts.get(cat)
        if cat == "report":
            # 报告自身就是本条要求的产物：用"已跑的一致性检查条数"作为证据量
            fact = facts.get("report")
            status = "covered" if (fact or 0) > 0 else "no_evidence"
        elif cat == "deliverable":
            status = "covered" if facts.get("n_artifacts", 0) else "no_evidence"
        elif not want:
            status = "unmapped"
        elif not have:
            status = "no_evidence"
        else:
            status = "covered" if (fact or 0) > 0 else "not_triggered"
        rows.append({"section": it["section"], "item": it["text"], "category": cat,
                     "rules": have, "evidence_count": fact, "status": status})

    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {
        "n_items": len(rows),
        "items": rows,
        "summary": counts,
        "unmapped_items": [r["item"] for r in rows if r["status"] == "unmapped"],
        "note": ("covered=有规则且有非空证据；not_triggered=有规则但本案例数据未触发；"
                 "unmapped=工单提到但无对应规则（须在 uncertainty 说明）；"
                 "no_evidence=有规则声明但产物缺失"),
    }


def find_workorder(work: str) -> str:
    """在 work/ 里找回清洗工单原文（clean_pipeline 会把输入副本放这里）。

    优先按文件名（workorder/工单）找；若工单写在 task.md 等文档里，则回退为扫描
    文本内容是否包含工单特征（工单 / workorder / W1...），避免直接判定"没有工单"。
    """
    if not os.path.isdir(work):
        return ""
    texts = []
    for n in sorted(os.listdir(work)):
        p = os.path.join(work, n)
        # 只扫描人写的说明文档，不扫本 Skill 自己产出的 rules.json / profile.json 等
        if not os.path.isfile(p) or not n.casefold().endswith((".md", ".txt", ".markdown", ".rst")):
            continue
        low = n.casefold()
        try:
            txt = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if "workorder" in low or "工单" in low or low.startswith("work_order"):
            return txt
        texts.append((n, txt))
    for _n, txt in texts:
        low = txt.casefold()
        if any(k in low for k in ("工单", "workorder", "work order", "任务项", "w1", "w2")) and \
                any(k in low for k in ("缺失", "重复", "单位", "异常", "报告", "交付")):
            return txt
    return ""
