---
name: citation-sync-manager
description: "Apply manuscript edits (insert/delete/reorder citations), renumber sequential-style in-text citations and the reference list in lockstep, merge duplicate bibliography entries with explainable criteria while rejecting same-title-different-source collisions, and verify every citation lands on the exact claim that needs it. Use for reference/citation management, numbering sync after edits, bibliography de-duplication, and in-text/list consistency; do not use for writing new manuscript prose."
---

# Citation sync and de-duplication (Q7, v6)

Edit citations deterministically. Unconstrained agents leave gaps after deletions, update body numbers but not the list, merge same-titled papers by different authors, and invent metadata. This skill fixes those failures by **computing** the numbering instead of asking a model to count, and by keeping every decision traceable.

> Core idea: **one numbering source of truth, computed by script; one explainable merge decision per group; every field grounded in the input.**

## Why the engine comes first (v6 change)

Renumbering, body/list synchronisation and duplicate grouping are arithmetic. Previous versions asked the model to do them sentence by sentence, which is exactly where correctness is lost. v6 runs `scripts/cite_engine.py` first: it reads the case, applies the edit operations, renumbers by first appearance, rewrites the bracket numbers, groups duplicates by DOI/title+author+year, and writes a complete `result.json`. The model then **reviews and corrects** that file — it no longer re-types the manuscript.

## Hard rules

1. **The case is the only denominator.** Read `/input/case.json` and `task.md`. Emit every field named by `case.output_contract`; never self-select a shorter list. `case_id` is copied verbatim.
2. **Run the engine before writing anything by hand.** `cite_engine.py build` is the primary path. Only if it exits `2` (`unsupported_case_schema`) do you fall back to the manual workflow in rule 3–9.
3. **Apply edits in order.** For each edit operation: `delete` removes the sentence and its citations; `insert` adds the requested source to the target sentence; `reorder` moves the sentence relative to its anchor. Use exactly the operation vocabulary the case declares. An operation the engine marked unresolved must be decided by you from the case text and recorded in `uncertain` — never silently skipped.
4. **Renumber from 1 by first appearance** in the final sentence order. Body bracket numbers are contiguous `1..N`, no gap, no duplicate. One sentence citing two sources uses `[3,4]` with both numbers present.
5. **Two-way sync.** The reference-list number set equals the body number set; each number maps to exactly one entry; every entry is cited in the body, and every cited id appears in exactly one numbered entry.
6. **Merge only on identity, never on resemblance.** Identical non-empty DOI merges. Without a DOI, require normalised title + first-author surname + same year; a ±1 year tolerance applies **only** to a preprint/published pair where at least one side has no DOI. **Two different non-empty DOIs are two papers** — even with identical titles, close years and overlapping authors. A shared title or a shared surname alone never merges.
7. **Do not over-merge.** Same title but different DOI / year / author set = different papers: list the pair in `merge_rejects` with the discriminating field, and mirror it in `uncertain` for author confirmation.
8. **Verbatim metadata.** Title/authors/year/doi/type/venue come from ONE canonical record (prefer the published version, then the earliest year). Never mix fields across duplicate members, never invent or "fix" a value.
9. **Every citation lands on a claim.** For each placement, name the concrete claim phrase that needs support and why this source matches; give an evidence quote copied verbatim from the source title or the sentence. Replace the engine's templated rationale wherever the sentence makes a more specific claim than the template states. No "citation needed" filler, no quote that cannot be located.
10. **Honest boundaries.** Mark missing / conflicting / unconfirmable items in `uncertain`, `version_boundary.manual_confirm` and `material_gaps`; `status` ∈ {ok, partial, unreadable, tool_missing}. A partial result must name what is unfinished.
11. **Budget discipline.** 64 model requests / 900 s / 16384 tokens per response. The engine removes the re-typing burden — spend the saved budget on rationales, evidence quotes and uncertainty, not on formatting.
12. **The checker is an aid, not the answer.** Fix real errors; never weaken a correct answer to satisfy a check. Checks whose denominator the case did not supply are skipped and reported.

## Workflow

### Step 1 — Contract
Read `/input/case.json` and `task.md`. Record the exact output field list, the manuscript sentences, the library records and every edit operation.

### Step 2 — Deterministic build (primary path)
```bash
python "$SKILL_DIR/scripts/cite_engine.py" build --case /input/case.json --out /app/output/result.json
```
It prints counts (`sentences`, `references`, `merges`, `rejects`, `unresolved_ops`). Exit `2` means the case schema is not one the engine understands — go to Step 4 (manual fallback) and say so in `uncertain`.

