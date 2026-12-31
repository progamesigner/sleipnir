# Sleipnir

Sleipnir is one container image that hosts a fleet of coding agents, for people who want their agents to run on a server instead of a laptop. It carries the agent CLIs (`codex`, `copilot`, `opencode`) with the toolchains they need, and the services that let you reach them from a desktop, a browser or a phone: [Herdr](https://herdr.dev) manages the terminals, [Moshi](https://getmoshi.app) reports to the phone, and Tailscale carries the traffic.

The private `ghcr.io/progamesigner/sleipnir-proprietary` image also includes Claude Code, Antigravity CLI, VS Code CLI, Rex and moshi-hook.

The container is built to be replaced often. Sign-ins, code and conversations live on volumes, and terminals and agent conversations can come back after an upgrade or a restart.

## Get started

You need Docker on a `linux/amd64` or `linux/arm64` machine and about 4 GB for the download.

A shell in the container has passwordless sudo and every agent sign-in you store there. Read the [deployment guide](docs/deployment.md) before exposing a service to other devices.

```sh
docker run -d --name sleipnir \
  -v sleipnir-home:/home/ubuntu \
  ghcr.io/progamesigner/sleipnir:latest
```

`docker logs sleipnir` shows the services starting. The Moshi web client is included only in the private image.

Open a shell in the container and sign in to an agent:

```sh
docker exec -it -u ubuntu -w /home/ubuntu/workspaces sleipnir zsh
codex
```

The sign-in is stored in the `sleipnir-home` volume. To check that it survives, replace the container and start `codex` again:

```sh
docker stop sleipnir
docker rm sleipnir
```

Then repeat the `docker run` command. `docker rm` deletes the container but keeps the volume. Running programs end with the container.

## Everyday use

- To reach it from other devices, turn on [Tailscale](docs/tailscale.md) and connect with `ssh ubuntu@<TS_HOSTNAME>`. Add the same SSH target in the Herdr desktop app under Settings → Machines, or run `herdr` in the SSH session for the terminal UI. With the private image, pair Moshi with `moshi-hook pair --token <token>`, then `moshi-hook install`.
- Sign in to each installed agent once. The agents and `gh` keep their credentials in the home directory, so they stay signed in as long as that is on a volume.
- To upgrade, pull the image and replace the container as above. A new image is published every day with the newest agent CLIs. If `/usr/local/agent-cli` is on a volume and you have updated a CLI there, that version stays in use until you run `sleipnir agent update` or `sleipnir agent reset`. Set `SLEIPNIR_ENABLE_HERMOD=1` to have agents reopen their conversations afterwards. [Recovery](docs/recovery.md) says what comes back and what does not.
- To update the agent CLIs, run `sleipnir agent update` inside the container. Other tools use their own updater, such as `herdr update` or `hc update`. Whether the update outlives a restart [depends on where the tool installs](docs/tools.md#update-a-cli-without-rebuilding).

## Documentation

| I want to… | Start here |
|---|---|
| Run it on Kubernetes or Docker, choose volumes, add health probes, upgrade | [Deployment](docs/deployment.md) |
| Know what a restart or an upgrade does to terminals and agent conversations | [Recovery](docs/recovery.md) |
| Connect over Tailscale and SSH | [Tailscale](docs/tailscale.md) |
| Look up an environment variable | [Configuration reference](docs/configuration.md) |
| See which services run, turn one on, or find out why one stopped | [Services](docs/services.md) |
| Have GnuPG and SSH keys unlocked at startup | [Keys](docs/keys.md) |
| Let agents build and run containers | [Docker sidecar](docs/docker.md) |
| See which tools are in the image, or update one without rebuilding | [Tools](docs/tools.md) |
| Build the image, pin a version, run the tests | [Building](docs/building.md) |
| Change the project with a coding agent | [AGENTS.md](AGENTS.md) |

## Development

The service definitions and scripts are in `rootfs/`, and `versions` pins what the `Dockerfile` installs. The tests run the scripts without a container:

```sh
python3 -m unittest discover -s tests -v
```

The same tests run on every push and pull request, and an image is published only after they pass. Run them yourself before you send a change. [Building](docs/building.md) has the build command and what the tests cover.

## License

The source code and documentation for Sleipnir are licensed under the [Apache License 2.0](LICENSE). Third-party materials retain their own licenses.

Copyright (c) 2026 Yang Sheng Han
