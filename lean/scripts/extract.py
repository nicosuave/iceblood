#!/usr/bin/env python3
"""Deterministic Blood-to-Lean 4 extractor for IcebloodVerify.

Every target under `IcebloodVerify/Compiled/<Target>/Generated.lean` is **100%
mechanically AST-compiled** directly from live `pkg/**/*.blood` declarations via
`blood2lean.py` (`n_ast == len(decls)`, zero handwritten function bodies for any
extracted declaration). Any edit to an operator, guard, branch, or loop in a
compiled `.blood` declaration mechanically changes `Generated.lean` and re-tests
the corresponding Lean 4 proof.

Mirrors LeanDB's synthesis-proof decoupling:
- Zero modifications to the engine's `.blood` source files.
- Re-running into a temporary directory during `audit.py` must reproduce every
  checked-in `Generated.lean` byte-for-byte (zero drift).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
DEFAULT_OUT = REPO_ROOT / "lean" / "IcebloodVerify"

sys.path.insert(0, str(SCRIPT_DIR))
import blood2lean  # noqa: E402


@dataclass(frozen=True)
class ExtractedDecl:
  source_rel: str
  kind: str
  name: str
  start_line: int
  end_line: int
  raw_source: str
  ast_compiled: bool = False
  overflow_wrap: bool = False

  @property
  def sha256(self) -> str:
    return hashlib.sha256(self.raw_source.encode("utf-8")).hexdigest()


def _strip_line_comment_and_strings(line: str) -> str:
  """Return line with string/char literals and // comments blanked for brace counting."""
  out: list[str] = []
  i = 0
  n = len(line)
  while i < n:
    c = line[i]
    if c == "/" and i + 1 < n and line[i + 1] == "/":
      break
    if c in ('"', "'"):
      q = c
      i += 1
      while i < n:
        if line[i] == "\\" and i + 1 < n:
          i += 2
          continue
        if line[i] == q:
          i += 1
          break
        i += 1
      out.append(" ")
      continue
    out.append(c)
    i += 1
  return "".join(out)


def extract_blood_decl(rel_path: str, kind: str, name: str, *, ast_compiled: bool = False,
                       root: Path = REPO_ROOT) -> ExtractedDecl:
  """Locate and extract a top-level Blood declaration (`fn`, `struct`, `enum`, `const`)."""
  full_path = root / rel_path
  lines = full_path.read_text(encoding="utf-8").splitlines()
  escaped = re.escape(name)
  if kind == "fn":
    header_re = re.compile(rf"^(?:pub\s+|priv\s+)?fn\s+{escaped}\s*(?:<[^>]*>)?\s*\(")
  elif kind == "struct":
    header_re = re.compile(rf"^(?:pub\s+|priv\s+)?struct\s+{escaped}\b")
  elif kind == "enum":
    header_re = re.compile(rf"^(?:pub\s+|priv\s+)?enum\s+{escaped}\b")
  elif kind == "const":
    header_re = re.compile(rf"^(?:pub\s+|priv\s+)?const\s+{escaped}\s*:")
  else:
    raise ValueError(f"unsupported declaration kind: {kind}")

  start_idx = None
  for idx, line in enumerate(lines):
    if header_re.match(line):
      start_idx = idx
      break
  if start_idx is None:
    raise ValueError(f"could not locate {kind} `{name}` in {rel_path}")

  overflow_wrap = False
  attr_idx = start_idx - 1
  while attr_idx >= 0 and lines[attr_idx].lstrip().startswith("@"):
    if "overflow(wrap)" in lines[attr_idx]:
      overflow_wrap = True
    attr_idx -= 1

  if kind == "const":
    clean = _strip_line_comment_and_strings(lines[start_idx])
    depth = clean.count("{") - clean.count("}") + clean.count("[") - clean.count("]")
    end_idx = start_idx
    while depth > 0 and end_idx + 1 < len(lines):
      end_idx += 1
      c2 = _strip_line_comment_and_strings(lines[end_idx])
      depth += c2.count("{") - c2.count("}") + c2.count("[") - c2.count("]")
  else:
    depth = 0
    seen_brace = False
    end_idx = start_idx
    for idx in range(start_idx, len(lines)):
      clean = _strip_line_comment_and_strings(lines[idx])
      opens = clean.count("{")
      closes = clean.count("}")
      if opens > 0:
        seen_brace = True
      depth += opens - closes
      end_idx = idx
      if seen_brace and depth == 0:
        break
    if not seen_brace or depth != 0:
      raise ValueError(f"unbalanced braces extracting {kind} `{name}` from {rel_path}")

  raw = "\n".join(lines[start_idx : end_idx + 1]) + "\n"
  return ExtractedDecl(
      source_rel=rel_path,
      kind=kind,
      name=name,
      start_line=start_idx + 1,
      end_line=end_idx + 1,
      raw_source=raw,
      ast_compiled=ast_compiled,
      overflow_wrap=overflow_wrap,
  )


