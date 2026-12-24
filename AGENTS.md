Read [docs/writing-blood.md](docs/writing-blood.md) before changing Blood code: habits, mistakes that compile, and ways around
what the compiler refuses. Before building a technique that another engine has, read [docs/research.md](docs/research.md).

Right before merging a pull request, join it with current main in a worktree and run `blood check` there (20 seconds). Two
that are green and merge cleanly in git can still break each other: one adds a member to an enum, the other a `match` over it.

    git fetch origin main <branch> && git worktree add --detach /tmp/join origin/main && cd /tmp/join
    git merge --no-edit origin/<branch> && blood check

If main has changed a package that the pull request changes too since its checks ran, also run that package's tests there, such
as `blood test pkg/engine` (70 seconds; `pkg/exec` with `--release`). Two changes that compile together can still undo each
other: one rewrites a filter by its shape, the other gives it a new one. This is a local run only. If it passes, merge at once
and don't wait for new checks.

Titles of commits and pull requests start with the area, then say in plain words what changed: `Benchmark: time iceblood and
DuckDB the same way`, not "Say what each time of the plain-file comparison includes, and open our tables first too". One change,
about 60 characters at most, clear to someone who hasn't followed the work. Details go in the body.
