#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 SQLite 库里的表取出成 CSV —— 让"数据库字段"这类输入也能进入同一条清洗管线。

为什么需要
----------
有的案例给的是 `.sqlite` 库而不是 CSV（题面明确"数据库字段"在覆盖范围内）。
本脚本只做"如实导出 + 结构记录"，不做任何清洗判断：
- 列出所有表、行数、列名与声明类型；
- 默认选"行数最多且至少有一列数值型"的表（可用 `--table` 指定）；
- 导出时保留原始值（NULL 导出为空串，让后续四态判定接管）；
- 记下 `sqlite_manifest.json`（表、行数、列类型、是否有主键），供报告引用。

用法
----
    python scripts/sqlite_source.py --db /input/lab.sqlite --work work
    python scripts/sqlite_source.py --db /input/lab.sqlite --work work --table measurements
"""
from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleanlib import sha256, write_json  # noqa: E402

NUMERIC_HINTS = ("INT", "REAL", "NUM", "DEC", "FLOAT", "DOUBLE")


def inspect(db_path: str) -> dict:
    con = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        tables = []
        for n in names:
            cols = [{"name": r[1], "type": r[2] or ""}
                    for r in con.execute(f'PRAGMA table_info("{n}")')]
            try:
                cnt = con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]
            except sqlite3.DatabaseError:
                cnt = None
            tables.append({"table": n, "rows": cnt, "columns": cols,
                           "n_numeric_columns": sum(
                               1 for c in cols if any(h in c["type"].upper() for h in NUMERIC_HINTS))})
        return {"db": os.path.abspath(db_path), "sha256": sha256(db_path), "tables": tables}
    finally:
        con.close()


def pick(meta: dict, wanted: str | None) -> dict | None:
    if wanted:
        for t in meta["tables"]:
            if t["table"] == wanted:
                return t
        return None
    cands = [t for t in meta["tables"] if (t["rows"] or 0) > 0]
    if not cands:
        return None
    cands.sort(key=lambda t: ((t["n_numeric_columns"] > 0), t["rows"]), reverse=True)
    return cands[0]


def export(db_path: str, table: str, work: str) -> dict:
    con = sqlite3.connect(f"file:{os.path.abspath(db_path)}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        cur = con.execute(f'SELECT * FROM "{table}"')
        header = [d[0] for d in cur.description]
        rows = []
        nulls = 0
        for rec in cur:
            out = []
            for v in tuple(rec):
                if v is None:
                    nulls += 1
                    out.append("")          # NULL → 空，交给四态判定（不当 0、不插补）
                else:
                    out.append(str(v))
            rows.append(out)
    finally:
        con.close()

    os.makedirs(work, exist_ok=True)
    path = os.path.join(work, f"from_sqlite_{table}.csv")
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return {"table": table, "path": os.path.abspath(path), "rows": len(rows),
            "columns": header, "n_null_cells": nulls,
            "note": "NULL 导出为空串；未做任何值转换或插补"}


def main():
    ap = argparse.ArgumentParser(description="导出 SQLite 表为 CSV（只读，不改库）")
    ap.add_argument("--db", required=True)
    ap.add_argument("--work", default="work")
    ap.add_argument("--table", default=None)
    a = ap.parse_args()
    if not os.path.isfile(a.db):
        print(f"错误：找不到数据库 {a.db}", file=sys.stderr)
        sys.exit(2)
    try:
        meta = inspect(a.db)
    except sqlite3.DatabaseError as e:
        print(f"错误：数据库无法打开或已损坏（{e}）", file=sys.stderr)
        sys.exit(2)

    chosen = pick(meta, a.table)
    if chosen is None:
        print("错误：库中没有可用表（或指定的表不存在）。可选表："
              + ", ".join(t["table"] for t in meta["tables"]), file=sys.stderr)
        sys.exit(2)

    info = export(a.db, chosen["table"], a.work)
    meta["chosen"] = info
    meta["note"] = ("选表规则：行数最多且至少一列数值型；可用 --table 指定。"
                    "导出仅做 NULL→空 的表示转换，其余原样保留。")
    write_json(os.path.join(a.work, "sqlite_manifest.json"), meta)

    print(f"库: {os.path.basename(a.db)}  表 {len(meta['tables'])} 个")
    for t in meta["tables"]:
        mark = "*" if t["table"] == chosen["table"] else " "
        print(f" {mark} {t['table']:<24} 行 {str(t['rows']):>7}  列 {len(t['columns'])}  "
              f"数值列 {t['n_numeric_columns']}")
    print(f"已导出: {info['path']}（{info['rows']} 行，NULL 单元格 {info['n_null_cells']} 个）")


if __name__ == "__main__":
    main()
