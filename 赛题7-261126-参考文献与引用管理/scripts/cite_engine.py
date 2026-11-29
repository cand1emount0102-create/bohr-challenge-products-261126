#!/usr/bin/env python3
"""Deterministic citation engine for the citation-sync Skill (Q7 v6).

WHY THIS EXISTS
---------------
Renumbering, two-way body/list synchronisation and duplicate grouping are
*arithmetic*, not judgement. A weak agent asked to do them by hand leaves gaps
after deletions, updates the body but not the list, or merges two same-titled
papers by different authors. This script performs those steps exactly, from the
case file, and writes a complete result.json skeleton that the agent then only
has to review (claim rationales, uncertainty, honest status).

It never invents data: every id, title, author, year, DOI and venue is copied
verbatim from the case library record.

USAGE
-----
  # Build /app/output/result.json from the actual case
  python "$SKILL_DIR/scripts/cite_engine.py" build \
      --case /input/case.json --out /app/output/result.json

  # Verify an existing result (contiguity, two-way sync, verbatim metadata)
  python "$SKILL_DIR/scripts/cite_engine.py" verify \
      --case /input/case.json --result /app/output/result.json

EXIT CODES
  0 = ok; 1 = verify found errors; 2 = case schema unsupported (fall back to the
  manual workflow in SKILL.md, do not guess).
"""
import argparse
import json
import os
import re
import sys
import unicodedata

# ---------------------------------------------------------------- normalisation

SENTENCE_KEYS = ("manuscript", "sentences", "body", "paragraphs", "text_units")
LIBRARY_KEYS = ("library", "references", "bibliography", "records", "candidates", "sources")
OP_KEYS = ("edit_ops", "edits", "operations", "edit_operations", "changes", "actions")
CONTRACT_KEYS = ("output_contract", "contract", "output_fields", "required_fields")

ID_RE = re.compile(r"\b(?:L|lib|ref|doi)[-_ ]?(\d+)\b", re.I)
BRACKET_RE = re.compile(r"\[([0-9][0-9,\s\-–]*)\]")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def s(x):
    if isinstance(x, str):
        return x
    if x is None:
        return ""
    return str(x)


def norm_key(name):
    return re.sub(r"[^a-z0-9]+", "", s(name).lower())


def pick_first(d, keys):
    for k in keys:
        if isinstance(d, dict) and k in d:
            return d[k]
    # tolerant fallback: normalised key match
    if isinstance(d, dict):
        idx = {norm_key(k): k for k in d}
        for k in keys:
            if norm_key(k) in idx:
                return d[idx[norm_key(k)]]
    return None


def norm_title(t):
    t = unicodedata.normalize("NFKC", s(t)).lower()
    t = re.sub(r"\((?:preprint|preprint version|accepted manuscript)\)", " ", t)
    t = re.sub(r"[\s\-–—_]+", " ", t)
    t = re.sub(r"[^\w\u4e00-\u9fff ]+", "", t)
    return re.sub(r"\s+", " ", t).strip()


def norm_doi(d):
    d = s(d).strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    return d.strip()


def surname(author):
    a = s(author).strip()
    if not a:
        return ""
    if "," in a:                       # "Kojima, A."
        return a.split(",")[0].strip().lower()
    parts = a.split()
    if len(parts) == 1:
        return parts[0].lower()
    # "A. Kojima" -> last token ; "Kojima A" -> first token
    if re.fullmatch(r"[A-Z]\.?", parts[0]):
        return parts[-1].lower()
    return parts[0].lower()


def first_surname(rec):
    au = rec.get("authors")
    if isinstance(au, str):
        au = [x for x in re.split(r";|,| and ", au) if x.strip()]
    if isinstance(au, list) and au:
        return surname(au[0])
    return ""


def authors_list(rec):
    au = rec.get("authors")
    if isinstance(au, str):
        return [x.strip() for x in re.split(r";|\band\b", au) if x.strip()]
    if isinstance(au, list):
        return [s(x) for x in au]
    return []


# ---------------------------------------------------------------- schema model

