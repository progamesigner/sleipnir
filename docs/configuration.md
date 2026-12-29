# Configuration reference

Sleipnir is configured with environment variables on the container. s6 passes them to every service (`S6_KEEP_ENV=1`), and [SSH sessions](tailscale.md#what-an-ssh-sessions-environment-contains) get them too, except `TS_AUTHKEY`.

## Service switches

Set a switch to `1` to run the service and `0` to leave it down. The [service page](services.md) describes each one.

| Variable | Default | Service |
| --- | --- | --- |
| `SLEIPNIR_ENABLE_HERDR` | `1` | The classic herdr server. |
| `SLEIPNIR_ENABLE_HERDR_CORE` | `1` | herdr-core, for the Herdr desktop app and `hc`. |
| `SLEIPNIR_ENABLE_MOSHI` | `0` public, `1` private | Moshi daemon and web client. |
| `SLEIPNIR_ENABLE_OSEWA` | `1` | The osewa host server. |
| `SLEIPNIR_ENABLE_TAILSCALE` | `0` | Tailscale, and connecting the node. |
| `SLEIPNIR_ENABLE_HERMOD` | `0` | Installs Hermod's hooks, which let herdr-core [resume agent conversations](recovery.md). |
| `SLEIPNIR_ENABLE_DOTFILES` | `0` | Clones and installs dotfiles at startup. |
| `SLEIPNIR_ENABLE_CODE_TUNNEL` | `0` | The VS Code tunnel. |
| `SLEIPNIR_ENABLE_RC_CLAUDE` | `0` | Claude remote control. |
| `SLEIPNIR_ENABLE_RC_CODEX` | `0` | Codex remote control. |
| `SLEIPNIR_ENABLE_RC_AGY` | `0` | Antigravity remote control. |
| `SLEIPNIR_ENABLE_REX` | `0` | Keeps a Rex server running. |
| `SLEIPNIR_ENABLE_SCHEDULER` | `0` | The crontab scheduler. |
| `SLEIPNIR_ENABLE_SKIRNIR` | `0` | Skírnir. |

## Workspace

| Variable | Default | Purpose |
| --- | --- | --- |
| `SLEIPNIR_WORKSPACE` | `/home/ubuntu/workspaces` | Code directory. `rc-claude`, `rc-codex` and `rc-agy` start here, and `sleipnir-init` creates it. It sits under `$HOME` so that the Moshi file browser can open it. |
| `HERDR_STARTUP_CWD` | `$SLEIPNIR_WORKSPACE` | herdr seeds an initial shell pane here. |

## Tailscale

| Variable | Default | Purpose |
| --- | --- | --- |
| `TS_AUTHKEY` | — | Tailscale auth key. Use a reusable, tagged key; an ephemeral node is deleted when it goes offline and comes back with a new address. Without it `tailscale up` is skipped. |
| `TS_HOSTNAME` | `sleipnir` | Tailnet hostname. Set it per container. `OSEWA_NAME` and `CLAUDE_RC_NAME` default to it. |
| `TS_STATE_DIR` | `/var/lib/tailscale` | Tailscale state. Also where Tailscale SSH keeps its host keys. |
| `SLEIPNIR_TAILSCALE_TUN` | `tailscale0` | Passed to `tailscaled --tun`. Set `userspace-networking` when the container has no `/dev/net/tun` or no `NET_ADMIN`. See [networking mode](tailscale.md#networking-mode). |

## Keys

| Variable | Default | Purpose |
| --- | --- | --- |
| `SLEIPNIR_GPG_PASSPHRASES` | `/run/secrets/gpg` | Directory of GnuPG passphrase files, one per keygrip. |
| `SLEIPNIR_SSH_PASSPHRASES` | `/run/secrets/ssh` | Directory of SSH passphrase files, one per key file name. |
| `SLEIPNIR_UNLOCK_TTL` | `604800` | Seconds a key stays [unlocked](keys.md), seven days by default. |

## Dotfiles

| Variable | Default | Purpose |
| --- | --- | --- |
| `DOTFILES_REPOSITORY` | `https://github.com/progamesigner/dotfiles` | Git repository cloned into `/home/ubuntu/.dotfiles` on startup. The directory is emptied first. |
| `DOTFILES_INSTALL_SCRIPT` | `install.sh` | Installer run as `ubuntu`. A relative path inside the repository. |

## Moshi

| Variable | Default | Purpose |
| --- | --- | --- |
| `MOSHI_LISTEN` | `0.0.0.0:24544` | Address of the Moshi web client. |
| `MOSHI_ALLOWED_HOSTS` | — | Comma-separated hostnames browsers may use for the Moshi web client, such as an Ingress host. Moshi rejects any other `Host` or `Origin`. The service applies it with `moshi-hook set allowed-hosts` on every start, so it replaces the stored list; `none` clears it. Unset leaves the stored list alone. An invalid value is logged and the stored list stays in effect. |

## osewa

| Variable | Default | Purpose |
| --- | --- | --- |
| `OSEWA_LISTEN` | `:7322` | osewa listen address. TCP (TLS WebSocket) and UDP (QUIC) share the port. |
| `OSEWA_NAME` | `$TS_HOSTNAME` | Server name that osewa clients see; falls back to `sleipnir`. |
| `OSEWA_QUIC` | `1` | Set to `0` to pass `--no-quic` when only TCP reaches the container. Clients still work over TCP, about 300 ms slower per connection. |

## herdr-core and Hermod

| Variable | Default | Purpose |
| --- | --- | --- |
| `SLEIPNIR_CORE_FAILURE_THRESHOLD` | `3` | Failed checks in a row before the service sends SIGTERM to a core it did not start. Values below 2 count as 2. |
| `HC_SESSION` | `default` | The herdr-core session whose lock and socket the service watches. |
| `SLEIPNIR_HERMOD_NO_RECOVERY` | — | Set to `1` in one agent's environment to keep it out of [recovery](recovery.md#turning-recovery-off). |

## Remote control and VS Code

| Variable | Default | Purpose |
| --- | --- | --- |
| `CLAUDE_RC_NAME` | `$TS_HOSTNAME` | Name shown in the Claude app. The service also passes it as the session name prefix, because without a prefix Claude falls back to the hostname, which under Kubernetes is the pod name unless the pod sets `hostname`. |
| `SLEIPNIR_RC_CODEX_HOME` | — | Absolute directory that gives `rc-codex` its [own Codex home](services.md#rc-codex). |
| `CODE_TUNNEL_NAME` | `sleipnir` | Name shown in vscode.dev. The CLI lowercases the name and accepts only letters, digits and `-`, up to 20 characters, so an uppercase value registers lowercased. |

## Rex, scheduler and Skírnir

| Variable | Default | Purpose |
| --- | --- | --- |
| `SLEIPNIR_REX_ARGS` | — | Extra `rex server run` options, split on whitespace, such as `--extra-listen` or `--state-dir`. |
| `SLEIPNIR_SCHEDULER_CRONTAB` | `/etc/sleipnir/scheduler/crontab` | Crontab to validate, watch and run. Mount a file here or point to another path. |
| `SLEIPNIR_SCHEDULER_WORKDIR` | `/home/ubuntu` | Working directory of scheduled commands. Prefer absolute command paths in the crontab. |
| `SLEIPNIR_SKIRNIR_CONFIG` | `/etc/skirnir/config.yaml` | Skírnir config file. |

## Set by the image

The image sets these, and tools in the container rely on them: `HOME`, `PATH`, `SHELL`, `LANG` and `LC_ALL` (`C.utf8`), `DOCKER_HOST` (`unix:///run/docker/docker.sock`), `CARGO_HOME`, `GOPATH`, `GOROOT`, `NPM_CONFIG_PREFIX`, `UV_TOOL_DIR` and `UV_TOOL_BIN_DIR`.
