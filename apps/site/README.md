# Documentation and benchmark site

A static site rendered from [docs/](../../docs/README.md), with a [front page](front.md) of its own. The generator is written in Blood; a change to a page of docs/ needs no
change here.

```sh
apps/site/build.sh                                    # renders to target/site/out, to be opened as files or served
apps/site/build.sh --clean --demo DIR                 # as iceblood.org serves it, with the files of DIR at /demo
apps/site/build.sh --test                             # runs the generator's tests
```

| Part of the site | Source |
|---|---|
| Front page | [front.md](front.md). The headline is README.md's first paragraph. `<!-- results of docs/benchmarks/README.md -->` stands for the conditions and the chart of that page's section with the same title, so no number is written twice, and `<!-- by query: PAGE -->` for a report's first chart by query (`PAGE without Parquet files` leaves out the engines that don't read the Iceberg tables). A heading of level 3 has its code, tables and charts beside its text. After an engine change, run the query of "One query from SQL to pages" again |
| Navigation | The tables of `docs/README.md` and `docs/benchmarks/README.md`, in their order |
| Left out | What is for the engine's developers: research, the original design, Writing Blood and Verification (`internal` in [page.blood](page.blood)), and whatever follows `<!-- the site ends here -->` in a page. Links to these files go to GitHub |
| Benchmark overview | Every report listed in `docs/benchmarks/README.md` that has a bar chart, with its first chart and the list below that table |
| Charts | Tables that follow a `<!-- chart: .. -->` comment, see [Adding a report](../../docs/benchmarks/README.md#adding-a-report) |
| Diagrams | Mermaid flowcharts, state diagrams and sequence diagrams, as SVG |
| Search | An index of all headings and the text below each, loaded and searched in the browser |

The build fails on links to files, pages or headings that don't exist, on charts that name a missing column, and on diagrams that don't parse. It also fails when a benchmark names an engine's
version that isn't the newest in [versions.txt](versions.txt). Exceptions are listed there with their reason, and a build for iceblood.org needs that list checked on the same day.

Pages are plain HTML with one style sheet and one script ([static/](static)), which adds search, the theme switch and the charts by query. Without the script everything
but these three works. The fonts come from Google Fonts, with the system's as fallback.

## Hosting

The site is static files for iceblood.org. No generated page, `.wasm` or other build output is committed.

- **Cloudflare**: [wrangler.jsonc](wrangler.jsonc) serves `target/site/out` as Workers static assets, without a script. After `apps/site/build.sh --clean`, `npx wrangler deploy -c apps/site/wrangler.jsonc` publishes it. Nothing deploys automatically.
- **Redirects**: [redirect/](redirect) is a Worker that sends iceblood.dev, www.iceblood.dev and www.iceblood.org to iceblood.org with a 301, path and query kept.
- **Demo**: `--demo DIR` copies DIR, which needs an `index.html` with relative links, and only then links to it, first of all from the front page's main button. Cloudflare takes files up to 25 MiB. Run `tests/notebook/cards.py DIR` first: the demo's card on X needs its picture.
- **For search engines and link previews**: every page has a title, a description, a canonical address and Open Graph tags. `sitemap.xml`, `robots.txt` and `404.html` are generated.
- **Preview image**: [static/og.png](static/og.png) is a screenshot of [og.html](og.html) at 1200x630. After a change, take it again with a headless Chromium. static/og-demo.png is the same for the demo, from [og-demo.html](og-demo.html): it loads the live demo, so wait until the chart is there, and move the frame if the notebook's introduction changes its height.
