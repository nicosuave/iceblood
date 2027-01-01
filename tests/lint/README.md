# Blood's linter

`python3 tests/lint/run.py` compares `blood lint --json` with `known.txt` on every pull request that touches
Blood code. The list records a count per declaration and rule. Fixing a finding in one function cannot hide a new
one in another function in the same file. A package's name comes from its manifest. Fetched dependencies are excluded.

The site generator and notebook window have their own workspaces. The runner stages them under `target/lint/`
and runs `blood pkg fetch` for each lock. Only findings in the apps count there. Shared packages count once
in the root workspace. The notebook uses the browser build's manifest and source set, which includes all desktop
sources and `apps/notebook/web/web.blood`.

The check fails on new findings only. Fix them first. If a finding is deliberate, explain it in the pull request.
In particular, say at a `silent_catch` why losing the failure is safe.
`python3 tests/lint/run.py --write` allows what is new and changes nothing else. Review the diff before committing it.

The check also names unused allowances. Leave them in: a dropped line conflicts with every other pull request that
changes the line beside it, and GitHub ignores `merge=union`. `run.py --tidy` drops them all, in a pull request of
its own. If main fails the check, wait for its repair instead of allowing the finding in your branch.

Run `python3 tests/lint/test_run.py` to test the comparison without the compiler.

`python3 tests/lint/notices.py` fails if the notices of the installed Blood list a project that `THIRD_PARTY_NOTICES.md` doesn't name.
An upgrade of Blood can add one.
