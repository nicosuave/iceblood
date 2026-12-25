# Releasing to npm

A version on npm can't be replaced, only followed by a new one.

1. Run `tests/wasm/all.sh`, which compares the module's answers with DuckDB's.
2. Set the version in `pkg/version/version.blood`, and merge that with `[wasm]` in the commit message. The [release workflow](../.github/workflows/wheels.yml) builds the module, packs it, and checks the package in Chrome.
3. Download it: `gh run download RUN -R nicosuave/iceblood -n npm-wasm -D npm`.
4. Look at it with `tar tvzf`: `src/iceblood.wasm`, `LICENSE`, and `THIRD_PARTY_NOTICES.md` are there.
5. Publish it: `npm publish FILE.tgz --access public`.
6. Check the release: `npm pack iceblood-wasm@VERSION` in a new folder, then `python tests/wasm/package.py` with that file.