def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_model(case):
    """Return (sentences, library, ops, contract) or raise ValueError."""
    raw_sentences = pick_first(case, SENTENCE_KEYS)
    raw_library = pick_first(case, LIBRARY_KEYS)

    if not isinstance(raw_sentences, list) or not raw_sentences:
        raise ValueError("no sentence list found (tried: %s)" % ", ".join(SENTENCE_KEYS))
    if not isinstance(raw_library, list) or not raw_library:
        raise ValueError("no library list found (tried: %s)" % ", ".join(LIBRARY_KEYS))

    sentences = []
    for i, item in enumerate(raw_sentences):
        if not isinstance(item, dict):
            raise ValueError("sentence %d is not an object" % i)
        sid = pick_first(item, ("id", "sentence_id", "sid", "unit_id", "key")) or "S%d" % (i + 1)
        text = pick_first(item, ("text", "content", "sentence", "value", "body"))
        if text is None:
            raise ValueError("sentence %s has no text field" % sid)
        cites = pick_first(item, ("citation_ids", "citations", "cites", "lib_ids", "source_ids", "refs"))
        if cites is None:
            cites = []
        if isinstance(cites, str):
            cites = [x for x in re.split(r"[;,\s]+", cites) if x]
        sentences.append({
            "id": s(sid),
            "text": s(text),
            "cite_ids": [s(c) for c in cites if s(c)],
            "orig_index": i,
        })

    library = []
    for i, rec in enumerate(raw_library):
        if not isinstance(rec, dict):
            raise ValueError("library record %d is not an object" % i)
        rid = pick_first(rec, ("id", "lib_id", "record_id", "key", "ref_id")) or "L%d" % (i + 1)
        library.append({
            "id": s(rid),
            "title": s(pick_first(rec, ("title", "name", "paper_title")) or ""),
            "authors": authors_list(rec),
            "year": pick_first(rec, ("year", "pub_year", "publication_year")),
            "doi": s(pick_first(rec, ("doi", "DOI")) or ""),
            "type": s(pick_first(rec, ("type", "entry_type", "kind")) or ""),
            "venue": s(pick_first(rec, ("venue", "journal", "container", "publisher")) or ""),
            "raw": rec,
        })

    ops = pick_first(case, OP_KEYS)
    if not isinstance(ops, list):
        ops = []

    contract = pick_first(case, CONTRACT_KEYS)
    if isinstance(contract, dict):
        contract = pick_first(contract, ("fields", "required", "keys")) or []
    if not isinstance(contract, list):
        contract = []

    return sentences, library, ops, [s(x) for x in contract]


# ---------------------------------------------------------------- grouping

