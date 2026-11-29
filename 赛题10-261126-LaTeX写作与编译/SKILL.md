---
name: latex-preflight-repair
description: "Compile a small LaTeX project end-to-end, locate every error at file/line/root cause from the real compiler log, apply minimal semantic-preserving repairs, recompile to convergence, and deliver an editable source tree plus an honest reproducible build record. Falls back to deterministic static preflight when no TeX binary is available. Use for compile errors, broken refs/citations, tabular overflow, missing packages and repeatable builds; not for free-form writing or PDF-only delivery."
---

# LaTeX compile-and-repair loop (v7)

> **v7 变更（产物级验证）**：v4 只在日志层判断编译是否成功。v7 新增 `verify-pdf`：从**真实 PDF** 抽文本，检查页数/字符数、`??` 未解析引用标记、以及源码声明的章节标题是否真的渲染出来。日志干净但产物带 `??` 的情况，从此按失败处理。

A weak agent stops at the first compiler message, misses undefined references and bib mismatches, and often claims a compile it never ran. This skill drives the real compiler (when present), fixes the whole defect list, recompiles to a clean build, and keeps the deliverable editable. When no compiler exists, it degrades honestly to static preflight — never a fabricated compile.

> Core idea: **compile for real when you can; when you cannot, say so. Every defect has a file and a line. Every unverified state is labelled.**

## Runtime contract (read first)

- Inputs: `/input/case.json` (with `case_id`, `output_contract`), `/input/task.md`, and the source tree under `/input/project/` (or the path given in the case).
- Outputs: `/app/output/result.json` (all `output_contract` fields + `case_id`), `/app/output/fixed_project/` (complete editable tree), and the reports/artifacts you actually produce.
- Budget: 64 model requests / 900 s / 16384 tokens per response. Write the `result.json` skeleton early, then improve incrementally.
- `SKILL_DIR` = the directory containing this SKILL.md; scripts are at `$SKILL_DIR/scripts/`. Always define it explicitly before running scripts.
- A real TeX toolchain (`pdflatex`/`xelatex`/`lualatex`/`latexmk`, `bibtex`) may be preinstalled in the evaluation image. **Detect it; do not assume absence.**

## Hard rules

1. **Read the actual inputs.** Read `case.json`, `task.md`, and every `.tex`/`.bib` in the project. Trust the files, not the task label. `case_id` and contract fields come from the input.
2. **Detect the toolchain, then prefer the real compiler.** Run the toolchain probe (Step 1). If a TeX engine exists, follow the compile loop (Step 2). Only if none exists use the static fallback (Step 2b). Never fabricate a version, a log, a PDF, or a "compiled successfully" claim.
3. **Compile is evidence, not a claim.** `compiler.compile_attempted=true` only when the script actually ran a binary; `status=ok` only when the compile report shows `pdf_produced=true`. Otherwise `status=partial`/`unverified`/`failed`.
4. **One issue = one root cause from a real source.** Each issue carries `file`, `line`, `category`, `severity`, `root_cause`, `fix`, and `source` (`compile_log` or `static_scan`). Commented-out code is not a defect. Report every determinable issue, not just the first.
5. **Minimal, editable, meaning-preserving repairs.** Write a full editable tree to `/app/output/fixed_project/`. Apply the smallest change that removes the root cause. Never change a `\ref`/`\cite` target, number, or symbol that the input actually asserts: if a defect cannot be fixed without changing meaning, keep the original and flag it for author confirmation.
6. **Full contract in result.json.** Include `case_id` and **every** field in `case.output_contract`; copy field names from the contract, not from the example below.
7. **Recompile after repair.** Re-run the compile loop on `fixed_project`. Convergence (clean build or only author-confirmation items left) is the finish condition. Record real rounds and outcomes.
8. **Honest build record.** `build_record` states detected binaries, the exact command sequence, `rounds`, real `pdf_produced`, and `versions` as `{template, package, font, provided_by_input}` (each `not reported` unless actually supplied by input). Mark unverified steps.
9. **Traceable changes + honest uncertainty.** One `change_records` row per issue (`file/line/category/old/new/reason`). `sources` lists only real inputs. `uncertain` lists what could not be verified. Empty `uncertain` with no compiler is a bug.
10a. **Verify the artifact, not only the build.** After a real compile, extract text from the produced PDF (`verify-pdf`) and check page count, text length, unresolved `??` markers and the presence of declared section titles. A compile that yields `??` or an empty render is a failed deliverable, not a partial success.
10. **Verify the result file.** Run `check-result` after the final compile and copy its real `passed/total` into `validation.check_result`. Fix failing checks; do not hand-write `ok:true`.

