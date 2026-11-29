# Q10 Skill interface (v4)

## Inputs
- `/input/case.json`: `case_id`, `output_contract` (array of required result field names), and any task metadata.
- `/input/task.md`: natural-language task.
- `/input/project/`: editable LaTeX source tree (`main.tex`, sub-files, `.bib`). The project is the factual basis.

## Outputs
- `/app/output/result.json`: all `output_contract` fields plus `case_id`.
- `/app/output/preflight.json`: static scan report (always). `compile_report.json`: real compile report (when an engine exists).
- `/app/output/fixed_project/`: complete editable source tree after minimal repairs.
- A real PDF under the compile work dir when a compile succeeded (`compile_report.pdf_path`).

## Issue categories emitted by the scanner

| Category | Severity | Meaning |
|-|-|-|
| `undefined_ref` | error | `\ref`/`\eqref` key has no `\label` anywhere in the project. |
| `missing_bib_entry` | error | `\cite` key has no `.bib` entry. |
| `tabular_column_mismatch` | error | A tabular row supplies a different number of cells than its preamble declares. `\multicolumn` and escaped `&` are handled. |
| `package_after_document` | error | `\usepackage` appears after `\begin{document}`. |
| `missing_input` | error | `\input`/`\include` target file not found. |
| `env_mismatch` | error | `\begin{...}` not closed by the matching `\end{...}` (reported once at the opener). |
| `missing_package` | warning | A command requiring a known package is used but the package is not loaded in a valid preamble. |
| `math_delimiter` | warning | Unbalanced `$...$`, `\(...\)` or `\[...\]` delimiters. Warning only: macro tricks can split math across files. |

The scanner strips comments before matching, so commented-out commands are not defects. It never runs a compiler and never claims a successful build. The `compile` subcommand (v4) is separate: it really runs the detected engine and only reports success when a real PDF appears.

## Commands

```bash
SKILL_DIR=/skills/weekly-skill
# 1) static preflight (always)
python "$SKILL_DIR/scripts/latex_preflight.py" scan --root <project_dir> --out /app/output/preflight.json
# 2) real compile loop (when an engine is available)
python "$SKILL_DIR/scripts/latex_preflight.py" compile --root <project_dir> \
  --out /app/output/compile_report.json --max-rounds 4 --timeout 240
# 3) validate the result file
python "$SKILL_DIR/scripts/latex_preflight.py" check-result \
  --result /app/output/result.json --case /input/case.json --report /app/output/preflight.json
```

`compile` output fields: `status` (`tool_missing`/`failed`/`ok`), `compile_attempted`, `pdf_produced`, `pdf_path`, `rounds[]` (command + returncode), `commands[]`, `issues[]` (parsed from the real log, each with `file/line/category/severity/detail/source=compile_log`), and `log_excerpt`. No binary → `tool_missing` with no success claim. `status=ok` requires a real PDF on disk.

`check-result` verifies (v2 adds `validation_real_run`, `versions_detail` and a non-blocking `semantic_preservation` warning): contract fields present, correct `case_id`, honest status (no fabricated compile when no binary exists), non-empty issue list with required fields, all scan issues represented with matching file/line, one change record per issue, non-empty sources, a `validation.check_result` with real `passed/total`, build_record with `commands`, `rounds` and `versions` split into template/package/font, and non-empty fixed_files. A repair that changes a `\ref`/`\cite` target without a manual-confirmation note is reported as a warning.

## Minimal worked example (illustrative, not a real case)

Given `main.tex` line 8: `See Figure~\ref{fig:missing}.` and no `\label{fig:missing}`, the scanner emits:

```json
{"file":"main.tex","line":8,"category":"undefined_ref","severity":"error",
 "key":"fig:missing","detail":"...","fix":"Add \\label{fig:missing} at the intended figure, or change the reference."}
```

The agent writes `result.json.issues[0]` with the same file/line/category plus `root_cause`, `fix` and `source`, applies the smallest repair in `fixed_project/main.tex`, and records the change in `change_records[0]`. When a real compile is available, prefer the `compile` log as the primary issue source and set `status=ok` only if `compile_report.pdf_produced=true`. If no compiler exists, use the static fallback, set `status=partial`/`unverified` and `compiler.compile_attempted=false` — a build recipe is documented but marked unverified, never claimed as done.