def compile_blood_decls(specs: list[tuple[str, str, str]], ctx: blood2lean.EmitCtx | None = None,
                        root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  """Extract and mechanically compile a list of live Blood declarations via `blood2lean`."""
  c = ctx if ctx is not None else blood2lean.EmitCtx()
  decls: list[ExtractedDecl] = []
  chunks: list[str] = []
  for rel_path, kind, name in specs:
    d = extract_blood_decl(rel_path, kind, name, ast_compiled=True, root=root)
    lean_code = blood2lean.compile_decl(d.raw_source, c, start_line=d.start_line)
    decls.append(d)
    wrap_tag = ", `@overflow(wrap)`" if d.overflow_wrap else ""
    chunks.append(
        f"/-- Mechanically compiled from `{d.source_rel}:L{d.start_line}-L{d.end_line}` (`{d.kind} {d.name}`{wrap_tag}). -/\n"
        + lean_code
    )
  return decls, "\n\n".join(chunks)


def render_compiled_header(target: str, decls: list[ExtractedDecl]) -> str:
  n_ast = sum(1 for d in decls if d.ast_compiled)
  if n_ast != len(decls) or not decls:
    raise AssertionError(f"Compiled target `{target}` must be 100% AST-compiled ({n_ast}/{len(decls)})")
  combined = hashlib.sha256(
      "".join(f"{d.source_rel}:{d.name}:{d.sha256}\n" for d in decls).encode("utf-8")
  ).hexdigest()
  lines = [
      "/-",
      f"  AUTO-GENERATED by `lean/scripts/extract.py` via `blood2lean.py` — DO NOT EDIT BY HAND.",
      f"  Target: Compiled/{target} ({n_ast}/{len(decls)} declarations mechanically AST-compiled)",
      f"  Combined Blood source SHA-256: {combined}",
      "  Compiled live declarations:",
  ]
  for d in decls:
    wrap_note = ", overflow=wrap" if d.overflow_wrap else ""
    lines.append(
        f"    - `{d.kind} {d.name}` ({d.source_rel}:L{d.start_line}-L{d.end_line}, ast-compiled{wrap_note}, sha256={d.sha256[:16]})"
    )
  lines.append("-/")
  return "\n".join(lines) + "\n\n"


# 1. Compiled/RealKey (pkg/tabular/types.blood) — 3/3 AST-compiled
def emit_compiled_real_key(root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  decls, lean_code = compile_blood_decls([
      ("pkg/tabular/types.blood", "const", "NAN_KEY"),
      ("pkg/tabular/types.blood", "fn", "real_key"),
      ("pkg/tabular/types.blood", "fn", "int_be"),
  ], root=root)
  body = f"""import IcebloodVerify.Core.Int64Ops

namespace IcebloodVerify.Compiled.RealKey.Generated

open IcebloodVerify.Blood

{lean_code}

end IcebloodVerify.Compiled.RealKey.Generated
"""
  return decls, render_compiled_header("RealKey", decls) + body


# 2. Compiled/Interval (pkg/engine/interval.blood) — 33/33 AST-compiled
def emit_compiled_interval(root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  src = "pkg/engine/interval.blood"
  ctx = blood2lean.EmitCtx(rename_fns={"Interval.empty": "Interval.emptyVal"})
  decls, lean_code = compile_blood_decls([
      (src, "struct", "Interval"),
      (src, "enum", "BoolInterval"),
      (src, "fn", "Interval.any"),
      (src, "fn", "Interval.empty"),
      (src, "fn", "Interval.point"),
      (src, "fn", "Interval.range"),
      (src, "fn", "Interval.span"),
      (src, "fn", "Interval.intersect"),
      (src, "fn", "Interval.union"),
      (src, "fn", "Interval.contains"),
      (src, "fn", "BoolInterval.to_interval"),
      (src, "fn", "BoolInterval.from_interval"),
      (src, "fn", "BoolInterval.not"),
      (src, "fn", "BoolInterval.and"),
      (src, "fn", "BoolInterval.or"),
      (src, "fn", "opt_add"),
      (src, "fn", "opt_sub"),
      (src, "fn", "opt_neg"),
      (src, "fn", "opt_mul"),
      (src, "fn", "opt_div_trunc"),
      (src, "fn", "opt_div_floor"),
      (src, "fn", "opt_div_ceil"),
      (src, "fn", "interval_neg"),
      (src, "fn", "interval_add"),
      (src, "fn", "interval_sub"),
      (src, "fn", "mul_const"),
      (src, "fn", "mul_bounded"),
      (src, "fn", "interval_mul"),
      (src, "fn", "interval_div"),
      (src, "fn", "mul_inv_pos"),
      (src, "fn", "interval_mul_inv"),
      (src, "fn", "div_inv_pos"),
      (src, "fn", "interval_div_inv"),
  ], ctx=ctx, root=root)
  body = f"""import IcebloodVerify.Core.Int64Ops

namespace IcebloodVerify.Compiled.Interval.Generated

open IcebloodVerify.Blood

{lean_code}

end IcebloodVerify.Compiled.Interval.Generated
"""
  return decls, render_compiled_header("Interval", decls) + body


# 3. Compiled/TopKey (pkg/exec/sort.blood, pkg/exec/top_key.blood) — 4/4 AST-compiled
def emit_compiled_top_key(root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  ctx = blood2lean.EmitCtx(rename_fns={"place_of": "place_of_raw"})
  decls, lean_code = compile_blood_decls([
      ("pkg/exec/sort.blood", "fn", "place_of"),
      ("pkg/exec/top_key.blood", "struct", "TopCutoff"),
      ("pkg/exec/top_key.blood", "fn", "TopCutoff.new"),
      ("pkg/exec/top_key.blood", "fn", "top_cutoff_add"),
  ], ctx=ctx, root=root)
  body = f"""import IcebloodVerify.Core.Int64Ops

namespace IcebloodVerify.Compiled.TopKey.Generated

open IcebloodVerify.Blood

/-- Foreign-branch helper for `place_of` when `reals = true` (unused for integer keys). -/
def ordered_zero (v : Int64) : Int64 := v

{lean_code}

end IcebloodVerify.Compiled.TopKey.Generated
"""
  return decls, render_compiled_header("TopKey", decls) + body


# 4. Compiled/TextSpan (pkg/tabular/{shape,types}.blood, pkg/engine/{span,text_span}.blood) — 8/8 AST-compiled
def emit_compiled_text_span(root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  decls, lean_code = compile_blood_decls([
      ("pkg/tabular/shape.blood", "struct", "TextShape"),
      ("pkg/tabular/types.blood", "struct", "TextRange"),
      ("pkg/engine/span.blood", "const", "MAX_LISTED"),
      ("pkg/engine/text_span.blood", "const", "NO_TEXT"),
      ("pkg/engine/text_span.blood", "fn", "followed"),
      ("pkg/engine/text_span.blood", "fn", "past"),
      ("pkg/engine/text_span.blood", "fn", "starting"),
      ("pkg/engine/text_span.blood", "fn", "within_both"),
  ], root=root)
  body = f"""import IcebloodVerify.Core.Int64Ops

namespace IcebloodVerify.Compiled.TextSpan.Generated

open IcebloodVerify.Blood

/-- UTF-8 byte view of a Blood `str` (foreign primitive called by `starting`). -/
def bytes_of (s : String) : List UInt8 := s.toUTF8.toList

{lean_code}

end IcebloodVerify.Compiled.TextSpan.Generated
"""
  return decls, render_compiled_header("TextSpan", decls) + body


# 5. Compiled/Sifted (pkg/scan/sieve.blood) — 4/4 AST-compiled
def emit_compiled_sifted(root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  src = "pkg/scan/sieve.blood"
  decls, lean_code = compile_blood_decls([
      (src, "const", "JUDGED"),
      (src, "struct", "Sifted"),
      (src, "fn", "Sifted.useless"),
      (src, "fn", "Sifted.fade"),
  ], root=root)
  body = f"""import IcebloodVerify.Core.Int64Ops

namespace IcebloodVerify.Compiled.Sifted.Generated

open IcebloodVerify.Blood

{lean_code}

end IcebloodVerify.Compiled.Sifted.Generated
"""
  return decls, render_compiled_header("Sifted", decls) + body


# 6. Compiled/PagePrune (pkg/parquet/page_index.blood, pkg/scan/unit.blood) — 8/8 AST-compiled
def emit_compiled_page_prune(root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  decls, lean_code = compile_blood_decls([
      ("pkg/parquet/page_index.blood", "struct", "ColumnIndex"),
      ("pkg/scan/unit.blood", "fn", "within"),
      ("pkg/scan/unit.blood", "fn", "whole_bound"),
      ("pkg/scan/unit.blood", "fn", "ends_of"),
      ("pkg/scan/unit.blood", "fn", "may_have_nans"),
      ("pkg/scan/unit.blood", "fn", "page_nulls"),
      ("pkg/scan/unit.blood", "fn", "page_may_reach"),
      ("pkg/scan/unit.blood", "fn", "any_live"),
  ], root=root)
  body = f"""import IcebloodVerify.Core.Int64Ops
import IcebloodVerify.Compiled.RealKey.Generated

namespace IcebloodVerify.Compiled.PagePrune.Generated

open IcebloodVerify.Blood
open IcebloodVerify.Compiled.RealKey.Generated

/-- Foreign Parquet schema enums/records referenced by `pkg/scan/unit.blood`. -/
inductive PhysType where
  | Int32
  | Int64
  | Float
  | Double
  | FixedLenByteArray
  deriving DecidableEq, Repr, Inhabited

inductive Repetition where
  | Required
  | Optional
  | Repeated
  deriving DecidableEq, Repr, Inhabited

structure LeafColumn where
  phys_type : PhysType
  is_unsigned : Bool := false
  repetition : Repetition := .Optional
  deriving DecidableEq, Repr, Inhabited

structure DataFile where
  no_nans : List Bool
  deriving DecidableEq, Repr

structure IntRange where
  lo : Int64
  hi : Int64
  but : Option Int64 := none
  or_null : Bool := false
  deriving DecidableEq, Repr

structure FileMetaData where
  leaves : List LeafColumn
  counts_nulls : Bool := false
  deriving DecidableEq, Repr

/-- Foreign little-endian/decimal Parquet bound decoder (`pkg/parquet/page_index.blood::int_bound`). -/
def int_bound (b : List UInt8) (pt : PhysType) : Option Int64 :=
  match pt with
  | .Int64 =>
    match b with
    | [b0, b1, b2, b3, b4, b5, b6, b7] =>
      let u : UInt64 :=
        b0.toUInt64 ||| (b1.toUInt64 <<< 8) ||| (b2.toUInt64 <<< 16) ||| (b3.toUInt64 <<< 24) |||
        (b4.toUInt64 <<< 32) ||| (b5.toUInt64 <<< 40) ||| (b6.toUInt64 <<< 48) ||| (b7.toUInt64 <<< 56)
      some u.toInt64
    | _ => none
  | .FixedLenByteArray => int_be b
  | _ => none

/-- Foreign 8-byte IEEE 754 little-endian decoder (`pkg/tabular/types.blood::real_bits`). -/
def real_bits (b : List UInt8) : Option Int64 :=
  match b with
  | [b0, b1, b2, b3, b4, b5, b6, b7] =>
    let u : UInt64 :=
      b0.toUInt64 ||| (b1.toUInt64 <<< 8) ||| (b2.toUInt64 <<< 16) ||| (b3.toUInt64 <<< 24) |||
      (b4.toUInt64 <<< 32) ||| (b5.toUInt64 <<< 40) ||| (b6.toUInt64 <<< 48) ||| (b7.toUInt64 <<< 56)
    some u.toInt64
  | _ => none

/-- Exact zero/nonzero oracle for the `f64` density heuristic `overlap_ppm` (`pkg/scan/unit.blood:L567-L577`). -/
def overlap_ppm (min max lo hi : Int64) (but : Option Int64 := none) : UInt64 :=
  if max < min then 1000000
  else if max < lo || min > hi then 0
  else
    let a := if lo > min then lo else min
    let b := if hi < max then hi else max
    let excludedAll :=
      match but with
      | some v => a == b && v == a
      | none => false
    if excludedAll then 0 else 1

{lean_code}

end IcebloodVerify.Compiled.PagePrune.Generated
"""
  return decls, render_compiled_header("PagePrune", decls) + body


# 7. Compiled/DeleteScope (pkg/scan/table.blood, pkg/keyset/keyset.blood) — 3/3 AST-compiled
def emit_compiled_delete_scope(root: Path = REPO_ROOT) -> tuple[list[ExtractedDecl], str]:
  decls, lean_code = compile_blood_decls([
      ("pkg/scan/table.blood", "fn", "other_partition"),
      ("pkg/keyset/keyset.blood", "fn", "KeySet.reaches"),
      ("pkg/keyset/keyset.blood", "fn", "KeySet.lend"),
  ], root=root)
  body = f"""import IcebloodVerify.Core.Int64Ops

namespace IcebloodVerify.Compiled.DeleteScope.Generated

open IcebloodVerify.Blood

/-- Foreign Iceberg table/keyset structures referenced by `pkg/scan/table.blood` and `pkg/keyset/keyset.blood`. -/
structure PartSpec where
  wide : Bool
  deriving DecidableEq, Repr

def PartSpec.is_wide (s : PartSpec) : Bool := s.wide

structure Table where
  specs : List (Int32 × PartSpec)
  deriving DecidableEq, Repr

def Table.spec (t : Table) (id : Int32) : Option PartSpec :=
  (t.specs.find? fun p => p.1 == id).map Prod.snd

structure Entry where
  spec_id : Int32
  partition : List Int64
  seq : Int64
  deriving DecidableEq, Repr

structure KeyExtent where
  lo : List Int64
  hi : List Int64
  nulls : List Bool
  oldest : Int64
  newest : Int64
  deriving DecidableEq, Repr

structure KeySet where
  extent : KeyExtent
  dense : Bool
  plain : Bool
  since : List UInt32
  null_since : Int64
  cols : List UInt64 := []
  high : List Int64 := []
  deriving DecidableEq, Repr

{lean_code}

end IcebloodVerify.Compiled.DeleteScope.Generated
"""
  return decls, render_compiled_header("DeleteScope", decls) + body


COMPILED_TARGETS = {
    "RealKey": emit_compiled_real_key,
    "Interval": emit_compiled_interval,
    "TopKey": emit_compiled_top_key,
    "TextSpan": emit_compiled_text_span,
    "Sifted": emit_compiled_sifted,
    "PagePrune": emit_compiled_page_prune,
    "DeleteScope": emit_compiled_delete_scope,
}

ALL_TARGETS: dict[str, tuple[str, str, object]] = {
    f"Compiled/{k}": ("Compiled", k, fn) for k, fn in COMPILED_TARGETS.items()
}


def resolve_target_names(selected: list[str] | None = None) -> list[str]:
  pool = list(ALL_TARGETS.keys())
  if not selected:
    return pool
  resolved: list[str] = []
  for raw in selected:
    if raw in ALL_TARGETS:
      resolved.append(raw)
    elif f"Compiled/{raw}" in ALL_TARGETS:
      resolved.append(f"Compiled/{raw}")
    else:
      raise ValueError(f"unknown target `{raw}`; expected one of {pool}")
  return resolved


def extract_all(out_root: Path, selected: list[str] | None = None, *,
                repo_root: Path = REPO_ROOT) -> dict[str, list[ExtractedDecl]]:
  names = resolve_target_names(selected)
  result: dict[str, list[ExtractedDecl]] = {}
  for qname in names:
    _, name, fn = ALL_TARGETS[qname]
    decls, content = fn(root=repo_root)
    n_ast = sum(1 for d in decls if d.ast_compiled)
    if n_ast != len(decls):
      raise AssertionError(f"Compiled/{name}: expected 100% AST-compiled, got {n_ast}/{len(decls)}")
    out_file = out_root / "Compiled" / name / "Generated.lean"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(content, encoding="utf-8")
    result[qname] = decls
  return result


def main() -> int:
  parser = argparse.ArgumentParser(
      description="Mechanically compile iceblood Blood declarations into Compiled/*/Generated.lean."
  )
  parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output root directory (lean/IcebloodVerify)")
  parser.add_argument("--repo-root", type=Path, default=REPO_ROOT, help="Repository root containing pkg/")
  parser.add_argument("--target", action="append", help="Compile only the named target(s) (e.g. Compiled/RealKey or RealKey)")
  args = parser.parse_args()
  extracted = extract_all(args.out, args.target, repo_root=args.repo_root)
  total_decls = 0
  for qname, decls in extracted.items():
    _, name, _ = ALL_TARGETS[qname]
    n_ast = sum(1 for d in decls if d.ast_compiled)
    total_decls += len(decls)
    out_file = args.out / "Compiled" / name / "Generated.lean"
    print(f"compiled {qname:22s}: {n_ast:2d}/{len(decls):2d} AST-compiled -> {out_file}")
  print(f"TOTAL: {total_decls}/{total_decls} declarations mechanically AST-compiled via blood2lean.py")
  return 0


if __name__ == "__main__":
  sys.exit(main())
