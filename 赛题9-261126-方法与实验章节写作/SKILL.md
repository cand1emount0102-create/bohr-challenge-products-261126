---
name: method-section-builder
description: "Build a reproducible method and experiment section from the supplied config snippets, training logs, dataset card and draft text: extract every required parameter with a verbatim source binding, correct draft value errors against the source, align dataset version and split, describe training/validation/testing separately with a decision point, fill a reproduction checklist without inventing values, and raise open questions for missing material. Use for methods/experiments writing, parameter-table generation and reproducibility tasks; do not use for polishing or citation management."
---

# Method and experiment section builder (Q9, v7)

Write method sections a reader can reproduce. Unconstrained agents copy wrong draft numbers forward, invent learning rates and seeds, omit half the parameters, blur the train/val/test conditions, and hide missing material instead of asking. This skill fixes those failures.

> **v7 变更（材料自适应）**：此前假设 case 直接给 config/log/dataset card 的文本与 source map。隐藏案例若只给配置文件、训练日志、代码目录，或干脆不给 source map，旧版就无从绑定。v7 新增 `scripts/material_ingest.py --kv`：先把真实文件读成文本，再从文本里抽出 `key=value` / `key: value` / `--flag value` 候选绑定（带 file:line），参数值直接抄 file:line，不靠记忆。
>
> Core idea: **every value has a source; every missing value is an open question.**

## Hard rules

1. **The case is the only denominator.** Read `/input/case.json` and `task.md`. Emit every field in `case.output_contract` (or the task spec); never self-select a shorter list. Required parameter keys, source maps, dataset card, baseline and evidence all come from the case. `case_id` is copied verbatim.
2. **No example values are answers.** Parameter names, numbers, dataset versions and metrics shown here are schematic illustrations only; real values come from the case material.
3. **Phases and decision points are explicit.** Describe training / validation / testing separately, each with its conditions. Include at least one real decision point (e.g. selecting the best epoch by validation metric) in the method steps.
4. **Parameter table covers every required key** declared by the case. Each row: key / value / unit / source / scope. `source` names where the value came from (config, log, code, manual_confirm).
5. **Values verbatim from source.** When the case supplies a source map, a `config`/`log` value must equal the mapped value exactly. Never "fix" a value to make the paragraph read better.
6. **Correct the draft against sources.** If the draft text disagrees with config/log/dataset card, the tables carry the SOURCE value and `version_boundary.corrections` records the change with a `draft -> correct` arrow.
7. **Dataset from card.** Copy version/size/split/split_method/preprocess verbatim from the case dataset card; correct a wrong draft version.
8. **Reproduction checklist, no invention.** Fill code_version / environment / seed / command / data_access. A field the material does not supply → `not reported`, plus an item in `open_questions` and `material_gaps`. Never invent a repo URL, command, environment or number.
9. **Baseline from case.** Copy baseline fields from the case; `evidence_id` from the case evidence whitelist. No invented baseline numbers.
10. **Honest limits.** `open_questions` is non-empty for missing material; `uncertain` names unconfirmable items; limits point to concrete missing scenarios, not "future work" boilerplate. `status` ∈ {ok, partial, unreadable, tool_missing}.
11. **Write the skeleton first, then fill.** Save `/app/output/result.json` with all contract fields early, then complete incrementally. Budget: 64 requests / 900 s / 16384 tokens per response.
12. **The checker is an aid, not the answer.** Fix real errors, but never weaken a correct answer to satisfy a check. The checker skips checks whose denominator the case did not supply and lists them in `skipped` — verify those manually.
13. **No source map, no free value.** When the case supplies no source map, a parameter value must come from `kv_candidates` (or a verbatim line you can point at) with its `file:line` recorded; a value that appears nowhere in the material is `not reported` + open question. The draft's own numbers are never a source.

## Workflow

1. **Contract** — read case.json/task.md; record output fields, required parameter keys, source maps, dataset card, baseline, draft text.
1b. **Intake — read the real files first** —
   ```bash
   python "$SKILL_DIR/scripts/material_ingest.py" --case /input/case.json --input-dir /input --out /app/work/materials.json --kv
   ```
   `readable_files` are the only acceptable sources. `kv_candidates` lists every `key = value` found in config/log/code with `file:line`; when the case has no source map, bind parameter values to those candidates **verbatim** (`source: "<file>:<line>"`). `case_shape.absent` tells you which denominators are missing — in particular, if there is no dataset card, every dataset field becomes `not reported` + open question, not a guess. If a file is `unreadable`, say so in `material_gaps`.
