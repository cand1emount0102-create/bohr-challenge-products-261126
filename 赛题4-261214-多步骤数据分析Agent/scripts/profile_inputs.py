#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Step 1/2：读取 case.json、定位契约、盘点表格与 SQLite，并推断分析角色。

设计要点：不假设文件名、不假设列名叫什么。所有候选路径都来自 case.json，
相对路径依次按 case 文件目录、--data-root、工作区根解析。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path

import pandas as pd

from contract_adapter import find_contract

TABLE_EXT = {".csv", ".tsv", ".txt", ".xls", ".xlsx", ".xlsm"}
DB_EXT = {".sqlite", ".sqlite3", ".db"}
PATH_HINT = re.compile(r"file|path|material|resource|input|data|url|附件|材料|数据", re.I)


class StageError(RuntimeError):
    """可被 pipeline 捕获并写成 failed 步骤的段级异常。"""


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _candidate_paths(node, out: list[str]) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            if isinstance(v, str) and PATH_HINT.search(str(k)) and _looks_like_path(v):
                out.append(v)
            else:
                _candidate_paths(v, out)
    elif isinstance(node, list):
        for v in node:
            _candidate_paths(v, out)
    elif isinstance(node, str) and _looks_like_path(node):
        out.append(node)


def _looks_like_path(s: str) -> bool:
    s = s.strip()
    return ("/" in s or "\\" in s) and bool(re.search(r"\.(csv|tsv|txt|xls|xlsx|sqlite|sqlite3|db|json|md)(\?|$)", s, re.I))


def resolve_path(raw: str, case_dir: str, data_root: str | None) -> str:
    p = Path(raw.strip())
    if p.is_absolute():
        return str(p)
    tries = [Path(case_dir) / p]
    if data_root:
        tries.append(Path(data_root) / p)
        tries.append(Path(data_root).parent / p)
    tries.append(Path.cwd() / p)
    for t in tries:
        if t.exists():
            return str(t.resolve())
    return str(tries[-1].resolve())


def collect_inputs(case: dict, case_path: str, data_root: str | None) -> dict:
    raw: list[str] = []
    _candidate_paths(case, raw)
    if isinstance(case.get("files"), dict):
        raw.extend(str(v) for v in case["files"].values())
    seen, paths = set(), []
    for s in raw:
        resolved = resolve_path(s, os.path.dirname(case_path), data_root)
        if resolved not in seen and os.path.isfile(resolved):
            seen.add(resolved)
            paths.append(resolved)
    tables, dbs, others = [], [], []
    for p in paths:
        ext = Path(p).suffix.lower()
        if ext in TABLE_EXT:
            tables.append(p)
        elif ext in DB_EXT:
            dbs.append(p)
        else:
            others.append(p)
    return {"tables": tables, "dbs": dbs, "others": others, "all": paths}


def read_table(path: str, encodings: list[str]) -> tuple[pd.DataFrame, str]:
    ext = Path(path).suffix.lower()
    if ext in (".xls", ".xlsx", ".xlsm"):
        try:
            df = pd.read_excel(path)
        except Exception as e:
            raise StageError(f"读取 Excel 失败：{type(e).__name__}: {e}")
        return df, "excel-engine"
    last = None
    for enc in encodings:
        try:
            df = pd.read_csv(path, encoding=enc, sep=None, engine="python")
            return df, enc
        except (UnicodeDecodeError, UnicodeError) as e:
            last = e
        except Exception as e:  # 分隔符猜测失败时退回逗号
            last = e
            try:
                df = pd.read_csv(path, encoding=enc)
                return df, enc + "+comma"
            except Exception as e2:
                last = e2
    raise StageError(f"表格编码/格式均无法解析：{type(last).__name__}: {last}")


