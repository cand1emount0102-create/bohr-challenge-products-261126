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
  6. 近似重复与主键冲突：单位写法不同但归一后相同只标记；主键重复但值不同只标记
  7. 单位不明/未登记：拒绝换算；清洗表保留数值（去后缀）、原值与单位登记 refused/change_log
  8. 日期时间：无歧义格式归一为 ISO 8601；日/月顺序有歧义则保留原文并登记拒绝
  9. 标题说明行与全空行：跳过但不丢 locator（仍按源文件物理行号回查）
 10. 无 PyYAML 的 YAML 兜底解析 + 多写法数据字典归一
 11. 同量纲双向换算（mg/L、µg/L、mg/m³、µg/m³、µg/mL 任意方向）
 12. 输入发现：带 qc/precision/units 等词的数据表仍判 table（不被误判为字典/规则）
 13. 字典未写单位时从表头括号（如 "conc (mg/L)"）兜底提取目标单位
 14. 标识列保留前导零（"001" 不被数值化成 1，不进数值异常/统计）
 15. UTF-16（BOM）与无 BOM UTF-16 文件可正确解码
 16. Unicode 科学计数（1.2×10⁻³、1.2 x 10^-3）与括号单位（12.5 (mg/L)）解析
 17. 单位列（每行 unit 列）在单测量列时生效，双向换算并留痕
 18. 契约组合写法（file_map + fields）可归一并落位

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
import align_contract  # noqa: E402
import clean_pipeline  # noqa: E402
import discover_inputs  # noqa: E402
import profile_table  # noqa: E402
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



def case_approx_and_pk(tmp):
    t, d, w, o = (os.path.join(tmp, f) for f in ("ap.csv", "ap.json", "apw", "apo"))
    _csv(t, ["sample", "conc"], [["S1", "10"], ["S1", "12"],
                                 ["S2", "3.2 µg/mL"], ["S2", "3.2 ug/mL"]])
    json.dump({"units": {"conc": "mg/L"}, "physical_bounds": {"conc": [0, 1000]},
               "primary_key": "sample"},
              open(d, "w", encoding="utf-8"), ensure_ascii=False)
    r = clean_pipeline.run(t, w, o, dictionary_path=d)
    approx = r["approx_duplicates"]
    pk = r["primary_key_conflicts"]
    ok = (len(approx) == 1 and approx[0]["row_ids"] == [3, 4]
          and len(pk) == 1 and pk[0]["key_value"] == "S1" and pk[0]["row_ids"] == [1, 2]
          and r["accounting"]["dropped"] == 0)
    check("approx_dup_and_pk_conflict_flag_only", ok,
          f"近似重复组 {[(g['row_ids'], g['fields_diff']) for g in approx]}；"
          f"主键冲突 {[(g['key_value'], g['row_ids']) for g in pk]}；未删除任何行")


def case_unit_refused(tmp):
    t, d, w, o = (os.path.join(tmp, f) for f in ("ur.csv", "ur.json", "urw", "uro"))
    _csv(t, ["sample", "conc", "age"], [["S1", "3.2 lbs", "3.2 µg/mL"], ["S2", "12", "7"]])
    json.dump({"units": {"conc": "mg/L"}}, open(d, "w", encoding="utf-8"), ensure_ascii=False)
    r = clean_pipeline.run(t, w, o, dictionary_path=d)
    refused = r["unit_records"]["refused"]
    reasons = {str(x["reason"]) for x in refused}
    row0 = r["clean_rows"][0]
    ch = r["changes"]
    ok = (len(refused) == 2 and any("未登记" in x or "跨量纲" in x for x in reasons)
          and "target_unit_unknown" in reasons
          and row0[1] == "3.2" and row0[2] == "3.2"          # 清洗表保持数值，不留单位文本
          and all(x["value"].endswith(("lbs", "µg/mL")) or "µg/mL" in x["value"] for x in refused)
          and len(ch) == 2 and all(c["action"] == "strip_unit_unconverted" for c in ch))
    check("unit_unknown_refused_keeps_numeric_and_logs", ok,
          f"拒绝 {len(refused)} 处（原因 {sorted(reasons)}）；清洗表保留数值 {row0[1:]}；"
          f"原件与后缀登记在 unit_mapping.refused / change_log")


