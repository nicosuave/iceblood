#!/usr/bin/env python3
"""Mutation tests proving `blood2lean.py` mechanically compiles EVERY `Compiled/` target.

For every target in `IcebloodVerify/Compiled/` (all 7 targets), mutating an operator,
guard, or loop condition in a temporary copy of the real `pkg/**/*.blood` file MUST:
  1. Mechanically change the emitted `Compiled/<Target>/Generated.lean` via `blood2lean.py`, AND
  2. Cause Lean 4 to reject the frozen `Compiled/<Target>/Correctness.lean` proof!
"""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
LEAN_DIR = SCRIPT_DIR.parent
REPO_ROOT = LEAN_DIR.parent

sys.path.insert(0, str(SCRIPT_DIR))
import audit  # noqa: E402
import extract  # noqa: E402

BLOOD_FILES = (
    "pkg/tabular/types.blood",
    "pkg/tabular/shape.blood",
    "pkg/engine/interval.blood",
    "pkg/engine/span.blood",
    "pkg/engine/text_span.blood",
    "pkg/exec/sort.blood",
    "pkg/exec/top_key.blood",
    "pkg/scan/sieve.blood",
    "pkg/scan/unit.blood",
    "pkg/scan/table.blood",
    "pkg/parquet/page_index.blood",
    "pkg/keyset/keyset.blood",
)


