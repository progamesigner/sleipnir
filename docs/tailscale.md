# Reach the container over Tailscale

Tailscale is off by default. With it on, the container joins your tailnet under its own name and accepts Tailscale SSH, which is how `ssh`, the Herdr desktop app, osewa enrollment and Rex over SSH reach it.

## Turn it on

Set these on the container:

| Variable | Value |
| --- | --- |
| `SLEIPNIR_ENABLE_TAILSCALE` | `1` |
| `TS_AUTHKEY` | A reusable, tagged auth key. An ephemeral node is deleted when it goes offline and comes back with a new address. |
| `TS_HOSTNAME` | The tailnet hostname, `sleipnir` by default. Set it per container. |
| `SLEIPNIR_TAILSCALE_TUN` | `userspace-networking` unless the container has `/dev/net/tun` and `NET_ADMIN` (see [networking mode](#networking-mode)). |

Mount a volume at `/var/lib/tailscale`. `tailscaled` keeps the node's identity and its SSH host keys in `TS_STATE_DIR`, which defaults to that path. Its log spool and log ID live there too, unless `TS_LOGS_DIR` points elsewhere. Without the volume the node registers again at every start.

Then approve the node, or use a pre-approved tagged auth key, and connect:

```sh
ssh ubuntu@<TS_HOSTNAME>
```

`tailscale-up` runs `tailscale up` with `--ssh`, `--hostname`, `--accept-dns=false` and `--accept-routes=false`. When `TS_AUTHKEY` is empty it logs a line and skips `tailscale up`, so the daemon runs with whatever state it already has. It waits at most 60 seconds for the node to connect, because a stop of the container waits for it. After that it logs the timeout, and `tailscaled` keeps trying with the key it was given.

Only `tailscale-up` reads the auth key, as root. `sleipnir-init` moves it out of the environment that s6 gives the services into `/run/s6/ts-authkey`, which only root can read. Services, their agents and SSH sessions do not receive it. A shell opened with `docker exec` or `kubectl exec` still does, because the runtime gives it the container's own environment.

## Networking mode

`tailscaled` runs as `ubuntu` with `--tun` set from `SLEIPNIR_TAILSCALE_TUN`.

- `tailscale0`, the default, asks for a kernel TUN device. That needs `/dev/net/tun` and the `NET_ADMIN` capability.
- `userspace-networking` needs neither. `tailscaled` runs as uid 1000 with an empty capability set, and Tailscale SSH works.

Userspace mode has two consequences:

- Outbound connections to other tailnet nodes have to go through the SOCKS5 proxy at `localhost:1055` or the HTTP proxy at `localhost:1056`. Connections to the public internet or to the cluster are not affected.
- It cannot use an exit node or a subnet router.

## Tailnet policy for SSH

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

The node must also carry `tag:sleipnir`, either from a pre-tagged auth key or from the Machines page. Use `"action": "check"` with a `checkPeriod` when you prefer periodic reauthentication.

## What an SSH session's environment contains

Tailscale SSH starts a login shell with a bare environment. It drops the image's `ENV` and the container's own environment: Deployment `env`, secrets such as API keys, and the `SLEIPNIR_*` switches. Left alone, that would break things in ways that are hard to trace. With no `LANG`, shells run in the C locale and `ls` prints UTF-8 file names as `$'\345…'` escapes. `PATH` would lack the agent CLIs and `herdr-core`. A core that the Herdr app started over SSH would hand none of the container's environment to its terminals or agents.

The image therefore appends to `/etc/zsh/zshenv`:

- `LANG` and `LC_ALL` from build time, for every zsh that lacks them.
- The image's `PATH`, for SSH sessions only.
- For SSH sessions, every variable s6 saved at boot in `/run/s6/container_environment` that the session does not already set. It skips `PWD`, `HOME`, `SHELL` and `PATH`. Values set by the session, or later in `~/.zshenv`, win.

Commands run over Tailscale SSH then resolve `herdr-core` and the other tools the same way the services do. The `herdr-core` service exists for a related reason: without it, the app's first `ssh … herdr-core connect` would start a core itself, inside that SSH session.

## What the health check does not cover

The [health checks](deployment.md#health-checks) are local. They do not prove that tailnet routing, ACLs or SSH work. Monitor those from another tailnet node.
