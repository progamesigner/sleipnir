# Build the image and change the project

## Layout

- `Dockerfile` has one stage per tool and a final stage that copies the results together.
- `rootfs/` is copied over `/` last. It holds the s6 service definitions in `etc/s6-overlay`, and the `sleipnir` command in `usr/local/bin` and its Python modules in `usr/local/lib/sleipnir`.
- `versions` selects what each build installs.
- `tests/` checks the scripts in `rootfs/` without a container.

## Tests

```sh
python3 -m unittest discover -s tests -v
```

The tests need Python 3, `gpg`, `ssh-agent`, `ssh-keygen`, `curl` and `jq`, and take about a minute and a half. One OpenCode plugin test is skipped without `node`. They copy each script, replace its fixed paths and `s6-setuidgid ubuntu` with temporary ones, and run it for real: the unlock tests start their own `gpg-agent` and `ssh-agent`, and the health check tests serve HTTP over a real Unix socket, with success, failure and timeout cases.

`test.yaml` runs them on every pull request and on every push to a branch other than `main`. For `main`, `publish.yaml` calls the same workflow before it builds the image, and `update.yaml` calls it before it merges new versions. Run them yourself before you send a change.

They do not start s6 or a container. Checking the whole container lifecycle still needs a built image and a container runtime.

## Versions

`versions` contains build selections as plain `KEY=VALUE` entries, without quotes, comments or shell expressions. The publish workflow passes the file contents directly to the build action.

Dockerfile defaults use `latest`, `main` or `none` where supported. `none` on a direct-download stage is an unset marker and does not produce a complete image, so a bare `docker build .` without the file fails. Python source verification uses the cosign version default provided by the pinned devcontainers installer.

Published builds use the selections in `versions`, including a fixed devcontainers commit and a fixed VS Code commit. The agent CLI entries stay `latest`. The publish workflow also passes `AGENT_BUILD_ID`, which changes on every run, so each build reinstalls the agent CLIs and the final stage copies the new install instead of a cached layer from an earlier build.

## Local build

Use Bash to pass the same file without evaluating it as shell code:

```bash
build_args=()
while IFS= read -r selection || [[ -n "$selection" ]]; do
    build_args+=(--build-arg "$selection")
done < versions
docker buildx build "${build_args[@]}" --platform linux/amd64,linux/arm64 -t ghcr.io/progamesigner/sleipnir:latest .
```

Building both platforms on one machine emulates one of them and takes a long time. Drop `--platform` to build only your own. The herdr stage reads an optional `github_token` build secret to authenticate its release lookup (`--secret id=github_token,env=GITHUB_TOKEN`).

Release assets disagree about how to spell an architecture, so the Dockerfile maps `TARGETARCH` per tool. s6-overlay wants `x86_64`/`aarch64`. Tailscale takes `amd64`/`arm64` unchanged. The VS Code CLI wants `x64`/`arm64`. Inside the feature installers herdr uses `aarch64` where moshi-hook uses `arm64`.

Some stages verify what they download. herdr-core comes straight from `releases.herdr.dev`: its stage reads the version's `manifest.json`, picks `linux-x86_64` or `linux-aarch64`, and checks the archive's SHA-256 against it. osewa and Skírnir are checked against their release's `SHA256SUMS`. Rex comes as the `rex` package from Superlogical's signed apt repository, and the image keeps only the binary, the `xterm-rex` terminfo entry and the SSH snippet that downgrades `TERM` for hosts without it. The Kubernetes installer verifies the official SHA-256 checksum for both architectures, with Helm and Kustomize disabled.

The final stage fails the build when an expected binary is missing from `PATH`.

## Publishing

`publish.yaml` runs on every push to `main`, daily at 12:30 UTC, and on demand. It runs the tests first and publishes nothing if they fail. Then it builds `linux/amd64` and `linux/arm64` on native runners, with a build cache in the registry per platform, provenance and an SBOM. Finally it joins the platforms for each image, tagged `latest`, `sha-<short commit>` and a version of the form `YYYY.MM.DD-r<run number>`.

`public` publishes to `ghcr.io/progamesigner/sleipnir`, and `proprietary` to the private package `ghcr.io/progamesigner/sleipnir-proprietary`; both currently contain the same tools and use the same tags.

## Dependency updates

`update.yaml` checks stable upstream versions daily at 12:00 UTC and can also be run on demand. It changes only `versions`, opens one pull request from `automation/update-versions` as `github-actions[bot]` with signed commits, runs the tests on that commit, and squash-merges it when they pass. The daily publish run half an hour later builds the result.

If the tests fail, the pull request stays open and `main` keeps the old versions. The next run updates the same pull request and tests it again. A pull request opened by `github-actions[bot]` starts no workflows of its own, so look for the test result in the `update.yaml` run. The tests do not read `versions` or build the image, so a version that breaks the image build still reaches `main` and fails in the publish run instead.

- A source lookup failure stops the whole run, so there are no partial updates.
- Major upgrades and prereleases are excluded.
- `UBUNTU_VERSION`, `KUBECTL_VERSION`, `GO_VERSION`, `PHP_VERSION` and `PYTHON_VERSION` stay within their current minor series. Change those pins yourself.
- Agent entries set to `latest` remain unchanged.

The pull request includes a version table and the upstream release notes as published. The repository's Actions settings must allow GitHub Actions to create pull requests.

`K9S_VERSION` pins k9s, with stable updates within its current major version.

Dependabot separately proposes weekly updates for the Dockerfile's base images and the workflow actions.
