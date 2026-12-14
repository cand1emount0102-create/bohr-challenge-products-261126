#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Skill 自测 —— 用构造好的"反面/边界"夹具证明脚本不是只在一种数据上碰巧能跑。

为什么要有它
------------
清洗脚本最常见的失败不是"报错"，而是"安静地做错"：单位换错 1000 倍、
去重把不同批次合并、编码读错变成乱码、表头重复导致列错位。
这些在真实案例里不一定出现，所以用夹具主动复现，逐项给结论。

夹具（全部在临时目录里生成，不写入仓库）：
  1. 单位换算：µg/mL → mg/L、ng/mL → mg/L，要求可逆（回滚误差 0）
  2. 去重策略：flag_only 时保留重复行并只登记，不删
  3. 编码：gb18030 编码的中文表头要能正确读出（不能靠 latin-1 强行读）
  4. 表头重复：两列同名 → 改名并留痕，不能静默覆盖
  5. 空表：只有表头 → 走 failed 分支，不产出假数据

用法
----
    python scripts/selftest.py            # 全部跑
    python scripts/selftest.py --keep     # 保留临时目录便于排查
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import clean_pipeline  # noqa: E402
from cleanlib import read_table, sha256  # noqa: E402

RESULTS: list[dict] = []


def _csv(path, header, rows, encoding="utf-8"):
    with open(path, "w", encoding=encoding, newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def _dict(path, units, bounds=None):
    json.dump({"units": units, "physical_bounds": bounds or {}},
              open(path, "w", encoding="utf-8"), ensure_ascii=False)


def check(cid, ok, detail):
    RESULTS.append({"check": cid, "pass": bool(ok), "detail": detail})
    print(f"  [{'PASS' if ok else 'FAIL'}] {cid}: {detail}")


def case_units(tmp):
    t, d, w, o = (os.path.join(tmp, f) for f in ("u.csv", "u.json", "uw", "uo"))
    _csv(t, ["sample", "conc"], [["S1", "3.2 µg/mL"], ["S2", "1500 ng/mL"], ["S3", "12"]])
    _dict(d, {"conc": "mg/L"}, {"conc": [0, 1000]})
    r = clean_pipeline.run(t, w, o, dictionary_path=d)
    um = json.load(open(os.path.join(o, "unit_mapping.json"), encoding="utf-8"))
    conv = um["conversions"]
    ok = (len(conv) == 2 and um["roundtrip"]["checked"] == um["roundtrip"]["passed"] == 2
          and abs(um["roundtrip"]["max_abs_error"]) < 1e-9)
    vals = {c["row_id"]: c["new"] for c in conv}
    ok = ok and vals.get(1) == "3.2" and vals.get(2) == "1.5"
    check("unit_conversion_reversible", ok,
          f"换算 {len(conv)} 次，回滚通过 {um['roundtrip']['passed']}，"
          f"结果 {vals}（期望 3.2 µg/mL→3.2、1500 ng/mL→1.5）")


def case_flag_only(tmp):
    t, w, o = (os.path.join(tmp, f) for f in ("d.csv", "dw", "do"))
    _csv(t, ["a", "b"], [["1", "x"], ["1", "x"], ["2", "y"]])
    r = clean_pipeline.run(t, w, o, dup_policy="flag_only")
    kept = len(r["clean_rows"])
    n_flag = r["accounting"]["n_duplicate_flagged_only"]
    ok = kept == 3 and n_flag == 1 and r["accounting"]["dropped"] == 0
    check("duplicate_flag_only", ok, f"保留 {kept} 行，标记重复 {n_flag} 行（不删除）")


def case_gb18030(tmp):
    t, w = os.path.join(tmp, "g.csv"), os.path.join(tmp, "gw")
    _csv(t, ["样品", "浓度"], [["S1", "3.5"], ["S2", "4.1"]], encoding="gb18030")
    ds = read_table(t)
    ok = ds["header"] == ["样品", "浓度"] and len(ds["rows"]) == 2
    check("encoding_gb18030", ok,
          f"实际编码 {ds['meta']['encoding'].get('encoding')}，表头 {ds['header']}")


def case_dup_header(tmp):
    t, w, o = (os.path.join(tmp, f) for f in ("h.csv", "hw", "ho"))
    _csv(t, ["a", "a", "b"], [["1", "2", "3"]])
    r = clean_pipeline.run(t, w, o)
    ren = r["values"]["header_renames"]
    ok = bool(ren) and r["header"] == ["a", "a_2", "b"]
    check("duplicate_header_renamed", ok, f"改名记录 {ren}，最终表头 {r['header']}")


def case_empty(tmp):
    t, w, o = (os.path.join(tmp, f) for f in ("e.csv", "ew", "eo"))
    _csv(t, ["a", "b"], [])
    try:
        r = clean_pipeline.run(t, w, o)
        kept = len(r["clean_rows"])
        check("empty_table", kept == 0 and r["accounting"]["raw"] == 0,
              f"空表处理为 kept={kept}（不产出假数据），raw=0")
    except Exception as e:
        check("empty_table", False, f"空表抛异常未处置: {type(e).__name__}: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", action="store_true")
    a = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="q1_selftest_")
    print(f"临时目录: {tmp}")
    print("\n[1] 单位换算可逆")
    case_units(tmp)
    print("\n[2] 去重策略 flag_only")
    case_flag_only(tmp)
    print("\n[3] gb18030 编码")
    case_gb18030(tmp)
    print("\n[4] 表头重复")
    case_dup_header(tmp)
    print("\n[5] 空表")
    case_empty(tmp)

    n_fail = sum(1 for r in RESULTS if not r["pass"])
    print(f"\n结果: {len(RESULTS) - n_fail}/{len(RESULTS)} 通过")
    if a.keep:
        print(f"临时目录已保留: {tmp}")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    if os.environ.get("Q1_SELFTEST_JSON"):
        json.dump(RESULTS, open(os.environ["Q1_SELFTEST_JSON"], "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
    sys.exit(0 if n_fail == 0 else 1)


if __name__ == "__main__":
    main()
