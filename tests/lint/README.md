# Blood's linter

`python3 tests/lint/run.py` compares `blood lint --json` with `known.txt` on every pull request that touches
Blood code. The list records a count per declaration and rule. Fixing a finding in one function cannot hide a new
one in another function in the same file. A package's name comes from its manifest. Fetched dependencies are excluded.

The site generator and notebook window have their own workspaces. The runner stages them under `target/lint/`
and runs `blood pkg fetch` for each lock. Only findings in the apps count there. Shared packages count once
in the root workspace. The notebook uses the browser build's manifest and source set, which includes all desktop
sources and `apps/notebook/web/web.blood`.

The check fails on new findings only. It names unused allowances, which a pull request that fixes some should drop. Fix new findings first. If a finding is deliberate,
explain it in the pull request. In particular, say at a `silent_catch` why losing the failure is safe.
Run `python3 tests/lint/run.py --write` to record the remaining counts and review the diff before committing it.
The old `--raise` spelling also drops unused allowances.

Run `python3 tests/lint/test_run.py` to test the comparison without the compiler.
