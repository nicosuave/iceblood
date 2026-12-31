#!/usr/bin/env python3
"""Zero-trust verification auditor for IcebloodVerify (adapted from LeanDB).

Every target under `IcebloodVerify/Compiled/` MUST be 100% AST-compiled via
`blood2lean.py` (`n_ast == len(decls)` is enforced as a hard failure).

Checks performed:
  1. Re-runs `extract.py` against live `pkg/**/*.blood` into a temp directory,
     enforces `n_ast == len(decls)` on every target, and asserts byte-for-byte
     equality with every checked-in `Generated.lean` (zero drift).
  2. Strips Lean comments and rejects any occurrence of forbidden escape hatches
     (`axiom`, `opaque`, `sorry`, `admit`, `unsafe`, `implemented_by`, `extern`, `partial`).
  3. Builds Lean targets via `lake build`.
  4. For every target's `Contract.lean`, parses `-- Proof solution: <sym>`, verifies
     that `<sym>` typechecks against `ProofContract.ExpectedSolution` with
     `hyp = expectedHyp`, and runs `#print axioms <sym>` enforcing
     `axioms ⊆ {propext, Classical.choice, Quot.sound}`.
  5. Writes a structured JSON audit report when `--report` is given.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = Path(__file__).resolve().parent
LEAN_DIR = SCRIPT_DIR.parent
REPO_ROOT = LEAN_DIR.parent
PKG_DIR = LEAN_DIR / "IcebloodVerify"

sys.path.insert(0, str(SCRIPT_DIR))
import extract  # noqa: E402

ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
FORBIDDEN_TOKEN_RE = re.compile(
    r"(?m)(?:^\s*(?:axiom|opaque|unsafe|partial)\b|\b(?:sorry|admit)\b|@\[(?:implemented_by|extern)\b)"
)
SOLUTION_HEADER_RE = re.compile(r"^--\s*Proof solution:\s*([A-Za-z0-9_.]+)\s*$")
AXIOMS_OUTPUT_RE = re.compile(r"^'([^']+)' depends on axioms:\s*\[([^\]]*)\]\s*$")
NO_AXIOMS_OUTPUT_RE = re.compile(r"^'([^']+)' does not depend on any axioms\s*$")


def strip_lean_comments(source: str) -> str:
  """Remove nested /- ... -/ block comments and -- line comments (preserving newlines)."""
  out: list[str] = []
  i = 0
  n = len(source)
  block_depth = 0
  in_string = False
  while i < n:
    c = source[i]
    if block_depth > 0:
      if c == "/" and i + 1 < n and source[i + 1] == "-":
        block_depth += 1
        i += 2
      elif c == "-" and i + 1 < n and source[i + 1] == "/":
        block_depth -= 1
        i += 2
      else:
        if c == "\n":
          out.append("\n")
        i += 1
      continue
    if in_string:
      if c == "\\" and i + 1 < n:
        out.append("  ")
        i += 2
      elif c == '"':
        in_string = False
        out.append('"')
        i += 1
      else:
        out.append("\n" if c == "\n" else " ")
        i += 1
      continue
    if c == '"':
      in_string = True
      out.append('"')
      i += 1
    elif c == "/" and i + 1 < n and source[i + 1] == "-":
      block_depth = 1
      i += 2
    elif c == "-" and i + 1 < n and source[i + 1] == "-":
      while i < n and source[i] != "\n":
        i += 1
    else:
      out.append(c)
      i += 1
  return "".join(out)


def check_forbidden_tokens(lean_files: list[Path]) -> list[str]:
  errors: list[str] = []
  for path in sorted(lean_files):
    stripped = strip_lean_comments(path.read_text(encoding="utf-8"))
    for m in FORBIDDEN_TOKEN_RE.finditer(stripped):
      line_no = stripped.count("\n", 0, m.start()) + 1
      try:
        label = str(path.relative_to(REPO_ROOT))
      except ValueError:
        label = str(path)
      errors.append(f"{label}:{line_no}: forbidden token `{m.group(0).strip()}`")
  return errors


def check_extraction_drift(targets: list[str]) -> tuple[list[str], dict[str, dict]]:
  errors: list[str] = []
  meta: dict[str, dict] = {}
  with tempfile.TemporaryDirectory(prefix="iceblood-extract-audit-") as tmp:
    tmp_out = Path(tmp)
    extracted = extract.extract_all(tmp_out, targets)
    for qname in targets:
      _, name, _ = extract.ALL_TARGETS[qname]
      decls = extracted[qname]
      n_ast = sum(1 for d in decls if d.ast_compiled)
      if n_ast != len(decls) or not decls:
        errors.append(f"{qname}: target MUST be 100% AST-compiled, got {n_ast}/{len(decls)}")
      fresh = (tmp_out / "Compiled" / name / "Generated.lean").read_text(encoding="utf-8")
      checked_in_path = PKG_DIR / "Compiled" / name / "Generated.lean"
      if not checked_in_path.exists():
        errors.append(f"{qname}: missing {checked_in_path.relative_to(REPO_ROOT)}")
        continue
      checked_in = checked_in_path.read_text(encoding="utf-8")
      if fresh != checked_in:
        errors.append(
            f"{qname}: extraction drift detected in {checked_in_path.relative_to(REPO_ROOT)} "
            "(rerun `python3 lean/scripts/extract.py` and re-verify proofs)"
        )
      meta[qname] = {
          "name": name,
          "ast_compiled_count": n_ast,
          "total_decls": len(decls),
          "declarations": [
              {
                  "source": d.source_rel,
                  "kind": d.kind,
                  "name": d.name,
                  "lines": f"L{d.start_line}-L{d.end_line}",
                  "ast_compiled": d.ast_compiled,
                  "overflow_wrap": d.overflow_wrap,
                  "sha256": d.sha256,
              }
              for d in decls
          ],
      }
  return errors, meta


def parse_contract_solution(qname: str) -> str:
  _, name, _ = extract.ALL_TARGETS[qname]
  contract_path = PKG_DIR / "Compiled" / name / "Contract.lean"
  first_line = contract_path.read_text(encoding="utf-8").splitlines()[0]
  m = SOLUTION_HEADER_RE.match(first_line)
  if not m:
    raise ValueError(f"{contract_path}: missing `-- Proof solution: <name>` header on line 1")
  return m.group(1)


def lean_env() -> dict[str, str]:
  env = os.environ.copy()
  elan_bin = str(Path.home() / ".elan" / "bin")
  if elan_bin not in env.get("PATH", "").split(os.pathsep):
    env["PATH"] = f"{elan_bin}{os.pathsep}{env.get('PATH', '')}"
  return env


def run_lake_build(modules: list[str] | None = None) -> float:
  cmd = ["lake", "build"] + (modules if modules else [])
  t0 = time.monotonic()
  res = subprocess.run(
      cmd,
      cwd=LEAN_DIR,
      env=lean_env(),
      capture_output=True,
      text=True,
  )
  dt = time.monotonic() - t0
  if res.returncode != 0:
    raise RuntimeError(f"`{' '.join(cmd)}` failed:\n{res.stdout}\n{res.stderr}")
  return dt


def audit_target_axioms(qname: str, solution_sym: str) -> tuple[list[str], float]:
  _, name, _ = extract.ALL_TARGETS[qname]
  mod_prefix = f"IcebloodVerify.Compiled.{name}"
  contract_ns = f"{mod_prefix}.ProofContract"
  snippet = (
      f"import {mod_prefix}.Contract\n"
      f"import {mod_prefix}.Correctness\n"
      f"def _auditCheck : {contract_ns}.ExpectedSolution := {solution_sym}\n"
      f"example : _auditCheck.hyp = {contract_ns}.expectedHyp := rfl\n"
      f"#print axioms {solution_sym}\n"
  )
  t0 = time.monotonic()
  res = subprocess.run(
      ["lake", "env", "lean", "--stdin"],
      cwd=LEAN_DIR,
      env=lean_env(),
      input=snippet,
      capture_output=True,
      text=True,
  )
  dt = time.monotonic() - t0
  if res.returncode != 0:
    raise RuntimeError(f"axiom/contract check failed for {qname}:\n{res.stdout}\n{res.stderr}")

  axioms: list[str] | None = None
  for line in res.stdout.splitlines():
    line = line.strip()
    m_none = NO_AXIOMS_OUTPUT_RE.match(line)
    if m_none and m_none.group(1) == solution_sym:
      axioms = []
      break
    m_ax = AXIOMS_OUTPUT_RE.match(line)
    if m_ax and m_ax.group(1) == solution_sym:
      raw = m_ax.group(2).strip()
      axioms = [a.strip() for a in raw.split(",") if a.strip()] if raw else []
      break
  if axioms is None:
    raise RuntimeError(f"could not parse `#print axioms` output for {qname}:\n{res.stdout}")
  disallowed = [a for a in axioms if a not in ALLOWED_AXIOMS]
  if disallowed:
    raise RuntimeError(f"{qname}: disallowed axioms {disallowed} (allowed: {sorted(ALLOWED_AXIOMS)})")
  return axioms, dt


def main() -> int:
  parser = argparse.ArgumentParser(description="Audit IcebloodVerify extraction, build, contracts, and axioms.")
  parser.add_argument("--target", action="append", help="Audit only the named target(s) (e.g. Compiled/RealKey or RealKey)")
  parser.add_argument("--report", type=Path, help="Write JSON audit report to PATH")
  parser.add_argument("--skip-build", action="store_true", help="Skip `lake build` (assume already built)")
  args = parser.parse_args()

  targets = extract.resolve_target_names(args.target)

  drift_errors, extracted_meta = check_extraction_drift(targets)
  if drift_errors:
    for err in drift_errors:
      print(f"FAIL [drift]: {err}", file=sys.stderr)
    return 1
  comp_decls = sum(extracted_meta[t]["ast_compiled_count"] for t in targets)
  comp_total = sum(extracted_meta[t]["total_decls"] for t in targets)
  print(
      f"OK   [drift]: {len(targets)} Compiled targets ({comp_decls}/{comp_total} AST-compiled = 100%) "
      "match live pkg/**/*.blood byte-for-byte"
  )

  lean_files = list(PKG_DIR.rglob("*.lean")) + [LEAN_DIR / "IcebloodVerify.lean"]
  token_errors = check_forbidden_tokens(lean_files)
  if token_errors:
    for err in token_errors:
      print(f"FAIL [tokens]: {err}", file=sys.stderr)
    return 1
  print(f"OK   [tokens]: {len(lean_files)} Lean files free of sorry/admit/axiom/opaque/unsafe/partial")

  build_secs = 0.0
  if not args.skip_build:
    if args.target:
      modules = [f"IcebloodVerify.Compiled.{extract.ALL_TARGETS[q][1]}.Correctness" for q in targets]
      build_secs = run_lake_build(modules)
    else:
      build_secs = run_lake_build()
    print(f"OK   [build]: `lake build` succeeded in {build_secs:.2f}s")

  report_compiled: dict[str, dict] = {}
  for qname in targets:
    sym = parse_contract_solution(qname)
    axioms, dt = audit_target_axioms(qname, sym)
    print(f"OK   [axioms] {qname:22s} {sym} -> {axioms} ({dt:.2f}s)")
    report_compiled[extracted_meta[qname]["name"]] = {
        "solution": sym,
        "axioms": axioms,
        "audit_seconds": round(dt, 3),
        "ast_compiled_count": extracted_meta[qname]["ast_compiled_count"],
        "total_decls": extracted_meta[qname]["total_decls"],
        "declarations": extracted_meta[qname]["declarations"],
    }

  if args.report:
    args.report.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "audited_at": datetime.now(timezone.utc).isoformat(),
        "allowed_axioms": sorted(ALLOWED_AXIOMS),
        "build_seconds": round(build_secs, 3),
        "summary": {
            "compiled_targets": len(report_compiled),
            "compiled_ast_decls": comp_decls,
            "compiled_total_decls": comp_total,
        },
        "compiled": report_compiled,
    }
    args.report.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"OK   [report]: wrote {args.report}")

  return 0


if __name__ == "__main__":
  sys.exit(main())
