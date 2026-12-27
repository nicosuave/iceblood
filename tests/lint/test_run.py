"""Exercise the lint gate with findings in Blood's JSON format."""
import contextlib, io, json, pathlib, subprocess, tempfile, unittest

import run


def finding(name, file=None):
    item = {"def_name": name, "rule": "silent_catch", "message": "discarded error"}
    if file:
        item["span"] = {"file": file, "line": 15, "col": 8}
    return item


class Lint(unittest.TestCase):
    def test_warnings_are_reported_but_a_failed_lint_cannot_reset_the_list(self):
        items = [finding("engine.process")]
        for version in ({}, {"schema_version": 1, "errors": 0}):
            report = json.dumps({**version, "warnings": 1, "findings": items})
            done = subprocess.CompletedProcess(["blood", "lint"], 1, report, "")
            self.assertEqual(run.parse_report(run.ROOT, done), items)
        for code, out in [(1, '{"warnings":0,"errors":1,"findings":[]}'), (2, report), (1, "no report")]:
            with self.assertRaises(SystemExit):
                run.parse_report(run.ROOT, subprocess.CompletedProcess(["blood", "lint"], code, out, ""))

    def test_manifest_names_and_fetched_dependencies(self):
        ours = [finding("bench_app.main"), finding("s3sim_app.main"), finding("tls.io.connected"),
                finding("engine.Source.list", r"pkg\engine\bind.blood")]
        deps = [finding("verify.explore"), finding("verify.check", ".blood/pkgs/verify/check.blood")]
        self.assertEqual(list(run.owned(ours + deps, run.members(run.ROOT))), ours)

    def test_isolated_apps_are_linted_once_without_counting_shared_packages(self):
        for name, symbol in (("notebook", "window.main"), ("site", "site.main")):
            app = "apps/" + name
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=run.HERE) as tmp:
                workspace = pathlib.Path(tmp)
                run.stage(app, workspace)
                self.assertIn(app, run.members(workspace))
                self.assertTrue((workspace / app / "main.blood").is_file())
                self.assertFalse((workspace / app / "workspace").exists())
                self.assertEqual((workspace / "package.lock").read_bytes(),
                                 (run.ROOT / app / "workspace" / "package.lock").read_bytes())
                if name == "notebook":
                    self.assertTrue((workspace / "pkg/sql/parser.blood").is_file())
                stale = workspace / app / "renamed.blood"
                stale.touch()
                run.stage(app, workspace)
                self.assertFalse(stale.exists())
                keep = [finding(symbol), finding(symbol, app + "/main.blood")]
                skip = [finding("sql.Parser.name"), finding("sql.Parser.name", "pkg/sql/parser.blood")]
                self.assertEqual(list(run.owned(keep + skip, [app])), keep)

    def test_notebook_includes_the_browser_and_points_at_the_original_source(self):
        with tempfile.TemporaryDirectory(dir=run.HERE) as tmp:
            workspace = pathlib.Path(tmp)
            app = "apps/notebook"
            overlay = run.stage(app, workspace)
            for name in ("package.blood", "web.blood"):
                self.assertEqual((workspace / app / name).read_bytes(), (run.ROOT / app / "web" / name).read_bytes())
            items = [finding("window.notebook_open", "apps/notebook/web.blood"), finding("window.main")]
            got = list(run.app_findings(items, app, overlay))
            self.assertEqual([run.source(f) for f in got], ["apps/notebook/web/web.blood", None])

    def test_a_fix_cannot_pay_for_a_new_finding_in_the_same_file(self):
        original = finding("engine.first", "pkg/engine/bind.blood")
        other = finding("engine.second", "pkg/engine/bind.blood")
        with tempfile.TemporaryDirectory(dir=run.HERE) as tmp, contextlib.redirect_stdout(io.StringIO()) as output:
            path = pathlib.Path(tmp) / "known.txt"
            self.assertEqual(run.check([original], mode="--write", path=path), 0)
            self.assertEqual(run.check([original], path=path), 0)
            self.assertEqual(run.check([other], path=path), 1)
            self.assertIn("engine.second: 1 of silent_catch", output.getvalue())
            self.assertEqual(run.check([], path=path), 0)
            self.assertIn("engine.first: 1 unused allowance(s)", output.getvalue())
            # --write only adds, so that pull requests don't conflict over lines that they drop.
            self.assertEqual(run.check([other], mode="--write", path=path), 0)
            self.assertEqual(path.read_text(), "engine.first silent_catch 1\nengine.second silent_catch 1\n")
            self.assertEqual(run.check([original, other, other], path=path), 1)
            self.assertEqual(run.check([other], mode="--tidy", path=path), 0)
            self.assertEqual(path.read_text(), "engine.second silent_catch 1\n")
            self.assertEqual(run.check([original], path=path), 1)


if __name__ == "__main__":
    unittest.main()
