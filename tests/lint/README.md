# Blood's linter

`python3 tests/lint/run.py` runs `blood lint` over everything and fails when a file has more findings of a rule
than `known.txt` allows. It runs on every pull request that touches Blood code (`.github/workflows/lint.yml`).
It needs only Python and Blood, and takes about 15 seconds.

`known.txt` holds what was there when the check came in, so that only new findings fail: a file or declaration, a
rule and a count to a line. Fixed some? `run.py --write` makes the list match the code. Having fewer than the
list allows is no error.

If a finding is wrong or the code is right as it is, `run.py --raise` allows what is there now. Say why in the
pull request. `silent_catch` is the one that most often is deliberate: a comment beside the `catch` should say
why the failure doesn't matter.

The findings of packages that tests depend on (`.blood/pkgs`) are left out.
