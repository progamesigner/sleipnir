# Sleipnir

One container image that hosts a whole agent fleet: [Herdr](https://herdr.dev) manages the panes (both the classic `herdr` server and the new `herdr-core` that the Herdr desktop app connects to), [Moshi](https://getmoshi.app) reports to the phone, Tailscale carries the traffic, and agent CLIs sit ready to be spawned into panes.

## What runs inside

| Service | Type | Enabled by | If it dies |
| --- | --- | --- | --- |
| `sleipnir-init` | oneshot | always | — |
| `dotfiles-init` | oneshot | `SLEIPNIR_ENABLE_DOTFILES` (default 0) | dependent agent services do not start |
| `permissions-init` | oneshot | always | dependent agent services do not start |
| `gpg-unlock` | oneshot | passphrase files in `/run/secrets/gpg` | that key stays locked; agent services still start. If the agent it started dies later, the next `gpg` call starts a new one and keys stay locked until the container restarts |
| `ssh-agent` | longrun | always | s6 restarts it; `ssh-unlock` does not run again, so keys stay out until the container restarts |
| `ssh-unlock` | oneshot | always; passphrase files in `/run/secrets/ssh` for keys that have one | that key stays out of the agent; agent services still start |
| `tailscaled` | longrun | `SLEIPNIR_ENABLE_TAILSCALE` (default 0) | container exits, Kubernetes restarts it |
| `tailscale-up` | oneshot | `SLEIPNIR_ENABLE_TAILSCALE` | — |
| `herdr` | longrun | `SLEIPNIR_ENABLE_HERDR` (default 1) | container exits |
| `herdr-core` | longrun | `SLEIPNIR_ENABLE_HERDR_CORE` (default 1) | s6 restarts it; its terminals keep running |
| `moshi` | longrun | `SLEIPNIR_ENABLE_MOSHI` (default 1) | s6 restarts it |
| `osewa` | longrun | `SLEIPNIR_ENABLE_OSEWA` (default 1) | s6 restarts it; its sessions keep running |
| `code-tunnel` | longrun | `SLEIPNIR_ENABLE_CODE_TUNNEL` (default 0) | s6 restarts it |
| `rc-agy` | longrun | `SLEIPNIR_ENABLE_RC_AGY` (default 0) | s6 restarts it |
| `rc-agy-log` | longrun | always; logger for `rc-agy` | s6 restarts it |
| `rc-claude` | longrun | `SLEIPNIR_ENABLE_RC_CLAUDE` (default 0) | s6 restarts it |
| `rc-claude-log` | longrun | always; logger for `rc-claude` | s6 restarts it |
| `rc-codex` | longrun | `SLEIPNIR_ENABLE_RC_CODEX` (default 0) | s6 restarts it |
| `scheduler` | longrun | `SLEIPNIR_ENABLE_SCHEDULER` (default 0) | s6 restarts it |
| `skirnir` | longrun | `SLEIPNIR_ENABLE_SKIRNIR` (default 0) | s6 restarts it |
| `rex` | longrun | `SLEIPNIR_ENABLE_REX` (default 0) | s6 restarts it |

Every service drops to `ubuntu` with `s6-setuidgid`. Only the s6 supervision tree runs as root, which is s6-overlay's normal arrangement.

`permissions-init` runs after `dotfiles-init` and re-tightens `~/.gnupg` and `~/.ssh` to `0700`, plus the files in them to owner-only. Both are PVC mounts, so they arrive as `0775` with the fsGroup setgid bit, and kubelet's fsGroup ownership change adds group write access to the files in them. GnuPG and OpenSSH both refuse a home directory anyone but the owner can reach, so without this step `gpg -k` warns about unsafe permissions and `ssh` rejects `~/.ssh/config`.

GnuPG and OpenSSH get the same arrangement: one agent and one unlock service each, laid out side by side.

| | GnuPG | OpenSSH |
| --- | --- | --- |
| Agent | started by `gpg-unlock` (`gpg-agent --daemon`), otherwise by `gpg` on first use | `ssh-agent` longrun (`ssh-agent -D`) |
| Socket | `/run/user/1000/gnupg/S.gpg-agent` | `/run/user/1000/ssh/S.ssh-agent` |
| How clients find it | GnuPG's built-in rule | `IdentityAgent` in `/etc/ssh/ssh_config.d/60-sleipnir.conf` |
| Private keys | `~/.gnupg/private-keys-v1.d` | `~/.ssh` (keys with a `.pub` file) |
| Unlock service | `gpg-unlock` | `ssh-unlock` |
| Passphrase files | `/run/secrets/gpg/<keygrip>` (`SLEIPNIR_GPG_PASSPHRASES`) | `/run/secrets/ssh/<key file name>` (`SLEIPNIR_SSH_PASSPHRASES`) |
| Unlock lifetime | `SLEIPNIR_UNLOCK_TTL` | `SLEIPNIR_UNLOCK_TTL` |

Neither agent needs an environment variable. GnuPG has no option and no variable for its socket: it uses `/run/user/<uid>/gnupg` when `/run/user/<uid>` belongs to the user and only the user can reach it, and `GNUPGHOME` otherwise. OpenSSH follows the same rule through `IdentityAgent /run/user/%i/ssh/S.ssh-agent`, where `%i` is the user's uid, so `ssh` and `git` find the agent in every service, terminal and agent session. A `~/.ssh/config` entry still overrides it. Only `ssh-add` and `ssh-keygen -Y` ignore `ssh_config`; run them with `SSH_AUTH_SOCK=/run/user/1000/ssh/S.ssh-agent`.

`sleipnir-init` creates `/run/user/1000` and the `gnupg` and `ssh` directories in it, owned by `ubuntu` with mode `0700`, on the container's memory-backed `/run`, so no socket sits on a PVC or outlives the container. `ssh-agent` first removes a socket left by an earlier run. GnuPG has no longrun: `gpg-agent` forks even with `--no-detach`, so s6 would see a longrun exit and restart it every second, and `gpg` starts an agent on first use anyway. Nothing starts `ssh-agent` on demand, so it stays a longrun in the foreground with `-D`.

`gpg-unlock` runs after `permissions-init`, and only when passphrase files are present in `/run/secrets/gpg` (override with `SLEIPNIR_GPG_PASSPHRASES`). It first kills any agent that `dotfiles-init` or an SSH login autostarted without preset support, then starts `gpg-agent --daemon`, which forks and stays running after the service ends. Each file is named after the keygrip of one key in `~/.gnupg/private-keys-v1.d` (`gpg -K --with-keygrip`). The service checks each passphrase against its key with `PASSWD --verify` and presets the ones that match. `gpg-agent` starts with `--allow-preset-passphrase` and `--max-cache-ttl` set to the unlock lifetime, because a preset passphrase is otherwise dropped two hours after it is set. When two keys share a passphrase, `gpg-agent` unlocks both with it, even if only one of them has a passphrase file.

`ssh-unlock` runs after `ssh-agent` and `permissions-init`, and adds each private key in `~/.ssh` that has a matching `.pub` file. A passphrase file in `/run/secrets/ssh` (override with `SLEIPNIR_SSH_PASSPHRASES`) is named after the key's file, such as `id_ed25519`. `ssh-add` reads it through an askpass helper that answers once, so a wrong passphrase fails instead of looping, and adds the key with `-t` set to the unlock lifetime. `ssh` and `git` then authenticate through the socket, so a sandbox can hide the private key files while still allowing the socket.

`rc-claude` runs with `--no-create-session-in-dir`, so nothing is pre-created in `SLEIPNIR_WORKSPACE`; every session comes from claude.ai/code or the app on demand. Those are auto-named, and the name prefix comes from `--remote-control-session-name-prefix` (`CLAUDE_RC_NAME`) rather than `--name`, which only labels a session the service creates itself. Claude lowercases the prefix and replaces everything but letters and digits with `-`.

Its status screen redraws about once a second, and with no TTY under s6 every redraw is reprinted in full, which buries everything else in `kubectl logs`. `remote-control` has no quiet mode, so `rc-claude` is an s6 pipeline instead: `producer-for` sends its stdout to `rc-claude-log`, which is `s6-log -b n3 s1000000 T /var/log/rc-claude` — four rotated 1MB files, timestamped, readable with `tail /var/log/rc-claude/current`. Only stdout is piped, so anything the CLI writes to stderr still reaches the container log.

`rc-agy` needs a detour. On Linux `agy remote-control start` writes a systemd user unit and hands it to `systemctl --user`, which cannot work here: there is no systemd and no session bus, so it fails at `daemon-reload`. The unit it writes points at `agy remote-control serve`, an undocumented foreground subcommand, and that is what the service runs directly under s6 — no systemd involved. The rest of the unit's semantics move into the service directory: `finish` stops the service for good on exit 3 (the unit's `RestartPreventExitStatus`) and otherwise sleeps 10s before s6 restarts it (`RestartSec`), with `timeout-finish` raised to 15s so that sleep survives. The sleep is skipped when the service is being stopped on purpose, so shutting the container down does not wait on it. The name shown in Antigravity Remote Control is set once with `agy remote-control start --name <name>` — it records the name before the systemd step fails — and persists in `~/.gemini/config/config.json`, which is on a PVC.

