#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Q6 intake: read case.json/task.md, normalize labels, language and output contract.

No translation is performed. Missing information is recorded in `unresolved`.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from contract_adapter import find_contract  # noqa: E402

LABEL_KEYS = {
    "wrong": ("wrong", "typo", "old", "original", "source", "from", "原文", "错误", "错字"),
    "correct": ("correct", "fixed", "new", "target", "to", "replacement", "正确", "目标", "english", "en"),
    "zh": ("zh", "chinese", "cn", "中文", "译文", "zh_cn", "zh-CN"),
    "id": ("id", "label_id", "labelId", "key", "标签编号"),
    "locator": ("locator", "location", "position", "位置", "坐标", "bbox"),
}


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None


def _first(d, keys):
    for k in keys:
        if isinstance(d, dict) and k in d and d[k] not in (None, ""):
            return d[k]
    return None


def _resolve(ref, case_path):
    if not isinstance(ref, str) or not ref:
        return None
    candidates = [ref,
                  os.path.join(os.path.dirname(case_path), ref),
                  os.path.join(os.path.dirname(case_path), os.path.basename(ref)),
                  os.path.join("/input", os.path.basename(ref)),
                  os.path.join(os.getcwd(), ref)]
    for p in candidates:
        if os.path.isfile(p):
            return os.path.abspath(p)
    return None


def _language_from(case, table, task_text):
    for src in (case, table):
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if any(t in str(k).lower() for t in ("language", "lang", "语言")) and isinstance(v, str) and v.strip():
                return v.strip()
    m = re.search(r"(?:language_version|target_language|语言版本)\s*[:：=]\s*([\w\-]+)", task_text or "")
    return m.group(1) if m else None


def _table_entries(table):
    if isinstance(table, list):
        return [x for x in table if isinstance(x, dict)]
    if isinstance(table, dict):
        for k in ("labels", "items", "results", "checks", "terms", "glossary", "对照表", "标签"):
            v = table.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
            if isinstance(v, dict):
                return [dict(entry, id=entry.get("id", key)) for key, entry in v.items()
                        if isinstance(entry, dict)]
        return [table]
    return []


def normalize_labels(table):
    out = []
    for i, e in enumerate(_table_entries(table), start=1):
        row = {k: _first(e, keys) for k, keys in LABEL_KEYS.items()}
        if not row["wrong"] and not row["correct"] and not row["zh"]:
            continue
        row["id"] = str(row["id"] or f"lbl_{i}")
        for k in ("wrong", "correct", "zh", "locator"):
            row[k] = str(row[k]) if row[k] is not None else ""
        out.append(row)
    return out


def main():
    ap = argparse.ArgumentParser(description="Q6 case intake and label normalization")
    ap.add_argument("--case", default="/input/case.json")
    ap.add_argument("--out-dir", default="/app/work")
    a = ap.parse_args()

    case_path = os.path.abspath(a.case)
    case = _load(case_path) or {}
    case["__path__"] = case_path

    task_path = os.path.join(os.path.dirname(case_path), "task.md")
    task_text = ""
    if os.path.isfile(task_path):
        task_text = open(task_path, encoding="utf-8", errors="replace").read()

    contract, contract_src = find_contract(case)
    files = case.get("files") or case.get("inputs") or {}
    refs = []
    if isinstance(files, dict):
        refs = [v for v in files.values() if isinstance(v, str)]
    elif isinstance(files, list):
        refs = [v for v in files if isinstance(v, str)]
    resolved = {}
    for ref in refs:
        p = _resolve(ref, case_path)
        if p:
            resolved[ref] = p

    label_ref = None
    label_table = None
    for ref, p in resolved.items():
        if any(t in ref.lower() for t in ("label", "term", "glossary", "对照", "文字")):
            label_ref, label_table = ref, _load(p)
            break
    if label_table is None:
        for ref, p in resolved.items():
            obj = _load(p)
            if isinstance(obj, (dict, list)) and _table_entries(obj):
                label_ref, label_table = ref, obj
                break

    labels = normalize_labels(label_table)
    language = _language_from(case, label_table, task_text)
    figures = [p for ref, p in resolved.items()
               if re.search(r"\.(svg|png|jpe?g|tiff?|webp|pdf)$", ref, re.I)]

    unresolved = []
    if not labels:
        unresolved.append("未找到标签对照表或标签表为空：不得自行猜测正确文本")
    if not language:
        unresolved.append("未从 case.json / 标签表 / task.md 读到目标语言版本：不得按提问语言猜测")
    if not figures:
        unresolved.append("未定位到输入图稿文件")

    brief = {
        "case_id": case.get("case_id") or case.get("id") or "unknown",
        "contract_source": contract_src,
        "output_contract": {k: v.get("type") for k, v in (contract or {}).items()},
        "language_version": language,
        "input_figures": figures,
        "label_table_ref": label_ref,
        "must_not_change": (label_table or {}).get("must_not_change", []) if isinstance(label_table, dict) else [],
        "unresolved": unresolved,
    }

    os.makedirs(a.out_dir, exist_ok=True)
    with open(os.path.join(a.out_dir, "labels.json"), "w", encoding="utf-8") as f:
        json.dump(labels, f, ensure_ascii=False, indent=2)
    with open(os.path.join(a.out_dir, "case_brief.json"), "w", encoding="utf-8") as f:
        json.dump(brief, f, ensure_ascii=False, indent=2)
    print(f"case_id={brief['case_id']} labels={len(labels)} language={language} "
          f"contract_fields={len(brief['output_contract'])} unresolved={len(unresolved)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
