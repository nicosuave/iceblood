# Releasing to npm

A version on npm can't be replaced, only followed by a new one.

1. Set the version in `pkg/version/version.blood`, and merge that with `[wheels]` in the commit message. The [release builds workflow](../.github/workflows/wheels.yml) packs and checks the packages on each system.
2. Download them: `gh run download RUN -R nicosuave/iceblood -p 'npm-*' -D npm`. The client, `iceblood-VERSION.tgz`, is the same in each folder.
3. Look at them with `tar tvzf`: the engine is executable, and `LICENSE` and `THIRD_PARTY_NOTICES.md` are there.
4. Publish the four `iceblood-<os>-<cpu>` packages first and the client last, so that nobody installs it without an engine: `npm publish FILE.tgz --access public`.
5. Check the release: `npm install iceblood@VERSION` in a new folder, then run `node tests/node/check.mjs --installed` there.
