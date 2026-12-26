#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""v7 M1：通用、只读、可审计的 SQLite 数据质量与结构查询引擎。

设计原则
- 只读连接 `mode=ro` + `PRAGMA query_only=ON`，绝不改写源库。
- 全量发现用户表/视图、字段、主键、行数、空值、不同值；结构、约束、QC 规则查询
  都真实执行并把 SQL / 绑定参数 / 返回行 / 状态写入 db_audit.json。
- 自动识别长表形式的 QC 规则（measure/参数/指标 + lower/min/下限 + upper/max/上限
  + 可选 unit/单位），规则与测量表同名字段参数化匹配，不硬编码 qc_limits/samples。
- 没有声明的约束、无可匹配规则、空库等写 not_applicable 及原因；损坏、缺失、锁库、
  查询失败写 failed/partial，并保留其他库/其他表的已得结果，绝不静默当成功。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
from pathlib import Path

SCHEMA_VERSION = "sqlite-audit-v7"
MAX_STORED_ROWS = 20
MAX_LOCATORS = 100


def qident(name) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def norm(value) -> str:
    return "".join(ch for ch in str(value).strip().lower() if ch.isalnum())


def _scalar(v):
    """把 sqlite 返回值转为严格 JSON 友好标量。"""
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        return {"encoding": "hex", "value": b.hex()}
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def _rowdict(row) -> dict:
    if isinstance(row, sqlite3.Row):
        return {k: row[k] for k in row.keys()}
    return dict(row)


def _as_num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f if math.isfinite(f) else None
    if isinstance(v, str):
        s = v.strip()
        if not s:
            return None
        try:
            f = float(s)
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None


def _sha256_file(path: str) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1024 * 1024), b""):
                h.update(block)
        return h.hexdigest()
    except Exception:
        return None


MEASURE_NAMES = {"measure", "measured", "analyte", "parameter", "param", "column", "columnname",
                 "field", "fieldname", "name", "test", "item", "indicator", "metric", "variable",
                 "property", "component", "feature", "measurement", "measurand", "指标", "项目",
                 "参数", "字段", "检测项目", "分析项", "变量"}
LOWER_NAMES = {"lower", "lowerlimit", "lowerbound", "low", "lo", "min", "minimum", "minvalue",
               "minval", "lsl", "lowervalue", "lowbound", "bottom", "acceptablemin", "expectedmin",
               "validmin", "lowerboundvalue", "下限", "下界", "最小值", "最低值", "下限值"}
UPPER_NAMES = {"upper", "upperlimit", "upperbound", "high", "hi", "max", "maximum", "maxvalue",
               "maxval", "usl", "uppervalue", "upbound", "top", "acceptablemax", "expectedmax",
               "validmax", "upperboundvalue", "上限", "上界", "最大值", "最高值", "上限值"}
UNIT_NAMES = {"unit", "units", "uom", "unitname", "measurementunit", "单位", "计量单位"}
RULE_TABLE_HINTS = ("qc", "limit", "spec", "threshold", "tolerance", "rule", "criter", "bound",
                    "range", "reference", "allowed", "accept", "质控", "规则", "限值", "标准",
                    "范围", "阈值", "判定")
MEASURE_TABLE_HINTS = ("sample", "measure", "observ", "reading", "record", "data", "result",
                       "log", "test", "assay", "sensor", "specimen", "站点", "样本", "测量",
                       "观测", "数据", "记录", "检测", "结果")


def _col_by_names(cols: list[dict], names: set[str]):
    for c in cols:
        if norm(c["name"]) in names:
            return c["name"]
    return None


def _pick_table_col(table: dict, names: set[str]):
    for c in table.get("columns") or []:
        if norm(c["name"]) in names:
            return c["name"]
    return None


class Runner:
    """集中执行并记录所有审计 SQL；不把失败伪装成空结果。"""

    def __init__(self):
        self.queries: list[dict] = []

    def run(self, con, sql: str, params=(), purpose: str = "", source_id: str = "",
            store: bool = True) -> tuple[list[dict], dict]:
        qid = f"q_{len(self.queries) + 1:04d}"
        rec = {"query_id": qid, "source_id": source_id, "purpose": purpose,
               "sql": " ".join(str(sql).split()), "params": [_scalar(p) for p in list(params)],
               "status": "ok"}
        try:
            cur = con.execute(sql, tuple(params))
            raw = cur.fetchall()
            desc = [d[0] for d in (cur.description or [])]
            rows = [dict(zip(desc, r)) for r in raw]
            rec["row_count"] = len(rows)
            if store:
                rec["rows_sample"] = [{str(k): _scalar(v) for k, v in r.items()}
                                      for r in rows[:MAX_STORED_ROWS]]
                if len(rows) > MAX_STORED_ROWS:
                    rec["rows_truncated"] = True
        except Exception as e:
            rows = []
            rec.update({"status": "failed", "error": f"{type(e).__name__}: {str(e)[:400]}",
                        "row_count": 0})
        self.queries.append(rec)
        return rows, rec


