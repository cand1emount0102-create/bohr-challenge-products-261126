# Q8 Intro/related-work interface (illustrative)

> All examples schematic, not real case data.

> The case.json supplied at runtime is the only denominator for field names, ids, counts and thresholds. When a case omits a denominator field (source map, dataset card, baseline, literature/evidence whitelist, gold groups), the checker SKIPS that check and lists it in `skipped` — verify it manually against the case instead of treating a skip as a pass on real data.

## result.json fields

| Field | Type | Meaning |
|-|-|-|
| case_id | string | From case.json |
| status | enum | ok / partial / unreadable / tool_missing |
| background | string | Grounded paragraph naming specific literature id + problem |
| related_work | list | `{dimension, items:[{ref_id, claim, condition, limitation}]}` |
| research_gap | object | `{statement, derived_from:[ref_id], how_this_work_fills}` |
| contributions | list | `{id, statement, evidence_id, evidence_kind}` |
| citation_coverage | list | ref ids actually discussed |
| uncertain | list | `{item, reason}` |
| sources | list | files actually read |
| version_boundary | object | `{diff_summary, author_judgments, manual_confirm}` |

## Grouping dimensions (examples)

- By problem setting: interface stability vs electrolyte vs stack pressure
- By method route: artificial layer / additive / 3D host / in-situ interphase
- By evaluation: cycling stability / Coulombic efficiency / temperature window

Each group needs a dimension name and ≥2 items. Within a group, compare on the shared dimension (conditions, limitations), not just list.

## Evidence binding rules

- `evidence_id` ∈ case.evidence ids only (e.g. M1, M2, E1, E2, T1).
- `evidence_kind` must equal that evidence's `type` (method/figure/table).
- Never use a literature id (R*) as evidence, and never invent a figure/table number.

## Gap derivation rules

- `derived_from` = ≥2 ref ids whose `limitation` fields jointly motivate the gap.
- All derived ids must be in `citation_coverage`.
- `how_this_work_fills` references only case evidence, not new conclusions.

## v3 verifiability

- `contributions[].statement` must echo a content keyword from the evidence `desc` (e.g. "gradient", "4 mA/cm2", "Coulombic efficiency"); vague "we study X" is rejected.
- `coverage_rationales: [{ref_id, why}]` must annotate every id in `citation_coverage` with why that work is key.
