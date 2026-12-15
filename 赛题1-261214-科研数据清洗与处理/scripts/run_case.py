#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""一条命令跑完整个案例：发现输入 → 盘点 → 清洗 → 报告 → 复跑一致性 → 复核 → result.json。

为什么要有编排脚本
------------------
题面要求"按记录复跑、逐字段核对"。把步骤散给 Agent 手工串，容易出现
"报告用内存值、表用另一遍算"的不一致；编排脚本保证**同一份输入、同一套规则、
顺序固定、无随机数**，并额外跑第二遍做确定性对比。

用法
----
    python scripts/run_case.py --input /input --work /app/work --out /app/output

    # 输入角色判错时可以覆盖
    python scripts/run_case.py --input /input --set table=Table_3.csv
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import string
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import align_contract  # noqa: E402
import clean_pipeline  # noqa: E402
import discover_inputs  # noqa: E402
import quality_report  # noqa: E402
import sqlite_source  # noqa: E402
import verify_cleaning  # noqa: E402
from cleanlib import read_table, sha256, write_json, write_text  # noqa: E402
from profile_table import load_json_maybe, load_struct_maybe, profile  # noqa: E402


def _roles(manifest: dict) -> dict:
    out = {}
    for role, path in (manifest.get("chosen") or {}).items():
        out[role] = path
    return out


def _run_once(roles: dict, work: str, out: str, csv_name="clean_table.csv",
              dup_policy="drop_exact", outlier_iqr_multiplier=3.0) -> dict:
    return clean_pipeline.run(roles.get("table"), work, out,
                              dictionary_path=roles.get("dictionary"),
                              metric_rules_path=roles.get("metric_rules"),
                              workorder_path=roles.get("workorder"),
                              csv_name=csv_name, dup_policy=dup_policy,
                              outlier_iqr_multiplier=outlier_iqr_multiplier)


def determinism_check(roles: dict, work: str, out: str, dup_policy="drop_exact",
                      outlier_iqr_multiplier=3.0) -> dict:
    """同输入跑第二遍到临时目录，逐字节比关键产物。这是"可复跑"的硬证据。"""
    w2 = os.path.join(work, "_rerun")
    o2 = os.path.join(out, "_rerun")
    if os.path.isdir(w2):
        shutil.rmtree(w2, ignore_errors=True)
    if os.path.isdir(o2):
        shutil.rmtree(o2, ignore_errors=True)
    try:
        _run_once(roles, w2, o2, dup_policy=dup_policy, outlier_iqr_multiplier=outlier_iqr_multiplier)
        files = ["clean_table.csv", "change_log.csv", "rules.yaml", "dropped_rows.csv"]
        same, detail = True, {}
        for f in files:
            p1, p2 = os.path.join(out, f), os.path.join(o2, f)
            if not (os.path.isfile(p1) and os.path.isfile(p2)):
                detail[f] = "missing"
                same = False
                continue
            h1, h2 = sha256(p1), sha256(p2)
            detail[f] = {"sha256": h1[:16], "same": h1 == h2}
            same &= h1 == h2
        return {"identical": same, "files": detail,
                "note": "管线无随机数、无时间戳写入；两次运行逐字节一致即视为可复跑"}
    except Exception as e:  # 复跑失败要如实报，不假装通过
        return {"identical": False, "error": f"{type(e).__name__}: {e}",
                "note": "第二遍复跑失败，确定性未获证"}
    finally:
        shutil.rmtree(w2, ignore_errors=True)
        shutil.rmtree(o2, ignore_errors=True)