def _table_keys(table: dict) -> tuple[str, list[str], str]:
    """返回 (选择键表达式, 键结果列名, 定位方法)。"""
    if table.get("rowid_alias"):
        return f'{table["rowid_alias"]} AS "__audit_rowid__"', ["__audit_rowid__"], "rowid"
    if table.get("primary_key"):
        return ", ".join(qident(c) for c in table["primary_key"]), list(table["primary_key"]), "primary_key"
    return "", [], "ordinal"


def _locator(basename: str, table: str, method: str, keys: list[str], row: dict,
             ordinal: int | None = None) -> str:
    if method == "rowid":
        return f"{basename}#{table}#rowid={row.get('__audit_rowid__')}"
    if method == "primary_key":
        return f"{basename}#{table}#pk:" + ",".join(f"{k}={row.get(k)!r}" for k in keys)
    return f"{basename}#{table}#ordinal={ordinal}"


def _inspect_source(path: str, index: int, runner: Runner) -> dict:
    sid = f"db{index}"
    base = os.path.basename(path)
    src = {"source_id": sid, "path": path, "file_name": base, "tables": [],
           "declared_foreign_keys": [], "status": "ok", "issues": [],
           "rowid_join": "read_only_mode_ro"}
    if not os.path.isfile(path):
        src.update({"status": "failed", "error": "数据库文件不存在或不是普通文件（failed）"})
        src["issues"].append(src["error"])
        return src
    src["size_bytes"] = os.path.getsize(path)
    src["sha256"] = _sha256_file(path)
    con = None
    try:
        uri = Path(os.path.abspath(path)).as_uri() + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=1.5)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA busy_timeout=1500")
        integrity, irec = runner.run(con, "PRAGMA integrity_check(1)", purpose="SQLite 内置完整性检查",
                                     source_id=sid)
        src["integrity_check"] = {"status": "ok" if integrity and str(list(integrity[0].values())[0]).lower() == "ok" else "not_ok",
                                   "rows": integrity[:20], "query_id": irec["query_id"]}
        if src["integrity_check"]["status"] != "ok":
            src["status"] = "partial"
            src["issues"].append("SQLite integrity_check 未返回 ok")
        rows, mrec = runner.run(con, "SELECT type, name, sql FROM sqlite_master WHERE type IN ('table','view') "
                                      "AND name NOT LIKE 'sqlite_%' ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, name",
                                purpose="只读发现全部用户表/视图", source_id=sid)
        if mrec["status"] != "ok":
            raise RuntimeError(mrec.get("error", "sqlite_master 不可读"))
        src["sqlite_master_query_id"] = mrec["query_id"]
        for m in rows:
            tname, ttype, tsql = m["name"], m["type"], m["sql"]
            trec = {"name": tname, "type": ttype, "sql": tsql, "status": "ok",
                    "columns": [], "primary_key": [], "rowid_alias": None}
            try:
                info, irec2 = runner.run(con, f"PRAGMA table_info({qident(tname)})", purpose=f"字段清单 {tname}",
                                         source_id=sid)
                cols = []
                for c in sorted(info, key=lambda r: r.get("cid", 0)):
                    cols.append({"ordinal": c.get("cid"), "name": c["name"], "declared_type": c.get("type"),
                                 "not_null": bool(c.get("notnull")), "default": _scalar(c.get("dflt_value")),
                                 "primary_key_position": int(c.get("pk") or 0)})
                trec["columns"] = cols
                trec["primary_key"] = [c["name"] for c in sorted([c for c in cols if c["primary_key_position"] > 0],
                                                                  key=lambda c: c["primary_key_position"])]
                trec["table_info_query_id"] = irec2["query_id"]
                rc, rrec = runner.run(con, f"SELECT COUNT(*) AS n FROM {qident(tname)}", purpose=f"行数 {tname}",
                                      source_id=sid)
                trec["row_count"] = int(rc[0]["n"]) if rc else None
                trec["row_count_query_id"] = rrec["query_id"]
                if ttype == "table" and "WITHOUT ROWID" not in str(tsql or "").upper():
                    for alias in ("_rowid_", "rowid"):
                        rr, rrid = runner.run(con, f"SELECT {alias} AS __rid__ FROM {qident(tname)} LIMIT 1",
                                              purpose=f"检测 rowid 定位可用性 {tname}", source_id=sid)
                        if rrid["status"] == "ok":
                            trec["rowid_alias"] = alias
                            break
                for c in cols:
                    sc, screc = runner.run(
                        con,
                        f"SELECT SUM(CASE WHEN {qident(c['name'])} IS NULL THEN 1 ELSE 0 END) AS nulls, "
                        f"COUNT(DISTINCT {qident(c['name'])}) AS distinct_non_null FROM {qident(tname)}",
                        purpose=f"列空值/不同值 {tname}.{c['name']}", source_id=sid, store=False)
                    if screc["status"] == "ok" and sc:
                        c["null_count"] = int(sc[0].get("nulls") or 0)
                        c["distinct_non_null"] = int(sc[0].get("distinct_non_null") or 0)
                        c["stats_query_id"] = screc["query_id"]
                    else:
                        c["null_count"] = None
                        c["distinct_non_null"] = None
                        c["stats_error"] = screc.get("error")
                        trec["status"] = "partial"
                        src["status"] = "partial"
                        src["issues"].append(f"{tname}.{c['name']} 列概况失败：{screc.get('error')}")
                fk, frec = runner.run(con, f"PRAGMA foreign_key_list({qident(tname)})",
                                      purpose=f"声明的外键 {tname}", source_id=sid)
                trec["foreign_key_query_id"] = frec["query_id"]
                grouped: dict[int, dict] = {}
                for r in fk:
                    k = int(r.get("id", 0))
                    g = grouped.setdefault(k, {"table": tname, "id": k, "referenced_table": r.get("table"),
                                               "from": [], "to": [], "on_update": r.get("on_update"),
                                               "on_delete": r.get("on_delete")})
                    g["from"].append(r.get("from"))
                    g["to"].append(r.get("to"))
                for g in grouped.values():
                    src["declared_foreign_keys"].append(g)
            except Exception as e:
                trec["status"] = "failed"
                trec["error"] = f"{type(e).__name__}: {str(e)[:400]}"
                src["status"] = "partial"
                src["issues"].append(f"{tname} 概况失败：{trec['error']}")
            src["tables"].append(trec)
    except Exception as e:
        src["status"] = "failed"
        src["error"] = f"{type(e).__name__}: {str(e)[:400]}"
        src["issues"].append(src["error"])
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return src


