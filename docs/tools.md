# Tools in the image and how to update them

## Agent CLIs

`codex`, `copilot` and `opencode` (plus `claude` and `agy` in the private image) are installed at build time from the [progamesigner/devcontainers](https://github.com/progamesigner/devcontainers) feature installers, the same ones the devcontainers use, so versions and install paths stay consistent between the two. Their entries in `versions` are `latest`, and every published build reinstalls them, so a new image carries the newest CLIs of that day.

`gh` comes from the same feature set. The agents lean on it for anything involving a pull request, and `~/.config/gh` keeps the login, so mount a [volume](deployment.md#volumes) there.

The image also carries `bubblewrap`, `iproute2`, `iptables` and `slirp4netns`. Claude Code and Codex need bubblewrap for their sandboxes, and Copilot CLI's network sandbox needs the rest.

## Languages and their installers

Each language comes with the thing that installs its dependencies. Without it the toolchain cannot check out a repository and build it.

| Language | Installer | How it gets in |
| --- | --- | --- |
| PHP | `composer` | `COPY --from=composer/composer:<version>-bin`, an image that holds the phar and nothing else |
| Node | `npm` | bundled with the node feature |
| Python | `uv`, `uvx` | `COPY --from=ghcr.io/astral-sh/uv` |
| Rust | `cargo` (with `clippy` and `rustfmt`) | already in the rust feature |
| Go | `go` | already in the go feature |

Bun and Deno are installed as well.

`UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` point at `/usr/local/uv`, owned by `ubuntu` and on `PATH`, so `uv tool install` from a terminal lands somewhere usable. `NPM_CONFIG_PREFIX` is `/usr/local/npm` for the same reason. A repository that needs pnpm or yarn can reach them through `corepack`, which Node 24 still bundles.

## Everything else

The image has what an agent reaches for when a repository does not build on the first try: `build-essential`, `git`, `jq`, `ripgrep`, `vim`, `curl`, `wget`, `zip`/`unzip`, `mosh` and `sudo`. It also includes the `devtools` feature (with cosign), the VS Code CLI, and the Docker CLI with Buildx and Compose for the [Docker sidecar](docker.md). zsh is `ubuntu`'s login and interactive shell.

`ubuntu` has passwordless sudo. s6 already supervises as root and drops each service with `s6-setuidgid`, so this grants a terminal nothing the supervision tree did not already have. It does mean that anyone who gets a shell in the container has root in it.

### kubectl and k9s

Both use `/home/ubuntu/.kube/config`, or `KUBECONFIG`. Mount a populated kubeconfig directory together with the certificates it references, or use a self-contained kubeconfig. Exec-based authentication also needs its credential helper in the image. Helm and Kustomize are not installed.

The image includes `lofn` and `syn` on `PATH` for kubectl credential plugins. To keep the enrolment in `~/.kube/syn/` across container replacements, mount a [persistent volume](deployment.md#volumes) at `/home/ubuntu/.kube` or `/home/ubuntu`.

`KUBECTL_VERSION` in `versions` pins the Kubernetes client. [Dependency updates](building.md#dependency-updates) stay within its minor series, so change the pin yourself when you upgrade the cluster.

## Update a CLI without rebuilding

Run `sleipnir agent update` to update all five agent CLIs, or name the ones to update:

```sh
sleipnir agent update claude codex
sleipnir agent status
sleipnir agent reset claude
sleipnir agent reset all
```

Updates go into `/usr/local/agent-cli/versions/<cli>/<version>/`. A lock serializes updates and resets. Each candidate must pass `--version` before an atomic symlink swap in `/usr/local/agent-cli/bin`. Updates keep the active and previous versions and prune older copies. A failed CLI keeps its old link; the command continues with the others and exits nonzero if any failed. Hermod hooks are refreshed after any update. A CLI already at the latest version needs no download.

The updater uses the same sources as the image installers: npm for Claude and Codex, the official Antigravity manifest, GitHub releases for Copilot, and OpenCode's update API with npm fallback. Antigravity and OpenCode downloads are checked against their published SHA512; npm verifies its package integrity. Copilot's installer source provides no SHA512 check.

Mount `/usr/local/agent-cli` on a volume to keep updates across container replacements. Without that volume, updates disappear with the container. A new image still uses any volume's selected versions until you update or reset them. Reset removes only the selected symlinks, leaving the downloaded versions on disk and allowing the image copies to run again. An override earlier on `PATH` still takes precedence.

`PATH` puts `/home/ubuntu/.local/bin` ahead of `/usr/local/bin`, then `/usr/local/agent-cli/bin` ahead of the image agent directories in `/usr/local/share`. The `agy` wrapper in `/usr/local/bin` delegates to the first other `agy` on `PATH`. Status shows that selected executable, its source (`pvc`, `image` or `override`), and its version.

For other tools, `ubuntu` owns the image's copies of `code`, `herdr`, `herdr-core`, `moshi-hook`, `osewa`, `tailscale`, `tailscaled`, `uv` and `uvx`, as well as the agent CLI directories. So `herdr update`, `moshi-hook update` and the like all work from inside the container. Whether an update survives a restart depends on where that tool installs:

- Into `~/.local/bin`: it persists when that path is on a volume.
- In place over `/usr/local/bin` or `/usr/local/share`: it is lost on restart, and the image's version is back.

`hc update` replaces the `herdr-core` it runs from, which is the image's `/usr/local/bin` copy unless `~/.local/bin` overrides it. To keep a newer core across restarts, install it with `curl -fsSL https://releases.herdr.dev/core/install.sh | sh`, which writes `~/.local/bin/herdr-core`. The `herdr-core` service starts the first copy on `PATH`, so it uses that one too.

`osewa update <host>`, run from a client, writes `~/.local/bin/osewa` and restarts the server.

Delete the override in `~/.local/bin` to fall back to the image's version. An old override keeps shadowing the image after an upgrade, so check there first when a tool is older than the image says.