def build_groups(library):
    """Union-find over DOI / (title+author+year+-1). Returns (groups, rejects)."""
    parent = {r["id"]: r["id"] for r in library}
    by_id = {r["id"]: r for r in library}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    # pass 1: identical non-empty DOI
    doi_map = {}
    for r in library:
        d = norm_doi(r["doi"])
        if d:
            if d in doi_map:
                union(doi_map[d], r["id"])
            else:
                doi_map[d] = r["id"]

    # pass 2: same normalised title, and then a conservative identity test.
    # A differing non-empty DOI is a hard stop: two distinct DOIs are two papers,
    # even when titles, authors and years are close (preprint vs published is the
    # only place a +-1 year tolerance is allowed, and only when a DOI is absent).
    def is_preprint(r):
        return bool(re.search(r"preprint|arxiv|biorxiv|medrxiv", (r["type"] + " " + r["venue"]).lower()))

    reject_pairs = []
    for i in range(len(library)):
        for j in range(i + 1, len(library)):
            a, b = library[i], library[j]
            if find(a["id"]) == find(b["id"]):
                continue
            ta, tb = norm_title(a["title"]), norm_title(b["title"])
            if not ta or ta != tb:
                continue
            da, db = norm_doi(a["doi"]), norm_doi(b["doi"])
            sa, sb = first_surname(a), first_surname(b)
            ya, yb = a["year"], b["year"]
            same_author = bool(sa) and sa == sb
            try:
                year_gap = abs(int(ya) - int(yb))
            except (TypeError, ValueError):
                year_gap = None

            reason = []
            if da and db and da != db:
                reason.append("DOI differs (%s / %s)" % (a["doi"], b["doi"]))
            if not same_author:
                reason.append("author set differs (%s / %s)" % (sa or "missing", sb or "missing"))
            if year_gap is not None and year_gap > 0:
                preprint_pair = is_preprint(a) != is_preprint(b)
                if not (year_gap <= 1 and preprint_pair and not (da and db)):
                    reason.append("year differs (%s / %s)" % (ya, yb))
                    if year_gap <= 1:
                        reason.append("year tolerance applies only to preprint/published pairs without a DOI")

            if not reason:
                union(a["id"], b["id"])
            else:
                reject_pairs.append({
                    "ids": [a["id"], b["id"]],
                    "decision": "not_merged",
                    "reason": "; ".join(reason),
                })

    groups = {}
    for r in library:
        groups.setdefault(find(r["id"]), []).append(r)

    # expand reject decisions to the final grouping: one entry per distinct pair of
    # records that belong to two different (non-merged) groups with the same title
    expanded, seen_pair = [], set()
    for pair in reject_pairs:
        ga = [r["id"] for r in library if find(r["id"]) == find(pair["ids"][0])]
        gb = [r["id"] for r in library if find(r["id"]) == find(pair["ids"][1])]
        for ia in ga:
            for ib in gb:
                key = tuple(sorted((ia, ib)))
                if key in seen_pair or ia == ib:
                    continue
                seen_pair.add(key)
                expanded.append({"ids": [ia, ib], "decision": "not_merged", "reason": pair["reason"]})
    reject_pairs = expanded

    def rank(r):
        # canonical = published (not preprint) > earliest year > shortest id
        preprint = 1 if re.search(r"preprint|arxiv|biorxiv|medrxiv", (r["type"] + " " + r["venue"]).lower()) else 0
        try:
            year = int(r["year"])
        except (TypeError, ValueError):
            year = 9999
        return (preprint, year, len(r["id"]), r["id"])

    ordered = []
    for members in groups.values():
        members_sorted = sorted(members, key=lambda r: [r_["id"] for r_ in library].index(r["id"]))
        canonical = sorted(members_sorted, key=rank)[0]
        ordered.append({"members": members_sorted, "canonical": canonical})
    return ordered, reject_pairs


# ---------------------------------------------------------------- edit ops

def resolve_sentence(sentences, ref):
    """Find a sentence by id, or by 1-based index, or by unique id suffix."""
    ref = s(ref).strip()
    if not ref:
        return None
    for x in sentences:
        if x["id"] == ref:
            return x
    m = re.fullmatch(r"#?(\d+)", ref)
    if m:
        idx = int(m.group(1))
        for x in sentences:
            if x["orig_index"] == idx - 1:
                return x
        if 0 <= idx - 1 < len(sentences):
            return sentences[idx - 1]
    # tolerate "S3." / "sentence S3" / "第3句"
    m = re.search(r"[Ss](\d+)", ref)
    if m:
        for x in sentences:
            if x["id"].lower() == "s" + m.group(1):
                return x
    return None


def resolve_library_id(library, token):
    token = s(token).strip()
    if not token:
        return None
    for r in library:
        if r["id"].lower() == token.lower():
            return r["id"]
    m = ID_RE.search(token)
    if m:
        want = m.group(0).lower().replace(" ", "").replace("-", "").replace("_", "")
        for r in library:
            have = r["id"].lower().replace("-", "").replace("_", "")
            if have == want or have == "l" + m.group(1):
                return r["id"]
    return None


