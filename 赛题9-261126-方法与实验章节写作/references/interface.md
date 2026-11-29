# Q9 Method-section interface (illustrative)

> All examples schematic, not real case data.

> The case.json supplied at runtime is the only denominator for field names, ids, counts and thresholds. When a case omits a denominator field (source map, dataset card, baseline, literature/evidence whitelist, gold groups), the checker SKIPS that check and lists it in `skipped` — verify it manually against the case instead of treating a skip as a pass on real data.

## result.json fields

| Field | Type | Meaning |
|-|-|-|
| case_id | string | From case.json |
| status | enum | ok / partial / unreadable / tool_missing |
| method_steps | list | `{step, input, operation, output, judgment}` |
| experiment_setup | string | train / val / test described separately |
| parameter_table | list | `{key, value, unit, source, scope}` |
| dataset_table | object | `{name, version, size, split, split_method, preprocess, usage}` |
| baseline_comparison | object | `{baseline_name, baseline_version, same_budget, metric, our_value, baseline_value, evidence_id}` |
| repro_checklist | object | `{code_version, environment, seed, command, data_access}` |
| open_questions | list | `{item, reason}` for missing/unconfirmable material |
| uncertain | list | `{item, reason}` |
| sources | list | files actually read |
| version_boundary | object | `{diff_summary, corrections, material_gaps}` |

## Source-binding rules

- `source=config` → value must equal `source_config[key]` verbatim.
- `source=log` → value must equal `source_log[key]` verbatim.
- `source=manual_confirm` (or `not reported`) → value cannot be verified from material; must appear in `open_questions`.
- Required keys come from `case.required_param_keys` (external denominator) — cover them all.

## Draft correction rules

- If `draft_text` value disagrees with its source, the parameter table / dataset_table must carry the SOURCE value, and `version_boundary.corrections` must record "draft → correct".
- Never carry a wrong draft value forward for readability.

## Repro checklist rules

- Five fields required. Absent from material → `"not reported"` AND an `open_questions` item naming the field.
- Never invent code version, command, environment, or data-access URL.

## Limits

- Point to concrete missing scenarios in the material. If the material gives none, state "not provided in material; confirm with author" rather than inventing a failure mode or writing boilerplate.

## v3 structure

- `experiment_setup`: three phases explicitly marked (Training/Validation/Test or 训练/验证/测试), each with its conditions.
- `method_steps`: at least one row has a non-empty `judgment` naming a decision point (e.g. select best epoch by validation MAE). All-`none` judgments are rejected.