def _table_map(src: dict) -> dict:
    return {t["name"]: t for t in src.get("tables") or []}


def _qc_checks(src: dict, con, runner: Runner, basename: str) -> list[dict]:
    checks: list[dict] = []
    sid = src["source_id"]
    tables = [t for t in src.get("tables") or [] if t.get("status") != "failed"]
    rule_tables = []
    for t in tables:
        cols = t.get("columns") or []
        measure = _pick_table_col(t, MEASURE_NAMES)
        lower = _pick_table_col(t, LOWER_NAMES)
        upper = _pick_table_col(t, UPPER_NAMES)
        hint = any(h in norm(t["name"]) for h in RULE_TABLE_HINTS)
        if measure and (lower or upper) and (hint or (lower and upper)):
            rule_tables.append((t, measure, lower, upper, _pick_table_col(t, UNIT_NAMES)))
    if not rule_tables:
        checks.append({"check_id": f"{sid}_qc_detection", "check_kind": "qc_range", "source_id": sid,
                       "status": "not_applicable", "reason": "未识别到含 measure/parameter 与 lower/upper 限值字段的规则表（not_applicable）",
                       "action": "profile_only"})
        return checks
    col_index: dict[str, list[tuple[str, str]]] = {}
    for t in tables:
        for c in t.get("columns") or []:
            col_index.setdefault(norm(c["name"]), []).append((t["name"], c["name"]))
    for rt, mcol, lcol, ucol, unitcol in rule_tables:
        rkey, rkeys, rmethod = _table_keys(rt)
        sel = (rkey + ", " if rkey else "") + "*"
        rules, qrec = runner.run(con, f"SELECT {sel} FROM {qident(rt['name'])} ORDER BY 1",
                                 purpose=f"读取 QC 规则表 {rt['name']}", source_id=sid)
        if qrec["status"] != "ok":
            checks.append({"check_id": f"{sid}_qc_rule_read", "check_kind": "qc_range", "source_id": sid,
                           "rule_table": rt["name"], "status": "failed", "reason": qrec.get("error"),
                           "action": "skip_qc_rules", "query_ids": [qrec["query_id"]]})
            continue
        if not rules:
            checks.append({"check_id": f"{sid}_qc_empty", "check_kind": "qc_range", "source_id": sid,
                           "rule_table": rt["name"], "status": "not_applicable",
                           "reason": "规则表存在但没有规则行", "action": "profile_only"})
            continue
        for ridx, rule in enumerate(rules, start=1):
            cid = f"{sid}_qc_{rt['name']}_{ridx:03d}"
            mv = rule.get(mcol)
            mstr = "" if mv is None else str(mv).strip()
            unit = rule.get(unitcol) if unitcol else None
            low, high = _as_num(rule.get(lcol)) if lcol else None, _as_num(rule.get(ucol)) if ucol else None
            bad_bound = []
            if low is None and lcol and rule.get(lcol) is not None and str(rule.get(lcol)).strip() != "":
                bad_bound.append(f"{lcol}={rule.get(lcol)!r} 不是有限数值")
            if high is None and ucol and rule.get(ucol) is not None and str(rule.get(ucol)).strip() != "":
                bad_bound.append(f"{ucol}={rule.get(ucol)!r} 不是有限数值")
            rule_loc = _locator(basename, rt["name"], rmethod, rkeys, rule, ordinal=ridx)
            rec = {"check_id": cid, "check_kind": "qc_range", "source_id": sid,
                   "rule_table": rt["name"], "rule_locator": rule_loc, "measure": mstr,
                   "unit": _scalar(unit), "lower": low, "upper": high,
                   "parameter_columns": {"measure": mcol, "lower": lcol, "upper": ucol, "unit": unitcol},
                   "action": "flag_only_never_modify_source", "status": "ok"}
            if not mstr:
                rec.update({"status": "not_applicable", "reason": "规则行 measure/参数名为空"})
                checks.append(rec)
                continue
            norm_m = norm(mstr)
            cands = col_index.get(norm_m, [])
            if not cands and "." in mstr:
                tn, cn = mstr.rsplit(".", 1)
                cands = [(t["name"], c["name"]) for t in tables for c in t.get("columns") or []
                         if t["name"] == tn and norm(c["name"]) == norm(cn)]
            # 规则表自身/另一规则表的字段不是测量列，优先排除。
            cands = [(tn, cn) for tn, cn in cands if tn not in {r[0]["name"] for r in rule_tables}]
            if not cands:
                rec.update({"status": "not_applicable",
                            "reason": f"未在任何测量表中找到与规则名 {mstr!r} 匹配的字段（not_applicable）",
                            "candidate_columns": []})
                checks.append(rec)
                continue
            def tscore(tn):
                n = norm(tn)
                return (2 if any(h in n for h in MEASURE_TABLE_HINTS) else 0,
                        -len(tn), tn)
            target_table, target_col = sorted(cands, key=lambda tc: tscore(tc[0]), reverse=True)[0]
            rec.update({"table": target_table, "column": target_col,
                        "candidate_columns": [f"{a}.{b}" for a, b in cands],
                        "resolution": "exact_normalized_column_name_match"})
            if bad_bound:
                rec.update({"status": "failed", "reason": "规则界限不可解析：" + "；".join(bad_bound),
                            "action": "skip_invalid_rule"})
                checks.append(rec)
                continue
            if low is None and high is None:
                rec.update({"status": "not_applicable", "reason": "该规则没有可用上下限，无法做越界查询"})
                checks.append(rec)
                continue
            if low is not None and high is not None and low > high:
                rec.update({"status": "failed", "reason": f"规则下限 {low} 大于上限 {high}，不执行越界查询"})
                checks.append(rec)
                continue
            tm = _table_map(src)[target_table]
            key_expr, keys, method = _table_keys(tm)
            sel_cols = ([key_expr] if key_expr else []) + [f"{qident(target_col)} AS __audit_value__"]
            # 选择键与目标值同名时上面会重复列名；目标列是主键的一部分时单独取别名仍不冲突。
            where = [f"{qident(target_col)} IS NOT NULL"]
            params: list = []
            clauses = []
            if low is not None:
                clauses.append(f"CAST({qident(target_col)} AS REAL) < ?")
                params.append(low)
            if high is not None:
                clauses.append(f"CAST({qident(target_col)} AS REAL) > ?")
                params.append(high)
            where.append("(" + " OR ".join(clauses) + ")")
            ordcol = tm.get("rowid_alias") or (qident(tm["primary_key"][0]) if tm.get("primary_key") else None)
            sql = f"SELECT {', '.join(sel_cols)} FROM {qident(target_table)} WHERE {' AND '.join(where)}"
            if ordcol:
                sql += f" ORDER BY {ordcol}"
            rows, q2 = runner.run(con, sql, params=params,
                                  purpose=f"参数化 QC 越界查询 {target_table}.{target_col}", source_id=sid)
            nonnull, q3 = runner.run(con, f"SELECT {qident(target_col)} AS __audit_value__ FROM {qident(target_table)} "
                                           f"WHERE {qident(target_col)} IS NOT NULL", purpose=f"数值可评估计数 {target_table}.{target_col}",
                                     source_id=sid, store=False)
            n_eval = sum(1 for r in nonnull if _as_num(r.get("__audit_value__")) is not None)
            n_invalid = len(nonnull) - n_eval
            flagged = []
            for r in rows:
                if _as_num(r.get("__audit_value__")) is None:
                    continue  # 非数值 CAST 为 0 的 SQLite 伪命中，不计越界
                flagged.append(r)
            n_out = len(flagged)
            locators = [_locator(basename, target_table, method, keys, r, ordinal=i + 1)
                        for i, r in enumerate(flagged[:MAX_LOCATORS])]
            rec.update({"status": "ok" if q2["status"] == "ok" and q3["status"] == "ok" else "failed",
                        "n_non_null": len(nonnull), "n_evaluated_numeric": n_eval,
                        "n_invalid_non_numeric": n_invalid, "out_of_range": n_out,
                        "out_of_range_ratio": (n_out / n_eval) if n_eval else None,
                        "locators": locators, "locators_truncated": n_out > MAX_LOCATORS,
                        "locator_method": method, "query_ids": [q2["query_id"], q3["query_id"]],
                        "sql": q2["sql"], "params": q2["params"], "action": "flag_only_never_modify_source"})
            if rec["status"] == "failed":
                rec["reason"] = q2.get("error") or q3.get("error")
            checks.append(rec)
    return checks