RUN_NOTES = """# 使用与方法说明（本次运行，usage）

> 由 `scripts/run_case.py` 自动生成，只描述**本次真实运行**做过什么；
> 未触发的分支写"未触发"，不写成"已验证"。

## 1. 输入（按内容识别，不依赖文件名）
$inputs

契约来源：`$contract_source`（字段 $n_fields 个：$fields）

## 2. 执行的步骤与产物
| 步骤 | 命令 | 产物 |
|-|-|-|
| 发现输入 | `discover_inputs.py` | `$work/00_manifest.json`、`01_contract.json` |
| 字段盘点 | `profile_table.py` | `$work/profile.json`、`profile.csv` |
| 清洗 | `clean_pipeline.py` | `clean_table.csv`、`change_log.csv`、`dropped_rows.csv`、`duplicate_flags.csv`、`approx_duplicates.csv`、`primary_key_conflicts.csv`、`missing_states.csv`、`outlier_flags.csv`、`rules.yaml`、`unit_mapping.json`、`row_index_map.csv` |
| 质量报告 | `quality_report.py` | `quality_report.md`、`field_issues.csv`、`descriptive_stats.csv`、`figures/missing_rate_by_field.svg`、`$work/verification_report.json` |
| 复跑一致性 | 同上，跑第二遍 | `determinism` 字段 |
| 独立复核 | `verify_cleaning.py` | `verification.json`（外部审计视角） |
| 契约落位 | `align_contract.py` | `result.json`、`_contract_report.json` |

## 3. 关键结果
- 行数：原始 $raw → 保留 $kept → 删除 $dropped（守恒 $conserved）
- 缺失四态：ND $nd / <LOD $lod / 录入缺失 $blank / 真值0 $true_zero（**均未插补**）
- 改动单元格 $changes 个；标记异常 $flagged 条（只标记，不删除、不盖帽）
- 近似重复 $approx 组、主键冲突 $pk 组（只标记不合并）；日期时间归一改动 $date 个
- 一致性自检：$selfcheck
- 独立复核：$audit
- 复跑一致性：$determinism

## 4. 依赖与版本
$deps

## 5. 适用范围与边界
- **适用**：有数据字典（字段语义/单位/物理范围/QC 规则）、有清洗工单的**表格类**科研数据
  （CSV / TSV / XLSX / 记录型 JSON / SQLite；多 sheet 自动选主表；多个表文件分别清洗并列出）。
- **不适用**：统计建模与假设检验、图表美化、数据库运维、从原始仪器文件重建实验设计。
- 本 Skill **不做插补**、**不推断总体统计量**；缺失与非法值只转状态并留痕。
- 缺失三态语义存在 `missing_states.csv`（sidecar），清洗表本身保持数值列可直接进统计。
- 日期/时间只归一**无歧义**的格式为 ISO 8601，保留原时区、不假设时区；日/月顺序有歧义则保留原文。
- 近似重复与主键冲突**只标记不删除/不合并**；完全重复整行默认去重（可用 --duplicate-policy 改只标记）。$tables_note

## 6. 失败与异常处置
| 情况 | 处置 |
|-|-|
| 空表 / 只有表头 | `status=failed`，写明"无可处理数据"，不产出假表 |
| 整列缺失 | 保留列，全部登记为缺失态，标注该列当前不可用 |
| 编码乱码 | 逐编码试读（utf-8-sig/utf-8/gb18030/cp1252/latin-1），报告实际编码与替换字符数 |
| 表头重复/错位 | 报出重复列名，按位置重命名，并记入变更日志 |
| 主键冲突 | 只在"完全重复整行"时删除并留 locator；依据不足的近似重复只标记 |
| 单位不明 | 拒绝换算，保留原值，记 `unit_refused` |
| 文件损坏 / 权限不足 | 如实报错并 `status=partial`，说明读到哪一步、缺什么 |
| 依赖缺失（pandas/yaml） | YAML 用内置解析器兜底；缺 pandas 读 xlsx 时如实报 `tool_missing` 并建议降级 CSV |
| 标题/说明行在表头前 | 识别并跳过（原文入 manifest/snapshot），locator 仍按源文件物理行号 |
| 全空行 | 跳过并登记行号，不计入数据行数（raw 只统计数据行） |
| 多表 / 多 sheet | 主表走完整流程；其余表分别清洗到 `tables/<表名>/` 并在 result.json 的 additional_tables 列出 |

## 7. 复现命令
```bash
# 脚本位于本 SKILL.md 同目录的 scripts/ 下；若当前目录不是 Skill 目录，先定位它
SKILL_DIR="<SKILL.md 所在目录，通常 /skills/weekly-skill>"
python "$$SKILL_DIR/scripts/run_case.py" --input <输入目录> --work work --out output
```

## 8. 最小调用示例（示意，非正式案例结果）
```bash
python scripts/discover_inputs.py --input /input --work work
python scripts/clean_pipeline.py --table /input/Table.csv --dictionary /input/dict.json \\
    --metric-rules /input/rules.yaml --workorder /input/workorder.md --work work --out output
python scripts/quality_report.py --work work --out output --case /input/case.json
python scripts/align_contract.py --case /input/case.json --values work/values.json \\
    --out output/result.json
```
示意输出（**示例，不是本次或平台的得分**）：
```json
{"case_id": "<案例ID>", "status": "success", "cleaned_table": "clean_table.csv",
 "row_accounting": {"raw": 100, "kept": 96, "dropped": 4}}
```
"""