Set `SLEIPNIR_RC_CODEX_HOME` to an absolute directory such as `/home/ubuntu/.codex-rc` to give `rc-codex` its own Codex home and control socket. Ordinary `codex` launches keep using their normal `CODEX_HOME`, so they do not discover the remote-control daemon. The service uses this directory for both start and stop. Leave the variable unset or empty to retain the existing Codex home and shared daemon behavior. An isolated home also has separate authentication, configuration, and session state; sign in and configure that home before enabling the service.

Herdr now ships in two lines. The classic `herdr` (0.9.x) is a terminal UI with its own server; Ghostty and other terminals reach it over SSH through `herdr remote-client-bridge`. The new line splits that in two: [herdr-core](https://github.com/herdrdev/herdr-core) (`hc`, `herdr-core`) is a headless daemon that owns terminals and draws nothing, and [herdr-app](https://github.com/herdrdev/herdr-app) is a desktop window (Vulkan, a desktop session required) that talks to a core locally or on an SSH machine. Sleipnir has no desktop, so it carries only the core; add the pod in the app under Settings → Machines with the same SSH target you use for `ssh`. The two lines keep separate terminals and state: a pane in `herdr` does not show up in the app, nor the reverse.

The `herdr-core` service runs `herdr-core serve` in the foreground under s6. Without it the app's first `ssh … herdr-core connect` would start a core itself, and that core would inherit Tailscale SSH's bare environment: no `LANG`, so the shells in its terminals run in the C locale and `ls` prints UTF-8 file names as `$'\345…'` escapes, and a `PATH` without the agent CLIs. Holders own the terminals, so restarting the service, or `hc update`, leaves programs running. When another core already holds the session lock (after `hc update` restarted it from a shell), the service monitors its socket every 5 seconds and sends SIGTERM only after repeated health check failures, with backoff. For the same reason, the image appends the build-time `LANG`, `LC_ALL` and, for SSH sessions only, `PATH` to `/etc/zsh/zshenv`, so commands run over Tailscale SSH resolve `herdr-core` and other tools the same way the services do. Tailscale SSH also drops the pod's own environment (Deployment `env`, secrets such as API keys, the `SLEIPNIR_*` switches), so a core started by the app would hand none of it to its terminals or agents. For SSH sessions `/etc/zsh/zshenv` therefore also exports every variable s6 saved at boot in `/run/s6/basedir/env` that the session does not already set, skipping `PWD`, `HOME`, `SHELL`, `PATH`, `S6_KEEP_ENV` and `TS_AUTHKEY`; values set by the session or later in `~/.zshenv` win.

Set `SLEIPNIR_ENABLE_HERMOD=1` to install Hermod's agent hooks. herdr-core restores lost terminals and starts each program again from the resume command the program last reported over OSC 7577; Hermod's hooks make that report for the agent CLIs. Each start hook reports the command that resumes the current session in the same working folder, keeping only the flags that shape how the agent runs. An end hook clears the command when the user quits, so herdr-core leaves the terminal at its shell. A hook never takes the token from its own environment. It reads it from `/proc/<pid>/environ` of the agent, or of the agent's parent when that parent is the `sleipnir-hermod exec` launcher, and reports for that process. Agent sandboxes run in their own PID namespace, so a sandboxed command can read neither. Hermod keeps no state of its own, writes the token nowhere, and runs no service.

Claude Code runs its start hooks again when a session resumes, so a resumed session reports its command at once. Antigravity runs `SessionStart` only for a new conversation and `PreInvocation` only before a prompt, so a resumed `agy` would report nothing until its first prompt, and a second loss before that prompt would bring back a bare shell. Hermod therefore reports `agy` as `sleipnir-hermod exec agy --conversation …`, and `/usr/local/bin/agy` links to `sleipnir-hermod`, so every `agy` starts through that launcher. The launcher reports its own command at once, so the report covers the agent from its first moment, then runs the first other `agy` on `PATH` as its child without `OSC7577_TOKEN` and exits as it does. agy's sandbox hands its environment unchanged to the commands it runs, and the token lets whoever holds it set a command that herdr-core later runs outside any sandbox; the launcher keeps it out of agy and stays alive as the process that holds it. The OpenCode plugin is installed when its CLI is present, as `~/.config/opencode/plugins/sleipnir-hermod/tui.js`. OpenCode 2 runs a top-level plugin file in its shared background service, which belongs to no terminal and holds no token, so the plugin runs in each TUI instead. Its TUI API has no event for a change of the session on screen, so the plugin checks once a second and reports the root session the TUI shows, in that session's own folder. Copilot needs no hook: it reports its own resume command over OSC 7577, sandboxed or not, so Hermod installs nothing for it and removes the hook file older images left in `~/.copilot/hooks`. Codex 0.176 and later report their own resume command too, so Hermod removes the hooks older images added to Codex's `hooks.json`.

`~/.local/state/sleipnir` **must be on a persistent volume**. It keeps the machine ID that `sleipnir-init` writes to `/etc/machine-id` at every start, because herdr-core forgets its terminals when that ID changes and each image build makes a new one. Agent conversation files and project folders must also survive restarts.

Hooks are appended after existing hooks. Installation leaves unrelated hooks in order. Hook commands call `sleipnir-hermod hook <agent> <event>` directly. No zsh hook is installed. Disabling `SLEIPNIR_ENABLE_HERMOD` stops the reports; commands already reported stay with herdr-core. An agent started with `SLEIPNIR_HERMOD_NO_RECOVERY=1` in its environment reports nothing, so herdr-core does not resume it; use this for agents whose launcher restarts them itself, such as a job queue. A resumed agent that shows an update, trust, quota or login prompt waits for the user. Conversations reopen idle without replaying prompts; in-flight processes and tasks are not restored. The separate `rc-*` services are outside this mechanism.

The three `rc-*` services exist so the agent CLIs own mobile apps keep working. A session started that way is a **separate process** from the ones herdr spawns into panes: it is not in a pane, so neither herdr nor Moshi can see it. By default the services share the respective CLI home directories with pane sessions; `SLEIPNIR_RC_CODEX_HOME` can separate Codex's home.


`osewa` runs the [osewa](https://osewa.dev) host server in the foreground, so its log goes to the container log. `osewa service install` and `osewa login --service` would write a systemd user unit, which cannot work here for the same reason as `rc-agy`, so s6 is the service manager instead. Each session lives in its own process, so a server restart does not end the sessions. osewa has no config file; the service passes `--listen` and `--name` from `OSEWA_LISTEN` and `OSEWA_NAME`.

The server key and the `devices` allow list live in `~/.config/osewa`. osewa refuses a key file that others can read and a `devices` file that others can write, so `sleipnir-init` creates the directory `0700` and `permissions-init` strips group and other access from the files in it, like `~/.ssh`.

The image pins the osewa release in `versions`. osewa documents hourly auto-update only for a server started as a service or with `--daemon`, so do not count on the foreground server here updating itself. To upgrade between image builds, run `osewa update <host>` from a client: it writes `~/.local/bin/osewa`, which comes first on `PATH`, and restarts the server under s6. Client and host must share the protocol version, so update the host when a client reports `update osewa on the host or here`.

`scheduler` runs a user-authored crontab with [Supercronic](https://github.com/aptible/supercronic). Supercronic fits the container better than `cron` or a systemd timer: PID 1 is `s6-svscan`, systemd is offline, and Supercronic is one static binary that logs to stdout without needing root or setuid. The service validates the crontab, drops to `ubuntu`, and watches the file for changes, including Kubernetes ConfigMap atomic updates.

The default crontab is `/etc/sleipnir/scheduler/crontab`; override it with `SLEIPNIR_SCHEDULER_CRONTAB`. One file can hold any number of jobs and may set `CRON_TZ` itself. Commands should use absolute paths. They start in `/home/ubuntu` unless `SLEIPNIR_SCHEDULER_WORKDIR` says otherwise. A missing or empty crontab brings the service down cleanly because having nothing scheduled is a normal state.

`skirnir` runs [Skírnir](https://github.com/progamesigner/skirnir), the runner that claims Huginn's runs and carries them out with the agent CLIs in this image. The image installs the release pinned as `SKIRNIR_VERSION` in `versions` after checking it against the release's `SHA256SUMS`. Skírnir runs as `ubuntu` like the agent CLIs it starts, so a run is kept to its workspace by each CLI's own sandbox, which the config's executor arguments turn on. The config in `SLEIPNIR_SKIRNIR_CONFIG` holds the runner token's variable, and Skírnir keeps the token itself out of the runs' environment. The service stays down when that config is missing or fails `skirnir check`, as it does without a token. On SIGTERM Skírnir stops claiming and lets running attempts finish.

`rex` runs a [Rex](https://www.superlogical.com/rex) server as `ubuntu` with `rex server run`. The image installs the `rex` package pinned in `versions` from Superlogical's signed apt repository, but keeps only the binary, the `xterm-rex` terminfo entry and the SSH snippet that downgrades `TERM` for hosts without it. The package's systemd units cannot run here, for the same reason as `rc-agy`, so s6 is the service manager. Any `rex` command starts a personal server when none is running, and that server stops about 10 seconds after its last session closes. The service keeps one running instead, so sessions stay available with nobody attached. When another Rex server already holds the socket, such as one a `rex` command started, the service waits for that server to end instead of restarting every second. The health check ignores the service.

`SLEIPNIR_REX_ARGS` adds options to `rex server run`. By default the server listens only on its Unix socket, `/home/ubuntu/.local/state/rex/run/server.sock`, because the container has no `/run/user`. To reach it from another device, use SSH (`rex -S ssh://ubuntu@<TS_HOSTNAME> ls`) or add a network listener such as `--extra-listen tailnet://:7297` (see Superlogical's remote access docs). A connection gets everything the server can do, including running programs as `ubuntu`, so open it only to the people your tailnet ACLs already trust with this pod. Saved sessions live in `/home/ubuntu/.local/state/rex`; mount a volume there (see [Volumes](#volumes)) to keep them across restarts. Running programs still end with the container. To let Moshi list Rex sessions, run `moshi-hook set rex-server /home/ubuntu/.local/state/rex/run/server.sock` once; the setting lives in `/home/ubuntu/.config/moshi`.

## Agent CLIs

`claude`, `codex`, `agy`, `copilot`, `opencode` — installed at build time from the same [progamesigner/devcontainers](https://github.com/progamesigner/devcontainers) feature installers the devcontainers use, so the versions and install paths stay consistent between the two. The image also includes kubectl, k9s, and the `devtools` feature (with cosign) and uses zsh as `ubuntu`’s login and interactive shell.

`gh` comes from the same feature set. The agents lean on it for anything involving a pull request, and the pod mounts a PVC at `~/.config/gh` to keep the login, so it belongs in the image rather than in `~/.local/bin`.

Beyond the language toolchains the image carries the things an agent reaches for when a repository does not build on the first try: `uv`/`uvx`, `build-essential`, `git`, `jq`, `ripgrep`, `vim`, `curl`, `wget`, `zip`/`unzip`, and `sudo`. `ubuntu` has passwordless sudo — s6 already supervises as root and drops each service with `s6-setuidgid`, so this grants a herdr pane nothing the supervision tree did not already have.

## Docker sidecar

The image includes Docker CLI 29.8.1, Buildx, and Compose, but no Docker daemon. It expects a per-pod `docker:29.8.1-dind-rootless` sidecar and connects through the Unix socket at `/run/docker/docker.sock`. The agent can use the normal workflow without pushing an intermediate image:

```sh
docker build -t app:test .
docker run --rm app:test
docker compose up -d
```

Mount the same socket `emptyDir` at `/run/user/1000` in the sidecar and `/run/docker` in Sleipnir. Mount the workspace at `SLEIPNIR_WORKSPACE` (default `/home/ubuntu/workspaces`) in both containers too: bind-mount source paths are resolved by the daemon, so `docker run -v "$PWD:/app" ...` only works when both containers see the same absolute path.

For a rootful sidecar using `--group=docker`, the image also adds `ubuntu` to the `docker` group with GID 2375. The socket's group must match this GID. This membership keeps Docker access working after `s6-setuidgid` or an SSH login rebuilds the user's groups; Kubernetes `supplementalGroups` alone does not survive that switch.

The daemon data directory `/home/rootless/.local/share/docker` should use a size-limited local `emptyDir`. Do not put Docker's graph data on the shared workspace volume. Losing this volume on pod replacement is intentional: repositories remain on their own volume, while containers, images, and build cache are disposable.

Run the sidecar with an explicit Unix-only host:

```yaml
securityContext:
  fsGroup: 1000
containers:
- name: docker
  image: docker:29.8.1-dind-rootless
  command:
  - dockerd-rootless.sh
  args:
  - --host=unix:///run/user/1000/docker.sock
  securityContext:
    privileged: true
    runAsUser: 1000
    runAsGroup: 1000
  readinessProbe:
    exec:
      command: [docker, --host, unix:///run/user/1000/docker.sock, info]
  volumeMounts:
  - name: docker-socket
    mountPath: /run/user/1000
  - name: docker-data
    mountPath: /home/rootless/.local/share/docker
  - name: workspace
    mountPath: /home/ubuntu/workspaces
volumes:
- name: docker-socket
  emptyDir: {}
- name: docker-data
  emptyDir:
    sizeLimit: 20Gi
```

Add the matching `docker-socket` and `workspace` mounts to the Sleipnir container. The explicit `dockerd-rootless.sh` command bypasses the official DinD entrypoint's automatic TCP listener; do not replace it with the default entrypoint, expose port 2375, or mount the Kubernetes node's Docker/containerd socket.

Docker-in-Docker requires `privileged`, including the rootless variant. Treat each Sleipnir pod as a trusted development worker, apply CPU, memory, PID, and ephemeral-storage limits, and schedule it on a dedicated node pool when repositories are not fully trusted. Rootless dockerd reduces the privileges of nested containers, but it does not remove the outer sidecar's Kubernetes privilege boundary.

Each language also needs the thing that actually installs its dependencies, otherwise the toolchain cannot check out a repository and build it:

| Language | Installer | How it gets in |
| --- | --- | --- |
| PHP | `composer` | `COPY --from=composer/composer:<version>-bin` — that image holds the phar and nothing else |
| Node | `npm` | bundled with the node feature |
| Python | `uv`, `uvx` | `COPY --from=ghcr.io/astral-sh/uv` |
| Rust | `cargo` (with `clippy` and `rustfmt`) | already in the rust feature |
| Go | `go` | already in the go feature |

`UV_TOOL_DIR` and `UV_TOOL_BIN_DIR` point at `/usr/local/uv`, owned by `ubuntu` and on `PATH`, so `uv tool install` from a pane lands somewhere usable. A repository that needs pnpm or yarn can reach them through `corepack`, which Node 24 still bundles.

`herdr` and `moshi` come from the same place, built with `BRIDGE=false`: their devcontainer bridge exists to reach a Mac's socket over SSH, and Sleipnir has no Mac to borrow from. It runs its own herdr server and its own Moshi daemon.

### Updating a CLI without rebuilding

`PATH` puts `/home/ubuntu/.local/bin` ahead of `/usr/local/bin`, and the baseline binaries are owned by `ubuntu`. So `herdr update`, `moshi-hook update`, `claude update` and friends all work from inside the pod. Whether an update survives a restart depends on where that tool installs:

- into `~/.local/bin` — persists, that path is on a PVC
- in place over `/usr/local/bin` — lost on restart, back to the image's version

`hc update` replaces the `herdr-core` it runs from, which is the image's `/usr/local/bin` copy unless `~/.local/bin` overrides it. To keep a newer core across restarts, install it with `curl -fsSL https://releases.herdr.dev/core/install.sh | sh`, which writes `~/.local/bin/herdr-core`.

Delete the override in `~/.local/bin` to fall back to the image baseline.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `TS_AUTHKEY` | — | Tailscale auth key. Use a **reusable, tagged** key; an ephemeral node is deleted when it goes offline and comes back with a new address. |
| `TS_HOSTNAME` | `sleipnir` | Tailnet hostname. Set it per pod, otherwise the node shows up under the pod name and changes on every redeploy. |
| `TS_STATE_DIR` | `/var/lib/tailscale` | Also where Tailscale SSH keeps its host keys. |
| `SLEIPNIR_ENABLE_TAILSCALE` | `0` | Set to `1` to run Tailscale and connect the node. |
| `SLEIPNIR_ENABLE_HERMOD` | `0` | Set to `1` to install Hermod's hooks, which let herdr-core resume agent conversations. |
| `SLEIPNIR_ENABLE_DOTFILES` | `0` | Set to `1` to clone and install dotfiles. |
| `DOTFILES_REPOSITORY` | `https://github.com/progamesigner/dotfiles` | Git repository cloned into `/home/ubuntu/.dotfiles` on startup. |
| `DOTFILES_INSTALL_SCRIPT` | `install.sh` | Repository-relative installer executed as `ubuntu`. |
| `MOSHI_LISTEN` | `0.0.0.0:24544` | Moshi web client. |
| `MOSHI_ALLOWED_HOSTS` | — | Comma-separated hostnames browsers may use for the Moshi web client, such as an Ingress host. Moshi rejects any other `Host` or `Origin`. The service applies it with `moshi-hook set allowed-hosts` on every start, so it replaces the stored list; `none` clears it. Unset leaves the stored list alone. An invalid value is logged and the stored list stays in effect. |
| `SLEIPNIR_ENABLE_OSEWA` | `1` | Set to `0` to disable the osewa host server. |
| `OSEWA_LISTEN` | `:7322` | osewa listen address. TCP (TLS WebSocket) and UDP (QUIC) share the port. |
| `OSEWA_NAME` | `$TS_HOSTNAME` | Server name that osewa clients see; falls back to `sleipnir`. |
| `OSEWA_QUIC` | `1` | Set to `0` to pass `--no-quic` when only TCP reaches the pod. Clients still work over TCP, about 300 ms slower per connection. |
| `SLEIPNIR_ENABLE_REX` | `0` | Set to `1` to keep a Rex server running. |
| `SLEIPNIR_REX_ARGS` | — | Extra `rex server run` options, split on whitespace, such as `--extra-listen` or `--state-dir`. |
| `SLEIPNIR_ENABLE_CODE_TUNNEL` | `0` | Set to `1` to run the VS Code tunnel. |
| `CODE_TUNNEL_NAME` | `sleipnir` | Name shown in vscode.dev. The CLI lowercases the name and accepts only letters, digits and `-`, up to 20 characters, so an uppercase value registers lowercased. |
| `CLAUDE_RC_NAME` | `$TS_HOSTNAME` | Name shown in the Claude app. It is also passed as the session name prefix; without it the prefix falls back to the hostname, which under Kubernetes is the pod name unless the pod sets `hostname`. |
| `SLEIPNIR_WORKSPACE` | `/home/ubuntu/workspaces` | Code directory. `rc-claude`, `rc-codex` and `rc-agy` start here, and `sleipnir-init` creates it. It sits under `$HOME` so that the Moshi file browser can open it. |
| `HERDR_STARTUP_CWD` | `$SLEIPNIR_WORKSPACE` | herdr seeds an initial shell pane here. |
| `SLEIPNIR_ENABLE_SCHEDULER` | `0` | Set to `1` to run the scheduler. |
| `SLEIPNIR_SCHEDULER_CRONTAB` | `/etc/sleipnir/scheduler/crontab` | Authored crontab to validate, watch and run. Mount a file here or point to another path. |
| `SLEIPNIR_SCHEDULER_WORKDIR` | `/home/ubuntu` | Working directory inherited by scheduled commands. Prefer absolute command paths in the crontab. |
| `SLEIPNIR_ENABLE_SKIRNIR` | `0` | Set to `1` to run Skírnir. |
| `SLEIPNIR_SKIRNIR_CONFIG` | `/etc/skirnir/config.yaml` | Skírnir config file. |
### Tailscale

`tailscaled` keeps its identity and SSH host keys in `TS_STATE_DIR` (default
`/var/lib/tailscale`). Its log spool and log ID live there too, unless
`TS_LOGS_DIR` points elsewhere.

### Health checks and recovery

`/usr/local/bin/sleipnir-healthcheck` uses Bash, coreutils, curl and jq already
in the image; it needs no Python runtime. Its `live` mode checks s6 process status
for enabled Herdr, Moshi and Tailscale services, connects to the configured Moshi listener,
and queries Tailscale's LocalAPI with a 3-second request deadline. Each check is
bounded; allow 10 seconds for the Kubernetes exec probe. Disabled services are
skipped. This catches an unresponsive daemon even when its PID and socket remain.

`sleipnir-healthcheck ready` additionally requires Tailscale's `Running` state
and an assigned address. Login or device approval failures leave the container
alive but not ready. Neither probe depends on a public service or a particular
peer, so an upstream outage does not directly cause a restart loop. These are
local checks; they do not prove that tailnet routing, ACLs, SSH or a complete
Moshi session works. Monitor those from another tailnet node separately.

Use `live` for startup (10-second interval, 30 failures) and liveness (30-second
interval, 3 failures), and `ready` for readiness (10-second interval, 2 failures).
On an unexpected Tailscale or Herdr exit, the finish script records a nonzero
exit code and invokes s6-overlay's `halt` entrypoint for an orderly container
shutdown. Kubernetes then restarts the container. A liveness failure provides
a fallback if shutdown or a service hangs; recovery interrupts in-memory agent
sessions. An uninterruptible kernel I/O wait can still require storage/node repair.

Publish the image containing the healthcheck and update the manifests image pin
before enabling these probes.

Run the health and finish regression tests with
`python3 -m unittest discover -s tests -v`. They include real Unix-socket HTTP
success, failure and timeout cases; full s6/container lifecycle validation still
requires a container runtime.

### Tailscale networking

Runs in userspace networking mode, which needs no `NET_ADMIN` and no `/dev/net/tun`. Verified as uid 1000 with an empty capability set: the daemon comes up, `--ssh` is accepted, host keys are generated, inbound SSH reaches the policy check, and `tailscale serve` proxies a TCP port.

Two consequences of userspace mode, neither of which this pod runs into:

- outbound connections **to other tailnet nodes** have to go through the SOCKS5 (`localhost:1055`) or HTTP (`localhost:1056`) proxy. Everything here talks to the public internet or to the cluster instead.
- it cannot use an exit node or a subnet router.

Tailscale SSH needs both a network grant for TCP port 22 and an SSH rule. The following policy limits access to the tailnet owner and the `ubuntu` account:

```json
"tagOwners": {
  "tag:sleipnir": ["autogroup:owner"]
},
"grants": [
  {
    "src": ["autogroup:owner"],
    "dst": ["tag:sleipnir"],
    "ip": ["tcp:22"]
  }
],
"ssh": [
  {
    "action": "accept",
    "src": ["autogroup:owner"],
    "dst": ["tag:sleipnir"],
    "users": ["ubuntu"]
  }
]
```

The node must also carry `tag:sleipnir`, either from a pre-tagged auth key or from the Machines page. Use `"action": "check"` with a `checkPeriod` when periodic reauthentication is preferred.

## Volumes

Each agent keeps its own credentials, so each gets its own volume. On every start, `sleipnir-init` creates these writable directories and corrects their ownership to `ubuntu:ubuntu`; this also handles fresh PVC mount points. A directory that already exists keeps its mode, so the `2775` that kubelet puts on a volume root with `fsGroup` survives and `fsGroupChangePolicy: OnRootMismatch` can skip the recursive ownership walk on the next start. Two are easy to miss:

| Path | Holds |
| --- | --- |
| `/home/ubuntu/.claude` | Claude Code, including `.credentials.json` |
| `/home/ubuntu/.codex` | Codex |
| `/home/ubuntu/.gemini` | Antigravity, including `config/hooks.json` |
| `/home/ubuntu/.copilot` | Copilot |
| `/home/ubuntu/.config/opencode` | OpenCode configuration |
| `/home/ubuntu/.local/share/opencode` | OpenCode **data** — a separate directory from the config |
| `/home/ubuntu/.config/herdr` | herdr socket, config, logs |
| `/home/ubuntu/.config/herdr-core` | herdr-core `config.toml` and templates |
| `/home/ubuntu/.local/state/sleipnir` | The machine ID; requires a persistent volume |
| `/home/ubuntu/.local/state/herdr-core` | herdr-core socket, terminal records, saved screens, machines; created `0700` because screens may hold secrets |
| `/home/ubuntu/.local/state/rex` | Rex saved sessions, host identity and socket; created `0700`, the mode Rex uses itself, because sessions may hold secrets |
| `/home/ubuntu/.config/moshi` | Moshi settings |
| `/home/ubuntu/.local/state/moshi` | Moshi **pairing secret** — lose it and you pair the phone again |
| `/home/ubuntu/.config/osewa` | osewa `server.key` and the `devices` allow list; lose it and every client enrolls again |
| `/home/ubuntu/.local/state/osewa` | osewa state; `--daemon` would log here, but the s6 service logs to the container log |
| `/home/ubuntu/.local/bin` | CLI updates that outlive a restart |
| `/home/ubuntu/.vscode-cli` | VS Code tunnel; the server downloads on first start |
| `/home/ubuntu/.vscode-server` | Remote extensions and their `globalStorage`; without it every restart reinstalls them |
| `/var/lib/tailscale` | Tailscale state and SSH host keys; owned by `ubuntu`, because `tailscaled` does not run as root |
| `/home/ubuntu/workspaces` | code (`SLEIPNIR_WORKSPACE`) |

## First start

Nothing is logged in yet, and that is fine: Herdr and Moshi come up on their own, so there is a way in before any agent exists.

1. If enabling Tailscale, approve the node or use a pre-approved tagged auth key.
2. Connect through an enabled access path, such as `ssh ubuntu@<TS_HOSTNAME>` with Tailscale or the Moshi web client on port 24544.
3. Log into each CLI once. Credentials land on the volumes and stay there.
4. Pair Moshi: `moshi-hook pair --token <token>`, then `moshi-hook install`.
5. Enroll an osewa client: on the client run `osewa login --no-install --addr <host>:7322 ubuntu@<TS_HOSTNAME>`. It runs `osewa enroll` over SSH, so it needs Tailscale SSH or another SSH path. `--no-install` keeps login from installing a second copy; the image already has `osewa` on `PATH`.
6. `code tunnel` prints a device-login URL on its first run; read it with `s6-svc` logs or from the pane.

## Building

`versions` contains build selections as plain `KEY=VALUE` entries, without quotes, comments, or shell expressions. The publish workflow passes the file contents directly to the build action. Dockerfile defaults use `latest`, `main`, or `none` where supported; `none` on a direct-download stage is an unset marker and does not produce a complete image. Python source verification uses the cosign version default provided by the pinned devcontainers installer. Published builds use the selections in `versions`, including a fixed VS Code commit. Agent selectors remain `latest`. The publish workflow also passes `AGENT_BUILD_ID`, which changes on every run, so each build reinstalls the agent CLIs and the final stage copies the new install instead of a cached layer from an earlier build.

For a local build, use Bash to pass the same file without evaluating it as shell code:

```bash
build_args=()
while IFS= read -r selection || [[ -n "$selection" ]]; do
    build_args+=(--build-arg "$selection")
done < versions
docker buildx build "${build_args[@]}" --platform linux/amd64,linux/arm64 -t ghcr.io/progamesigner/sleipnir:latest .
```

Release assets disagree about how to spell an architecture, so the Dockerfile maps `TARGETARCH` per tool: s6-overlay wants `x86_64`/`aarch64`, Tailscale takes `amd64`/`arm64` unchanged, the VS Code CLI wants `x64`/`arm64`, and inside the feature installers herdr uses `aarch64` where moshi-hook uses `arm64`. herdr-core comes straight from `releases.herdr.dev`; its stage reads the version's `manifest.json`, picks `linux-x86_64` or `linux-aarch64`, and checks the archive's SHA-256 against it.

Schedule the pods onto the x86 nodes. A Raspberry Pi will not carry multiple agent CLIs.

### Dependency updates

`update.yaml` checks stable upstream versions daily at 01:00 UTC and can also be run manually. It updates only `versions` and maintains one PR on `automation/update-versions`, using `github-actions[bot]` and verified commits. Review and merge the PR to trigger the existing image publication workflow; the updater never merges or deploys. Source lookup failures prevent all updates. Major upgrades are excluded, and runtime series are preserved. Agent entries set to `latest` remain unchanged.

The PR includes a version table and upstream release notes, without AI inference. Allow GitHub Actions to create pull requests in the repository's Actions settings. If PR CI is added later, workflows triggered by PRs created with `GITHUB_TOKEN` require approval to run.

`KUBECTL_VERSION` pins the Kubernetes client. Dependency updates stay within its minor series; change the pin deliberately when upgrading the cluster. The Kubernetes installer verifies the official SHA256 checksum for both amd64 and arm64. Helm and Kustomize are disabled in this installer stage.

`K9S_VERSION` pins k9s, with stable updates within its current major version. Both kubectl and k9s use `/home/ubuntu/.kube/config` (or `KUBECONFIG`). Mount a populated kubeconfig directory with referenced certificates or use a self-contained kubeconfig; exec-based authentication also requires its credential helper in the image.

## License

The source code and documentation for Sleipnir are licensed under the [Apache License 2.0](LICENSE). Third-party materials retain their own licenses.

Copyright (c) 2026 Yang Sheng Han