def case_datetime(tmp):
    t, w, o = (os.path.join(tmp, f) for f in ("dt.csv", "dtw", "dto"))
    _csv(t, ["sample", "when"], [["S1", "2024/1/5"], ["S2", "2024-01-06 08:30"],
                                 ["S3", "05/01/2024"], ["S4", "2024年2月3日"]])
    r = clean_pipeline.run(t, w, o)
    dr = r["datetime_records"]
    got = [row[1] for row in r["clean_rows"]]
    ok = (len(dr["converted"]) == 3 and len(dr["refused"]) == 1
          and dr["refused"][0]["reason"] == "ambiguous_day_month_order"
          and got == ["2024-01-05", "2024-01-06T08:30:00", "05/01/2024", "2024-02-03"])
    check("datetime_iso_or_refuse_ambiguous", ok,
          f"归一 {len(dr['converted'])} 个、拒绝 {len(dr['refused'])} 个；清洗后 {got}")


def case_preamble_blank(tmp):
    t, w, o = (os.path.join(tmp, f) for f in ("pb.csv", "pbw", "pbo"))
    with open(t, "w", encoding="utf-8", newline="") as fh:
        fh.write("Published aggregate table (replica)\nSample,conc\nS1,-999\n\nS2,3.5\n")
    r = clean_pipeline.run(t, w, o)
    meta = r["table_meta"]
    ch = [c for c in r["changes"] if c["rule_id"] == "R03"]
    ok = (meta.get("header_line") == 2 and len(meta.get("preamble") or []) == 1
          and meta.get("blank_rows_skipped") == [4] and r["accounting"]["raw"] == 2
          and ch and ch[0]["locator"].endswith("#L3#conc"))
    check("preamble_blank_rows_keep_physical_locator", ok,
          f"表头行 {meta.get('header_line')}，说明行 {len(meta.get('preamble') or [])}，"
          f"空行 {meta.get('blank_rows_skipped')}，raw={r['accounting']['raw']}，"
          f"变更 locator={ch[0]['locator'] if ch else None}")


def case_yaml_and_dict_schema(tmp):
    yaml_text = ("metrics:\n  conc: {unit: mg/L, bounds: [0, 500]}\n"
                 "fault_tokens:\n  sentinel: [\"-999\"]\n")
    obj = profile_table.mini_yaml_load(yaml_text)
    tokens = profile_table.collect_tokens(obj)
    bounds = profile_table.collect_bounds({}, obj)
    units = profile_table.collect_units({}, obj)
    d2 = {"fields": {"sample": {"role": "id", "primary_key": True},
                     "conc": {"unit": "mg/L", "range": [0, 500]}},
          "qc_rules": [{"rule": "sentinel_-999_is_missing", "tokens": ["-999"]}]}
    nd = profile_table.normalize_dictionary(d2)
    yp = os.path.join(tmp, "d.yaml")
    open(yp, "w", encoding="utf-8").write(
        "units:\n  conc: mg/L\nphysical_bounds:\n  conc: [0, 500]\nprimary_key: sample\n")
    loaded = profile_table.load_struct_maybe(yp)
    ok = (obj.get("metrics", {}).get("conc", {}).get("unit") == "mg/L"
          and tokens.get("sentinel") == ["-999"] and bounds.get("conc") == [0.0, 500.0]
          and units.get("conc") == "mg/L"
          and nd["units"].get("conc") == "mg/L" and nd["bounds"].get("conc") == [0.0, 500.0]
          and nd["primary_key"] == "sample" and nd["tokens"].get("sentinel") == ["-999"]
          and loaded.get("units", {}).get("conc") == "mg/L")
    check("yaml_fallback_and_dict_schema", ok,
          f"内置YAML解析 tokens={tokens} bounds={bounds}；字典 schema 归一 pk={nd['primary_key']}")

def case_bidirectional_units(tmp):
    t, d, w, o = (os.path.join(tmp, f) for f in ("bi.csv", "bi.json", "biw", "bio"))
    _csv(t, ["sample", "a", "b"],
         [["S1", "2.5 mg/m3", "250 µg/L"], ["S2", "500 µg/m3", "12.5 ug/mL"]])
    json.dump({"units": {"a": "µg/m³", "b": "mg/L"}},
              open(d, "w", encoding="utf-8"), ensure_ascii=False)
    r = clean_pipeline.run(t, w, o, dictionary_path=d)
    um = r["unit_records"]
    got = [row[1:] for row in r["clean_rows"]]
    ok = (len(um["conversions"]) == 3 and um["roundtrip"]["passed"] == 3
          and got == [["2500.0", "0.25"], ["500", "12.5"]])
    check("unit_conversion_bidirectional", ok,
          f"换算 {len(um['conversions'])} 次、回滚通过 {um['roundtrip']['passed']}；"
          f"清洗表 {got}（期望 2.5 mg/m3→2500 ug/m3、250 ug/L→0.25 mg/L）")