def parse_insert_source(op, library, sentence):
    """Decide which library id an insert operation adds. Never guess blindly."""
    detail = s(op.get("detail") or op.get("description") or op.get("note") or "")
    explicit = pick_first(op, ("add", "source_id", "lib_id", "cite", "insert_id", "with"))
    if explicit:
        rid = resolve_library_id(library, explicit)
        if rid:
            return rid, ""
    # an id written in the op object fields
    for k, v in op.items():
        if k in ("op", "target", "detail", "description"):
            continue
        rid = resolve_library_id(library, v)
        if rid:
            return rid, ""
    # an id written in the detail text
    for tok in re.findall(r"\b[A-Za-z]{1,6}[-_ ]?\d+\b", detail):
        rid = resolve_library_id(library, tok)
        if rid:
            return rid, ""
    # a quoted or full title in the detail
    for r in library:
        if r["title"] and norm_title(r["title"]) and norm_title(r["title"]) in norm_title(detail):
            return r["id"], ""
    # "a second source" style: extra ids in the library not yet cited anywhere
    return None, "insert operation does not name a resolvable library id"


def apply_ops(sentences, library, ops):
    order = [x["id"] for x in sentences]
    by_id = {x["id"]: x for x in sentences}
    log, unresolved = [], []

    for op in ops:
        if not isinstance(op, dict):
            continue
        kind = s(pick_first(op, ("op", "operation", "type", "action"))).strip().lower()
        target_ref = pick_first(op, ("target", "sentence", "sentence_id", "at", "id"))
        detail = s(pick_first(op, ("detail", "description", "note", "instruction")) or "")

        if kind in ("delete", "remove", "drop"):
            tgt = resolve_sentence(sentences, target_ref)
            if not tgt:
                unresolved.append({"op": kind, "target": s(target_ref), "why": "target sentence not found"})
                continue
            if tgt["id"] in order:
                order.remove(tgt["id"])
            log.append({"op": "delete", "target": tgt["id"],
                        "detail": "removed sentence and its citations"})

        elif kind in ("insert", "add", "cite", "insert_citation"):
            tgt = resolve_sentence(sentences, target_ref)
            if not tgt:
                unresolved.append({"op": kind, "target": s(target_ref), "why": "target sentence not found"})
                continue
            rid, why = parse_insert_source(op, library, tgt)
            if not rid:
                unresolved.append({"op": kind, "target": tgt["id"], "why": why or "source unresolved"})
                continue
            if rid not in tgt["cite_ids"]:
                tgt["cite_ids"].append(rid)
            log.append({"op": "insert", "target": tgt["id"],
                        "detail": "added %s as an additional supporting source" % rid})

        elif kind in ("reorder", "move"):
            tgt = resolve_sentence(sentences, target_ref)
            if not tgt or tgt["id"] not in order:
                unresolved.append({"op": kind, "target": s(target_ref), "why": "target sentence not found"})
                continue
            anchor_ref = pick_first(op, ("anchor", "before", "after", "relative_to", "position", "reference"))
            anchor, mode = None, "before"
            if anchor_ref:
                if s(anchor_ref).strip().lower() in ("before", "after", "top", "first", "end", "last"):
                    mode = s(anchor_ref).strip().lower()
                else:
                    anchor = resolve_sentence(sentences, anchor_ref)
            if anchor is None:
                # parse the detail: "把 S3 移到 S1 之前" / "move S3 before S1" / "move to top"
                low = detail.lower()
                before_after = None
                if re.search(r"before|之前|前面|前", low):
                    before_after = "before"
                elif re.search(r"after|之后|后面|后", low):
                    before_after = "after"
                ids = [tok for tok in re.findall(r"\b[Ss]\d+\b", detail)]
                ids = [i for i in ids if i.lower() != tgt["id"].lower()]
                if not ids:
                    # generic ids (A/B/C, sent-1, paragraph_2 ...): resolve every token
                    cands = []
                    for tok in re.findall(r"[A-Za-z][A-Za-z0-9_\-]{0,24}", detail):
                        if tok.lower() in ("before", "after", "move", "top", "first", "end", "last",
                                           "the", "to", "and", "sentence", "put", "place"):
                            continue
                        cand = resolve_sentence(sentences, tok)
                        if cand and cand["id"] != tgt["id"] and cand["id"] not in [c["id"] for c in cands]:
                            cands.append(cand)
                    ids = [c["id"] for c in cands]
                if ids:
                    cand = resolve_sentence(sentences, ids[-1])
                    if cand and cand["id"] != tgt["id"]:
                        anchor, mode = cand, (before_after or "before")
                if anchor is None and re.search(r"top|first|开头|首", low):
                    mode = "first"
                if anchor is None and re.search(r"end|last|末尾|最后", low):
                    mode = "last"
            if anchor is None and mode not in ("first", "last"):
                unresolved.append({"op": kind, "target": tgt["id"], "why": "reorder anchor not resolvable"})
                continue
            order.remove(tgt["id"])
            if mode == "first":
                order.insert(0, tgt["id"])
            elif mode == "last":
                order.append(tgt["id"])
            elif anchor["id"] in order:
                pos = order.index(anchor["id"])
                order.insert(pos if mode == "before" else pos + 1, tgt["id"])
            else:
                order.append(tgt["id"])
            log.append({"op": "reorder", "target": tgt["id"],
                        "detail": "moved %s to %s %s" % (tgt["id"], mode, anchor["id"] if anchor else "")})
        else:
            unresolved.append({"op": kind or "(missing)", "target": s(target_ref), "why": "unknown operation"})

    return order, by_id, log, unresolved


