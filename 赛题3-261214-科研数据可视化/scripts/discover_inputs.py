#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 1 · 读契约 + 发现输入（不靠文件名，按内容/结构识别角色）。

用法:
    python scripts/discover_inputs.py --input /input --work work

产出:
    work/00_inventory.json    输入清单、角色、哈希、主表选择理由
    work/01_contract.json     output_contract 字段清单（每案例动态）
    work/task_text.md         任务说明合并文本（task.md + case.json 的 question/task 字段）
    work/data_dictionary.json 归一化数据字典（单位/标签/类别/QC 规则）
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vizlib as V  # noqa: E402


SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode", "node_modules"}
TASK_KEYS = ("task", "question", "prompt", "instruction", "goal", "request", "description", "query")
DICT_HINT_KEYS = {"fields", "columns", "variables", "units", "unit_map", "dictionary", "数据字典"}
TABLE_EXT = V.TEXT_EXT | V.EXCEL_EXT | V.DB_EXT


def _iter_files(root: str):
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for n in sorted(names):
            if n.startswith("."):
                continue
            yield os.path.join(base, n)


def _looks_like_dictionary(path: str, obj=None) -> bool:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".yaml", ".yml"):
        txt = V.read_text(path)
        return any(k in txt for k in ("units:", "fields:", "columns:", "单位", "字典"))
    if ext == ".json":
        if obj is None:
            obj = V.read_json(path)
        if isinstance(obj, dict):
            keys = {str(k).lower() for k in obj.keys()}
            return bool(keys & DICT_HINT_KEYS) or ("unit" in keys and "fields" not in keys)
        return False
    if ext == ".md":
        txt = V.read_text(path)
        head = txt[:500].lower()
        if "output_contract" in txt or "```json" in txt:
            return False
        return ("|" in txt and any(k in head for k in ("unit", "单位", "字段", "dictionary", "字典", "data dictionary")))
    return False


def _table_meta(path: str, task_text: str) -> dict:
    ext = os.path.splitext(path)[1].lower()
    if ext in V.DB_EXT:
        tabs = V.sqlite_tables(path)
        usable = [t for t in tabs if t.get("rows", 0) > 0]
        named = [t for t in usable if t["table"].lower() in task_text.lower()]
        cand = named or usable
        pick = max(cand, key=lambda t: t["rows"] * max(1, min(len(t["columns"]), 12))) if cand else None
        return {"kind": "sqlite", "tables": tabs, "table": pick["table"] if pick else None,
                "rows": pick["rows"] if pick else 0, "columns": pick["columns"] if pick else []}
    tb = V.read_table_file(path, task_text=task_text)
    return {"kind": tb.get("kind", ext.lstrip(".")), "rows": len(tb.get("rows", [])),
            "columns": tb.get("columns", []), "notes": tb.get("notes", []),
            "encoding": tb.get("encoding"), "delimiter": tb.get("delimiter"),
            "sheet": tb.get("sheet"), "sheets": tb.get("sheets"), "table": tb.get("table")}