def _constraints(src: dict, con, runner: Runner, basename: str) -> list[dict]:
    out: list[dict] = []
    sid = src["source_id"]
    tables = [t for t in src.get("tables") or [] if t.get("status") != "failed"]
    for ti, t in enumerate(tables, start=1):
        cid = f"{sid}_pk_{ti:03d}"
        tn = t["name"]
        pk = t.get("primary_key") or []
        if not pk:
            out.append({"check_id": cid, "check_kind": "primary_key_uniqueness", "source_id": sid,
                        "table": tn, "status": "not_applicable",
                        "reason": "该表/视图没有声明 PRIMARY KEY；不把普通列猜成主键"})
            continue
        pk_expr = ", ".join(qident(c) for c in pk)
        sql = (f"SELECT {pk_expr}, COUNT(*) AS __audit_dupes__ FROM {qident(tn)} GROUP BY {pk_expr} "
               f"HAVING COUNT(*) > 1 ORDER BY __audit_dupes__ DESC")
        rows, q = runner.run(con, sql, purpose=f"重复主键组检查 {tn}", source_id=sid)
        out.append({"check_id": cid, "check_kind": "primary_key_uniqueness", "source_id": sid,
                    "table": tn, "primary_key": pk, "status": "ok" if q["status"] == "ok" else "failed",
                    "duplicate_groups": len(rows),
                    "duplicate_rows_excess": sum(int(r.get("__audit_dupes__", 0)) - 1 for r in rows),
                    "duplicate_keys_sample": [{k: _scalar(v) for k, v in r.items() if k != "__audit_dupes__"} for r in rows[:20]],
                    "query_ids": [q["query_id"]], "sql": q["sql"]})
    fks = src.get("declared_foreign_keys") or []
    if not fks:
        out.append({"check_id": f"{sid}_fk_none", "check_kind": "foreign_key_orphans", "source_id": sid,
                    "status": "not_applicable", "reason": "数据库没有声明任何 FOREIGN KEY；不推定业务关联"})
    tmap = _table_map(src)
    for fi, fk in enumerate(fks, start=1):
        cid = f"{sid}_fk_{fi:03d}"
        child = fk["table"]
        parent = fk.get("referenced_table")
        frm, to = list(fk.get("from") or []), list(fk.get("to") or [])
        rec = {"check_id": cid, "check_kind": "foreign_key_orphans", "source_id": sid,
               "child_table": child, "referenced_table": parent, "from": frm, "to": to,
               "on_delete": fk.get("on_delete"), "status": "ok"}
        if parent not in tmap or child not in tmap or not frm:
            rec.update({"status": "failed", "reason": "声明的外键引用了不存在的表/字段信息不完整"})
            out.append(rec)
            continue
        pt = tmap[parent]
        if len(to) != len(frm) or any(x in (None, "") for x in to):
            to = list(pt.get("primary_key") or [])
        if len(to) != len(frm):
            rec.update({"status": "not_applicable", "reason": "外键未写被引用列且父表无可用 PRIMARY KEY，无法解析连接列"})
            out.append(rec)
            continue
        child_cols = {norm(c["name"]) for c in tmap[child].get("columns") or []}
        parent_cols = {norm(c["name"]) for c in pt.get("columns") or []}
        if any(norm(x) not in child_cols for x in frm) or any(norm(x) not in parent_cols for x in to):
            rec.update({"status": "failed", "reason": "外键声明的 from/to 列在实际表中缺失"})
            out.append(rec)
            continue
        ranges = ", ".join(f"{qident(x)} AS __audit_fk_{i}__" for i, x in enumerate(frm))
        notnull = " AND ".join(f"c.{qident(x)} IS NOT NULL" for x in frm)
        join = " AND ".join(f"p.{qident(pc)} = c.{qident(cc)}" for cc, pc in zip(frm, to))
        sql = f"SELECT COUNT(*) AS __audit_n__ FROM {qident(child)} AS c WHERE {notnull} AND NOT EXISTS (SELECT 1 FROM {qident(parent)} AS p WHERE {join})"
        cnt, q1 = runner.run(con, sql, purpose=f"声明外键孤儿计数 {child} -> {parent}", source_id=sid)
        key_expr, keys, method = _table_keys(tmap[child])
        sel = ([f"c.{tm_key}" if False else key_expr] if key_expr else []) + [ranges]
        # 给子表键表达式加 c 别名（rowid 与列名均可用 c.<expr>）。
        if key_expr:
            if method == "rowid":
                sel[0] = f"c.{tmap[child]['rowid_alias']} AS \"__audit_rowid__\""
            else:
                sel[0] = ", ".join(f"c.{qident(k)} AS {qident(k)}" for k in keys)
        details_sql = (f"SELECT {', '.join(x for x in sel if x)} FROM {qident(child)} AS c WHERE {notnull} AND NOT EXISTS "
                       f"(SELECT 1 FROM {qident(parent)} AS p WHERE {join}) LIMIT {MAX_LOCATORS}")
        detail, q2 = runner.run(con, details_sql, purpose=f"外键孤儿行定位 {child} -> {parent}", source_id=sid)
        n = int(cnt[0]["__audit_n__"]) if cnt and q1["status"] == "ok" else None
        rec.update({"orphan_count": n, "n_child_rows": tmap[child].get("row_count"),
                    "locators": [_locator(basename, child, method, keys, r, ordinal=i + 1) for i, r in enumerate(detail)],
                    "query_ids": [q1["query_id"], q2["query_id"]], "sql": q1["sql"]})
        if q1["status"] != "ok" or q2["status"] != "ok":
            rec.update({"status": "failed", "reason": q1.get("error") or q2.get("error")})
        out.append(rec)
    return out


