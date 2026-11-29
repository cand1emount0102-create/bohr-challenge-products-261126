#!/usr/bin/env python3
"""LaTeX preflight and real-compile loop (v4) - deterministic, standard library only.

Subcommands:
  scan          Scan a .tex project, emit issues with file/line/category/severity.
  compile       Really compile a project with detected TeX binaries, parse the
                log into file/line issues, and verify a PDF was produced.
                Never fabricates: no binary -> status tool_missing, no result.
  check-result  Validate result.json against the case contract and the scan report.

The scan path never claims a compile succeeded. The compile path only reports
success when a real binary ran and a real log shows an output PDF.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ISSUE_FIELDS = ("file", "line", "category", "severity", "detail", "fix")


def strip_comment(line: str) -> str:
    """Remove an unescaped '%' comment tail, keeping the newline offset."""
    out = []
    i = 0
    while i < len(line):
        c = line[i]
        if c == "\\":
            out.append(c)
            if i + 1 < len(line):
                out.append(line[i + 1])
                i += 2
                continue
            i += 1
            continue
        if c == "%":
            break
        out.append(c)
        i += 1
    return "".join(out)


def read_tex(path: Path) -> list[str]:
    return [strip_comment(x.rstrip("\r\n")) for x in path.read_text(encoding="utf-8", errors="replace").splitlines()]


def count_cols(spec: str) -> int:
    """Count actual columns in a tabular preamble (ignore rules and arguments)."""
    s = spec.strip()
    i, n = 0, 0
    while i < len(s):
        c = s[i]
        if c in "@><pmb":
            j = i + 1
            if j < len(s) and s[j] == "{":
                depth, j = 1, j + 1
                while j < len(s) and depth:
                    if s[j] == "{":
                        depth += 1
                    elif s[j] == "}":
                        depth -= 1
                    j += 1
                i = j
                continue
        if c in "lcrX":
            n += 1
        elif c == "*":
            m = re.match(r"\*\{(\d+)\}\{", s[i:])
            if m:
                cnt = int(m.group(1))
                rest = s[i + m.end():]
                depth, j = 1, 0
                while j < len(rest) and depth:
                    if rest[j] == "{":
                        depth += 1
                    elif rest[j] == "}":
                        depth -= 1
                    j += 1
                n += cnt * count_cols(rest[: j - 1])
                i += m.end() + j
                continue
        i += 1
    return n


def count_cells(line: str) -> int:
    """Count cells on one tabular row, honouring escaped & and \\multicolumn."""
    cells, i = 1, 0
    while i < len(line):
        if line[i] == "\\":
            if i + 1 < len(line) and line[i + 1] == "&":
                i += 2
                continue
            m = re.match(r"\\multicolumn\s*\{\s*(\d+)\s*\}", line[i:])
            if m:
                cells += int(m.group(1)) - 1
                j = i + m.end()
                # Skip the alignment and content groups: an '&' inside them is
                # cell content, not a column separator.
                for _ in range(2):
                    if j < len(line) and line[j] == "{":
                        depth, j = 1, j + 1
                        while j < len(line) and depth:
                            if line[j] == "{":
                                depth += 1
                            elif line[j] == "}":
                                depth -= 1
                            j += 1
                i = j
                continue
            i += 2
            continue
        if line[i] == "&":
            cells += 1
        i += 1
    return cells


def resolve_include(ref: str, current: Path, root: Path) -> Path | None:
    candidates = []
    base = current.parent / ref
    candidates += [base, root / ref]
    if not Path(ref).suffix:
        candidates += [Path(str(base) + ".tex"), Path(str(root / ref) + ".tex")]
    for c in candidates:
        if c.is_file():
            return c.resolve()
    return None


def scan(root: Path) -> dict:
    root = root.resolve()
    entry = root / "main.tex"
    if not entry.is_file():
        raise SystemExit(f"main.tex not found under {root}")

    files: dict[Path, list[str]] = {}
    queue = [entry.resolve()]
    issues: list[dict] = []
    while queue:
        p = queue.pop(0)
        if p in files:
            continue
        files[p] = read_tex(p)

    # Follow includes; collect issues for missing targets.
    include_re = re.compile(r"\\(?:input|include)\s*\{([^{}]+)\}")
    changed = True
    while changed:
        changed = False
        for p, lines in list(files.items()):
            for lineno, text in enumerate(lines, 1):
                for m in include_re.finditer(text):
                    target = resolve_include(m.group(1).strip(), p, root)
                    if target is None:
                        issues.append({
                            "file": p.relative_to(root).as_posix(), "line": lineno,
                            "category": "missing_input", "severity": "error",
                            "key": m.group(1).strip(),
                            "detail": f"\\input target {m.group(1).strip()!r} does not exist under the project",
                            "fix": "Supply the missing .tex file, or replace the \\input with the actual existing file path.",
                        })
                    elif target not in files:
                        files[target] = read_tex(target)
                        changed = True

    # Bib keys.
    bib_keys: set[str] = set()
    for bp in sorted(root.rglob("*.bib")):
        txt = bp.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"@\w+\s*\{\s*([^,\s]+)\s*,", txt):
            bib_keys.add(m.group(1))

    # Labels / refs across the whole project.
    labels: set[str] = set()
    refs: list[tuple[Path, int, str]] = []
    cites: list[tuple[Path, int, str]] = []
    for p, lines in files.items():
        for lineno, text in enumerate(lines, 1):
            for m in re.finditer(r"\\label\s*\{([^{}]+)\}", text):
                labels.add(m.group(1).strip())
            for m in re.finditer(r"\\(?:eqref|ref|autoref|pageref)\s*\{([^{}]+)\}", text):
                refs.append((p, lineno, m.group(1).strip()))
            for m in re.finditer(r"\\cite\w*\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}", text):
                for key in m.group(1).split(","):
                    key = key.strip()
                    if key:
                        cites.append((p, lineno, key))

    for p, lineno, key in refs:
        if key not in labels:
            issues.append({
                "file": p.relative_to(root).as_posix(), "line": lineno,
                "category": "undefined_ref", "severity": "error", "key": key,
                "detail": f"\\ref{{{key}}} has no matching \\label in the project",
                "fix": f"Add \\label{{{key}}} at the intended figure/table/section, or change the reference to an existing label.",
            })
    for p, lineno, key in cites:
        if key not in bib_keys:
            issues.append({
                "file": p.relative_to(root).as_posix(), "line": lineno,
                "category": "missing_bib_entry", "severity": "error", "key": key,
                "detail": f"\\cite{{{key}}} has no matching entry in any .bib file",
                "fix": f"Add a @article/@inproceedings entry with key {key} to refs.bib, or correct the citation key.",
            })

    # Environment pairing (stack), package declarations/order, tabular widths.
    required_pkg = {
        "includegraphics": "graphicx", "multirow": "multirow",
        "cellcolor": "xcolor", "rowcolor": "xcolor",
        "url": "url", "href": "hyperref",
    }
    # Packages loaded in a valid preamble (before \begin{document}); sub-files
    # inherit the main file's preamble, so package use is checked project-wide.
    loaded: set[str] = set()
    for p, lines in sorted(files.items()):
        for text in lines:
            if re.search(r"\\begin\s*\{\s*document\s*\}", text):
                break
            for m in re.finditer(r"\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\s*\{([^{}]+)\}", text):
                loaded.add(m.group(1).strip())

    for p, lines in sorted(files.items()):
        rel = p.relative_to(root).as_posix()
        doc_line = None
        env_stack: list[tuple[str, int]] = []
        unmatched_ends: dict[str, int] = {}
        tabular: tuple[int, int] | None = None  # (declared columns, opening line)
        dollar_open: int | None = None

        for lineno, text in enumerate(lines, 1):
            for m in re.finditer(r"\\(?:usepackage|RequirePackage)(?:\[[^\]]*\])?\s*\{([^{}]+)\}", text):
                if doc_line is not None and lineno > doc_line:
                    issues.append({
                        "file": rel, "line": lineno, "category": "package_after_document",
                        "severity": "error", "key": m.group(1).strip(),
                        "detail": "\\usepackage appears after \\begin{document}; it will not be applied correctly",
                        "fix": "Move the \\usepackage line into the preamble, before \\begin{document}.",
                    })
            if re.search(r"\\begin\s*\{\s*document\s*\}", text):
                doc_line = lineno

            for cmd, pkg in required_pkg.items():
                if re.search(r"\\" + cmd + r"\b", text) and pkg not in loaded:
                    issues.append({
                        "file": rel, "line": lineno, "category": "missing_package",
                        "severity": "warning", "key": pkg,
                        "detail": f"\\{cmd} is used but package {pkg} is not loaded in the preamble",
                        "fix": f"Add \\usepackage{{{pkg}}} before \\begin{{document}} if this command is intended.",
                    })

            for m in re.finditer(r"\\begin\s*\{([^{}]+)\}", text):
                name = m.group(1).strip()
                env_stack.append((name, lineno))
                if name in ("tabular", "tabularx", "tabular*"):
                    pm = re.match(r"\\begin\s*\{\s*" + re.escape(name) + r"\s*\}\s*\{([^{}]*)\}", text[m.start():])
                    if pm:
                        tabular = (count_cols(pm.group(1)), lineno)

            for m in re.finditer(r"\\end\s*\{([^{}]+)\}", text):
                name = m.group(1).strip()
                if env_stack and env_stack[-1][0] == name:
                    env_stack.pop()
                    if name in ("tabular", "tabularx", "tabular*"):
                        tabular = None
                else:
                    # A mismatched closer is reported once, at its opener, when
                    # the file is closed. Reporting both ends is a duplicate.
                    unmatched_ends[name] = lineno
                    if name in ("tabular", "tabularx", "tabular*"):
                        tabular = None

            if tabular is not None and lineno > tabular[1]:
                cells = count_cells(text)
                if cells and cells != tabular[0]:
                    issues.append({
                        "file": rel, "line": lineno, "category": "tabular_column_mismatch",
                        "severity": "error", "key": None,
                        "detail": f"tabular declares {tabular[0]} columns but this row supplies {cells} cells",
                        "fix": f"Adjust the row to {tabular[0]} cells or widen the tabular column specification to {cells} columns.",
                    })

        # Warning-level math delimiter balance (never an error: TeX macro
        # tricks can legitimately move the delimiter across files).
        for lineno, text in enumerate(lines, 1):
            i = 0
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == "$":
                    if dollar_open is None:
                        dollar_open = lineno
                    else:
                        dollar_open = None
                i += 1
            for opener, closer, label in (("\\(", "\\)", "\\(...\\)"), ("\\[", "\\]", "\\[...\\]")):
                if text.count(opener) != text.count(closer):
                    issues.append({
                        "file": rel, "line": lineno, "category": "math_delimiter",
                        "severity": "warning", "key": label,
                        "detail": f"Unbalanced {label} delimiters on this line",
                        "fix": "Add the matching closing delimiter or escape the literal one.",
                    })
        if dollar_open is not None:
            issues.append({
                "file": rel, "line": dollar_open, "category": "math_delimiter",
                "severity": "warning", "key": "$...$",
                "detail": "An inline math delimiter opened here is not closed in this file",
                "fix": "Close the math span with a matching $ or escape a literal dollar sign.",
            })

        for name, lineno in env_stack:
            closer = unmatched_ends.get(name)
            detail = (f"\\begin{{{name}}} at line {lineno} is not closed by a matching \\end{{{name}}}"
                      + (f"; found \\end{{{name}}} elsewhere at line {closer}" if closer else ""))
            issues.append({
                "file": rel, "line": lineno, "category": "env_mismatch",
                "severity": "error", "key": name,
                "detail": detail,
                "fix": f"Change the mismatched closing command to \\end{{{name}}} or add the missing \\end{{{name}}}.",
            })

    tools = {b: shutil.which(b) for b in ("pdflatex", "xelatex", "lualatex", "latexmk", "bibtex")}
    available = {k: v for k, v in tools.items() if v}
    issues.sort(key=lambda x: (x["file"], x["line"], x["category"]))
    return {
        "root": str(root),
        "files_scanned": [p.relative_to(root).as_posix() for p in sorted(files)],
        "compiler": {
            "available": bool(available),
            "binaries": {k: (v or "tool_missing") for k, v in tools.items()},
            "compile_attempted": False,
            "status": "unverified" if not available else "not_attempted_static_only",
        },
        "issues": issues,
        "issue_count": len(issues),
    }


# ---------------------------------------------------------------------------
# v4: real compile loop. Everything below only reports what actually happened.
# ---------------------------------------------------------------------------

def detect_toolchain() -> dict:
    tools = {b: shutil.which(b) for b in ("pdflatex", "xelatex", "lualatex", "latexmk", "bibtex")}
    available = {k: v for k, v in tools.items() if v}
    return {
        "binaries": {k: (v or "tool_missing") for k, v in tools.items()},
        "available": bool(available),
        "engine": next((b for b in ("pdflatex", "xelatex", "lualatex", "latexmk") if tools.get(b)), None),
        "bibtex": bool(tools.get("bibtex")),
    }


LOG_LINE_RE = re.compile(r"(?:\./)?([^\s:]+\.tex):(\d+):\s*(.*)")
LOG_ERROR_RE = re.compile(r"^!\s*(.*)")
LOG_WARN_RE = re.compile(r"(LaTeX Warning|Package \w+ Warning):\s*(.*)")


def parse_compile_log(log: str, root: Path) -> list[dict]:
    """Turn a real TeX log into structured issues. Only determinable items.

    LaTeX dumps the context line after a `!` error; the file:line is usually on
    the following `./file.tex:N:` line. We attach the nearest preceding error
    message to each locator, dedupe by (file, line, category), and never invent
    a location when none appears in the log.
    """
    issues: list[dict] = []
    pending_error: str | None = None
    seen: set[tuple] = set()
    for raw in log.splitlines():
        line = raw.strip()
        m_err = LOG_ERROR_RE.match(line)
        if m_err:
            msg = m_err.group(1).strip()
            if msg and not msg.lower().startswith("emergency stop"):
                pending_error = msg
            continue
        m_warn = LOG_WARN_RE.match(line)
        if m_warn:
            msg = (m_warn.group(2) or "").strip()
            low = msg.lower()
            if "citation" in low and "undefined" in low:
                key = re.search(r"citation[`'\"]([^'\"]+)[`'\"]", msg)
                pending_error = "undefined citation: " + (key.group(1) if key else msg)
            elif "reference" in low and "undefined" in low:
                key = re.search(r"reference[`'\"]([^'\"]+)[`'\"]", msg)
                pending_error = "undefined reference: " + (key.group(1) if key else msg)
            continue
        m_loc = LOG_LINE_RE.match(line)
        if m_loc and pending_error:
            f, ln, tail = m_loc.group(1), int(m_loc.group(2)), (m_loc.group(3) or "")
            category = "compile_error"
            low = pending_error.lower()
            if "undefined citation" in low:
                category = "missing_bib_entry"
            elif "undefined reference" in low:
                category = "undefined_ref"
            elif "undefined control sequence" in low or "unknown" in low:
                category = "undefined_command"
            elif "not found" in low or "file" in low:
                category = "missing_file"
            key = (f, ln, category)
            if key not in seen:
                seen.add(key)
                issues.append({
                    "file": f, "line": ln, "category": category, "severity": "error",
                    "detail": (pending_error + (" | " + tail if tail else ""))[:400],
                    "fix": "See the compiler message; apply the smallest source change that removes it.",
                    "source": "compile_log",
                })
            pending_error = None
    return issues


def compile_project(root: Path, out_dir: Path, max_rounds: int = 4, timeout: int = 240) -> dict:
    """Run a real pdflatex -> bibtex -> pdflatex x2 loop in a work copy.

    Returns a report describing only what actually ran. No binary -> tool_missing
    with no success claim. A run succeeds only if a real .pdf appears on disk.
    """
    tc = detect_toolchain()
    root = root.resolve()
    # `out_dir` is the path of the JSON report; the compile work area is a
    # sibling directory derived from it, never the report path itself.
    report_path = out_dir.resolve()
    work_root = report_path.parent / (report_path.stem + "_compile")
    work_root.mkdir(parents=True, exist_ok=True)
    entry = root / "main.tex"
    report: dict = {
        "toolchain": tc,
        "status": "tool_missing",
        "compile_attempted": False,
        "commands": [],
        "rounds": [],
        "issues": [],
        "pdf_produced": False,
        "pdf_path": None,
        "log_excerpt": "",
        "note": "",
    }
    if not tc["available"] or not tc["engine"]:
        report["note"] = "No TeX binary detected by shutil.which; no compile attempted."
        return report

    work = work_root / "compile_work"
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(root, work)
    # Use the absolute path reported by shutil.which, not the bare command name:
    # this works on POSIX and on Windows where the binary is a .cmd/.exe shim.
    engine = tc["binaries"].get(tc["engine"]) or tc["engine"]
    bibtex_bin = tc["binaries"].get("bibtex") if tc["bibtex"] else None
    job = "main"
    env = dict(os.environ)
    env.setdefault("TEXINPUTS", "")
    report["compile_attempted"] = True
    report["status"] = "failed"

    def run(cmd: list[str]) -> tuple[int, str]:
        report["commands"].append(" ".join(cmd))
        try:
            p = subprocess.run(cmd, cwd=work, capture_output=True, text=True,
                               timeout=timeout, env=env, errors="replace")
            return p.returncode, (p.stdout or "") + "\n" + (p.stderr or "")
        except subprocess.TimeoutExpired:
            return 124, "TIMEOUT after %ss" % timeout
        except OSError as e:
            return 127, "OS error: %s" % e

    all_issues: list[dict] = []
    full_log_parts: list[str] = []
    base_flags = ["-interaction=nonstopmode", "-file-line-error", f"{job}.tex"]
    rc, log = run([engine, *base_flags])
    full_log_parts.append(log)
    all_issues.extend(parse_compile_log(log, work))
    report["rounds"].append({"command": f"{engine} pass 1", "returncode": rc})
    if bibtex_bin and (work / f"{job}.aux").exists():
        rc2, log2 = run([bibtex_bin, job])
        full_log_parts.append(log2)
        report["rounds"].append({"command": "bibtex " + job, "returncode": rc2})
        for _ in range(2):
            rc3, log3 = run([engine, *base_flags])
            full_log_parts.append(log3)
            all_issues.extend(parse_compile_log(log3, work))
            report["rounds"].append({"command": engine + " rerun", "returncode": rc3})
    else:
        for _ in range(max_rounds - 1):
            rc3, log3 = run([engine, *base_flags])
            full_log_parts.append(log3)
            all_issues.extend(parse_compile_log(log3, work))
            report["rounds"].append({"command": engine + " rerun", "returncode": rc3})

    full_log = "\n".join(full_log_parts)
    # Never claim success from a return code alone; require a real PDF on disk.
    pdfs = sorted(work.rglob("*.pdf"))
    report["pdf_produced"] = bool(pdfs)
    report["pdf_path"] = (pdfs[0].relative_to(work).as_posix() if pdfs else None)
    report["status"] = "ok" if pdfs else "failed"
    # Dedupe issues across rounds.
    uniq: dict[tuple, dict] = {}
    for i in all_issues:
        uniq.setdefault((i["file"], i["line"], i["category"]), i)
    report["issues"] = sorted(uniq.values(), key=lambda x: (x["file"], x["line"], x["category"]))
    report["log_excerpt"] = "\n".join(full_log.splitlines()[-60:])
    return report


def check_result(result: dict, case: dict, report: dict) -> dict:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    contract = case.get("output_contract") or []
    missing = [k for k in contract if k not in result]
    add("output_contract_fields", not missing, "missing: " + ", ".join(missing) if missing else "all fields present")
    add("case_id", result.get("case_id") == case.get("case_id"), "case_id must come from input")

    status = result.get("status")
    add("status_honest", status in ("ok", "partial", "unverified", "failed"),
        "status must be ok/partial/unverified/failed, got " + repr(status))
    comp = result.get("compiler") or {}
    # status=ok is only honest if the result claims a real, PDF-backed compile.
    if status == "ok":
        br = result.get("build_record") or {}
        real_ok = bool(comp.get("compile_attempted")) and bool(br.get("pdf_produced"))
        add("ok_backed_by_real_compile", real_ok,
            "status=ok requires compiler.compile_attempted=true and build_record.pdf_produced=true")
    if not report["compiler"]["available"]:
        add("no_fabricated_compile", comp.get("compile_attempted") is False and status != "ok",
            "no TeX binary detected: compile_attempted=false and status != ok required")

    issues = result.get("issues") or []
    add("issues_nonempty", isinstance(issues, list) and len(issues) > 0, "issues must be a non-empty list")
    bad_shape = [i for i in issues if not all(f in i for f in ISSUE_FIELDS)]
    add("issue_shape", not bad_shape, f"{len(bad_shape)} issue(s) missing required fields")

    def norm_file(s: str) -> str:
        return s.replace("\\", "/").split("/")[-1]

    report_keys = {(norm_file(i["file"]), i["category"], i.get("key")): i for i in report["issues"]}
    result_keys = {(norm_file(i.get("file", "")), i.get("category"), i.get("key")): i for i in issues}
    uncovered = [k for k in report_keys if k not in result_keys]
    add("issue_coverage", not uncovered, "uncovered: " + repr(uncovered[:6]) if uncovered else "all scan issues represented")
    wrong_line = []
    for k, ri in result_keys.items():
        if k in report_keys:
            a, b = ri.get("line"), report_keys[k]["line"]
            if not isinstance(a, int) or abs(a - b) > 1:
                wrong_line.append((k, a, b))
    add("issue_lines", not wrong_line, "line mismatch: " + repr(wrong_line[:4]) if wrong_line else "lines match scan report")

    changes = result.get("change_records") or []
    add("change_records", isinstance(changes, list) and len(changes) >= len(report["issues"]),
        "one change record per scan issue expected")
    add("sources", isinstance(result.get("sources"), list) and len(result["sources"]) > 0,
        "sources must list actual input files")
    val = result.get("validation") or {}
    cr = val.get("check_result") or {}
    add("validation_real_run", isinstance(val, dict)
        and isinstance(cr.get("passed"), int) and isinstance(cr.get("total"), int)
        and cr["total"] >= 13 and cr["passed"] == cr["total"],
        "validation.check_result must record a real passed/total obtained after running the checker")
    br = result.get("build_record") or {}
    ver = br.get("versions")
    add("versions_detail", isinstance(ver, dict)
        and all(k in ver for k in ("template", "package", "font", "provided_by_input")),
        "build_record.versions needs template/package/font/provided_by_input")
    add("build_record", isinstance(br, dict) and bool(br.get("commands")) and "rounds" in br,
        "build_record needs commands and rounds")
    add("fixed_files", isinstance(result.get("fixed_files"), list) and len(result["fixed_files"]) > 0,
        "at least one editable fixed file must be listed")

    warnings: list[str] = []
    semantic_risk = [c for c in changes if isinstance(c, dict)
                     and any(t in (str(c.get("old", "")) + str(c.get("new", ""))) for t in ("\\ref{", "\\cite{"))
                     and str(c.get("old", "")) != str(c.get("new", ""))]
    uncertain_text = json.dumps(result.get("uncertain") or [], ensure_ascii=False)
    if semantic_risk and not any(k in uncertain_text for k in ("manual", "confirm", "semantic", "ambiguous", "human")):
        warnings.append("semantic_preservation: a reference/citation target changed without a manual-confirmation note")

    passed = sum(1 for c in checks if c["ok"])
    return {"passed": passed, "total": len(checks), "checks": checks, "warnings": warnings,
            "ok": passed == len(checks)}




# --------------------------------------------------------------- pdf verification

def _pdf_text(path: Path) -> tuple[str, str, int]:
    """Return (text, backend, pages). Tries pypdf, then a pure-stdlib reader."""
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(path))
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
        return text, "pypdf", len(reader.pages)
    except ImportError:
        pass
    except Exception:
        pass
    import re as _re
    import zlib as _zlib
    try:
        data = path.read_bytes()
    except OSError:
        return "", "unreadable", 0
    objs = {int(m.group(1)): m.group(2)
            for m in _re.finditer(rb"(\d+)\s+0\s+obj(.*?)endobj", data, _re.S)}
    pages = [n for n, b in objs.items() if _re.search(rb"/Type\s*/Page[^s]", b)]
    chunks = []
    for num in sorted(pages):
        body = objs[num]
        for ref in _re.findall(rb"/Contents\s+(\d+)\s+0\s+R", body):
            blob = objs.get(int(ref), b"")
            m = _re.search(rb"stream\r?\n", blob)
            if not m:
                continue
            raw = blob[m.end():blob.find(b"endstream", m.end())].rstrip(b"\r\n")
            try:
                raw = _zlib.decompress(raw)
            except _zlib.error:
                pass
            for line in _re.findall(rb"\((.*?)\)\s*Tj", raw, _re.S):
                chunks.append(line.decode("latin-1", "replace"))
    return "\n".join(chunks), "stdlib", len(pages)


def verify_pdf(pdf: Path, tex_root: Path | None = None,
               expect: list[str] | None = None) -> dict:
    """Check the compiled artifact itself, not the build log.

    A PDF on disk is necessary but not sufficient: the deliverable claim is that
    the fixed source *renders*. So look inside the PDF for unresolved-reference
    markers (LaTeX prints '??') and for the section titles the source declares.
    """
    errors, warnings = [], []
    if not pdf.exists():
        return {"status": "failed", "errors": ["pdf not found: %s" % pdf],
                "warnings": [], "stats": {}}
    text, backend, pages = _pdf_text(pdf)
    chars = len(text.strip())
    stats = {"pdf": pdf.name, "backend": backend, "pages": pages, "chars": chars}
    if pages == 0:
        errors.append("pdf reports 0 pages")
    if chars == 0:
        errors.append("no extractable text: the page may be an image or the file is truncated")

    qq = text.count("??")
    stats["unresolved_markers"] = qq
    if qq:
        errors.append("pdf shows %d unresolved reference marker(s) '??' - a \\ref/\\cite or table/figure number did not resolve" % qq)

    expected = list(expect or [])
    if tex_root:
        try:
            for tex in sorted(tex_root.rglob("*.tex")):
                src = tex.read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r"\\section\*?\{([^}]{1,160})\}", src):
                    expected.append(re.sub(r"\\[A-Za-z]+\*?(\{[^}]*\})?", "", m.group(1)))
        except OSError as exc:
            warnings.append("could not read tex root: %s" % exc)
    norm = lambda t: re.sub(r"\s+", " ", t).strip().lower()
    hay = norm(text)
    missing = [e for e in dict.fromkeys(x.strip() for x in expected if x and x.strip())
               if e and norm(e) not in hay]
    stats["expected_titles"] = len(expected)
    stats["missing_titles"] = missing[:10]
    if missing:
        warnings.append("%d declared section title(s) not found in the rendered text (check \\include/\\input and the ToC)" % len(missing))

    return {"status": "ok" if not errors else "failed", "errors": errors,
            "warnings": warnings, "stats": stats}


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--root", required=True)
    s.add_argument("--out", required=True)
    comp = sub.add_parser("compile")
    comp.add_argument("--root", required=True)
    comp.add_argument("--out", required=True)
    comp.add_argument("--max-rounds", type=int, default=4)
    comp.add_argument("--timeout", type=int, default=240)
    vp = sub.add_parser("verify-pdf")
    vp.add_argument("--pdf", required=True)
    vp.add_argument("--tex-root", default=None)
    vp.add_argument("--expect", default=None, help="comma-separated strings that must appear")
    vp.add_argument("--out", default=None)
    c = sub.add_parser("check-result")
    c.add_argument("--result", required=True)
    c.add_argument("--case", required=True)
    c.add_argument("--report", required=True)
    args = ap.parse_args()

    if args.cmd == "scan":
        rep = scan(Path(args.root))
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"issue_count": rep["issue_count"], "files": rep["files_scanned"],
                          "categories": sorted({i["category"] for i in rep["issues"]})}, ensure_ascii=False))
    elif args.cmd == "compile":
        rep = compile_project(Path(args.root), Path(args.out),
                              max_rounds=args.max_rounds, timeout=args.timeout)
        out = Path(args.out)
        out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": rep["status"], "compile_attempted": rep["compile_attempted"],
                          "pdf_produced": rep["pdf_produced"], "issue_count": len(rep["issues"]),
                          "rounds": len(rep["rounds"]), "engine": rep["toolchain"]["engine"]}, ensure_ascii=False))
    elif args.cmd == "verify-pdf":
        rep = verify_pdf(Path(args.pdf), Path(args.tex_root) if args.tex_root else None,
                         [x for x in (args.expect or "").split(",") if x.strip()])
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        sys.exit(0 if rep["status"] == "ok" else 1)
    else:
        result = json.loads(Path(args.result).read_text(encoding="utf-8"))
        case = json.loads(Path(args.case).read_text(encoding="utf-8"))
        rep = json.loads(Path(args.report).read_text(encoding="utf-8"))
        out = check_result(result, case, rep)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        sys.exit(0 if out["ok"] else 1)


if __name__ == "__main__":
    main()