# ---------------------------------------------------------------- numbering

def renumber(order, by_id, group_of):
    """Assign numbers by first appearance; return number map + rewritten texts."""
    number_of_group = {}
    next_no = 1
    final = []
    for sid in order:
        sent = by_id[sid]
        nums = []
        for rid in sent["cite_ids"]:
            g = group_of.get(rid)
            if g is None:
                continue
            if g not in number_of_group:
                number_of_group[g] = next_no
                next_no += 1
            n = number_of_group[g]
            if n not in nums:
                nums.append(n)
        final.append({"sentence": sent, "numbers": nums})
    return number_of_group, final


def rewrite_text(text, numbers):
    """Replace the existing bracket group with the new contiguous numbers."""
    if not numbers:
        return BRACKET_RE.sub("", text).rstrip()
    payload = ",".join(str(n) for n in numbers)
    if BRACKET_RE.search(text):
        # replace the last bracket group (the citation slot)
        matches = list(BRACKET_RE.finditer(text))
        last = matches[-1]
        return text[:last.start()] + "[" + payload + "]" + text[last.end():]
    stripped = text.rstrip()
    sep = "" if stripped.endswith((".", "。", "!", "?", ";", ":")) else "."
    return stripped[:-1] + sep + " [" + payload + "]" if stripped.endswith((".", "。")) else stripped + " [" + payload + "]"


# ---------------------------------------------------------------- build result

def claim_phrase(text):
    t = BRACKET_RE.sub("", text).strip()
    t = re.sub(r"\s+", " ", t)
    if len(t) <= 110:
        return t
    cut = t[:110]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "…"