def run(input_dir: str, work_dir: str) -> dict:
    input_dir = os.path.abspath(input_dir)
    work_dir = os.path.abspath(work_dir)
    V.ensure_dir(work_dir)
    if not os.path.isdir(input_dir):
        sys.exit(f"输入目录不存在: {input_dir}")

    files = list(_iter_files(input_dir))
    # ---- 1) case.json 与 output_contract ----
    case_path, case_obj, contract, contract_src = None, {}, {}, ""
    for p in files:
        if os.path.splitext(p)[1].lower() != ".json":
            continue
        obj = V.read_json(p)
        if isinstance(obj, dict):
            c, src = V.extract_contract(obj)
            if c:
                case_path, case_obj, contract, contract_src = p, obj, c, src
                break
    if case_path is None:
        for p in files:
            if os.path.basename(p).lower() in ("case.json", "input.json", "instance.json"):
                case_path = p
                case_obj = V.read_json(p, {}) or {}
                break
    case_obj = case_obj or {}
    case_obj["__path__"] = case_path or input_dir

    # ---- 2) task 文本 ----
    task_parts, task_files = [], []
    for p in files:
        base = os.path.basename(p).lower()
        if os.path.splitext(p)[1].lower() == ".md" and (base.startswith("task") or "任务" in base):
            task_parts.append(V.read_text(p))
            task_files.append(V.relpath(p, input_dir))
    if case_obj:
        for k in TASK_KEYS:
            v = case_obj.get(k)
            if isinstance(v, str) and v.strip():
                task_parts.append(v.strip())
    task_text = "\n\n".join(p for p in task_parts if p.strip())
    # 任务里可能提到输入文件名与问句，保存为 work/task_text.md
    with open(os.path.join(work_dir, "task_text.md"), "w", encoding="utf-8") as f:
        f.write(task_text)

    # ---- 3) 数据字典/材料 ----
    dicts, dict_files, table_files, other_files = [], [], [], []
    for p in files:
        if p in (case_path,):
            continue
        ext = os.path.splitext(p)[1].lower()
        base = os.path.basename(p).lower()
        if ext == ".md" and p and V.relpath(p, input_dir) in task_files:
            continue
        if ext in TABLE_EXT:
            # json 先看是不是记录表还是字典
            if ext == ".json":
                obj = V.read_json(p)
                if isinstance(obj, (list,)) or (isinstance(obj, dict) and any(
                        isinstance(obj.get(k), list) and obj.get(k) and isinstance(obj[k][0], dict)
                        for k in ("records", "rows", "data", "items"))):
                    table_files.append(p)
                    continue
            table_files.append(p)
            continue
        if _looks_like_dictionary(p):
            dict_files.append(p)
            dicts.append(V.parse_dictionary_file(p))
            continue
        if ext in V.DOC_EXT:
            other_files.append(p)
    dictionary = V.merge_dictionaries(dicts)
    # 字典未声明单位时，从任务材料中"字段名（单位）"或"单位：…"的明确写法补充（记录来源 task_text，不靠印象猜）
    import re as _re
    STOP = {"组", "比较", "差异", "分布", "指标", "数据", "关系", "趋势", "构成", "占比", "热图", "矩阵",
            "样本量", "单位", "图", "表", "n", "注", "说明"}
    UNIT_RE = _re.compile(r"^[A-Za-zμµ°℃%][A-Za-z0-9μµ°℃%/_^\-]{0,11}$")
    fields_now = dictionary.setdefault("fields", {})
    units_now = dictionary.setdefault("units", {})
    task_unit_src = {}
    for fld in list(fields_now.keys()) + [meta for meta in [] ]:
        ent = fields_now.get(fld) or {}
        if ent.get("unit") or fld in units_now:
            continue
        aliases = [a for a in (fld, ent.get("label_en"), ent.get("label_zh"), ent.get("label")) if a]
        found = None
        for al in aliases:
            for m in _re.finditer(_re.escape(str(al)) + r"\s*[（(]\s*([^()\n]{1,14}?)\s*[)）]", task_text):
                cand = m.group(1).strip()
                if cand in STOP or not UNIT_RE.match(cand):
                    continue
                found = cand
                break
            if found:
                break
        if found:
            if not ent:
                ent = {"unit": None, "label": fld, "label_en": None, "label_zh": None,
                       "categories": None, "type": None, "description": ""}
            ent["unit"] = found
            ent["unit_source"] = "task_text"
            fields_now[fld] = ent
            units_now[fld] = found
            task_unit_src[fld] = "task_text"
    if task_unit_src:
        dictionary["task_unit_sources"] = task_unit_src

    # ---- 4) 主表选择 ----
    candidates = []
    files_map = case_obj.get("files") if isinstance(case_obj.get("files"), dict) else {}
    declared = [str(v) for v in files_map.values() if isinstance(v, str)]
    for p in table_files:
        rel = V.relpath(p, input_dir)
        meta = _table_meta(p, task_text)
        if meta["rows"] <= 0:
            candidates.append({"path": rel, "abs": p, **meta, "score": -1})
            continue
        name = os.path.basename(p).lower()
        score = meta["rows"] * max(1, min(len(meta["columns"]), 12))
        why = ["rows_x_cols"]
        if any(rel.lower() == d.lower() or name == os.path.basename(d).lower() for d in declared):
            score *= 100
            why.append("declared_in_case_files")
        if name and name.replace("_faulty", "").split(".")[0].split("-")[0] in task_text.lower():
            score *= 5
            why.append("mentioned_in_task")
        candidates.append({"path": rel, "abs": p, **meta, "score": score, "why": why})
    candidates.sort(key=lambda c: c["score"], reverse=True)
    main = candidates[0] if candidates and candidates[0]["score"] >= 0 else None

    # 若主表是 sqlite，且 case files 指定了 table，优先按指定 table 重读
    if main and main["kind"] == "sqlite":
        hint = None
        for k, v in files_map.items():
            if isinstance(v, str) and v.lower().endswith(tuple(V.DB_EXT)) and (
                    k.lower() in ("table", "db", "database") or "table" in k.lower()):
                hint = k
        # 多数情况只需按任务/最大表选；记录可用表清单
        main["table_hint"] = hint

    inventory = {
        "input_dir": input_dir,
        "generated_at": V.now_iso(),
        "case_path": V.relpath(case_path, input_dir) if case_path else "",
        "case_id": case_obj.get("case_id") or case_obj.get("id") or "unknown",
        "contract": {"target": V.relpath(case_path, input_dir) if case_path else "",
                     "source": contract_src, "fields": contract},
        "task_files": task_files,
        "case_keys": sorted(k for k in case_obj.keys() if not k.startswith("__")) if isinstance(case_obj, dict) else [],
        "dictionary_files": [V.relpath(p, input_dir) for p in dict_files],
        "dictionary": dictionary,
        "tables": [{k: v for k, v in c.items() if k != "abs"} for c in candidates],
        "main_table": {k: v for k, v in main.items() if k != "abs"} if main else None,
        "other_files": [V.relpath(p, input_dir) for p in other_files],
        "hashes": {V.relpath(p, input_dir): V.sha256_file(p) for p in files if os.path.getsize(p) < 20 * 1024 * 1024},
    }
    V.write_json(os.path.join(work_dir, "00_inventory.json"), inventory)
    V.write_json(os.path.join(work_dir, "01_contract.json"), {
        "source": contract_src, "target": inventory["contract"]["target"],
        "fields": contract,
        "fields_count": len(contract),
        "note": "output_contract 逐案例下发；落位按语义槽，不写死字段名",
    })
    V.write_json(os.path.join(work_dir, "data_dictionary.json"), dictionary)

    print(f"[discover] 输入文件 {len(files)} 个；主表 {main['path'] if main else '<无>'} "
          f"({main['rows'] if main else 0} 行 × {len(main['columns']) if main else 0} 列)")
    print(f"[discover] 契约字段 {len(contract)} 个 ← {contract_src or '<未找到，按通用字段交付>'}")
    print(f"[discover] 字典 {len(dictionary.get('fields', {}))} 字段，单位 {len(dictionary.get('units', {}))} 个；"
          f"任务文本 {len(task_text)} 字符")
    return inventory


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    run(a.input, a.work)


if __name__ == "__main__":
    main()
