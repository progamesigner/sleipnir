# Deploy Sleipnir and keep its state

Sleipnir is one container. Everything a person would miss after a restart lives in a handful of directories, so a deployment is mostly a matter of putting those on volumes. The image is published for `linux/amd64` and `linux/arm64`. Give it a machine with room for several agent CLIs at once; a single-board computer is too small.

Anyone who gets a shell in the container has passwordless sudo and every agent sign-in stored there. Expose its ports only to people you trust with both.

## Volumes

Each agent keeps its own credentials in its own directory. On every start `sleipnir-init` creates these writable directories and corrects their ownership to `ubuntu:ubuntu`, which also handles fresh volume mount points. A directory that already exists keeps its mode, so the `2775` that kubelet puts on a volume root with `fsGroup` survives, and `fsGroupChangePolicy: OnRootMismatch` can skip the recursive ownership walk on the next start.

| Path | Holds |
| --- | --- |
| `/home/ubuntu/.claude` | Claude Code, including `.credentials.json` and `.claude.json`, to which `~/.claude.json` is linked |
| `/home/ubuntu/.codex` | Codex |
| `/home/ubuntu/.gemini` | Antigravity, including `config/hooks.json` |
| `/home/ubuntu/.copilot` | Copilot |
| `/home/ubuntu/.config/opencode` | OpenCode configuration |
| `/home/ubuntu/.local/share/opencode` | OpenCode data, a separate directory from the config and easy to miss |
| `/home/ubuntu/.config/gh` | The GitHub CLI login |
| `/home/ubuntu/.config/herdr` | herdr socket, config, logs |
| `/home/ubuntu/.config/herdr-core` | herdr-core `config.toml` and templates |
| `/home/ubuntu/.local/state/sleipnir` | The [machine ID](recovery.md#the-machine-id); requires a persistent volume |
| `/home/ubuntu/.local/state/herdr-core` | herdr-core terminal records, saved screens, machines and logs; created `0700` because screens may hold secrets. Its sockets are in `/run/user/1000/herdr-core` |
| `/home/ubuntu/.local/state/rex` | Rex saved sessions and host identity; created `0700`, the mode Rex uses itself, because sessions may hold secrets |
| `/home/ubuntu/.config/moshi` | Moshi settings |
| `/home/ubuntu/.local/state/moshi` | Moshi pairing secret, also easy to miss; lose it and you pair the phone again |
| `/home/ubuntu/.config/osewa` | osewa `server.key` and the `devices` allow list; lose it and every client enrolls again |
| `/home/ubuntu/.local/state/osewa` | osewa state; `--daemon` would log here, but the s6 service logs to the container log |
| `/usr/local/agent-cli` | Agent CLI updates and active symlinks; mount a volume to keep them across replacements |
| `/home/ubuntu/.local/bin` | [CLI updates](tools.md#update-a-cli-without-rebuilding) that outlive a restart |
| `/home/ubuntu/.gnupg`, `/home/ubuntu/.ssh` | [Keys](keys.md) |
| `/home/ubuntu/.kube` | kubeconfig for kubectl and k9s, if you use them; `sleipnir-init` does not create it |
| `/home/ubuntu/.vscode-cli` | VS Code tunnel; the server downloads on first start |
| `/home/ubuntu/.vscode-server` | Remote extensions and their `globalStorage`; without it every restart reinstalls them |
| `/var/lib/tailscale` | Tailscale state and SSH host keys; owned by `ubuntu`, because `tailscaled` does not run as root |
| `/home/ubuntu/workspaces` | Code (`SLEIPNIR_WORKSPACE`) |

`sleipnir-init` also creates `~/.agents`, `~/.cache`, `~/.local/share/claude`, `~/.local/share/uv`, `~/.local/state/gh`, `~/.local/state/herdr` and `~/.local/state/opencode`.

Everything outside the volumes comes from the image again at each start. The [recovery page](recovery.md#what-survives) lists what a restart does to running work.

## Docker

One named volume over the whole home directory covers every `/home/ubuntu` row in the table:

```sh
docker run -d --name sleipnir --restart unless-stopped \
  -p 127.0.0.1:24544:24544 \
  -v sleipnir-home:/home/ubuntu \
  -v sleipnir-agent-cli:/usr/local/agent-cli \
  -v sleipnir-tailscale:/var/lib/tailscale \
  -e SLEIPNIR_ENABLE_TAILSCALE=1 \
  -e SLEIPNIR_TAILSCALE_TUN=userspace-networking \
  -e TS_AUTHKEY \
  -e TS_HOSTNAME=sleipnir \
  ghcr.io/progamesigner/sleipnir-proprietary:latest
```

`-e TS_AUTHKEY` passes the variable from your shell, so export it first. Leave out the Tailscale lines to run without it. A restart policy matters because the container exits on purpose when `herdr` or `tailscaled` dies. The private image requires GHCR authentication with a `read:packages` PAT.

The image exposes 24544 (Moshi web client) and 7322 TCP and UDP (osewa).

## Kubernetes

Run one replica per person or team, with the volumes above. Set `securityContext.fsGroup: 1000` so volume roots are writable by `ubuntu`. Set `TS_HOSTNAME` per pod; otherwise every pod joins the tailnet as `sleipnir`. `OSEWA_NAME` and `CLAUDE_RC_NAME` follow it.

Mount the scheduler's crontab, Skírnir's config and the [key passphrases](keys.md) as files. The [configuration reference](configuration.md) has their paths.

To let agents build and run containers, add the [Docker sidecar](docker.md).

## First start

Nothing is logged in yet, and that is fine. Herdr and Moshi come up on their own, so there is a way in before any agent exists.

1. If you enabled Tailscale, approve the node or use a pre-approved tagged auth key.
2. Connect through an enabled access path, such as `ssh ubuntu@<TS_HOSTNAME>` with [Tailscale](tailscale.md), or the Moshi web client on port 24544.
3. Log into each CLI once. Credentials land on the volumes and stay there.
4. Pair Moshi: `moshi-hook pair --token <token>`, then `moshi-hook install`.
5. Enroll an [osewa client](services.md#osewa).
6. If the VS Code tunnel is on, follow the device-login URL that `code tunnel` prints to the container log on its first run.

If browsers reach the Moshi web client under a hostname, such as an Ingress host, set `MOSHI_ALLOWED_HOSTS`. Moshi rejects any other `Host` or `Origin`.

## Health checks

`/usr/local/bin/sleipnir healthcheck` takes one argument, `live` or `ready`. It uses Python, coreutils and curl already in the image. Run it as root with the container's environment, which is what an exec probe does; as `ubuntu` it cannot read s6's service state.

`live` checks the s6 process status of the enabled `herdr`, `herdr-core` and `tailscaled` services, and queries Tailscale's LocalAPI with a 3-second request deadline. Disabled services are skipped. Each check is bounded, so allow 10 seconds for the exec probe. This catches a `tailscaled` that stops answering even when its PID and socket remain. For `herdr-core` it sees only the monitor that starts the core, so both probes still pass when the core cannot start or does not answer. Restarting the container for that would end the agents that are still running.

`ready` additionally requires `moshi` and `osewa` to be up, a connection to the configured Moshi listener, and Tailscale's `Running` state with an assigned address. A broken Moshi or osewa, or a login or device approval failure, leaves the container alive but not ready.

Neither probe depends on a public service or a particular peer, so an upstream outage does not directly cause a restart loop. These are local checks. They do not prove that tailnet routing, ACLs, SSH or a complete Moshi session works, so monitor those from another tailnet node.

```yaml
startupProbe:
  exec:
    command: [sleipnir, healthcheck, live]
  periodSeconds: 10
  failureThreshold: 30
  timeoutSeconds: 10
livenessProbe:
  exec:
    command: [sleipnir, healthcheck, live]
  periodSeconds: 30
  failureThreshold: 3
  timeoutSeconds: 10
readinessProbe:
  exec:
    command: [sleipnir, healthcheck, ready]
  periodSeconds: 10
  failureThreshold: 2
  timeoutSeconds: 10
```

When `tailscaled` or `herdr` exits unexpectedly, the container shuts down in order and Kubernetes restarts it. A liveness failure is the fallback if shutdown or a service hangs. Either way the restart ends every running agent, so read [what survives](recovery.md#what-survives) before tightening the thresholds. An uninterruptible kernel I/O wait can still require storage or node repair.

## Upgrade

Pull the new image and replace the container. Images are tagged `latest`, a date tag such as `2026.12.23-r123`, and `sha-<short commit>`; pin one of the last two when you want to choose the moment. The agent CLIs in each build are the newest of that day.

Before you replace a container people are using, check that `~/.local/state/sleipnir` and the directories above are on volumes, and tell them that running programs will end. [Recovery](recovery.md) describes what comes back.
