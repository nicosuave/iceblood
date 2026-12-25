# Checks of the Node package

```sh
(cd node && npm install)
node tests/node/check.mjs ./iceblood      # the sources in node/ over that binary
tests/node/installed.sh ./iceblood        # packs it, installs it into a new folder, compiles types.ts and runs the checks there
```

Each takes about 10 seconds. CI runs the second one on Linux, macOS and Windows. The check that a killed program takes its engine with it runs on Linux only.
