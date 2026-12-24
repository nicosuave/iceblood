# Checks of the documentation

```sh
python examples.py ./iceblood                 # every SQL block of the pages that have a setup file, or of the pages named after the binary
python links.py                               # links between Markdown files, anchors included
python layouts.py ./iceblood ./s3sim          # the table in docs/performance.md: partitioning, compaction, sorting, Bloom filters
```

`examples.py` runs `setup/PAGE.sql` against an empty `--folder`, then the ` ```sql ` blocks of `docs/PAGE.md` in order, each in a process of its own. A block
followed by a ` ```text ` block has to print it, if that is a table drawn by `duckbox`. A block after `<!-- not run: REASON -->` is skipped.

`layouts.py` takes a minute and needs `blood build s3sim_app.main --release -o s3sim`. Its times vary by about 10% between runs, bytes and requests by less.
