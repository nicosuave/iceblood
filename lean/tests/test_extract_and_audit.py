#!/usr/bin/env python3
"""Unit tests for the IcebloodVerify extraction and zero-trust audit scripts."""

from pathlib import Path
import sys
import tempfile
import unittest

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import audit  # noqa: E402
import extract  # noqa: E402


class TestExtractAndAudit(unittest.TestCase):
  def test_strip_lean_comments_preserves_lines_and_strips_nested(self):
    src = "def a := 1 -- sorry\n/- outer /- sorry -/ axiom -/\ndef b := 2\n"
    stripped = audit.strip_lean_comments(src)
    self.assertEqual(stripped.count("\n"), src.count("\n"))
    self.assertNotIn("sorry", stripped)
    self.assertNotIn("axiom", stripped)
    self.assertIn("def a := 1", stripped)
    self.assertIn("def b := 2", stripped)

  def test_forbidden_token_detector_rejects_sorry_and_axiom(self):
    with tempfile.TemporaryDirectory() as tmp:
      good = Path(tmp) / "Good.lean"
      good.write_text("-- sorry in comment\ndef ok : Nat := 1\n", encoding="utf-8")
      self.assertEqual(audit.check_forbidden_tokens([good]), [])

      bad_sorry = Path(tmp) / "BadSorry.lean"
      bad_sorry.write_text("theorem t : True := by sorry\n", encoding="utf-8")
      self.assertTrue(audit.check_forbidden_tokens([bad_sorry]))

      bad_axiom = Path(tmp) / "BadAxiom.lean"
      bad_axiom.write_text("axiom cheat : False\n", encoding="utf-8")
      self.assertTrue(audit.check_forbidden_tokens([bad_axiom]))

  def test_extraction_matches_checked_in_files_and_compiled_is_100_percent_ast(self):
    all_names = list(extract.ALL_TARGETS.keys())
    errors, meta = audit.check_extraction_drift(all_names)
    self.assertEqual(errors, [])
    self.assertEqual(set(meta.keys()), set(all_names))
    for qname, info in meta.items():
      self.assertGreater(info["total_decls"], 0, f"{qname} extracted zero declarations")
      if qname.startswith("Compiled/"):
        self.assertEqual(
            info["ast_compiled_count"],
            info["total_decls"],
            f"{qname} must be 100% AST-compiled",
        )

  def test_render_compiled_header_rejects_non_ast_decl(self):
    fake_decl = extract.ExtractedDecl(
        source_rel="pkg/fake.blood",
        kind="fn",
        name="fake",
        start_line=1,
        end_line=1,
        raw_source="fn fake() {}\n",
        ast_compiled=False,
    )
    with self.assertRaises(AssertionError):
      extract.render_compiled_header("Fake", [fake_decl])


if __name__ == "__main__":
  unittest.main()