class TestBlood2LeanMutation(unittest.TestCase):
  def _check_mutation_breaks_proof(
      self,
      target: str,
      rel_blood: str,
      old_snippet: str,
      new_snippet: str,
      expected_lean_diff: str,
  ) -> None:
    qname = f"Compiled/{target}"
    src_path = REPO_ROOT / rel_blood
    original_blood = src_path.read_text(encoding="utf-8")
    self.assertIn(old_snippet, original_blood)
    mutated_blood = original_blood.replace(old_snippet, new_snippet, 1)
    self.assertNotEqual(original_blood, mutated_blood)

    with tempfile.TemporaryDirectory(prefix=f"iceblood-mut-{target}-") as tmp:
      tmp_root = Path(tmp)
      dst_blood = tmp_root / rel_blood
      dst_blood.parent.mkdir(parents=True, exist_ok=True)
      dst_blood.write_text(mutated_blood, encoding="utf-8")
      for rel in BLOOD_FILES:
        p = tmp_root / rel
        if not p.exists():
          p.parent.mkdir(parents=True, exist_ok=True)
          shutil.copy2(REPO_ROOT / rel, p)

      out_dir = tmp_root / "gen"
      extract.extract_all(out_dir, [qname], repo_root=tmp_root)
      mutated_lean = (out_dir / "Compiled" / target / "Generated.lean").read_text(encoding="utf-8")
      original_lean = (LEAN_DIR / "IcebloodVerify" / "Compiled" / target / "Generated.lean").read_text(encoding="utf-8")

      self.assertNotEqual(mutated_lean, original_lean)
      self.assertIn(expected_lean_diff, mutated_lean)

      spec_lean = (LEAN_DIR / "IcebloodVerify" / "Compiled" / target / "Spec.lean").read_text(encoding="utf-8")
      contract_lean = (LEAN_DIR / "IcebloodVerify" / "Compiled" / target / "Contract.lean").read_text(encoding="utf-8")
      corr_lean = (LEAN_DIR / "IcebloodVerify" / "Compiled" / target / "Correctness.lean").read_text(encoding="utf-8")

      self_prefix = f"import IcebloodVerify.Compiled.{target}."
      imports: list[str] = [
          "import IcebloodVerify.Core.Contract",
          "import IcebloodVerify.Core.Int64Ops",
      ]
      body_lines: list[str] = []
      for chunk in (mutated_lean, spec_lean, contract_lean, corr_lean):
        for line in chunk.splitlines():
          if line.startswith(self_prefix) or line.startswith("import IcebloodVerify.Core."):
            continue
          if line.startswith("import "):
            if line not in imports:
              imports.append(line)
            continue
          body_lines.append(line)

      res = subprocess.run(
          ["lake", "env", "lean", "--stdin"],
          cwd=LEAN_DIR,
          env=audit.lean_env(),
          input="\n".join(imports + [""] + body_lines) + "\n",
          capture_output=True,
          text=True,
      )
      self.assertNotEqual(
          res.returncode, 0,
          f"Mutating `{old_snippet}` -> `{new_snippet}` in {rel_blood} did NOT break {qname} proof!",
      )

  # 1. Compiled/RealKey (real_key + AST-compiled int_be loop)
  def test_real_key_gt_to_ge_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="RealKey",
        rel_blood="pkg/tabular/types.blood",
        old_snippet="if size > 0x7ff0_0000_0000_0000 { return NAN_KEY }",
        new_snippet="if size >= 0x7ff0_0000_0000_0000 { return NAN_KEY }",
        expected_lean_diff="size ≥ 0x7ff0000000000000",
    )

  def test_real_key_int_be_loop_guard_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="RealKey",
        rel_blood="pkg/tabular/types.blood",
        old_snippet="if i + 8 < b.len() && b[i] != (if v < 0 { 255u8 } else { 0u8 }) { return .None }",
        new_snippet="if i + 7 < b.len() && b[i] != (if v < 0 { 255u8 } else { 0u8 }) { return .None }",
        expected_lean_diff="(i + 7) <",
    )

  # 2. Compiled/Interval (mul_inv_pos + AST-compiled interval_div)
  def test_interval_mul_inv_ceil_to_floor_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="Interval",
        rel_blood="pkg/engine/interval.blood",
        old_snippet=".Some(tl) if tl > 0 => if oh is .Some(h) { opt_div_ceil(tl, h) } else { .Some(1) }",
        new_snippet=".Some(tl) if tl > 0 => if oh is .Some(h) { opt_div_floor(tl, h) } else { .Some(1) }",
        expected_lean_diff="opt_div_floor (tl) (h)",
    )

  def test_interval_div_zero_divisor_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="Interval",
        rel_blood="pkg/engine/interval.blood",
        old_snippet="if b.contains(0) { return Interval.any() }",
        new_snippet="if b.contains(0) { return Interval.empty() }",
        expected_lean_diff="Interval.emptyVal",
    )

  # 3. Compiled/TopKey (place_of + AST-compiled top_cutoff_add)
  def test_top_key_place_of_desc_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="TopKey",
        rel_blood="pkg/exec/sort.blood",
        old_snippet="if descending { -1 ^ x } else { x }",
        new_snippet="if descending { -x } else { x }",
        expected_lean_diff="(-(x))",
    )

  def test_top_key_cutoff_nulls_first_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="TopKey",
        rel_blood="pkg/exec/top_key.blood",
        old_snippet="let need: u64 = if nulls_first && c.saw_null { std.u64.saturating_sub(want, 1) } else { want }",
        new_snippet="let need: u64 = if nulls_first && c.saw_null { want } else { want }",
        expected_lean_diff="let need : UInt64 :=",
    )

  # 4. Compiled/TextSpan (AST-compiled past index mutation)
  def test_text_span_past_increment_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="TextSpan",
        rel_blood="pkg/engine/text_span.blood",
        old_snippet="out[out.len() - 1] = last + 1",
        new_snippet="out[out.len() - 1] = last + 2",
        expected_lean_diff="(last + 2)",
    )

  # 5. Compiled/Sifted (Sifted.useless threshold)
  def test_sifted_useless_gt_to_ge_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="Sifted",
        rel_blood="pkg/scan/sieve.blood",
        old_snippet="s.seen >= JUDGED && s.kept * 10 > s.seen * 9",
        new_snippet="s.seen >= JUDGED && s.kept * 10 >= s.seen * 9",
        expected_lean_diff="≥ ((s).seen * 9)",
    )

  # 6. Compiled/PagePrune (AST-compiled any_live word loop)
  def test_page_prune_any_live_loop_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="PagePrune",
        rel_blood="pkg/scan/unit.blood",
        old_snippet="if live[w] != 0 { return true }",
        new_snippet="if live[w] == 0 { return true }",
        expected_lean_diff="== 0)",
    )

  # 7. Compiled/DeleteScope (AST-compiled KeySet.lend mut receiver)
  def test_delete_scope_keyset_lend_gt_to_ge_breaks_proof(self):
    self._check_mutation_breaks_proof(
        target="DeleteScope",
        rel_blood="pkg/keyset/keyset.blood",
        old_snippet="    s.cols = cols.clone()\n    s.plain = s.dense && s.extent.oldest > last",
        new_snippet="    s.cols = cols.clone()\n    s.plain = s.dense && s.extent.oldest >= last",
        expected_lean_diff="≥ last)",
    )


if __name__ == "__main__":
  unittest.main()