### Step 3 — Review, do not re-type
Open the produced `result.json` and check, in this order:
1. **Final order** — does it match the edit operations (deleted sentence gone, moved sentence in place)?
2. **Numbering** — first sentence carrying a number gets `[1]`; numbers never skip.
3. **Merge decisions** — for every merged group, confirm one shared DOI or (no DOI) title+surname+same year. If a merge is wrong, split it: restore both entries, move the pair to `merge_rejects` with the discriminating field, and log it in `change_records`.
4. **Uncited records** — records the engine reported as uncited really are not cited in the final text.
5. **Rationales** — upgrade each to name the actual claim in that sentence (the engine's template names the sentence, you name the claim). Keep `evidence_quote` verbatim.
6. **Inserted source** — an `insert` operation's added id must be the one the case names, not merely "a plausible" record.

### Step 4 — Manual fallback (only if the engine exits 2)
Apply rules 3–9 by hand, sentence by sentence, writing `final_manuscript` in final order, then the reference list, then placements. Same fields, same invariants.

### Step 5 — Verify
```bash
python "$SKILL_DIR/scripts/cite_engine.py" verify --case /input/case.json --result /app/output/result.json
python "$SKILL_DIR/scripts/cite_validate.py" --result /app/output/result.json --case /input/case.json
```
Both must not report `fail`. `verify` re-checks contiguity, two-way sync, first-appearance order and verbatim metadata; `cite_validate` checks contract fields, placement specificity and case-declared denominators.

### Step 6 — Evidence and boundaries
Fill `change_records` (every correction you made to the engine output, with `from`/`to`/`reason`), `uncertain`, `sources` (files actually read) and `version_boundary`. Keep `efficiency` and `innovation_evidence` short and derived from fields already in the result — e.g. edit operations applied, final numbering range, and the merge criterion actually used on this library.

## result.json shape (ILLUSTRATIVE STRUCTURE — not case data)

Field names below are one common shape. **Use the field names and counts declared by `case.output_contract`**; if they differ, the case wins. The engine already emits this shape; replace every `<...>` with a value read from the case.

```json
{
  "case_id": "<from case.json>",
  "status": "ok",
  "final_manuscript": [{"sentence_id": "<id>", "text": "<claim> [1,2].", "citation_ids": ["<lib_id>"]}],
  "reference_list": [{"number": 1, "ids": ["<lib_id>"], "title": "<verbatim>", "authors": "<verbatim>",
                      "year": "<verbatim>", "doi": "<verbatim>", "type": "<verbatim>",
                      "venue": "<verbatim>", "merge_reason": "<why>", "canonical_id": "<lib_id>"}],
  "citation_placements": [{"sentence_id": "<id>", "lib_id": "<lib_id>", "number": 1,
                           "rationale": "<claim phrase needing support + why this source matches>",
                           "evidence_quote": "<verbatim from source or sentence>"}],
  "merges": [{"ids": ["<lib_id>"], "decision": "merged", "reason": "<criterion>", "canonical_id": "<lib_id>"}],
  "merge_rejects": [{"ids": ["<lib_id>"], "decision": "not_merged", "reason": "<discriminating field>"}],
  "edit_log": [{"op": "<delete|insert|reorder>", "target": "<id>", "detail": "<what changed>"}],
  "change_records": [{"change": "<what>", "detail": "<before -> after>"}],
  "uncertain": [{"item": "<what>", "reason": "<why>"}],
  "sources": ["<files actually read>"],
  "efficiency": {"edit_ops_applied": "<n of m>", "renumber_range": "<1..N>", "engine": "deterministic"},
  "innovation_evidence": {"sync_pair": "<body number set == reference_list number set>", "merge_criterion": "<criterion used>"},
  "version_boundary": {"diff_summary": "<summary>", "manual_confirm": [], "material_gaps": [], "anomalies": []}
}
```

## Failure handling

| Situation | Action |
|:-|-|
| Engine exits `2` (schema) | Use the manual fallback; record `"engine": "manual fallback"` in `efficiency` and the reason in `uncertain`. |
| Edit operation unresolved by the engine | Decide from the case text; if the case does not say, leave it applied-as-unspecified and record it in `uncertain`. |
| Library field missing | Copy only what exists; put the gap in `uncertain` / `material_gaps`. |
| Two entries ambiguous (same title, no DOI) | Do not merge; add to `merge_rejects` with the discriminating field plus `uncertain`. |
| Numbers would skip | Never accept a gap: re-run the engine, which numbers by first appearance. |
| Checker flags metadata drift | Recopy from the exact canonical record; do not guess. |
| Cannot finish | Save honest partial, `status: partial`, list unfinished ids. |

## Resources
- `scripts/cite_engine.py` — deterministic edit → renumber → sync → dedupe engine (stdlib only) plus `verify` mode.
- `scripts/cite_validate.py` — strict checker for contract fields, numbering, sync, placement specificity, verbatim metadata; case-denominator-aware.
- `references/interface.md` — field spec, merge criteria, examples (all schematic).