def _joinability(src: dict, con, runner: Runner) -> list[dict]:
    out: list[dict] = []
    sid = src["source_id"]
    tables = [t for t in src.get("tables") or [] if t.get("type") == "table" and t.get("status") != "failed"]
    if len(tables) < 2:
        return [{"check_id": f"{sid}_join_na", "check_kind": "cross_table_joinability", "source_id": sid,
                 "status": "not_applicable", "reason": "少于两个可读用户表，无跨表可连接性可查"}]
    found = 0
    for i in range(len(tables)):
        for j in range(i + 1, len(tables)):
            a, b = tables[i], tables[j]
            bcols = {norm(c["name"]): c["name"] for c in b.get("columns") or []}
            for ca in a.get("columns") or []:
                cb = bcols.get(norm(ca["name"]))
                if not cb:
                    continue
                found += 1
                cid = f"{sid}_join_{found:03d}"
                cola, colb = ca["name"], cb
                sql = (f"SELECT (SELECT COUNT(DISTINCT CAST({qident(cola)} AS TEXT)) FROM {qident(a['name'])} WHERE {qident(cola)} IS NOT NULL) AS left_distinct, "
                       f"(SELECT COUNT(DISTINCT CAST({qident(colb)} AS TEXT)) FROM {qident(b['name'])} WHERE {qident(colb)} IS NOT NULL) AS right_distinct, "
                       f"(SELECT COUNT(*) FROM (SELECT DISTINCT CAST({qident(cola)} AS TEXT) AS k FROM {qident(a['name'])} WHERE {qident(cola)} IS NOT NULL) x "
                       f"JOIN (SELECT DISTINCT CAST({qident(colb)} AS TEXT) AS k FROM {qident(b['name'])} WHERE {qident(colb)} IS NOT NULL) y ON x.k = y.k) AS overlap_distinct")
                rows, q = runner.run(con, sql, purpose=f"同名字段可连接性 {a['name']}.{cola} ↔ {b['name']}.{colb}: 去重交集/覆盖率",
                                     source_id=sid)
                rec = {"check_id": cid, "check_kind": "cross_table_joinability", "source_id": sid,
                       "table_a": a["name"], "column_a": cola, "table_b": b["name"], "column_b": colb,
                       "shared_column_name": True, "status": "ok" if q["status"] == "ok" and rows else "failed",
                       "join_method": "去重后 CAST AS TEXT 等值连接；结果为候选键，不主张业务因果",
                       "query_ids": [q["query_id"]], "sql": q["sql"]}
                if rec["status"] == "ok":
                    r = rows[0]
                    ld, rd, ov = int(r["left_distinct"]), int(r["right_distinct"]), int(r["overlap_distinct"])
                    rec.update({"left_distinct": ld, "right_distinct": rd, "overlap_distinct": ov,
                                "left_coverage": (ov / ld) if ld else None, "right_coverage": (ov / rd) if rd else None,
                                "joinable": ov > 0})
                else:
                    rec.update({"joinable": None, "reason": q.get("error") or "未返回结果"})
                out.append(rec)
    if found == 0:
        out.append({"check_id": f"{sid}_join_none", "check_kind": "cross_table_joinability", "source_id": sid,
                    "status": "not_applicable", "reason": "各用户表之间没有规范化后同名的字段，无法仅凭名字提出连接键"})
    return out