## Workflow

### Step 0 — Contract and skeleton
Read inputs; record `case_id`, `output_contract`, project root. Write the `result.json` skeleton with all contract fields immediately.

### Step 1 — Toolchain probe
```bash
SKILL_DIR=/skills/weekly-skill
python "$SKILL_DIR/scripts/latex_preflight.py" scan \
  --root <project_dir> --out /app/output/preflight.json
```
The scan report's `compiler` block tells you whether an engine/bibtex were detected (`binaries`, `available`). You may also probe directly:
```bash
python -c "import shutil; print({b: shutil.which(b) for b in ('pdflatex','xelatex','lualatex','latexmk','bibtex')})"
```

### Step 2 — Real compile loop (when a TeX engine is available)
```bash
python "$SKILL_DIR/scripts/latex_preflight.py" compile \
  --root <project_dir> --out /app/output/compile_report.json \
  --max-rounds 4 --timeout 240
```
This runs a real `engine → bibtex → engine ×2` sequence in a work copy, parses the real log into file/line issues, and checks for a real output PDF. Read `compile_report.json`:
- `status`, `compile_attempted`, `pdf_produced`, `pdf_path`, `rounds`, `commands`
- `issues` (from the real log), `log_excerpt` (last 60 lines — use it to understand cascading errors)
Use these issues as your primary defect list. Fix them with minimal edits into `/app/output/fixed_project/`, then re-run Step 2 on `fixed_project` to confirm convergence. Record the real before/after rounds in `validation`.

### Step 2a — Inspect the rendered PDF, not just the log
A PDF on disk proves the engine exited; it does not prove the fix rendered. Open the artifact:
```bash
python "$SKILL_DIR/scripts/latex_preflight.py" verify-pdf \
  --pdf <compile_report.pdf_path or /app/output/fixed_project/main.pdf> \
  --tex-root /app/output/fixed_project --out /app/output/pdf_check.json
```
It extracts the real text from the PDF and reports:
- `stats.pages` / `stats.chars`: 0 pages or 0 characters means an empty/image-only render — not a success.
- `stats.unresolved_markers`: LaTeX prints `??` when a `\ref`/`\cite` (or table/figure number) failed to resolve. Any marker is an error to fix and recompile.
- `stats.missing_titles`: `\section` titles declared in the source that never appear in the rendered text (usually a broken `\include`/`\input` or a stale ToC).
Record the real numbers in `validation.pdf_check` and put `??` offenders in `issues` with the source that produced them. Never write `render_verified: true` without running this step.

### Step 2b — Static fallback (only when no engine was detected)
The `scan` report already lists all determinable issues with file/line/category. Apply the same minimal repairs into `/app/output/fixed_project/`, re-run `scan` on the fixed tree, and set `compiler.available=false`, `compile_attempted=false`, `status=partial`/`unverified`. Never claim a compile.

### Step 3 — Fill result.json
Fill `issues`, `change_records`, `build_record`, `sources`, `uncertain`, `validation`, `status`, and the two evidence fields below. Merge issues from the real compile (primary) and the static scan (catches bib/ref issues a compiler may mask); dedupe by `(file, line, category)`.

