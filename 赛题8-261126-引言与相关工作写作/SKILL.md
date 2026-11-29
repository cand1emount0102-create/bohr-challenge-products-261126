---
name: intro-related-work-builder
description: "Draft a manuscript introduction and related-work section grounded in the supplied literature cards and evidence list: build a specific cited background, group related work by explicit dimensions with claim/condition/limitation triples, derive the research gap from at least two cited limitations without inverting their polarity, and bind each contribution to a real method/figure/table evidence id with checkable content. Use for introduction writing, related-work organization, gap derivation and contribution-alignment; do not use for polishing or citation numbering."
---

# Intro and related-work builder (Q8, v7)

Draft introductions a reviewer can verify. Unconstrained agents write empty "widely studied" backgrounds, list papers one by one without comparison, assert gaps without evidence, invert a source's limitation into a benefit, and cite figure numbers that do not exist. This skill fixes those failures.

> Core idea: **every statement traces to a card; every contribution traces to a real evidence id.**

## Hard rules

1. **The case is the only denominator.** Read `/input/case.json` and `task.md`. Emit every field in `case.output_contract` (or the task spec); never self-select a shorter list. All literature ids, evidence ids, counts and thresholds come from the case — not from examples in this Skill. `case_id` is copied verbatim.
2. **No example values are answers.** Ids, dimensions, numbers and sample sentences shown here are schematic illustrations only.
3. **Background is grounded.** Name at least one specific literature id and its concrete problem/constraint. Avoid empty-flow phrases ("widely studied", "of great importance", "近年来受到广泛关注") — use the case-declared list when supplied.
4. **Related work is grouped, not listed.** Build at least two groups (or the case-declared minimum), each with an explicit dimension (problem setting / method route / evaluation). Compare within a dimension, do not just enumerate.
5. **Each item is a triple from its card.** `claim` / `condition` / `limitation` copied or faithfully paraphrased from that literature card. Missing field → `not reported`, never invented.
6. **Gap is derived, polarity preserved.** `derived_from` cites at least two literature ids whose limitations support the gap; cited ids must appear in citation coverage. Never turn a source limitation into a benefit (e.g. "degrades above 60 C" must not become "remains stable above 60 C") — compare assertion polarity, not just keywords.
7. **Contributions bind to real evidence, with content.** Each contribution's `evidence_id` is from the case evidence whitelist and `evidence_kind` matches that evidence's type. Its statement names at least one concrete keyword from the evidence description so the support is checkable. Never cite a literature id as evidence or invent a figure number.
8. **Coverage is annotated.** List the key works actually discussed; for each, say why it is key. Metadata comes from the cards only.
9. **Honest boundaries.** Mark author judgments and unresolved limitations in `uncertain` and mirror them in `version_boundary.author_judgments`. `uncertain` is not empty when a limitation is unresolved. `status` ∈ {ok, partial, unreadable, tool_missing}.
10. **Write the skeleton first, then fill.** Save `/app/output/result.json` with all contract fields early, then complete incrementally. Budget: 64 requests / 900 s / 16384 tokens per response.
11. **The checker is an aid, not the answer.** Fix real errors, but never weaken a correct answer to satisfy a check. It skips checks whose denominator the case did not supply and lists them in `skipped` — verify those manually.
12. **Nothing unread stays in the draft.** Every claim, condition, limitation, number and citation must come from a file listed in `materials.json.readable_files` (or a case-declared card). If the material does not state it, write `not reported` or move it to `uncertain`. When literary cards are derived rather than supplied, name the source file per card in `sources`.

## Workflow

1. **Contract** — read case.json/task.md; record output fields, literature cards, evidence list, and any declared thresholds.
1b. **Intake — what material actually exists** — run:
   ```bash
   python "$SKILL_DIR/scripts/material_ingest.py" --case /input/case.json --input-dir /input --out /app/work/materials.json
   ```
   Use `readable_files` / `extracted/*.txt` as the only source of literature content. Read `case_shape.present` to see whether literature cards, an evidence list, a glossary or anchors are actually declared; `case_shape.absent` lists what is missing. If literature cards are absent, build them from the read texts (title/authors/year/claim/condition/limitation) and say in `sources` that the cards were derived, not supplied. If a file is `unreadable`, report it — never reconstruct a paper from its filename or from memory.