2. **Skeleton** — write result.json with `case_id`, `status`, every contract field empty.
3. **Parameters** — for each required key, pick its source and copy the value verbatim; note draft disagreements in corrections.
4. **Dataset & setup** — copy the dataset table from the card; write experiment_setup separating train/val/test with a decision point in method_steps.
5. **Draft alignment** — re-read the draft; fix every value that disagrees with a source; record each correction.
6. **Repro & baseline** — fill the checklist (absent → `not reported` + open question + material gap); fill baseline from the case.
7. **Validate** — `python "$SKILL_DIR/scripts/method_validate.py" --result /app/output/result.json --case /input/case.json`; fix real errors, re-run, then fill `uncertain`, `sources`, `version_boundary`.
8. **Record work and evidence** — fill two short top-level objects in result.json: `efficiency` (required parameter keys bound, draft corrections recorded, checklist gaps raised) and `innovation_evidence` (parameter source bindings matched to the case source map, open questions matched to material gaps). Derive every value from the case files or from fields already in result.json; do not invent numbers.

## result.json shape (ILLUSTRATIVE STRUCTURE — not case data)

Field names below are one common shape. **Use the field names and counts declared by `case.output_contract`**; if they differ, the case wins. Replace every `<...>` with a value read from the case.

```json
{
  "case_id": "<from case.json>",
  "status": "ok",
  "method_steps": [{"step": 1, "input": "<input>", "operation": "<operation>",
                    "output": "<output>", "judgment": "<a real decision point>"}],
  "experiment_setup": "<Training: <conditions>. Validation: <conditions>. Testing: <conditions>.>",
  "parameter_table": [{"key": "<required key>", "value": "<verbatim>", "unit": "<unit>",
                       "source": "<config|log|code|manual_confirm>", "scope": "<scope>"}],
  "dataset_table": {"name": "<from card>", "version": "<from card>", "size": "<from card>",
                    "split": "<from card>", "split_method": "<from card>", "preprocess": "<from card>"},
  "baseline_comparison": {"baseline_name": "<from case>", "baseline_version": "<from case>",
                          "same_budget": "<from case>", "metric": "<from case>",
                          "our_value": "<from case>", "baseline_value": "<from case>",
                          "evidence_id": "<case evidence id>"},
  "repro_checklist": {"code_version": "not reported", "environment": "not reported",
                      "seed": "<from material>", "command": "not reported", "data_access": "not reported"},
  "open_questions": [{"item": "<field>", "reason": "not in material; confirm with author"}],
  "uncertain": [{"item": "<what>", "reason": "<why>"}],
  "sources": ["<files actually read>"],
  "efficiency": {"params_bound": "<parameter_table row count from case.required_keys>", "draft_corrections": "<version_boundary.corrections count>", "checklist_gaps": "<open_questions count>"},
  "innovation_evidence": {"source_binding": "<parameter_table[].source matches case.source_map>", "gap_questions": "<open_questions match case material gaps>"},
  "version_boundary": {"diff_summary": "<summary>", "corrections": ["<draft> -> <correct>"],
                       "material_gaps": ["<field>"]}
}
```

## Failure handling

| Situation | Action |
|-|-|
| Config and log disagree | Prefer the field's declared source; put the conflict in `uncertain` + `open_questions`. |
| Required key absent from all sources | value `not reported`, source `manual_confirm`, add `open_questions`. |
| Draft value wrong | Correct to the source value; record in `corrections` with an arrow. |
| Checker flags a value | Recopy from the named source; do not guess. |
| Checker skipped a check | The case did not supply that denominator; verify manually against the case. |
| Cannot finish | Honest partial, `status: partial`, list unfinished items. |

## Resources
- `scripts/method_validate.py` — deterministic checker (standard library only), case-denominator-aware.
- `scripts/material_ingest.py` — material intake + `--kv` parameter harvest (config/log/code) with file:line provenance.
- `references/interface.md` — field spec, source-binding rules, examples (all schematic).
