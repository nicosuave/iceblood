# Checks of the documentation

```sh
python examples.py ./iceblood                 # the pages that have a setup file, or those named after the binary
python links.py                               # links between Markdown files, anchors included
python layouts.py ./iceblood ./s3sim          # the table in docs/performance.md: partitioning, compaction, sorting, Bloom filters
```

`examples.py` runs `setup/PAGE.sql` against an empty `--folder`, then the ` ```sql ` blocks of `docs/PAGE.md` in order, each in a process of its own. A block
followed by a ` ```text ` block has to print it, if that is a table drawn by `duckbox`. The snapshot id and
the time in the examples are replaced by those of the first snapshot of the table named in the setup file's first line. A block after `<!-- not run: REASON -->` is skipped.

`layouts.py` takes a minute and needs `blood build s3sim_app.main --release -o s3sim`. Its times vary by about 10% between runs, bytes and requests by less.