def read_sqlite(path: str) -> dict:
    try:
        con = sqlite3.connect(path)
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        tables = {}
        for name in names:
            if name.startswith("sqlite_"):
                continue
            cols = [{"name": r[1], "type": r[2], "pk": bool(r[5])} for r in con.execute(f'PRAGMA table_info("{name}")')]
            n = con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            sample = pd.read_sql_query(f'SELECT * FROM "{name}" LIMIT 5', con)
            tables[name] = {"columns": cols, "n_rows": int(n), "sample": sample.astype(str).to_dict("records")}
        con.close()
        return {"path": path, "tables": tables}
    except Exception as e:
        raise StageError(f"数据库连接/查询失败（{type(e).__name__}）：{e}")


def infer_roles(df: pd.DataFrame, cfg: dict) -> dict:
    a = cfg.get("analysis") or {}
    cols = list(df.columns)
    low = {str(c).lower(): c for c in cols}
    group = None
    for h in a.get("group_hints") or []:
        if str(h).lower() in low:
            group = low[str(h).lower()]
            break
    if group is None:
        for c in cols:
            nun = int(df[c].nunique(dropna=True))
            if 1 < nun <= min(int(a.get("max_group_levels", 20)), max(2, len(df) // 5)):
                group = c
                break
    value = None
    for h in a.get("value_hints") or []:
        if str(h).lower() in low and pd.api.types.is_numeric_dtype(df[low[str(h).lower()]]):
            value = low[str(h).lower()]
            break
    if value is None and group is not None:
        nums = [c for c in cols if c != group and pd.api.types.is_numeric_dtype(df[c])]
        if nums:
            value = nums[0]
    if value is None:
        nums = [c for c in cols if pd.api.types.is_numeric_dtype(df[c])]
        if nums:
            value = nums[0]
    reason = []
    reason.append("按配置 group_hints 命中" if group in [low.get(str(h).lower()) for h in a.get("group_hints") or []] else "按低基数推断分组列")
    reason.append("按配置 value_hints 命中" if value in [low.get(str(h).lower()) for h in a.get("value_hints") or []] else "按数值类型推断分析列")
    return {"group": group, "value": value, "reason": "；".join(reason)}


def profile(case: dict, case_path: str, work: str, data_root: str | None, cfg: dict) -> dict:
    inputs = collect_inputs(case, case_path, data_root)
    if not inputs["tables"]:
        raise StageError("case.json 中未发现可读取的表格文件")
    table_path = inputs["tables"][0]
    df, encoding = read_table(table_path, cfg.get("encoding_candidates") or ["utf-8-sig", "utf-8", "gb18030", "latin-1"])
    if df.empty or len(df.columns) == 0:
        raise StageError(f"空表或只有表头：{table_path}")
    df = df.reset_index(drop=True)
    manifest = []
    for p in inputs["all"]:
        manifest.append({"path": p, "size": os.path.getsize(p), "sha256": sha256(p),
                         "role": "table" if p in inputs["tables"] else ("db" if p in inputs["dbs"] else "other")})
    profile_data = {
        "table": {"path": table_path, "encoding": encoding, "n_rows": int(len(df)), "n_cols": int(len(df.columns)),
                  "columns": [str(c) for c in df.columns],
                  "dtypes": {str(c): str(df[c].dtype) for c in df.columns},
                  "missing": {str(c): int(df[c].isna().sum()) for c in df.columns},
                  "nunique": {str(c): int(df[c].nunique(dropna=True)) for c in df.columns},
                  "first_rows": df.head(3).astype(str).to_dict("records")},
        "roles": infer_roles(df, cfg),
        "dbs": [],
        "uncertainty": [],
    }
    for p in inputs["dbs"]:
        try:
            profile_data["dbs"].append(read_sqlite(p))
        except StageError as e:
            profile_data["uncertainty"].append({"item": "sqlite", "reason": str(e), "action": "skip_db_stage"})
    os.makedirs(work, exist_ok=True)
    contract, src = find_contract(case)
    with open(os.path.join(work, "00_contract.json"), "w", encoding="utf-8") as f:
        json.dump({"source": src, "contract": contract}, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work, "01_manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    with open(os.path.join(work, "02_profile.json"), "w", encoding="utf-8") as f:
        json.dump(profile_data, f, ensure_ascii=False, indent=2)
    return {"df": df, "manifest": manifest, "profile": profile_data,
            "inputs": inputs, "contract": contract, "contract_source": src}
