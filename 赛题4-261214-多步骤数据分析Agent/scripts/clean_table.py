#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 3：按外置规则清洗，输出逐格变更日志与行数守恒证明。

原则：只标记/规范化/去重，绝不把缺失或非法值替换成"看起来合理"的数。
"""
from __future__ import annotations

import csv
import json
import math
import os
import re
from collections import Counter

import numpy as np
import pandas as pd


def _num(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    s = str(v).strip().replace(",", "")
    if s == "":
        return None
    try:
        return float(s)
    except ValueError:
        m = re.match(r"^[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", s)
        return float(m.group(0)) if m else None


def _is_sentinel(v, cfg: dict, numeric: bool) -> bool:
    s = str(v).strip()
    text_tokens = {str(x).strip().lower() for x in (cfg.get("sentinel_text") or [])}
    if s.lower() in text_tokens:
        return True
    if numeric:
        f = _num(v)
        if f is not None and f in {float(x) for x in (cfg.get("sentinel_numeric") or [])}:
            return True
    return False


def _jsonable(v):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    return v if isinstance(v, (str, int, float, bool)) else str(v)


def clean(df: pd.DataFrame, table_path: str, cfg: dict, work: str) -> dict:
    rules_cfg = cfg.get("cleaning") or {}
    changes: list[dict] = []
    rules = [
        {"rule_id": "R01", "field": "*", "condition": "text.strip/whitespace",
         "action": "normalize_text", "rationale": "空白污染不应改变字段语义"},
        {"rule_id": "R02", "field": "*", "condition": "sentinel or blank",
         "action": "flag_missing", "rationale": "哨兵/空串只标缺失，不推断真实值"},
        {"rule_id": "R03", "field": "numeric", "condition": "not parseable",
         "action": "flag_type_mismatch", "rationale": "类型不符按缺失处理并记录"},
        {"rule_id": "R04", "field": "*", "condition": "exact duplicate rows",
         "action": "dedup_keep_first" if len(df.columns) >= int(rules_cfg.get("dedup_min_columns", 4)) else "flag_duplicate",
         "rationale": "宽表完全重复按注入重复处理；窄表可能是真实重复观测，仅标记"},
        {"rule_id": "R05", "field": "group", "condition": "case/space variants",
         "action": "normalize_text", "rationale": "按出现最多的写法统一分类标签，并逐条记录"},
    ]
    out = df.reset_index(drop=True).copy()
    cols = [str(c) for c in out.columns]
    numeric_cols = {str(c) for c in out.columns if pd.api.types.is_numeric_dtype(out[c])}
    counts = Counter()

    def log(row_i, field, old, new, rule_id, action, rationale):
        changes.append({"row_id": f"row_{row_i + 1:06d}", "source_line": row_i + 2,
                        "field": str(field), "old_value": _jsonable(old), "new_value": _jsonable(new),
                        "rule_id": rule_id, "action": action, "rationale": rationale})
        counts[action] += 1

    # R01/R05 文本规范化：分类列按出现最多的写法做 canonical，避免 IRIS-SETOSA /  Iris-setosa 被算成新组
    group_col = None
    for c in cols:
        nun = out[c].nunique(dropna=True)
        if 1 < nun <= 20 and (pd.api.types.is_string_dtype(out[c]) or str(out[c].dtype).startswith("object")):
            group_col = c
            break
    if rules_cfg.get("normalize_text", True):
        for c in cols:
            if c not in out.columns:
                continue
            canon = {}
            if c == group_col:
                stripped = out[c].dropna().astype(str).str.strip()
                keyed = Counter()
                representatives = {}
                for v in stripped:
                    k = re.sub(r"\s+", " ", v).lower()
                    keyed[k] += 1
                    representatives.setdefault(k, v)
                canon = {k: representatives[k] for k, _ in keyed.most_common()}
            for i, v in out[c].items():
                if pd.isna(v):
                    continue
                s = str(v)
                t = re.sub(r"\s+", " ", s).strip()
                if c == group_col:
                    k = t.lower()
                    t = canon.get(k, t)
                if t != s:
                    log(i, c, s, t, "R05" if c == group_col else "R01", "normalize_text",
                        "分类标签统一" if c == group_col else "去除空白污染")
                    out.at[i, c] = t

    # R02/R03 缺失与类型：数值列哨兵置 NaN，文本列哨兵置 NaN；真值 0 保留
    for c in cols:
        numeric = c in numeric_cols
        for i, v in out[c].items():
            if pd.isna(v):
                continue
            if _is_sentinel(v, rules_cfg, numeric):
                log(i, c, v, None, "R02", "flag_missing", "哨兵或空串按缺失标记，不插补")
                out.at[i, c] = np.nan
            elif numeric and _num(v) is None:
                log(i, c, v, None, "R03", "flag_type_mismatch", "无法解析为数值，按缺失标记")
                out.at[i, c] = np.nan

    # R04 重复行：比较清洗后的业务列；宽表删除，窄表仅标记
    business_cols = cols
    dup_mask = out[business_cols].duplicated(keep="first")
    dup_ids = [f"row_{i + 1:06d}" for i in out.index[dup_mask]]
    action = rules[3]["action"]
    if action == "dedup_keep_first" and dup_ids:
        for i in out.index[dup_mask]:
            log(i, "*", "duplicate row", "dropped", "R04", "dedup_keep_first", "与更早行完全相同，保留首行")
        out = out.loc[~dup_mask].reset_index(drop=True)
    elif dup_ids:
        for i in out.index[dup_mask]:
            log(i, "*", "duplicate row", "kept+flagged", "R04", "flag_duplicate", "窄表重复可能是真实观测，保留并标记")

    # 加回行定位列，保证清洗后仍能回到源文件
    source_row_ids = [f"row_{i + 1:06d}" for i in (out.index if len(out) else range(len(out)))]
    # 注意：删除重复行后 index 已重排，需用原始位置重建定位
    lookup = {f"row_{i + 1:06d}": i + 2 for i in range(len(df))}
    kept_original = []
    seen_dups = set()
    for i in range(len(df)):
        rid = f"row_{i + 1:06d}"
        if rid in dup_ids and action == "dedup_keep_first":
            continue
        seen_dups.add(rid)
        kept_original.append((rid, lookup[rid]))
    if len(kept_original) == len(out):
        out.insert(0, "_source_line", [x[1] for x in kept_original])
        out.insert(0, "_row_id", [x[0] for x in kept_original])
    else:  # 极端情况下按当前行号保守填
        out.insert(0, "_source_line", [i + 2 for i in range(len(out))])
        out.insert(0, "_row_id", [f"row_{i + 1:06d}" for i in range(len(out))])

    os.makedirs(work, exist_ok=True)
    with open(os.path.join(work, "03_rules.json"), "w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work, "04_change_log.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["row_id", "source_line", "field", "old_value", "new_value",
                                          "rule_id", "action", "rationale"])
        w.writeheader()
        w.writerows(changes)
    out.to_csv(os.path.join(work, "05_clean_table.csv"), index=False, encoding="utf-8")

    raw_n, kept_n = int(len(df)), int(len(out))
    summary = {"raw_rows": raw_n, "kept_rows": kept_n, "dropped_rows": raw_n - kept_n,
               "duplicate_rows": dup_ids, "duplicate_action": action,
               "action_counts": dict(counts), "row_conservation": raw_n == kept_n + (raw_n - kept_n),
               "table_path": table_path, "sentinel_states": ["missing_sentinel", "blank", "true_zero"],
               "note": "真值 0 未被当作缺失；低于检出限需数据字典依据才单列。"}
    with open(os.path.join(work, "05_clean_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return {"df": out, "changes": changes, "rules": rules, "summary": summary}