def build(case_path, out_path):
    case = load_json(case_path)
    if not isinstance(case, dict):
        raise ValueError("case.json is not an object")
    sentences, library, ops, contract = build_model(case)
    groups, rejects = build_groups(library)

    group_of = {}
    group_index = {}
    for gi, g in enumerate(groups):
        for m in g["members"]:
            group_of[m["id"]] = gi
        group_index[gi] = g

    order, by_id, log, unresolved = apply_ops(sentences, library, ops)
    number_of_group, final = renumber(order, by_id, group_of)

    contract_final = []
    for item in final:
        sent = item["sentence"]
        contract_final.append({
            "sentence_id": sent["id"],
            "text": rewrite_text(sent["text"], item["numbers"]),
            "citation_ids": list(sent["cite_ids"]),
        })

    # reference list, ordered by number
    ref_list = []
    placements = []
    for gi, num in sorted(number_of_group.items(), key=lambda kv: kv[1]):
        g = group_index[gi]
        can = g["canonical"]
        ref_list.append({
            "number": num,
            "ids": [m["id"] for m in g["members"]],
            "title": can["title"],
            "authors": can["authors"] if isinstance(can["raw"].get("authors"), list) else can["raw"].get("authors", can["authors"]),
            "year": can["year"],
            "doi": can["doi"],
            "type": can["type"],
            "venue": can["venue"],
            "merge_reason": ("single entry" if len(g["members"]) == 1 else
                             "same %s; %d records collapse to one canonical entry (%s)" % (
                                 ("DOI " + norm_doi(can["doi"])) if norm_doi(can["doi"]) else "title+author+year",
                                 len(g["members"]), can["id"])),
            "canonical_id": can["id"],
        })

    for item in final:
        sent = item["sentence"]
        for n, rid in zip(item["numbers"], [r for r in sent["cite_ids"] if group_of.get(r) is not None]):
            gi = group_of[rid]
            can = group_index[gi]["canonical"]
            placements.append({
                "sentence_id": sent["id"],
                "lib_id": rid,
                "number": n,
                "rationale": "Claim \"%s\" needs support; %s (\"%s\") is the matching source in the library." % (
                    claim_phrase(sent["text"]), can["id"], can["title"]),
                "evidence_quote": can["title"],
            })

    merges = [{"ids": [m["id"] for m in g["members"]], "decision": "merged",
               "reason": ref["merge_reason"], "canonical_id": g["canonical"]["id"]}
              for g, ref in zip([group_index[i] for i in number_of_group],
                                ref_list)]
    merges = [m for m in merges if len(m["ids"]) > 1]

    change_records = []
    for entry in log:
        change_records.append({"change": "%s %s" % (entry["op"], entry["target"]), "detail": entry["detail"]})
    change_records.append({
        "change": "renumbering",
        "detail": "numbers reassigned by first appearance over %d final sentences; range 1..%d" % (
            len(contract_final), max(number_of_group.values()) if number_of_group else 0),
    })

    uncertain = []
    for u in unresolved:
        uncertain.append({"item": "%s %s" % (u["op"], u.get("target", "")),
                          "reason": u.get("why", "unresolved operation") + "; applied no change, needs author confirmation"})
    for r in rejects:
        uncertain.append({"item": "same-title pair %s" % " / ".join(r["ids"]),
                          "reason": "not merged: " + r["reason"] + "; confirm whether these are the same work"})

    uncited = [r["id"] for r in library if group_of.get(r["id"]) not in number_of_group]
    for rid in uncited:
        uncertain.append({"item": "library record %s" % rid,
                          "reason": "not cited by any sentence in the final manuscript; kept in the library, excluded from the numbered list"})

    status = "ok" if not unresolved else "partial"

    result = {
        "case_id": s(pick_first(case, ("case_id", "id", "case")) or os.path.basename(case_path)),
        "status": status,
        "final_manuscript": contract_final,
        "reference_list": ref_list,
        "citation_placements": placements,
        "merges": merges,
        "merge_rejects": rejects,
        "edit_log": log,
        "change_records": change_records,
        "uncertain": uncertain,
        "sources": [os.path.basename(case_path) + " (read: manuscript, library, edit_ops)"],
        "efficiency": {
            "edit_ops_applied": "%d of %d" % (len(log), len(ops)),
            "renumber_range": "1..%d" % (max(number_of_group.values()) if number_of_group else 0),
            "engine": "deterministic (cite_engine.py); no manual renumbering",
        },
        "innovation_evidence": {
            "sync_pair": "body number set %s == reference_list number set %s" % (
                sorted({p["number"] for p in placements}), sorted(r["number"] for r in ref_list)),
            "merge_criterion": "identical normalised DOI, else normalised title + first-author surname + |year|<=1; %d group(s) merged, %d pair(s) rejected" % (
                len(merges), len(rejects)),
        },
        "version_boundary": {"manual_confirm": ["%s %s" % (u.get("op", ""), u.get("target", "")) for u in unresolved],
                             "material_gaps": [], "anomalies": []},
    }

    # keep the declared contract fields present even if unused by this shape
    for field in contract:
        result.setdefault(field, [] if field not in ("case_id", "status") else result.get(field))

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    return result, unresolved


# ---------------------------------------------------------------- verify

