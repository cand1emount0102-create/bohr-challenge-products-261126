#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Standalone text-only smoke test for the Q4 skill bundle.

Usage:
    python tests/smoke_test.py

It runs the clearly synthetic, two-column toy data shipped in ``examples/``
through the same zero-argument ``auto_run.py`` entry an Agent uses. The toy
values were written for software testing, are not scientific observations,
and are never presented as a platform-case result. No network is used.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
AUTO = ROOT / "scripts" / "auto_run.py"
CASE = ROOT / "examples" / "toy_case.json"
TOY = ROOT / "examples" / "toy_data.csv"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    assert AUTO.is_file() and CASE.is_file() and TOY.is_file()
    case = json.loads(CASE.read_text(encoding="utf-8"))
    assert case["case_id"] == "synthetic-toy-demo"
    assert "SYNTHETIC TOY DATA" in case["note"]
    assert len(TOY.read_text(encoding="utf-8").strip().splitlines()) == 31
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    with tempfile.TemporaryDirectory(prefix="q4_v7_smoke_") as td:
        tmp = Path(td)
        out, work = tmp / "output", tmp / "work"
        cmd = [sys.executable, str(AUTO), "--case", str(CASE), "--out", str(out),
               "--work", str(work)]
        started = time.perf_counter()
        proc = subprocess.run(cmd, cwd=str(tmp), env=env, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120)
        elapsed = time.perf_counter() - started
        if proc.returncode != 0:
            print(proc.stdout[-2000:])
            print(proc.stderr[-2000:], file=sys.stderr)
            raise AssertionError(f"auto_run exit={proc.returncode}")
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        verification = json.loads((out / "verification.json").read_text(encoding="utf-8"))
        stats = json.loads((out / "stats.json").read_text(encoding="utf-8"))
        assert result["status"] == "success"
        assert result["case_id"] == "synthetic-toy-demo"
        assert isinstance(result["steps"], list) and len(result["steps"]) >= 5
        assert all(s["status"] == "ok" for s in result["steps"])
        assert verification["all_pass"] is True and len(verification["checks"]) == 5
        assert all(c["pass"] for c in verification["checks"])
        assert stats["overall"]["n"] == 30
        assert stats["comparison"]["n_tested"] == 30 and stats["comparison"]["k"] == 3
        assert stats["db_audit"]["status"] == "not_applicable"
        for name in ("analysis_report.md", "figure1.svg", "figure1.png", "figure_code.py",
                     "pipeline_snapshot.py", "clean_table.csv", "traceability.json",
                     "steps.json", "db_audit.json", "figure_manifest.json"):
            assert (out / name).is_file(), name
        assert (out / "figure1.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        manifest = json.loads((out / "figure_manifest.json").read_text(encoding="utf-8"))
        assert manifest["backend"].startswith("matplotlib")
        assert manifest["n_points"] == 30 and manifest["groups"] == ["A", "B", "C"]
        first_svg, first_csv = _sha(out / "figure1.svg"), _sha(out / "clean_table.csv")
        # Re-run in-place with the same seed: visual artifacts and cleaned data must reproduce.
        proc2 = subprocess.run(cmd, cwd=str(tmp), env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=120)
        assert proc2.returncode == 0
        assert _sha(out / "figure1.svg") == first_svg
        assert _sha(out / "clean_table.csv") == first_csv
        assert "[auto_run] DONE" in proc.stdout and '"status": "success"' in proc.stdout
        print(f"SMOKE PASS: synthetic toy, 30 rows, 3 groups, 5 checks, {elapsed:.2f}s")
        print("Reproducible SVG and clean_table hashes across repeated run.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