def audit_databases(db_paths: list[str], work: str, out: str) -> dict:
    runner = Runner()
    payload: dict = {"schema_version": SCHEMA_VERSION,
                     "engine": {"name": "db_audit.py", "read_only": True, "uri_mode": "ro", "pragma_query_only": True,
                                "dependencies": "Python 标准库 sqlite3", "sql_execution": "每次审计真实执行并留痕",
                                "max_stored_rows_per_query": MAX_STORED_ROWS, "max_locators": MAX_LOCATORS},
                     "status": "ok", "note": "", "sources": [], "qc_checks": [], "constraints": [],
                     "joinability": [], "queries": runner.queries}
    paths = list(db_paths or [])
    if not paths:
        payload.update({"status": "not_applicable", "note": "本案例未提供 SQLite 库；数据库结构/规则审计不适用，未伪造结果。"})
        payload["summary"] = {"n_databases": 0, "n_readable": 0, "n_tables": 0, "n_views": 0, "n_columns": 0,
                              "n_qc_rules": 0, "n_qc_out_of_range": 0, "n_qc_failed": 0, "n_declared_fks": 0,
                              "n_fk_orphans": 0, "n_pk_duplicate_groups": 0, "n_join_candidates": 0,
                              "n_joinable_pairs": 0, "n_not_applicable": 0}
    else:
        for idx, path in enumerate(paths, start=1):
            sid = f"db{idx}"
            src = _inspect_source(path, idx, runner)
            payload["sources"].append(src)
            if src.get("status") == "failed" or not src.get("tables") and src.get("status") != "ok":
                continue
            if not src.get("tables"):
                payload.setdefault("limitations", []).append({"item": f"{sid}.tables", "reason": "数据库可打开但没有用户表/视图", "status": "not_applicable"})
                continue
            con = None
            try:
                con = sqlite3.connect(Path(os.path.abspath(path)).as_uri() + "?mode=ro", uri=True, timeout=1.5)
                con.row_factory = sqlite3.Row
                con.execute("PRAGMA query_only=ON")
                base = os.path.basename(path)
                payload["qc_checks"].extend(_qc_checks(src, con, runner, base))
                payload["constraints"].extend(_constraints(src, con, runner, base))
                payload["joinability"].extend(_joinability(src, con, runner))
            except Exception as e:
                src["status"] = "failed"
                src["issues"].append(f"审计阶段异常：{type(e).__name__}: {str(e)[:300]}")
            finally:
                if con is not None:
                    try:
                        con.close()
                    except Exception:
                        pass
        bad_status = [c for c in payload["qc_checks"] + payload["constraints"] + payload["joinability"]
                      if c.get("status") == "failed"]
        if any(s.get("status") != "ok" for s in payload["sources"]) or bad_status:
            payload["status"] = "partial"
        sources = payload["sources"]
        alltables = [t for s in sources for t in s.get("tables") or [] if t.get("status") != "failed"]
        payload["summary"] = {"n_databases": len(paths), "n_readable": sum(1 for s in sources if s.get("status") != "failed"),
                              "n_tables": sum(1 for t in alltables if t.get("type") == "table"),
                              "n_views": sum(1 for t in alltables if t.get("type") == "view"),
                              "n_columns": sum(len(t.get("columns") or []) for t in alltables),
                              "n_qc_rule_tables": len({c.get("rule_table") for c in payload["qc_checks"] if c.get("rule_table")}),
                              "n_qc_rules": sum(1 for c in payload["qc_checks"] if c.get("check_id", "").find("_qc_") >= 0 and c.get("check_kind") == "qc_range" and c.get("measure") is not None),
                              "n_qc_evaluated": sum(1 for c in payload["qc_checks"] if c.get("status") == "ok"),
                              "n_qc_out_of_range": sum(int(c.get("out_of_range") or 0) for c in payload["qc_checks"]),
                              "n_qc_failed": sum(1 for c in payload["qc_checks"] if c.get("status") == "failed"),
                              "n_declared_fks": sum(len(s.get("declared_foreign_keys") or []) for s in sources),
                              "n_fk_orphans": sum(int(c.get("orphan_count") or 0) for c in payload["constraints"] if c.get("check_kind") == "foreign_key_orphans"),
                              "n_pk_duplicate_groups": sum(int(c.get("duplicate_groups") or 0) for c in payload["constraints"] if c.get("check_kind") == "primary_key_uniqueness"),
                              "n_join_candidates": sum(1 for c in payload["joinability"] if c.get("check_id") and c.get("table_a")),
                              "n_joinable_pairs": sum(1 for c in payload["joinability"] if c.get("joinable") is True),
                              "n_not_applicable": sum(1 for c in payload["qc_checks"] + payload["constraints"] + payload["joinability"] if c.get("status") == "not_applicable")}
    payload["queries"] = runner.queries
    payload["uncertainty"] = []
    for s in payload["sources"]:
        if s.get("status") != "ok":
            payload["uncertainty"].append({"item": f"sqlite:{s.get('source_id')}", "source": s.get("path"),
                                           "reason": s.get("error") or "; ".join(s.get("issues") or []) or "审计未全部成功",
                                           "action": "continue_with_other_sources_and_mark_partial"})
    for c in payload["qc_checks"] + payload["constraints"] + payload["joinability"]:
        if c.get("status") == "failed":
            payload["uncertainty"].append({"item": f"sqlite:{c.get('check_id')}", "reason": c.get("reason") or c.get("error") or "查询失败",
                                           "action": "retain_error_no_fabricated_result"})
    payload["checks"] = payload["qc_checks"]  # v4 兼容别名：旧调用方读取 checks/out_of_range
    payload["limitations"] = [{"item": c.get("check_id"), "reason": c.get("reason")} for c in payload["qc_checks"] + payload["constraints"] + payload["joinability"] if c.get("status") == "not_applicable"]
    os.makedirs(out, exist_ok=True)
    os.makedirs(work, exist_ok=True)
    for p in (os.path.join(work, "07_sqlite_checks.json"), os.path.join(work, "08_db_audit.json"),
              os.path.join(out, "sqlite_checks.json"), os.path.join(out, "db_audit.json")):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2, default=str)
    return payload
