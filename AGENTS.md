Read [docs/writing-blood.md](docs/writing-blood.md) before changing Blood code: habits, mistakes that compile, and ways around
what the compiler refuses. Before building a technique that another engine has, read [docs/research.md](docs/research.md).

Code that is vendored, translated or closely adapted from another project is listed in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) with its file, source and license, in the same pull request.

Right before merging a pull request, join it with current main in a worktree and run `blood check` there (20 seconds). Two
that are green and merge cleanly in git can still break each other: one adds a member to an enum, the other a `match` over it.

    git fetch origin main <branch> && git worktree add --detach /tmp/join origin/main && cd /tmp/join
    git merge --no-edit origin/<branch> && blood check

If main has changed a package that the pull request changes too since its checks ran, also run that package's tests there, such
as `blood test pkg/engine` (70 seconds; `pkg/exec` with `--release`). Two changes that compile together can still undo each
other: one rewrites a filter by its shape, the other gives it a new one. This is a local run only. If it passes, merge at once
and don't wait for new checks.

CI skips a system that has already passed with the same code diff, so a push that only edits `docs/`, `tests/` or Markdown, or merges
main without changing the pull request's code, is green within a minute.

Write commits, pull requests, docs and code comments for database engineers. Use the standard technical term (predicate pushdown,
row group, cold cache, p50 latency), be precise and dense, and don't paraphrase or explain terms the reader knows.

Commit and pull request titles are `area: what changed`, imperative, about 60 characters at most, one change each:
`bench: separate process startup from query latency`. Details go in the body.

Squash-merge every pull request. The squash commit's title is the pull request's title plus its number (`bench: pin lake files in page
cache (#312)`), and its body is a short summary, not the list of commits. Branch each pull request from current main: after a squash, the
old branch's commits aren't in main's history, so building on it causes conflicts.

    gh api -X PUT repos/nicosuave/iceblood/pulls/<n>/merge -f merge_method=squash \
      -f commit_title='area: what changed (#<n>)' -f commit_message='<summary>'