def write_run_notes(path: str, manifest: dict, res: dict, qres: dict, audit: dict,
                    det: dict, values: dict) -> str:
    inputs = "\n".join(
        f"- `{f['path']}`（{f['bytes']} B, sha256 `{f['sha256'][:16]}…`）→ 角色 **{f['role']}**"
        f"（置信度 {f['confidence']}，{f['why']}）"
        for f in manifest["files"])
    contract = manifest.get("contract") or {}
    fields = ", ".join(sorted(contract.keys())) if isinstance(contract, dict) else str(contract)
    acc = res["accounting"]
    v = qres["verification"]
    nums = v["numbers"]
    audit_txt = ("全部通过（%d 项）" % len(audit["checks"])) if audit.get("all_pass") else \
        ("未通过 %d 项：%s" % (audit.get("n_failed", 0),
                             ", ".join(c["check"] for c in audit["checks"] if not c["pass"])))
    det_txt = "两次运行逐字节一致" if det.get("identical") else \
        ("不一致/未获证：" + str(det.get("error") or det.get("files")))
    deps = (f"- Python {platform.python_version()} / {platform.system()} {platform.release()}\n"
            f"- 标准库：csv, json, decimal, statistics, hashlib, datetime, sqlite3\n"
            f"- 可选：pyyaml（读 YAML；缺失时用内置解析器兜底）、pandas+openpyxl（读 xlsx）\n"
            f"- 脚本与输入哈希：`run_manifest.json`；无随机数、无时间戳写入")
    extras = values.get("additional_tables") or []
    tables_note = ("\n- 额外表：" + "；".join(
        f"`{e.get('table')}`（保留 {e.get('kept')} 行，输出 `{e.get('cleaned_table')}`）" for e in extras)) if extras else ""
    date_n = len((values.get("datetime_records") or {}).get("converted") or [])
    text = string.Template(RUN_NOTES).substitute(
        inputs=inputs, contract_source=v.get("case_id") and "case.json" or "case.json",
        n_fields=len(contract) if isinstance(contract, dict) else 0, fields=fields,
        work="work", raw=acc["raw"], kept=acc["kept"], dropped=acc["dropped"],
        conserved=acc["conserved"], nd=nums.get("nd", 0),
        lod=nums.get("lod", 0), blank=nums.get("blank", 0),
        true_zero=nums["true_zero_cells"], changes=nums["changes"],
        flagged=nums["flagged_outliers"],
        approx=len(values.get("approx_duplicates") or []),
        pk=len(values.get("primary_key_conflicts") or []),
        date=date_n, tables_note=tables_note,
        selfcheck=f"{len(v['checks']) - v['n_failed']}/{len(v['checks'])} 通过",
        audit=audit_txt, determinism=det_txt, deps=deps)
    write_text(path, text)
    return path


