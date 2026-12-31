# Services in the container

[s6-overlay](https://github.com/just-containers/s6-overlay) is the service manager. PID 1 is `s6-svscan` and there is no systemd, so tools that install themselves as systemd units get an s6 service here instead. Switches and names are in the [configuration reference](configuration.md).

## What runs and what happens when it stops

| Service | Type | Enabled by | If it dies |
| --- | --- | --- | --- |
| `sleipnir-init` | oneshot | always | — |
| `dotfiles-init` | oneshot | `SLEIPNIR_ENABLE_DOTFILES` (default 0) | it logs a line; services start without the dotfiles |
| `permissions-init` | oneshot | always | dependent agent services do not start |
| `gpg-unlock` | oneshot | passphrase files in `/run/secrets/gpg` | that key stays locked; agent services still start. If the agent it started dies later, the next `gpg` call starts a new one and keys stay locked until the container restarts |
| `ssh-agent` | longrun | always | s6 restarts it; `ssh-unlock` does not run again, so keys stay out until the container restarts |
| `ssh-unlock` | oneshot | always; passphrase files in `/run/secrets/ssh` for keys that have one | that key stays out of the agent; agent services still start |
| `tailscaled` | longrun | `SLEIPNIR_ENABLE_TAILSCALE` (default 0) | container exits, and Kubernetes or Docker's restart policy starts it again |
| `tailscale-up` | oneshot | `SLEIPNIR_ENABLE_TAILSCALE` | — |
| `herdr` | longrun | `SLEIPNIR_ENABLE_HERDR` (default 1) | container exits |
| `herdr-core` | longrun | `SLEIPNIR_ENABLE_HERDR_CORE` (default 1) | s6 restarts it; its terminals keep running |
| `moshi` | longrun | `SLEIPNIR_ENABLE_MOSHI` (public 0, private 1) | s6 restarts it |
| `osewa` | longrun | `SLEIPNIR_ENABLE_OSEWA` (default 1) | s6 restarts it; its sessions keep running |
| `code-tunnel` | longrun | `SLEIPNIR_ENABLE_CODE_TUNNEL` (default 0) | s6 restarts it |
| `rc-agy` | longrun | `SLEIPNIR_ENABLE_RC_AGY` (default 0) | s6 restarts it after 10 seconds; exit status 3 stops it for good |
| `rc-agy-log` | longrun | always; logger for `rc-agy` | s6 restarts it |
| `rc-claude` | longrun | `SLEIPNIR_ENABLE_RC_CLAUDE` (default 0) | s6 restarts it |
| `rc-claude-log` | longrun | always; logger for `rc-claude` | s6 restarts it |
| `rc-codex` | longrun | `SLEIPNIR_ENABLE_RC_CODEX` (default 0) | s6 restarts it |
| `scheduler` | longrun | `SLEIPNIR_ENABLE_SCHEDULER` (default 0) | s6 restarts it |
| `skirnir` | longrun | `SLEIPNIR_ENABLE_SKIRNIR` (default 0) | s6 restarts it |
| `rex` | longrun | `SLEIPNIR_ENABLE_REX` (default 0) | s6 restarts it |

A disabled longrun marks itself down and exits, so s6 does not restart it.

Every long-running program drops to `ubuntu` with `s6-setuidgid`. The s6 supervision tree, the init oneshots and the two loggers run as root, which is s6-overlay's normal arrangement.

When `herdr` or `tailscaled` exits unexpectedly, its finish script records exit code 1 and calls s6-overlay's `halt` for an orderly container shutdown. Stopping either one on purpose with `s6-svc -d` does not stop the container. [Health checks](deployment.md#health-checks) cover a service that hangs without exiting.

## Startup steps

`sleipnir-init` creates the writable directories listed under [volumes](deployment.md#volumes) and corrects their ownership. It also links `~/.claude.json` to `~/.claude/.claude.json` so Claude Code's account file sits on the `.claude` volume, restores the [machine ID](recovery.md#the-machine-id), and moves `TS_AUTHKEY` to a file only root can read.

`dotfiles-init` runs only with `SLEIPNIR_ENABLE_DOTFILES=1`. It empties `/home/ubuntu/.dotfiles` at every start, so do not keep edits there. Then it clones `DOTFILES_REPOSITORY` into that directory and runs `DOTFILES_INSTALL_SCRIPT` from it as `ubuntu`. The script path must be relative and stay inside the repository. Afterwards, if `gh` is signed in and Git has no credential helper configured, it runs `gh auth setup-git` so Git over HTTPS uses the `gh` login. If the clone or the install script fails, it logs a line and the services start without the dotfiles, until the container restarts.

`permissions-init` runs after `dotfiles-init` and re-tightens `~/.gnupg`, `~/.ssh` and `~/.config/osewa`. The [key page](keys.md#permissions-on-key-directories) says why.

## herdr and herdr-core

Herdr ships in two lines. The classic `herdr` (0.9.x) is a terminal UI with its own server. Ghostty and other terminals reach it over SSH through `herdr remote-client-bridge`. The new line splits that in two. [herdr-core](https://github.com/herdrdev/herdr-core) (`hc`, `herdr-core`) is a headless daemon that owns terminals and draws nothing. [herdr-app](https://github.com/herdrdev/herdr-app) is a desktop window (Vulkan, a desktop session required) that talks to a core locally or on an SSH machine. Sleipnir has no desktop, so it carries only the core. Add the container in the app under Settings → Machines with the same SSH target you use for `ssh`. The two lines keep separate terminals and state: a pane in `herdr` does not show up in the app, nor the reverse.

`herdr` starts its first shell pane in `HERDR_STARTUP_CWD`, which defaults to the workspace.

`herdr` and `moshi-hook` are built with `BRIDGE=false`. The devcontainer bridge exists to reach a Mac's socket over SSH, and Sleipnir has no Mac to borrow from. It runs its own herdr server and its own Moshi daemon.

How the `herdr-core` service keeps terminals alive, and how agents come back after a restart, is on the [recovery page](recovery.md).

## Remote control for the agents' own apps

The three `rc-*` services exist so the agent CLIs' own mobile apps keep working. A session started that way is a separate process from the ones herdr spawns into panes. It is not in a pane, so neither herdr nor Moshi can see it, and [agent recovery](recovery.md) does not cover it. By default the services share each CLI's home directory with pane sessions. All three start in `SLEIPNIR_WORKSPACE`.

### rc-claude

`rc-claude` runs `claude remote-control` with `--no-create-session-in-dir`, so nothing is pre-created in `SLEIPNIR_WORKSPACE`. Every session comes from claude.ai/code or the app on demand. Those are auto-named, and the name prefix comes from `--remote-control-session-name-prefix` (`CLAUDE_RC_NAME`). `--name` only labels a session the service creates itself. Claude lowercases the prefix and replaces everything but letters and digits with `-`.

Its status screen redraws about once a second, and with no TTY under s6 every redraw is reprinted in full, which buries everything else in the container log. `remote-control` has no quiet mode, so `rc-claude` is an s6 pipeline instead. `producer-for` sends its stdout to `rc-claude-log`, which is `s6-log -b n3 s1000000 T /var/log/rc-claude`: four rotated 1 MB files, timestamped, readable with `tail /var/log/rc-claude/current`. Only stdout is piped, so anything the CLI writes to stderr still reaches the container log.

### rc-agy

On Linux `agy remote-control start` writes a systemd user unit and hands it to `systemctl --user`. That cannot work here: there is no systemd and no session bus, so it fails at `daemon-reload`. The unit it writes points at `agy remote-control serve`, an undocumented foreground subcommand, and the service runs that directly under s6.

The rest of the unit's behavior moves into the service directory. `finish` stops the service for good on exit 3 (the unit's `RestartPreventExitStatus`) and otherwise sleeps 10 seconds before s6 restarts it (`RestartSec`). `timeout-finish` is raised to 15 seconds so that sleep survives. The sleep is skipped when the service is being stopped on purpose, so shutting the container down does not wait on it.

agy's sandbox hands its environment unchanged to the commands it runs. The service therefore starts agy without any variable whose name contains `KEY`, `TOKEN` or `SECRET`.

Its stdout goes to `rc-agy-log`, with the same rotation as `rc-claude-log`, in `/var/log/rc-agy`.

Set the name shown in Antigravity Remote Control once with `agy remote-control start --name <name>`. The command records the name before its systemd step fails, and the name persists in `~/.gemini/config/config.json`.

### rc-codex

`rc-codex` runs `codex remote-control start`, then checks every 30 seconds that the Codex app-server daemon still answers and exits when it does not, so s6 starts it again. Its finish script runs `codex remote-control stop`.

Set `SLEIPNIR_RC_CODEX_HOME` to an absolute directory such as `/home/ubuntu/.codex-rc` to give `rc-codex` its own Codex home and control socket. Ordinary `codex` launches keep using their normal `CODEX_HOME`, so they do not discover the remote-control daemon. The service uses this directory for both start and stop. Leave the variable unset or empty to share the usual Codex home and daemon. An isolated home also has separate authentication, configuration and session state, so sign in and configure that home before enabling the service.

## osewa

`osewa` runs the [osewa](https://osewa.dev) host server in the foreground, so its log goes to the container log. `osewa service install` and `osewa login --service` would write a systemd user unit, which cannot work here for the same reason as `rc-agy`. Each session lives in its own process, so a server restart does not end the sessions. osewa has no config file. The service passes `--listen` and `--name` from `OSEWA_LISTEN` and `OSEWA_NAME`, and `--no-quic` when `OSEWA_QUIC=0`.

The server key and the `devices` allow list live in `~/.config/osewa`. osewa refuses a key file that others can read and a `devices` file that others can write, so `sleipnir-init` creates the directory `0700` and `permissions-init` strips group and other access from the files in it, like `~/.ssh`.

To enroll a client, run this on the client:

```sh
osewa login --no-install --addr <host>:7322 ubuntu@<TS_HOSTNAME>
```

It runs `osewa enroll` over SSH, so it needs Tailscale SSH or another SSH path. `--no-install` keeps login from installing a second copy, because the image already has `osewa` on `PATH`.

The image pins the osewa release in `versions`. osewa documents hourly auto-update only for a server started as a service or with `--daemon`, so do not count on the foreground server here updating itself. To upgrade between image builds, run `osewa update <host>` from a client. It writes `~/.local/bin/osewa`, which comes first on `PATH`, and restarts the server under s6. Client and host must share the protocol version, so update the host when a client reports `update osewa on the host or here`.

## scheduler

`scheduler` runs a crontab you write with [Supercronic](https://github.com/aptible/supercronic). Supercronic fits the container better than `cron` or a systemd timer: it is one static binary that logs to stdout and needs neither root nor setuid. The service validates the crontab, drops to `ubuntu`, and watches the file for changes, including the atomic updates Kubernetes makes to a ConfigMap.

The default crontab is `/etc/sleipnir/scheduler/crontab`. Mount a file there or point `SLEIPNIR_SCHEDULER_CRONTAB` at another path. One file can hold any number of jobs and may set `CRON_TZ` itself. Commands should use absolute paths. They start in `/home/ubuntu` unless `SLEIPNIR_SCHEDULER_WORKDIR` says otherwise.

A missing or empty crontab brings the service down cleanly, because having nothing scheduled is a normal state. An invalid crontab is logged and also leaves the service down. In both cases the service starts again only when the container restarts or you run `s6-svc -u /run/service/scheduler` as root.

## skirnir

`skirnir` runs [Skírnir](https://github.com/progamesigner/skirnir), the runner that claims Huginn's runs and carries them out with the agent CLIs in this image. Skírnir runs as `ubuntu` like the agent CLIs it starts, so each CLI's own sandbox keeps a run to its workspace. The executor arguments in the config turn that sandbox on.

The config in `SLEIPNIR_SKIRNIR_CONFIG` names the variable that holds the runner token, and Skírnir keeps the token itself out of the runs' environment. The service stays down when that config is missing or fails `skirnir check`, as it does without a token. On SIGTERM Skírnir stops the agent CLIs that are running and reports their attempts as failed. Huginn may offer a run again when no turn of it had finished.

## rex

`rex` runs a [Rex](https://www.superlogical.com/rex) server as `ubuntu` with `rex server run`. The package's systemd units cannot run here, for the same reason as `rc-agy`. Any `rex` command starts a personal server when none is running, and that server stops about 10 seconds after its last session closes. The service keeps one running instead, so sessions stay available with nobody attached. When another Rex server already holds the socket, such as one a `rex` command started, the service waits for that server to end instead of restarting every second. The health check ignores the service.

`SLEIPNIR_REX_ARGS` adds options to `rex server run`. By default the server listens only on its Unix socket, `/run/user/1000/rex/server.sock`. To reach it from another device, use SSH (`rex -S ssh://ubuntu@<TS_HOSTNAME> ls`) or add a network listener such as `--extra-listen tailnet://:7297` (see Superlogical's remote access docs). A connection gets everything the server can do, including running programs as `ubuntu`, so open it only to the people your tailnet ACLs already trust with this container.

Saved sessions live in `/home/ubuntu/.local/state/rex`. Mount a [volume](deployment.md#volumes) there to keep them across restarts. Running programs still end with the container. To let Moshi list Rex sessions, run `moshi-hook set rex-server /run/user/1000/rex/server.sock` once. The setting lives in `/home/ubuntu/.config/moshi`.

## code-tunnel

`code-tunnel` runs `code tunnel` with its data in `/home/ubuntu/.vscode-cli`. It passes `--accept-server-license-terms`, so enabling the service accepts the VS Code Server license terms. On its first run it prints a device-login URL to the container log (`docker logs` or `kubectl logs`). The name shown in vscode.dev comes from `CODE_TUNNEL_NAME`.
