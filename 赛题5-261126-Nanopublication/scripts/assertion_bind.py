#!/usr/bin/env python3
"""Evidence binder for the nanopublication assertion Skill (Q5 v4).

WHY THIS EXISTS
---------------
The two things a weak agent gets wrong on this task are (a) the evidence quote is
not actually verbatim in the material and (b) the location it names is not the
place the quote came from. Both are mechanical to check, and the first one can be
repaired mechanically when the quote *is* present somewhere else with different
spacing, dashes, quotes or case.

This script does not invent evidence. It only:
  * enumerates the real locations and their text (so coverage is measurable),
  * locates each assertion's quote in the real material (exact, then normalised),
  * rewrites `evidence.location` when the quote is found under another location,
  * flags quotes that are absent (must be rewritten by the agent from the source),
    too short to be sufficient, or straddling two predicates,
  * reports coverage and duplication so the agent can see what is missing.

USAGE
-----
  python "$SKILL_DIR/scripts/assertion_bind.py" scan --case /input/case.json --out /app/work/locations.json
  python "$SKILL_DIR/scripts/assertion_bind.py" bind --case /input/case.json \
      --result /app/output/result.json --fix
  # --fix writes corrected locations back into result.json (quotes are never edited)

EXIT CODES: 0 = no errors, 1 = at least one quote cannot be located, 2 = bad input.
"""
import argparse
import json
import os
import re
import sys
import unicodedata

MATERIAL_KEYS = ("material", "materials", "locations", "paper_text", "body", "paragraphs", "text")
HEADER_KEYS = ("source_header", "header", "metadata", "source_meta")


def s(x):
    return x if isinstance(x, str) else ("" if x is None else str(x))


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm(text):
    """Normalisation used only for *matching*; never stored back."""
    t = unicodedata.normalize("NFKC", s(text))
    t = t.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    t = re.sub(r"[\u2010-\u2015\u2212]", "-", t)
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


def load_locations(case):
    """Return ordered {loc_id: text}. Accepts dict or list-of-objects material."""
    raw = None
    for k in MATERIAL_KEYS:
        if isinstance(case, dict) and k in case:
            raw = case[k]
            break
    if raw is None:
        raise ValueError("no material found (tried: %s)" % ", ".join(MATERIAL_KEYS))

    locs = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(v, str):
                locs[s(k)] = v
            elif isinstance(v, dict):
                text = (v.get("text") or v.get("content") or v.get("paragraph") or "")
                locs[s(v.get("id") or v.get("location") or k)] = s(text)
            elif isinstance(v, list):
                for i, item in enumerate(v):
                    if isinstance(item, dict):
                        locs[s(item.get("id") or item.get("location") or ("%s[%d]" % (k, i)))] = s(
                            item.get("text") or item.get("content") or "")
                    else:
                        locs["%s[%d]" % (k, i)] = s(item)
    elif isinstance(raw, list):
        for i, item in enumerate(raw):
            if isinstance(item, dict):
                locs[s(item.get("id") or item.get("location") or "p[%d]" % (i + 1))] = s(
                    item.get("text") or item.get("content") or "")
            else:
                locs["p[%d]" % (i + 1)] = s(item)
    if not locs:
        raise ValueError("material parsed to zero locations")
    return locs


def split_sentences(text):
    parts = re.split(r"(?<=[.!?。！？])\s+", s(text).strip())
    return [p.strip() for p in parts if p.strip()]


def locate(quote, locs, hint=None):
    """Find the quote. Returns (location, mode) or (None, reason)."""
    q = s(quote).strip()
    if not q:
        return None, "empty quote"
    # exact, preferring the hinted location
    order = ([hint] if hint in locs else []) + [k for k in locs if k != hint]
    for k in order:
        if q in locs[k]:
            return k, "exact"
    nq = norm(q)
    if not nq:
        return None, "empty quote after normalisation"
    for k in order:
        if nq in norm(locs[k]):
            return k, "normalised (whitespace/dash/quote/case variant)"
    # substring of a sentence, tolerate a trailing period or leading capital
    q2 = nq.rstrip(" .;:")
    for k in order:
        if q2 and q2 in norm(locs[k]):
            return k, "normalised without trailing punctuation"
    return None, "not found in any location"