def case_table_with_qc_words(tmp):
    root = os.path.join(tmp, "disc")
    inp = os.path.join(root, "input")
    os.makedirs(inp, exist_ok=True)
    _csv(os.path.join(inp, "measurements.csv"),
         ["sample", "qc_flag", "precision", "units", "range_flag"],
         [["S1", "ok", "0.01", "mg/L", "in"], ["S2", "ok", "0.02", "mg/L", "out"]])
    json.dump({"fields": {"sample": {"role": "id"}, "value": {"unit": "mg/L"}}, "units": {"value": "mg/L"}},
              open(os.path.join(inp, "my_dictionary.json"), "w", encoding="utf-8"), ensure_ascii=False)
    open(os.path.join(inp, "qc_rules.yaml"), "w", encoding="utf-8").write(
        "metrics:\n  value: {unit: mg/L, bounds: [0, 100]}\nfault_tokens:\n  sentinel: [\"-999\"]\n")
    open(os.path.join(inp, "workorder.md"), "w", encoding="utf-8").write(
        "# 工单\n- W1 缺失四态\n- W2 重复记录\n")
    m = discover_inputs.discover(inp, os.path.join(root, "work"))
    chosen = {k: os.path.basename(v) for k, v in m["chosen"].items()}
    ok = (chosen.get("table") == "measurements.csv"
          and chosen.get("dictionary") == "my_dictionary.json"
          and chosen.get("metric_rules") == "qc_rules.yaml"
          and chosen.get("workorder") == "workorder.md")
    check("discover_table_not_hijacked_by_keywords", ok, f"chosen={chosen}")


def case_header_unit_fallback(tmp):
    t, d, w, o = (os.path.join(tmp, f) for f in ("hu.csv", "hu.json", "huw", "huo"))
    _csv(t, ["sample", "conc (mg/L)"], [["S1", "1500 µg/L"], ["S2", "2 mg/L"]])
    json.dump({"fields": {"sample": {"role": "id"}}, "note": "no units declared"},
              open(d, "w", encoding="utf-8"), ensure_ascii=False)
    r = clean_pipeline.run(t, w, o, dictionary_path=d)
    got = [row[1] for row in r["clean_rows"]]
    ok = (got == ["1.5", "2"] and len(r["unit_records"]["conversions"]) == 1
          and r["unit_records"]["conversions"][0]["dst_unit"] == "mg/L")
    check("header_unit_fallback", ok, f"清洗表 {got}（期望 1500 µg/L→1.5 mg/L）")


def case_id_leading_zero(tmp):
    t, d, w, o = (os.path.join(tmp, f) for f in ("id.csv", "id.json", "idw", "ido"))
    _csv(t, ["sample_id", "value", "station"],
         [["001", "10.5", "007"], ["002", "12.0", "008"], ["003", "-999", "009"]])
    json.dump({"units": {"value": "mg/L"}}, open(d, "w", encoding="utf-8"))
    r = clean_pipeline.run(t, w, o, dictionary_path=d)
    rows = r["clean_rows"]
    ok = ([x[0] for x in rows] == ["001", "002", "003"]
          and [x[2] for x in rows] == ["007", "008", "009"]
          and rows[2][1] == ""
          and not r["outliers"])
    check("id_leading_zero_preserved", ok,
          f"清洗表 {rows}（期望标识列 001/002/003 与前导零保留；value 列 -999→空）")


def case_utf16(tmp):
    t1 = os.path.join(tmp, "u16bom.csv")
    t2 = os.path.join(tmp, "u16nobom.csv")
    body = "sample,浓度\nS1,3.5\nS2,4.1\n"
    with open(t1, "wb") as fh:
        fh.write(body.encode("utf-16"))           # 带 BOM
    with open(t2, "wb") as fh:
        fh.write(body.encode("utf-16-le"))        # 无 BOM
    d1, d2 = read_table(t1), read_table(t2)
    ok = (d1["header"] == ["sample", "浓度"] and len(d1["rows"]) == 2
          and d2["header"] == ["sample", "浓度"] and len(d2["rows"]) == 2
          and "16" in str(d1["meta"].get("encoding", {}).get("encoding"))
          and "16" in str(d2["meta"].get("encoding", {}).get("encoding")))
    check("utf16_encoding_detected", ok,
          f"BOM→{d1['meta'].get('encoding', {}).get('encoding')}；无 BOM→{d2['meta'].get('encoding', {}).get('encoding')}；"
          f"表头 {d1['header']} / {d2['header']}")


