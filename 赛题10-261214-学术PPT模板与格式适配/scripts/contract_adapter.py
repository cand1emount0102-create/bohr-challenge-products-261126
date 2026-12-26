# -*- coding: utf-8 -*-
"""Step 6：按运行时 output_contract 动态对齐写 result.json。

契约字段名只在评测容器 /input/case.json 里，禁止写死字段名。本适配器：
  1. 递归查找 case.json / task.md 中的 output_contract（支持 dict/list/properties schema）；
  2. 先按字段名精确/别名/语义槽匹配真实值，并把值按契约声明类型转形（如 speaker_notes 可为
     string/dict/list）；仍缺的字段才按类型补默认值，并列入 defaulted_by_type；
  3. defaulted_by_type 非空时强制 status=partial 并写入 uncertainty（不拿空壳冒充成功）；
  4. 始终保证 case_id/status/sources/uncertainty/changes 存在；写出 _contract_report.json。

用法:
    python scripts/contract_adapter.py --case /input/case.json --values work/values.json \
        --out /app/output/result.json --artifacts output/deck.pptx output/preview.pdf
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

CONTRACT_KEYS = ("output_contract", "outputContract", "output-contract",
                 "required_outputs", "requiredOutputs", "result_contract", "resultContract")
FIELD_SPEC_KEYS = ("fields", "properties", "outputs", "required", "items", "schema")

SLOTS = {
    "editable_deck": ("editable_deck", "editableDeck", "deck", "deck_path", "pptx",
                      "editable_pptx", "presentation", "slide_file", "deck_file"),
    "slide_plan": ("slide_plan", "slidePlan", "page_plan", "plan", "outline", "slides_plan"),
    "evidence_map": ("evidence_map", "evidenceMap", "evidence_mapping", "evidence",
                     "slide_evidence", "citations", "source_map"),
    "speaker_notes": ("speaker_notes", "speakerNotes", "notes", "talk_notes", "script",
                      "speaker_script", "narration"),
    "rendered_previews": ("rendered_previews", "renderedPreviews", "previews", "render",
                          "render_files", "preview_files"),
    "render_log": ("render_log", "renderLog", "export_log", "render_record"),
    "template_used": ("template_used", "templateUsed", "template_applied", "template"),
    "template_audit": ("template_audit", "templateAudit", "audit", "deviation_log",
                       "deviation_record", "layout_audit", "compliance_audit"),
    "verification": ("verification", "verify", "self_check", "selfCheck", "qc", "checks_report"),
    "summary": ("summary", "abstract", "conclusion", "answer", "overview"),
    "status": ("status", "run_status", "state"),
    "sources": ("sources", "source_files", "references", "locators"),
    "uncertainty": ("uncertainty", "uncertainties", "open_questions", "limitations"),
    "changes": ("changes", "change_log", "provenance", "modification_log"),
    "artifacts": ("artifacts", "files", "outputs", "deliverables"),
}


def _iter_nodes(obj, depth=0):
    if depth > 12:
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from _iter_nodes(v, depth + 1)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield f"[{i}]", v
            yield from _iter_nodes(v, depth + 1)


def find_contract(case: dict):
    for k, v in _iter_nodes(case):
        if isinstance(k, str) and k in CONTRACT_KEYS and isinstance(v, (dict, list)) and v:
            return _normalize_contract(v), f"case.json:{k}"
    base = os.path.dirname(os.path.abspath(case.get("__path__", ".")))
    for cand in ("task.md", "task_zh.md"):
        p = os.path.join(base, cand)
        if not os.path.isfile(p):
            continue
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        for block in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S):
            try:
                obj = json.loads(block)
            except json.JSONDecodeError:
                continue
            for k, v in _iter_nodes(obj):
                if isinstance(k, str) and k in CONTRACT_KEYS and isinstance(v, (dict, list)) and v:
                    return _normalize_contract(v), f"{cand}:{k}"
    return None, ""


def _guess_type(spec):
    if isinstance(spec, bool):
        return "boolean"
    if isinstance(spec, (int, float)):
        return "number"
    if isinstance(spec, list):
        return "array"
    if isinstance(spec, dict):
        t = spec.get("type")
        if isinstance(t, list):
            return str(t[0]) if t else "unknown"
        if isinstance(t, str):
            return t
        for k in ("value", "default"):
            if k in spec:
                return _guess_type(spec[k])
        return "object"
    if isinstance(spec, str):
        s = spec.strip().lower()
        for t in ("string", "number", "integer", "boolean", "array", "object"):
            if t in s:
                return t
    return "unknown"


def _normalize_contract(raw) -> dict:
    out = {}

    def add(name, spec):
        if not isinstance(name, str) or not name:
            return
        if isinstance(spec, dict):
            out[name] = {"type": spec.get("type") or spec.get("datatype") or _guess_type(spec),
                         "required": bool(spec.get("required", True)),
                         "desc": spec.get("description") or spec.get("desc") or ""}
        else:
            out[name] = {"type": _guess_type(spec), "required": True, "desc": ""}

    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                add(item, {})
            elif isinstance(item, dict):
                add(item.get("name") or item.get("field") or item.get("key") or item.get("id"), item)
    elif isinstance(raw, dict):
        inner = None
        for k in FIELD_SPEC_KEYS:
            if isinstance(raw.get(k), (dict, list)):
                inner = raw[k]
                break
        if inner is not None and not any(k in raw for k in ("type", "required")):
            return _normalize_contract(inner)
        for name, spec in raw.items():
            add(name, spec)
    return out


def _norm_key(k: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


_SLOT_LOOKUP = {}
for canon, names in SLOTS.items():
    for n in names:
        _SLOT_LOOKUP[_norm_key(n)] = canon

# 未知字段名兜底：按字段名里的语义词根映射到已有真实值（契约名换了也不至于留空）
FUZZY_SLOTS = (
    # 先匹配语义更具体的字段（避免 presentation_notes / deck_notes 被误判为 deck）
    (("speakernote", "notes", "script", "narration", "讲稿", "备注"), "speaker_notes"),
    (("evidence", "citation", "locator", "sourcemap", "provenance", "证据", "定位"), "evidence_map"),
    (("audit", "deviation", "compliance", "偏差", "合规"), "template_audit"),
    (("verif", "selfcheck", "qcreport", "自检", "核验"), "verification"),
    (("renderlog", "exportlog", "renderrecord", "导出", "渲染记录"), "render_log"),
    (("preview", "renderedpreview", "renderfile", "pdf", "png", "预览"), "rendered_previews"),
    (("slideplan", "pageplan", "outline", "plan", "大纲", "页级"), "slide_plan"),
    (("deck", "pptx", "presentation", "slidefile", "演示", "幻灯"), "editable_deck"),
    (("template", "模板", "master"), "template_used"),
    (("summary", "abstract", "overview", "摘要", "概述"), "summary"),
    (("status", "runstate", "状态"), "status"),
    (("source", "reference", "来源"), "sources"),
    (("uncert", "limitation", "不确定"), "uncertainty"),
    (("change", "modification", "变更", "修改记录"), "changes"),
    (("artifact", "deliverable", "文件", "产物"), "artifacts"),
)


def _lookup(name: str, values: dict):
    if name in values:
        return values[name], name
    nk = _norm_key(name)
    if nk in _SLOT_LOOKUP and _SLOT_LOOKUP[nk] in values:
        return values[_SLOT_LOOKUP[nk]], _SLOT_LOOKUP[nk]
    for k, v in values.items():
        if _norm_key(k) == nk:
            return v, k
    if nk in _SLOT_LOOKUP:
        return None, _SLOT_LOOKUP[nk]
    # v5：按词根加权得分取最优，避免短词根先命中造成误映射（如 "notes" 压过 "deck"）
    best, best_score = None, 0
    for toks, canon in FUZZY_SLOTS:
        if canon not in values:
            continue
        hits = [t for t in toks if t in nk]
        if not hits:
            continue
        score = max(len(t) for t in hits)
        # 词根需覆盖字段名足够比例，避免长字段名里的偶然子串误匹配
        if score < 4 or score / max(len(nk), 1) < 0.16:
            continue
        if score > best_score:
            best, best_score = (values[canon], canon), score
    return best if best else (None, None)


def coerce(val, t: str):
    t = (t or "").lower()
    if "string" in t:
        if isinstance(val, dict):
            parts = []
            for k, v in val.items():
                if str(k).isdigit():
                    parts.append(f"第 {k} 页：{v}")
                else:
                    parts.append(f"{k}: {v}")
            return "\n".join(parts)
        if isinstance(val, list):
            return "\n".join(str(x) for x in val)
        return str(val)
    if "array" in t:
        if isinstance(val, dict):
            if all(str(k).isdigit() for k in val):
                return [{"slide": int(k), "notes": v} if isinstance(v, str) else dict(v, slide=int(k))
                        for k, v in val.items()]
            return [val]
        if isinstance(val, list):
            return val
        if isinstance(val, str):
            lines = [x.strip() for x in val.splitlines() if x.strip()]
            return lines if len(lines) > 1 else [val]
        return [val]
    if "object" in t:
        if isinstance(val, dict):
            return val
        if isinstance(val, list):
            return {str(i + 1): v for i, v in enumerate(val)}
        if isinstance(val, str):
            return {"text": val}
        return {"value": val}
    if "integer" in t:
        try:
            return int(float(val))
        except (TypeError, ValueError):
            return val
    if "number" in t:
        try:
            return float(val)
        except (TypeError, ValueError):
            return val
    if "boolean" in t:
        if isinstance(val, str):
            return val.strip().lower() in ("true", "1", "yes", "pass", "passed")
        return bool(val)
    return val


def _default_for(t: str):
    t = (t or "").lower()
    if "string" in t:
        return ""
    if "array" in t:
        return []
    if "object" in t:
        return {}
    if "boolean" in t:
        return False
    if "integer" in t:
        return 0
    if "number" in t:
        return 0
    return None


def build_result(case: dict, values: dict, artifacts: list, contract: dict):
    result, filled, missing, defaulted, coerced = {}, [], [], [], []
    for name, spec in contract.items():
        val, src = _lookup(name, values)
        if val is not None:
            t = spec.get("type") or "unknown"
            new = coerce(val, t)
            if new is not val and type(new) is not type(val):
                coerced.append({"field": name, "from_slot": src, "to_type": t})
            result[name] = new
            filled.append(name)
        else:
            d = _default_for(spec.get("type", "unknown"))
            if d is None:
                missing.append(name)
            else:
                result[name] = d
                defaulted.append(name)
    for k, v in values.items():
        if k not in result:
            result[k] = v
    case_id = case.get("case_id") or case.get("id") or case.get("caseId") or values.get("case_id") or "unknown"
    result.setdefault("case_id", case_id)
    result.setdefault("status", "success" if not missing and not defaulted else "partial")
    result.setdefault("sources", [])
    result.setdefault("uncertainty", [])
    result.setdefault("changes", [])
    if defaulted:
        if result.get("status") == "success":
            result["status"] = "partial"
        unc = result.get("uncertainty")
        if isinstance(unc, list):
            unc.append({"item": "contract_fields_defaulted", "reason": f"契约字段无对应真实值: {defaulted}",
                        "action": "按类型留空并标 partial，待补充真实内容"})
    if artifacts:
        result.setdefault("artifacts", [{"path": a, "type": os.path.splitext(a)[1].lstrip(".") or "file"}
                                        for a in artifacts])
    report = {
        "contract_source": case.get("__contract_source__", ""),
        "contract_fields": {k: v.get("type") for k, v in contract.items()},
        "filled_from_values": sorted(filled),
        "defaulted_by_type": sorted(defaulted),
        "missing": sorted(missing),
        "type_coerced": coerced,
        "note": "defaulted_by_type 非空时 status 已降级为 partial；不得用空壳冒充 success。",
    }
    return result, report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case")
    ap.add_argument("--values", required=True)
    ap.add_argument("--out", default="/app/output/result.json")
    ap.add_argument("--artifacts", nargs="*", default=[])
    ap.add_argument("--demo", action="store_true")
    a = ap.parse_args()
    if a.demo:
        cases = [
            ({"case_id": "d1"}, {"editable_deck": "deck.pptx", "slide_plan": [{"slide": 1}],
                                 "speaker_notes": {"1": "讲稿一"}, "template_audit": {"all_pass": True}}),
        ]
        ok = True
        for case, vals in cases:
            contract = {"editable_deck": {"type": "string"}, "slide_plan": {"type": "array"},
                        "speaker_notes": {"type": "string"}, "template_audit": {"type": "object"}}
            res, rep = build_result(case, vals, [], contract)
            good = res["editable_deck"] == "deck.pptx" and "第 1 页" in res["speaker_notes"] and \
                not rep["defaulted_by_type"] and res["status"] == "success"
            ok &= good
            print("[demo]", "PASS" if good else "FAIL", json.dumps(res, ensure_ascii=False)[:160])
        sys.exit(0 if ok else 1)
    if not a.case:
        ap.error("需要 --case")
    case_path = os.path.abspath(a.case)
    try:
        case = json.load(open(case_path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"无法读取 case.json: {e}")
    case["__path__"] = case_path
    try:
        values = json.load(open(a.values, encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        sys.exit(f"无法读取 values.json: {e}")
    contract, src = find_contract(case)
    if contract is None:
        print("警告：未找到 output_contract，仅写通用字段", file=sys.stderr)
        contract = {}
    case["__contract_source__"] = src
    result, report = build_result(case, values, a.artifacts, contract)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(result, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    rp = os.path.join(os.path.dirname(os.path.abspath(a.out)), "_contract_report.json")
    json.dump(report, open(rp, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"[contract_adapter] 来源={src or '<无>'} 契约字段={len(contract)} 填充={len(report['filled_from_values'])} "
          f"默认={report['defaulted_by_type']} 缺失={report['missing']}")
    sys.exit(3 if report["missing"] else 0)


if __name__ == "__main__":
    main()
