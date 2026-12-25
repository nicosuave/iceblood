# Documentation and benchmark site

A static site rendered from [docs/](../../docs/README.md), with a [front page](front.md) of its own. The generator is written in Blood; a change to a page of docs/ needs no
change here.

```sh
apps/site/build.sh                                    # renders to target/site/out
apps/site/build.sh --test                             # runs the generator's tests
python3 -m http.server -d target/site/out 8080        # any static server works, as do files opened directly
```

| Part of the site | Source |
|---|---|
| Front page | [front.md](front.md). The headline is README.md's first paragraph. `<!-- results of README.md -->` stands for the conditions and the chart of README.md's section with the same title, so no number is written twice |
| Navigation | The tables of `docs/README.md` and `docs/benchmarks/README.md`, in their order |
| Benchmark overview | Every report listed in `docs/benchmarks/README.md` that has a bar chart, with its first chart and the list below that table |
| Charts | Tables that follow a `<!-- chart: .. -->` comment, see [Adding a report](../../docs/benchmarks/README.md#adding-a-report) |
| Diagrams | Mermaid flowcharts, state diagrams and sequence diagrams, as SVG |
| Search | An index of all headings and the first 700 bytes below each, searched in the browser |

The build fails on links to files, pages or headings that don't exist, on charts that name a missing column, and on diagrams that don't parse.

Pages are plain HTML with one style sheet and one script ([static/](static)), which adds search, the theme switch and the charts by query. Without the script everything
but these three works. The fonts come from Google Fonts, with the system's as fallback.