### Step 4 — Verify
```bash
python "$SKILL_DIR/scripts/latex_preflight.py" check-result \
  --result /app/output/result.json --case /input/case.json \
  --report /app/output/preflight.json
```
Fix every failing check, then re-run it once more and record the final `passed/total`.

## Evidence fields (short, embedded, derived from the case — these are what count)

Keep these at the top level of `result.json`, 1–3 lines each, values derived from the input case or from your own real outputs. Never invent timings, scores, or request counts.

- `efficiency`: measured comparison against the no-skill baseline using real artifacts — e.g. `{"defects_found_by_skill": <n>, "baseline_defects_found": <n>, "skill_line_numbers": <n>, "compile_rounds_to_converge": <n>, "rescan_after_repair": true}`. Fill numbers you actually observed; omit any you did not measure.
- `innovation_evidence`: the method boundary and value — e.g. `{"method": "real compile-log root-cause loop + minimal semantic-preserving repair + recompile to convergence", "boundary": "static fallback when no engine; no judgement of visual layout", "value": "catches cross-file ref/bib/column defects that a first compiler error hides"}`.

## result.json shape (illustrative — placeholders, NOT a real case)

```json
{
  "case_id": "<case.case_id from input>",
  "status": "<partial|unverified|failed|ok: only ok if pdf_produced=true>",
  "compiler": {"available": <from toolchain probe>, "compile_attempted": <bool>,
               "status": "<verified|unverified>", "binaries": {"pdflatex": "<path or tool_missing>"}},
  "issues": [{"file": "<file>", "line": <int>, "category": "<category>", "severity": "<error|warning>",
              "key": "<key or null>", "root_cause": "<why>", "fix": "<smallest fix>",
              "source": "<compile_log|static_scan>"}],
  "fixed_files": ["<editable file under fixed_project/>"],
  "build_record": {"commands": ["<real command sequence>"], "rounds": <int>,
                   "pdf_produced": <bool>, "pdf_path": "<path or null>",
                   "versions": {"template": "not reported", "package": "not reported",
                                "font": "not reported", "provided_by_input": false},
                   "unverified_steps": ["<steps not actually run>"]},
  "change_records": [{"file": "<file>", "line": <int>, "category": "<category>",
                      "old": "<original>", "new": "<repaired>", "reason": "<why semantic-preserving>"}],
  "sources": ["<real input files only>"],
  "uncertain": ["<what static analysis or the compile could not confirm>"],
  "validation": {"before": {"issue_count": <n>}, "after": {"issue_count": <n>},
                 "check_result": {"passed": <int>, "total": <int>, "ok": <bool>}},
  "efficiency": {"defects_found_by_skill": <n>, "compile_rounds_to_converge": <n>},
  "innovation_evidence": {"method": "<...>", "boundary": "<...>", "value": "<...>"}
}
```
Replace every `<...>` with values from the actual case and your real run. Do not copy literal example values.

## Failure handling

| Situation | Action |
|-|-|
| No TeX binary | Static fallback; `compiler.available=false`, `compile_attempted=false`, `status=partial`/`unverified`; still deliver repaired sources. |
| Compile fails with many errors | Work from the earliest file/line; apply minimal fixes; recompile. Use `log_excerpt` for cascades. |
| A fix would change scientific meaning | Keep the original, add a redundant label/entry where possible, record in `uncertain` + `change_records.reason`. |
| Input lacks material for a fix | Leave the original, add an `uncertain` item and a manual-confirmation note in `change_records`; do not invent. |
| Checker flags a missing field | Copy the field name from `case.output_contract`; never guess. |
| Cannot finish | Honest `status=partial`/`failed`, list unfinished items; never claim a compile or a score. |

## Resources
- `scripts/latex_preflight.py` — `scan` (deterministic static scanner), `compile` (real compile loop + log parser), `check-result` (contract/honesty checker). Standard library only.
- `scripts/latex_preflight.py` — `scan` / `compile` / `verify-pdf` / `check-result`.
- `references/interface.md` — field contract, issue categories, commands and examples.