def quote_problems(quote, location_text):
    """Sufficiency heuristics, reported as warnings only."""
    out = []
    q = s(quote).strip()
    words = re.findall(r"\S+", q)
    if len(words) < 4:
        out.append("quote shorter than 4 tokens; may not be sufficient to identify the claim")
    if len(words) > 45:
        out.append("quote longer than 45 tokens; may carry a second predicate")
    if len(split_sentences(q)) > 1:
        out.append("quote spans more than one sentence; may carry a second predicate")
    return out


def bind(case, result, fix=False):
    locs = load_locations(case)
    assertions = result.get("assertions")
    if not isinstance(assertions, list):
        return {"status": "fail", "errors": ["result has no assertions list"], "warnings": [], "stats": {}}

    errors, warnings, fixed = [], [], []
    per_loc = {k: 0 for k in locs}
    seen = {}

    for i, a in enumerate(assertions):
        if not isinstance(a, dict):
            errors.append("assertion %d is not an object" % i)
            continue
        ev = a.get("evidence")
        if not isinstance(ev, dict):
            errors.append("assertion %d has no evidence object" % i)
            continue
        quote = s(ev.get("quote"))
        hint = s(ev.get("location"))
        if not quote:
            errors.append("assertion %d has an empty quote" % i)
            continue

        found, how = locate(quote, locs, hint)
        if found is None:
            errors.append("assertion %d quote not found in material (%s): %r" % (i, how, quote[:60]))
            continue
        if found != hint:
            msg = "assertion %d location %r -> %r (%s)" % (i, hint, found, how)
            if fix:
                ev["location"] = found
                a["evidence"] = ev
                fixed.append(msg)
            else:
                errors.append(msg + "; run with --fix or correct it")
        per_loc[found] = per_loc.get(found, 0) + 1
        nq = norm(quote)
        if nq in seen:
            warnings.append("assertion %d reuses the same quote as assertion %d" % (i, seen[nq]))
        else:
            seen[nq] = i
        for p in quote_problems(quote, locs[found]):
            warnings.append("assertion %d: %s" % (i, p))

    covered = [k for k, n in per_loc.items() if n > 0]
    uncovered = [k for k, n in per_loc.items() if n == 0]
    if uncovered:
        warnings.append("locations without any assertion: %s" % ", ".join(uncovered))

    report = {
        "status": "fail" if errors else ("warn" if warnings else "pass"),
        "errors": errors,
        "warnings": warnings,
        "fixed": fixed,
        "stats": {
            "assertions": len(assertions),
            "locations_in_case": len(locs),
            "locations_covered": len(covered),
            "coverage": round(len(covered) / max(1, len(locs)), 3),
            "quote_reuse": len(assertions) - len(seen),
        },
    }
    if fix and fixed:
        report["status"] = "fail" if errors else "fixed"
    return report


def scan(case):
    locs = load_locations(case)
    header = None
    for k in HEADER_KEYS:
        if isinstance(case, dict) and isinstance(case.get(k), dict):
            header = case[k]
            break
    rows = []
    for k, v in locs.items():
        rows.append({"location": k, "chars": len(v), "sentences": len(split_sentences(v))})
    out = {
        "locations": rows,
        "total_locations": len(locs),
        "total_chars": sum(r["chars"] for r in rows),
        "source_header_fields": sorted(header.keys()) if header else [],
        "note": "every location listed here is a candidate evidence site; a location with no assertion must be justified in uncertain",
    }
    return out


def main():
    ap = argparse.ArgumentParser(description="Evidence binder for Q5 assertions")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sc = sub.add_parser("scan", help="list the real locations")
    sc.add_argument("--case", required=True)
    sc.add_argument("--out", required=False)

    bd = sub.add_parser("bind", help="locate and check every evidence quote")
    bd.add_argument("--case", required=True)
    bd.add_argument("--result", required=True)
    bd.add_argument("--fix", action="store_true", help="write corrected locations back")

    args = ap.parse_args()
    try:
        case = load(args.case)
        if args.cmd == "scan":
            out = scan(case)
            if args.out:
                os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
                with open(args.out, "w", encoding="utf-8") as f:
                    json.dump(out, f, ensure_ascii=False, indent=2)
            print(json.dumps(out, ensure_ascii=False, indent=2))
            return 0

        result = load(args.result)
        report = bind(case, result, fix=args.fix)
        if args.fix and report.get("fixed"):
            with open(args.result, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report["status"] == "fail" else 0
    except ValueError as exc:
        print(json.dumps({"status": "bad_input", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    except FileNotFoundError as exc:
        print(json.dumps({"status": "missing_input", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
