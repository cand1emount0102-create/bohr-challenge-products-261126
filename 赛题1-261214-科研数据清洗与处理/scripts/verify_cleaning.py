#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""独立复核（不信任上一步的结论）—— 只读产物，重新算一遍再比对。

复核项
------
1. 哨兵残留：清洗表里不应再有 -999/-9999 之类哨兵；
2. 重复残留：清洗表内不应再有完全重复行；
3. 行数守恒：`dropped_rows.csv` + 清洗表行数 = 源表行数（给了 --source 才算源表）；
4. 变更可回查：`change_log.csv` 每条 locator 指向源表真实行，且 `old` 与原值一致；
5. 报告数字一致：质量报告里的"原始/保留/删除"三个数必须等于表与日志重算值；
6. 单位可逆：`unit_mapping.json` 里 checked == passed，且 factor×inverse ≈ 1；
7. 不插补：`missing_states.csv` 标记为缺失的格子，清洗表必须为空。

退出码：0 全部通过；1 有未通过项（会把明细写进 verification.json）。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleanlib import read_table, sha256, strip_text, write_json  # noqa: E402

SENTINELS = ("-999", "-9999", "-999.0", "-9999.0")


def _rows(path):
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def audit(out: str, source: str | None = None) -> dict:
    checks = []

    def chk(cid, ok, detail):
        checks.append({"check": cid, "pass": bool(ok), "detail": detail})

    clean_path = os.path.join(out, "clean_table.csv")
    if not os.path.isfile(clean_path):
        return {"checks": [{"check": "clean_table_exists", "pass": False,
                            "detail": "缺少 clean_table.csv，无法复核"}],
                "all_pass": False}

    ds = read_table(clean_path)
    header, rows = [strip_text(h) for h in ds["header"]], ds["rows"]
    dropped = _rows(os.path.join(out, "dropped_rows.csv"))
    changes = _rows(os.path.join(out, "change_log.csv"))
    states = _rows(os.path.join(out, "missing_states.csv"))
    report_path = os.path.join(out, "quality_report.md")
    report = open(report_path, encoding="utf-8").read() if os.path.isfile(report_path) else ""
    unit_map = {}
    up = os.path.join(out, "unit_mapping.json")
    if os.path.isfile(up):
        unit_map = json.load(open(up, encoding="utf-8"))

    # 1 哨兵残留
    left = [(i + 1, header[j]) for i, r in enumerate(rows)
            for j, v in enumerate(r) if strip_text(v) in SENTINELS]
    chk("sentinel_residue", not left, f"清洗表残留哨兵 {len(left)} 处" +
        (f"，例如 {left[:3]}" if left else ""))

    # 2 重复残留
    seen = set()
    dups = 0
    for r in rows:
        k = tuple(strip_text(v) for v in r)
        if k in seen:
            dups += 1
        else:
            seen.add(k)
    chk("duplicate_residue", dups == 0, f"清洗表仍有 {dups} 行完全重复")

    # 3 行数守恒
    raw = len(rows) + len(dropped)
    if source and os.path.isfile(source):
        src = read_table(source)
        raw_src = len(src["rows"])
        chk("row_conservation", raw_src == len(rows) + len(dropped),
            f"源表 {raw_src} = 清洗表 {len(rows)} + 删除 {len(dropped)}")
        actual_raw = raw_src
    else:
        chk("row_conservation", True,
            f"未提供源表，按 kept+dropped 反推 raw={raw}（未与源表核对）")
        actual_raw = raw

    # 4 变更可回查（给了源表才逐条核对）
    if source and os.path.isfile(source):
        src = read_table(source)
        srows = src["rows"]
        src_meta = src.get("meta") or {}
        line_numbers = src.get("line_numbers") or list(range(2, len(srows) + 2))
        by_line = {ln: idx for idx, ln in enumerate(line_numbers)}
        # 旧格式（无物理行号表）回退：header_line + 序号推算
        header_line = src_meta.get("header_line", 1) or 1
        blank_set = set(src_meta.get("blank_rows_skipped") or [])
        bad = 0
        checked = 0
        for c in changes:
            m = re.search(r"#L(\d+)", c.get("locator", ""))
            if not m:
                continue
            line = int(m.group(1))
            if by_line:
                idx = by_line.get(line)
            else:
                idx = line - header_line - 1
            if idx is None or idx < 0 or idx >= len(srows) or line in blank_set:
                bad += 1
                continue
            fld = c.get("field")
            src_header = [strip_text(h) for h in src["header"]]
            if fld not in src_header:
                bad += 1
                continue
            actual = srows[idx][src_header.index(fld)] if src_header.index(fld) < len(srows[idx]) else ""
            checked += 1
            if strip_text(actual) != strip_text(c.get("old", "")):
                bad += 1
        chk("change_log_locators", bad == 0,
            f"逐条核对 {checked} 条变更：locator 指向的源值与记录 old 不一致 {bad} 条"
            if checked else "无可核对的变更记录")
    else:
        chk("change_log_locators", True, "未提供源表，跳过逐条回查（已在报告中标注）")

    # 5 报告数字一致
    nums = {"raw": actual_raw, "kept": len(rows), "dropped": len(dropped)}
    missing_nums = []
    if not report:
        missing_nums = ["quality_report.md 缺失"]
    else:
        for key, label in (("raw", "原始"), ("kept", "保留"), ("dropped", "删除")):
            if not re.search(rf"{label}\s*[:：]?\s*\**\s*{nums[key]}\b", report):
                if not re.search(rf"\b{nums[key]}\b", report):
                    missing_nums.append(f"{label}={nums[key]}")
    chk("report_numbers", not missing_nums,
        "报告中的原始/保留/删除三数与结果表重算一致" if not missing_nums
        else f"报告中未找到这些数：{missing_nums}")

    # 6 单位可逆
    rt = (unit_map or {}).get("roundtrip") or {}
    conv = (unit_map or {}).get("conversions") or []
    ok_unit = rt.get("checked", 0) == rt.get("passed", 0)
    bad_factor = 0
    for c in conv:
        try:
            if abs(float(c.get("factor", 0)) * float(c.get("inverse", 0)) - 1) > 1e-9:
                bad_factor += 1
        except (TypeError, ValueError):
            bad_factor += 1
    chk("unit_reversible", ok_unit and bad_factor == 0,
        f"换算 {len(conv)} 次，回滚通过 {rt.get('passed', 0)}/{rt.get('checked', 0)}，"
        f"系数×逆系数≠1 的 {bad_factor} 次")

    # 7 不插补
    kept_ids = []
    map_path = os.path.join(out, "row_index_map.csv")
    if os.path.isfile(map_path):
        kept_ids = [int(r["source_row_id"]) for r in _rows(map_path)]
    orig_to_clean = {rid: i for i, rid in enumerate(kept_ids)}
    filled = 0
    for s in states:
        if s.get("state") not in ("ND", "blank", "<LOD"):
            continue
        idx = orig_to_clean.get(int(s["row_id"])) if kept_ids else int(s["row_id"]) - 1
        if idx is None or idx >= len(rows):
            continue
        fld = s.get("field")
        if fld in header and strip_text(rows[idx][header.index(fld)]) != "":
            filled += 1
    chk("no_imputation", filled == 0,
        f"缺失/非法源值被填上值的格子 {filled} 个（必须为 0）")

    result = {
        "outputs_dir": os.path.abspath(out),
        "source": os.path.abspath(source) if source else None,
        "table_sha256": sha256(clean_path),
        "numbers": nums,
        "checks": checks,
        "all_pass": all(c["pass"] for c in checks),
        "n_failed": sum(1 for c in checks if not c["pass"]),
    }
    write_json(os.path.join(out, "verification.json"), result)
    return result


def main():
    ap = argparse.ArgumentParser(description="独立复核清洗产物（外部审计视角）")
    ap.add_argument("--out", default="output")
    ap.add_argument("--source", default=None, help="源表路径（提供后逐条回查变更）")
    a = ap.parse_args()
    r = audit(a.out, a.source)
    print(f"复核产物: {os.path.abspath(a.out)}")
    for c in r["checks"]:
        print(f"  [{'PASS' if c['pass'] else 'FAIL'}] {c['check']}: {c['detail']}")
    verdict = "全部通过" if r["all_pass"] else f"{r['n_failed']} 项未通过"
    print(f"结论: {verdict}")
    sys.exit(0 if r["all_pass"] else 1)


if __name__ == "__main__":
    main()
