# Releasing to GitHub and Homebrew

The [release workflow](../.github/workflows/release.yml) is started by hand. It builds `iceblood` for Linux (x86-64, ARM64), macOS (Apple Silicon) and Windows (x86-64), installs the Linux packages on Debian, Ubuntu, Rocky Linux and Fedora, queries with the command and the [ADBC driver](../pkg/adbc/README.md) of each, opens the notebook window on macOS and Windows, and publishes the archives, `.deb` and `.rpm` files with their SHA-256 sums.

1. Set the version in `pkg/version/version.blood`, on main or on a branch for the release. A published version is never replaced. Afterwards main gets the next one with `-dev0` after it, such as `0.5.0-dev0`, which can't be published.
2. Try it without publishing: `gh workflow run release.yml -R nicosuave/iceblood`, or **Run workflow** on the Actions page. The files are in the run's `release-*` artifacts.
3. Publish: `gh workflow run release.yml -R nicosuave/iceblood -f publish=true`. Add `-f commit=SHA` in both to release that commit, of main or of a branch with fixes for a release, rather than the newest of main. This tags the commit as `vVERSION` and creates the release with [these notes](notes.md). It builds everything again, about an hour. To publish the very files that were tested, push the commit to a `claude/` branch with `[wheels] [wasm]` in its message and add `-f run=RUN`, the number of its successful [release builds](../.github/workflows/wheels.yml) run.
4. Sign, notarize and publish the notebook's Mac app of that run, see below.
5. PyPI and npm take their packages from the same run. With their [trusted publishers](#pypi-and-npm-without-tokens) set up, add `-f packages=true` in step 3. By hand: see [python/RELEASE.md](../python/RELEASE.md) and [node/RELEASE.md](../node/RELEASE.md).

## Profile-guided optimization

The commands for Linux and Windows on x86-64 are built twice by [profiled.sh](profiled.sh): once to count what runs, and once optimized for those counts. The archives, `.deb`, `.rpm`, wheels and npm packages hold these programs, and the workflow runs `tests/quick.sh` on the one for Linux before anything is published. Everything else is built once, without a profile.

[train.py](train.py) is what it trains on: the queries of [tests/shapes](../tests/shapes/README.md) over a made-up web shop, writes to Iceberg tables, CSV and JSON files, and the server. No query or data of a benchmark that we publish belongs in there. After a change to it, time TPC-H, TPC-DS and writes against a build without a profile: code that the training misses isn't optimized for size, but a loop written without branches can get slower, as Zstandard's did.

## PyPI and npm without tokens

With `packages=true` the workflow uploads the wheels and npm packages itself. PyPI and npm accept them because they come from `release.yml` in the environment `release`, so no token is stored anywhere. Set that up once, shortly before a release: npm drops a new trusted publisher that hasn't published within two days.

1. GitHub, [Settings, Environments](https://github.com/nicosuave/iceblood/settings/environments): **New environment**, name `release`. Tick **Required reviewers** and add yourself. Under **Deployment branches and tags** choose **Selected branches and tags** and add `main`. Without this, anyone who can push a branch could publish. **Save protection rules**.
2. PyPI, [the project's publishing settings](https://pypi.org/manage/project/iceblood/settings/publishing/), GitHub tab: owner `nicosuave`, repository `iceblood`, workflow `release.yml`, environment `release`. **Add**.
3. npm, in a terminal. The first command asks for two-factor authentication in the browser; choose there to skip it for the next five minutes.

   ```sh
   npx npm@12 login
   for name in iceblood-linux-x64 iceblood-linux-arm64 iceblood-darwin-arm64 iceblood-windows-x64 iceblood iceblood-wasm; do
     npx npm@12 trust github "$name" --file release.yml --repo nicosuave/iceblood --env release --allow-publish --yes; sleep 2
   done
   ```

Each release then waits on its page under Actions until the reviewer presses **Review deployments** and approves it. If an upload fails, **Re-run failed jobs** passes over what is already there.

## The notebook's Mac app

macOS blocks a downloaded app that Apple hasn't notarized. The workflow builds *Iceblood Notebook.app* with an ad hoc signature, opens it, and keeps it as the artifact `notebook-macos-arm64`. The Developer ID certificate and the credentials for notarization are in the maintainer's keychain, not on GitHub, so the last step runs on that Mac:

```sh
packaging/notarize.sh RUN              # signs, notarizes and staples the app of that run, into dist/
packaging/notarize.sh RUN --publish    # and adds it to the release as iceblood-notebook-VERSION-macos-arm64.zip
```

`--publish` also starts the tap's workflow, which writes `Casks/iceblood-notebook.rb`. `CODESIGN_IDENTITY` and `NOTARY_PROFILE` name another certificate and another `notarytool` profile than `sidequery-notarization`.

## Homebrew

The formula is `Formula/iceblood.rb` in [nicosuave/homebrew-tap](https://github.com/nicosuave/homebrew-tap), whose `update-formula` workflow writes the version and sums of a release into it. The release workflow starts that one if the repository secret `HOMEBREW_TAP_TOKEN` holds a token that can write to the tap. Without it, start it yourself after a release:

```sh
gh api --method POST repos/nicosuave/homebrew-tap/dispatches -f event_type=update-formula \
  -f 'client_payload[formula]=iceblood' -f 'client_payload[version]=VERSION' -f 'client_payload[repo]=nicosuave/iceblood'
```

## Building the packages locally

Set `BLOOD_NO_RELR=1` on Linux: by default Blood packs relocations, and glibc before 2.36 can't load the program.

```sh
export BLOOD_NO_RELR=1
pkg/version/stamp.sh blood build iceblood.main --release -o iceblood
pkg/version/stamp.sh packaging/driver.sh libadbc_driver_iceblood.so --release
packaging/archive.sh ./iceblood ./libadbc_driver_iceblood.so linux-x86_64    # dist/iceblood-VERSION-linux-x86_64.tar.gz
packaging/linux.sh ./iceblood ./libadbc_driver_iceblood.so                   # dist/*.deb and dist/*.rpm
packaging/check.sh dist                                                      # installs them in Docker containers
```