def case_unicode_sci_and_bracket_unit(tmp):
    from cleanlib import parse_number
    d1, i1 = parse_number("1.2×10⁻³")
    d2, i2 = parse_number("2.5 x 10^2 mg/L")
    d3, i3 = parse_number("12.5 (mg/L)")
    d4, i4 = parse_number("1 234,5 µg/L")
    ok = (str(d1) == "0.0012" and d2 == 250 and i2.get("unit") == "mg/L"
          and d3 is not None and str(d3) == "12.5" and i3.get("unit") == "mg/L"
          and d4 is not None and str(d4) == "1234.5")
    check("unicode_scientific_and_bracket_unit", ok,
          f"1.2×10⁻³→{d1}；2.5 x 10^2 mg/L→{d2} {i2.get('unit')}；12.5 (mg/L)→{d3} {i3.get('unit')}；1 234,5→{d4}")


def case_unit_column(tmp):
    t, d, w, o = (os.path.join(tmp, f) for f in ("uc.csv", "uc.json", "ucw", "uco"))
    _csv(t, ["sample", "concentration", "unit"],
         [["S1", "1500", "µg/L"], ["S2", "2.0", "mg/L"], ["S3", "3.2", "lbs"]])
    json.dump({"units": {"concentration": "mg/L"}}, open(d, "w", encoding="utf-8"))
    r = clean_pipeline.run(t, w, o, dictionary_path=d)
    got = [row[1] for row in r["clean_rows"]]
    um = r["unit_records"]
    ok = (got == ["1.5", "2.0", "3.2"] and len(um["conversions"]) == 1
          and um["conversions"][0]["row_id"] == 1 and len(um["refused"]) == 1
          and um["refused"][0]["src_unit"] == "lbs")
    check("unit_column_single_measurement", ok,
          f"清洗表数值 {got}；换算 {len(um['conversions'])} 次（1500 µg/L→1.5 mg/L）；拒绝 {len(um['refused'])} 次")


def case_contract_file_map(tmp):
    case = {"case_id": "fm", "output_contract": {
        "file_map": {"cleaned_table": {"type": "string"}},
        "fields": {"quality_report": {"type": "string"}}}}
    vals = {"cleaned_table": "clean_table.csv", "quality_report": "quality_report.md",
            "status": "success"}
    res, rep = align_contract.build(case, vals, tmp, [])
    ok = (res.get("cleaned_table") == "clean_table.csv"
          and res.get("quality_report") == "quality_report.md"
          and not rep.get("defaulted_by_type"))
    check("contract_file_map_fields", ok,
          f"输出 {res.get('cleaned_table')!r} / {res.get('quality_report')!r}，默认补 {rep.get('defaulted_by_type')}")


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
    print("\n[6] 近似重复与主键冲突")
    case_approx_and_pk(tmp)
    print("\n[7] 单位不明/未登记拒绝")
    case_unit_refused(tmp)
    print("\n[8] 日期时间归一/拒绝")
    case_datetime(tmp)
    print("\n[9] 标题说明行与全空行")
    case_preamble_blank(tmp)
    print("\n[10] 无 PyYAML 兜底 / 字典 schema 归一")
    case_yaml_and_dict_schema(tmp)
    print("\n[11] 同量纲双向换算")
    case_bidirectional_units(tmp)
    print("\n[12] 输入发现：带 qc/precision 词的表仍判 table")
    case_table_with_qc_words(tmp)
    print("\n[13] 表头括号单位兜底")
    case_header_unit_fallback(tmp)
    print("\n[14] 标识列保留前导零")
    case_id_leading_zero(tmp)
    print("\n[15] UTF-16 编码")
    case_utf16(tmp)
    print("\n[16] Unicode 科学计数 / 括号单位")
    case_unicode_sci_and_bracket_unit(tmp)
    print("\n[17] 单位列换算（单测量列）")
    case_unit_column(tmp)
    print("\n[18] 契约 file_map+fields")
    case_contract_file_map(tmp)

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