2. **Skeleton** — write result.json with `case_id`, `status`, every contract field empty.
3. **Background** — write a grounded paragraph naming a specific problem from at least one card; self-check against empty-flow phrases.
4. **Related work** — choose dimensions; assign every case paper to a group; fill claim/condition/limitation from each card.
5. **Gap** — write the gap; cite ≥2 limitation ids; explain how this work fills it using only case evidence; check polarity.
6. **Contributions** — bind each contribution to a real evidence id with matching kind and a content keyword; annotate coverage.
7. **Validate** — `python "$SKILL_DIR/scripts/intro_validate.py" --result /app/output/result.json --case /input/case.json`; fix real errors, re-run, then fill `uncertain`, `sources`, `version_boundary`.
8. **Record work and evidence** — fill two short top-level objects in result.json: `efficiency` (literature cards actually processed, groups formed with declared dimensions, evidence bindings used) and `innovation_evidence` (gap derivation from cited card limitations, contribution alignment to case evidence ids/kinds). Derive every value from the case files or from fields already in result.json; do not invent numbers.

## result.json shape (ILLUSTRATIVE STRUCTURE — not case data)

Field names below are one common shape. **Use the field names and counts declared by `case.output_contract`**; if they differ, the case wins. Replace every `<...>` with a value read from the case.

```json
{
  "case_id": "<from case.json>",
  "status": "ok",
  "background": "<grounded paragraph naming a specific literature id + its problem>",
  "related_work": [{"dimension": "<problem setting / method route / evaluation>",
                    "items": [{"ref_id": "<id>", "claim": "<from card>",
                               "condition": "<from card>", "limitation": "<from card>"}]}],
  "research_gap": {"statement": "<gap from cited limitations>", "derived_from": ["<ref_id>"],
                   "how_this_work_fills": "<uses only case evidence>"},
  "contributions": [{"id": "<id>", "statement": "<names evidence content keyword>",
                     "evidence_id": "<evidence id>", "evidence_kind": "<method|figure|table>"}],
  "citation_coverage": ["<ref_id>"],
  "coverage_rationales": [{"ref_id": "<id>", "why": "<why key>"}],
  "uncertain": [{"item": "<what>", "reason": "<why>"}],
  "sources": ["<files actually read>"],
  "efficiency": {"cards_processed": "<count from case.literature_cards>", "groups_formed": "<related_work group count>", "evidence_bindings": "<contributions count with case evidence ids>"},
  "innovation_evidence": {"gap_derivation": "<research_gap.derived_from ids match card limitations>", "contribution_alignment": "<contributions[].evidence_id and kind match case evidence>"},
  "version_boundary": {"diff_summary": "<summary>", "author_judgments": [], "manual_confirm": []}
}
```

## Failure handling

| Situation | Action |
|-|-|
| Card field missing | Write `not reported`; do not invent. |
| Fewer than 2 papers share a dimension | Regroup so each group meets the case minimum; note any single-paper dimension in `uncertain`. |
| Evidence id not found | Do not cite it; pick from the whitelist or mark `manual_confirm`. |
| Checker flags a paraphrase | Align wording to the card field; do not fabricate. |
| Checker skipped a check | The case did not supply that denominator; verify manually against the case. |
| Cannot finish | Honest partial, `status: partial`, list unfinished parts. |

## Resources
- `scripts/intro_validate.py` — deterministic checker (standard library only), case-denominator-aware.
- `scripts/material_ingest.py` — material intake (pdf/ooxml/json/text) and case-shape report; unreadable files are reported, never guessed.
- `references/interface.md` — field spec, grouping dimensions, examples (all schematic).
