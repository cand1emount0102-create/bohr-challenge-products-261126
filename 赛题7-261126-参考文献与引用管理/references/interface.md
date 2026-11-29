# Q7 Reference-management interface (illustrative)

> All examples in this file are schematic, not real case data. The case.json supplied at runtime is the only denominator for field names, ids, counts and thresholds. When a case omits a denominator field (e.g. a `library` or `gold_groups`), the checker SKIPS that check and lists it in `skipped` — verify it manually against the case instead of treating the skip as a pass on real data.

## result.json fields

| Field | Type | Meaning |
|-|-|-|
| case_id | string | Copied verbatim from case.json |
| status | enum | ok / partial / unreadable / tool_missing |
| final_manuscript | list | `{sentence_id, text, citation_ids}` in post-edit order; `text` has renumbered `[n]` brackets |
| reference_list | list | `{number, ids, title, authors, year, doi, type, venue, merge_reason}` |
| citation_placements | list | `{sentence_id, lib_id, number, rationale, evidence_quote}` |
| merges | list | `{ids, decision, reason, canonical_id}` |
| merge_rejects | list | `{ids, decision, reason}` |
| edit_log | list | `{op, target, detail}` |
| change_records | list | change notes |
| uncertain | list | `{item, reason}` |
| sources | list | input files actually read |
| version_boundary | object | `{diff_summary, manual_confirm, material_gaps, anomalies}` |

## Merge decision criteria (ordered)

1. **Same DOI** (non-empty, equal after strip/lower) → merge. Strongest criterion.
2. **No DOI on at least one side**: normalize title (casefold, strip punctuation/whitespace, drop `(preprint)`/`arXiv:` markers, unify hyphen variants like `Hole-transport` ↔ `Hole transport`), require author set equal OR subset with same first author, AND year equal (±1 allowed only for a preprint vs published pair) → merge, with reason naming each matched field.
3. **Two different non-empty DOIs** → do NOT merge, whatever the title/author/year overlap. Add to `merge_rejects` naming the discriminating fields. Two DOIs are two papers.
4. **Same title but different year / author set (no DOI available)** → do NOT merge; add to `merge_rejects`.
5. **Same author surname only, or same title only** → never merge.

## Deterministic engine

`scripts/cite_engine.py build --case <case.json> --out <result.json>` performs criteria 1–5, the edit operations and the numbering below in one pass, then writes the full result shape. `verify` re-checks the invariants (contiguity, two-way sync, first-appearance order, verbatim metadata). The engine copies title/authors/year/doi/type/venue from the canonical record; if it exits `2`, the case schema is unsupported and the manual workflow applies.


## Numbering rules

- Sequential style: first appearance in the final sentence order gets number 1, next distinct source 2, etc.
- One sentence citing two sources: `[3,4]`; reference_list still has two entries numbered 3 and 4.
- After deleting a sentence, no number gaps are allowed — renumber 1..N over the remaining sentences.

## Citation placement rationale (good vs bad)

- Good: "Claim 'high power conversion efficiency' is a quantitative result that needs a supporting source; L1 'Efficient perovskite solar cells' matches." + `evidence_quote` verbatim from the source title or manuscript ("Efficient perovskite solar cells").
- Bad: "citation needed", "see reference", "support", or a rationale that does not name the claim or the matching evidence; an empty `evidence_quote`, or a quote not located in any source title / manuscript sentence.
- The checker rejects vague rationales, rationales naming no claim word, and quotes that cannot be located. `version_boundary.manual_confirm` must list open decisions (e.g. whether a deleted sentence's reference remains in the master library).