def main():
    ap = argparse.ArgumentParser(description="跑完一个清洗案例并产出可复核结果")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--work", default="work")
    ap.add_argument("--out", default="output")
    ap.add_argument("--set", nargs="*", default=[], metavar="ROLE=PATH")
    ap.add_argument("--duplicate-policy", default="drop_exact",
                    choices=["drop_exact", "flag_only"])
    ap.add_argument("--outlier-iqr-multiplier", type=float, default=3.0)
    a = ap.parse_args()

    os.makedirs(a.work, exist_ok=True)
    os.makedirs(a.out, exist_ok=True)
    overrides = dict(kv.split("=", 1) for kv in a.set if "=" in kv)

    manifest = discover_inputs.discover(a.input, a.work, overrides)
    roles = _roles(manifest)
    # 工单可能写在 task.md 等任务说明里：没有单独工单文件时用 task 文档兜底
    if not roles.get("workorder") and roles.get("task"):
        roles["workorder"] = roles["task"]
        manifest.setdefault("chosen", {})["workorder"] = roles["task"]
        manifest["workorder_fallback"] = os.path.basename(roles["task"])

    # 没有可识别的表格时，如果给了 SQLite 库就从中导出一张表（只读、原样导出）
    sqlite_info = None
    if not roles.get("table") and roles.get("database"):
        try:
            meta = sqlite_source.inspect(roles["database"])
            chosen = sqlite_source.pick(meta, None)
            if chosen:
                sqlite_info = sqlite_source.export(roles["database"], chosen["table"], a.work)
                roles["table"] = sqlite_info["path"]
                manifest.setdefault("chosen", {})["table"] = sqlite_info["path"]
                print(f"[输入] 未发现 CSV/表格文件，已从 SQLite 导出表 `{chosen['table']}`"
                      f"（{sqlite_info['rows']} 行，NULL {sqlite_info['n_null_cells']} 个，原样导出）")
        except Exception as e:  # 库损坏/权限不足要如实报
            print(f"[输入] SQLite 读取失败：{type(e).__name__}: {e}", file=sys.stderr)

    if not roles.get("table"):
        write_json(os.path.join(a.out, "result.json"), {
            "case_id": manifest.get("case_id") or "unknown", "status": "failed",
            "summary": "输入目录中未找到可识别的表格文件，未执行清洗。",
            "uncertainty": [{"item": "input_table_missing",
                             "detail": "discover_inputs 未识别出 table 角色",
                             "resolved": False}]})
        print("失败：未识别出表格文件。请用 --set table=<文件名> 指定。", file=sys.stderr)
        sys.exit(2)

    # 空表守卫：宁可如实 failed，也不产出"看起来正常"的空结果
    try:
        _ds = read_table(roles["table"])
        if len(_ds["rows"]) == 0:
            write_json(os.path.join(a.out, "result.json"), {
                "case_id": manifest.get("case_id") or "unknown", "status": "failed",
                "summary": "表存在但没有数据行（仅表头或全空），无可清洗内容，未产出结果表。",
                "cleaned_table": None,
                "uncertainty": [{"item": "empty_table",
                                 "detail": "输入表数据行数为 0；按硬规则 H1/H8 不构造占位数据。",
                                 "resolved": False}]})
            print("失败：输入表没有数据行，已写 status=failed 的 result.json（未产出假表）。")
            sys.exit(0)
    except Exception as e:
        print(f"[输入] 预读表失败: {type(e).__name__}: {e}（继续，后续步骤会再报）", file=sys.stderr)

    # 盘点（只读，先看清再动手）
    dictionary_obj = load_struct_maybe(roles.get("dictionary"))
    rules_obj = load_struct_maybe(roles.get("metric_rules"))
    prof = profile(roles["table"], dictionary_obj, rules_obj)
    write_json(os.path.join(a.work, "profile.json"), prof)

    res = _run_once(roles, a.work, a.out, dup_policy=a.duplicate_policy,
                    outlier_iqr_multiplier=a.outlier_iqr_multiplier)
    case_obj = load_json_maybe(roles.get("case"))
    qres = quality_report.build(a.work, a.out, case_obj)

    # 同一输入目录里若有多个表文件：主表走完整流程，其余表分别清洗到 tables/<name>/
    extra_tables = []
    seen_tables = {os.path.abspath(roles["table"])}
    for f in manifest.get("files") or []:
        if f.get("role") != "table" or not f.get("abs"):
            continue
        apath = os.path.abspath(f["abs"])
        if apath in seen_tables or len(extra_tables) >= 6:
            continue
        seen_tables.add(apath)
        stem = os.path.splitext(os.path.basename(apath))[0]
        stem = "".join(ch if ch.isalnum() or ch in "-_.+" else "_" for ch in stem) or f"table{len(extra_tables)+1}"
        sub_out = os.path.join(a.out, "tables", stem)
        sub_work = os.path.join(a.work, "tables", stem)
        roles_e = dict(roles)
        roles_e["table"] = apath
        try:
            prof_e = profile(apath, dictionary_obj, rules_obj)
            write_json(os.path.join(sub_work, "profile.json"), prof_e)
            res_e = _run_once(roles_e, sub_work, sub_out, dup_policy=a.duplicate_policy,
                              outlier_iqr_multiplier=a.outlier_iqr_multiplier)
            qres_e = quality_report.build(sub_work, sub_out, case_obj)
            acc_e = res_e["accounting"]
            extra_tables.append({
                "table": f["path"], "cleaned_table": os.path.relpath(
                    os.path.join(sub_out, "clean_table.csv"), a.out).replace("\\", "/"),
                "quality_report": os.path.relpath(os.path.join(sub_out, "quality_report.md"), a.out).replace("\\", "/"),
                "raw": acc_e["raw"], "kept": acc_e["kept"], "dropped": acc_e["dropped"],
                "approx_duplicate_groups": len(res_e.get("approx_duplicates") or []),
                "primary_key_conflicts": len(res_e.get("primary_key_conflicts") or []),
                "checks_pass": qres_e["verification"]["all_pass"],
                "status": "success" if qres_e["verification"]["all_pass"] else "partial",
            })
        except Exception as e:  # 单表失败不掩盖，也不影响主表结果
            extra_tables.append({"table": f["path"], "status": "failed",
                                 "error": f"{type(e).__name__}: {e}"})

    det = determinism_check(roles, a.work, a.out, dup_policy=a.duplicate_policy,
                            outlier_iqr_multiplier=a.outlier_iqr_multiplier)
    audit = verify_cleaning.audit(a.out, roles.get("table"))

    # 把确定性与复核结论并入 values，再落位 result.json
    values = load_json_maybe(os.path.join(a.work, "values.json"))
    values["additional_tables"] = extra_tables
    values["statistics"] = values.get("descriptive_stats") or {}
    # 代码/运行清单：记录脚本哈希、Python/平台与输入哈希（可复现证据）
    skill_scripts = os.path.dirname(os.path.abspath(__file__))
    code_list = []
    for n in sorted(os.listdir(skill_scripts)):
        p_ = os.path.join(skill_scripts, n)
        if n.endswith(".py") and os.path.isfile(p_):
            code_list.append({"name": f"scripts/{n}", "sha256": sha256(p_), "bytes": os.path.getsize(p_)})
    values["code_manifest"] = code_list
    values["code"] = code_list
    run_manifest = {
        "random_seed": None,
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()}",
        "scripts": code_list,
        "inputs": [{"path": f["path"], "sha256": f["sha256"], "role": f["role"]}
                   for f in manifest.get("files") or []],
        "arguments": {"duplicate_policy": a.duplicate_policy,
                      "outlier_iqr_multiplier": a.outlier_iqr_multiplier},
        "note": "管线无随机数、无时间戳写入；同输入重复运行逐字节一致（见 determinism）",
    }
    write_json(os.path.join(a.out, "run_manifest.json"), run_manifest)
    values["run_manifest"] = "run_manifest.json"
    if extra_tables:
        u = values.setdefault("uncertainty", [])
        failed = [e for e in extra_tables if e.get("status") == "failed"]
        u.append({"item": "multiple_tables_processed_independently",
                  "detail": "输入目录含多个表文件：主表结果在根产物，其余表分别清洗到 tables/<表名>/，"
                            "未跨表合并（缺少跨表主键映射依据），表中关联需人工确认。",
                  "impact": f"额外表 {len(extra_tables)} 个", "resolved": False})
        if failed:
            values["status"] = "partial"
            u.append({"item": "additional_table_failed",
                      "detail": "；".join(f"{e['table']}: {e.get('error')}" for e in failed[:3]),
                      "impact": "额外表", "resolved": False})
    values["determinism"] = det
    values["verification"] = {**values.get("verification", {}), "audit": {
        "all_pass": audit.get("all_pass"), "n_failed": audit.get("n_failed"),
        "checks": audit.get("checks")}}
    if not det.get("identical") or not audit.get("all_pass"):
        values["status"] = "partial"
        u = values.setdefault("uncertainty", [])
        if not det.get("identical"):
            u.append({"item": "determinism", "detail": "两次运行未逐字节一致",
                      "resolved": False})
        if not audit.get("all_pass"):
            u.append({"item": "external_audit",
                      "detail": "独立复核有未通过项：" + ", ".join(
                          c["check"] for c in audit["checks"] if not c["pass"]),
                      "resolved": False})
    write_json(os.path.join(a.work, "values.json"), values)
    write_run_notes(os.path.join(a.out, "usage.md"), manifest, res, qres, audit, det, values)

    skip = {"result.json"}
    artifacts = sorted(os.path.relpath(os.path.join(b, n), a.out).replace("\\", "/")
                       for b, _, ns in os.walk(a.out) for n in ns if n not in skip)
    # usage.md 之后再算 artifacts，保证它自己也在清单里；同时回写 values，防止契约
    # 的 artifacts 字段被清洗阶段的旧清单覆盖
    values["artifacts"] = artifacts
    write_json(os.path.join(a.work, "values.json"), values)
    result, report = align_contract.build(
        {**load_json_maybe(roles.get("case") or ""), "__path__": roles.get("case") or ""},
        values, a.out, artifacts)
    write_json(os.path.join(a.out, "result.json"), result)
    write_json(os.path.join(a.work, "_contract_report.json"), report)

    acc = res["accounting"]
    print(f"== 运行完成 ==")
    print(f"  行数 {acc['raw']} → {acc['kept']}（删 {acc['dropped']}，守恒 {acc['conserved']}）")
    print(f"  变更 {len(res['changes'])} 条；缺失状态 {len(res['states'])} 条；异常标记 {len(res['outliers'])} 条；"
          f"近似重复 {len(res.get('approx_duplicates') or [])} 组；主键冲突 {len(res.get('primary_key_conflicts') or [])} 组")
    if extra_tables:
        print(f"  额外表：{len(extra_tables)} 个（输出 tables/<表名>/，未跨表合并）")
    print(f"  一致性自检 {len(qres['checks']) - qres['verification']['n_failed']}/"
          f"{len(qres['checks'])}；独立复核 {'通过' if audit['all_pass'] else '未通过'}；"
          f"复跑一致 {det.get('identical')}")
    print(f"  result.json 契约字段 {len(report['filled'])} 落位 / "
          f"{len(report['defaulted_by_type'])} 默认 / {len(report['unresolved'])} 未解析")
    print(f"  产物目录 {os.path.abspath(a.out)}")


if __name__ == "__main__":
    main()