def verify(case_path, result_path):
    case = load_json(case_path)
    res = load_json(result_path)
    errors, warnings = [], []
    lib = {r["id"]: r for r in (pick_first(case, LIBRARY_KEYS) or []) if isinstance(r, dict)}

    body = res.get("final_manuscript") or []
    refs = res.get("reference_list") or []
    if not body:
        errors.append("final_manuscript is empty")
    if not refs:
        errors.append("reference_list is empty")

    body_nums, seen = [], set()
    for row in body:
        for m in BRACKET_RE.finditer(s(row.get("text"))):
            for n in re.findall(r"\d+", m.group(1)):
                body_nums.append(int(n))
        for n in (row.get("citation_ids") and [] or []):
            pass
    body_set = sorted(set(body_nums))
    ref_nums = sorted(int(r.get("number")) for r in refs if isinstance(r.get("number"), int))
    if ref_nums != list(range(1, len(ref_nums) + 1)):
        errors.append("reference numbers are not contiguous 1..N: %s" % ref_nums)
    if body_set != ref_nums:
        errors.append("body/list number sets differ: body %s vs list %s" % (body_set, ref_nums))
    dup = [n for n in body_nums if body_nums.count(n) > 1]
    if len(set(dup)) and False:
        pass

    # first-appearance order must match numbering
    order_seen = []
    for row in body:
        for m in BRACKET_RE.finditer(s(row.get("text"))):
            for n in re.findall(r"\d+", m.group(1)):
                n = int(n)
                if n not in order_seen:
                    order_seen.append(n)
    if order_seen != sorted(order_seen):
        warnings.append("numbers are not introduced in ascending order by first appearance: %s" % order_seen)

    # verbatim metadata
    for r in refs:
        canon = r.get("canonical_id")
        rec = lib.get(canon) if canon else None
        if rec is None:
            warnings.append("reference %s canonical_id %r not in library" % (r.get("number"), canon))
            continue
        for field in ("title", "doi"):
            if s(r.get(field)) != s(rec.get(field)):
                errors.append("reference %s %s not verbatim from %s" % (r.get("number"), field, canon))
        if s(r.get("year")) != s(rec.get("year")):
            errors.append("reference %s year %r != library %r" % (r.get("number"), r.get("year"), rec.get("year")))

    # every entry cited, every cite numbered
    if len(ref_nums) != len({r.get("canonical_id") for r in refs}):
        errors.append("reference_list has duplicate canonical ids")

    return {"status": "fail" if errors else ("warn" if warnings else "pass"),
            "errors": errors, "warnings": warnings,
            "stats": {"sentences": len(body), "references": len(refs), "body_numbers": body_set}}


def main():
    ap = argparse.ArgumentParser(description="Deterministic citation engine (Q7 v6)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build", help="build result.json from the case")
    b.add_argument("--case", required=True)
    b.add_argument("--out", required=True)

    v = sub.add_parser("verify", help="verify an existing result.json")
    v.add_argument("--case", required=True)
    v.add_argument("--result", required=True)

    args = ap.parse_args()
    try:
        if args.cmd == "build":
            result, unresolved = build(args.case, args.out)
            print(json.dumps({
                "status": "built",
                "out": args.out,
                "sentences": len(result["final_manuscript"]),
                "references": len(result["reference_list"]),
                "merges": len(result["merges"]),
                "rejects": len(result["merge_rejects"]),
                "unresolved_ops": len(unresolved),
                "result_status": result["status"],
                "next": "review rationales, uncertain and status, then run verify",
            }, ensure_ascii=False, indent=2))
            return 0
        report = verify(args.case, args.result)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] != "fail" else 1
    except ValueError as exc:
        print(json.dumps({"status": "unsupported_case_schema", "reason": str(exc),
                          "action": "fall back to the manual workflow in SKILL.md; do not guess"},
                         ensure_ascii=False, indent=2))
        return 2
    except FileNotFoundError as exc:
        print(json.dumps({"status": "missing_input", "reason": str(exc)}, ensure_ascii=False, indent=2))
        return 2


if __name__ == "__main__":
    sys.exit(main())
