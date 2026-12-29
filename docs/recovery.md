# Keep terminals and agent conversations across restarts

Two things can interrupt work in the container. A service restart or an in-place update leaves programs running. A container restart, which every image upgrade causes, ends every process, and what comes back depends on what you put on volumes and whether Hermod is on.

## What survives

| Event | What happens to your work |
| --- | --- |
| s6 restarts `herdr-core`, or you run `hc update` | Terminals and the programs in them keep running. |
| s6 restarts `osewa` | Sessions keep running. Each one lives in its own process. |
| The container restarts or is replaced by a new image | Every process ends. Sign-ins, settings, code and conversation files survive when their directories are on [volumes](deployment.md#volumes). herdr-core brings back the terminals it was told to keep. With Hermod, agents in those terminals reopen their conversations. |
| `herdr` or `tailscaled` exits unexpectedly, or a liveness probe fails | The container restarts, with the result above. |

A resumed conversation reopens idle. Prompts are not replayed, and processes or tasks that were running inside the agent are not restored. A resumed agent that shows an update, trust, quota or login prompt waits for you. The `rc-*` services are outside this mechanism.

## How herdr-core keeps terminals

The `herdr-core` service runs `herdr-core serve` in the foreground under s6. Each terminal belongs to a separate holder process, so restarting the service, or `hc update`, leaves programs running.

`hc update` can leave a core running that s6 did not start. When another core already holds the session lock, the service does not start a second one. It checks that core's socket every 5 seconds and sends SIGTERM only after repeated failed checks (three by default, `SLEIPNIR_CORE_FAILURE_THRESHOLD`), waiting longer after each attempt.

After a container restart, herdr-core restores the terminals marked to keep (`hc keep <terminal>` or `hc run --keep`). It starts each program again from the resume command the program last reported over the OSC 7577 terminal sequence, and starts a shell when there is none.

## The machine ID

`~/.local/state/sleipnir` must be on a persistent volume. It keeps the machine ID that `sleipnir-init` writes to `/etc/machine-id` at every start. herdr-core forgets its terminals when that ID changes, and each image build would otherwise bring a new one.

For recovery to work, these also have to survive: `~/.local/state/herdr-core` (terminal records and saved screens), each agent's home directory (conversation files) and the project folders.

## Hermod: resume commands for agent CLIs

Set `SLEIPNIR_ENABLE_HERMOD=1` to install Hermod's agent hooks when the container starts. Hermod is the `sleipnir hermod` command in this image. Its hooks report each agent's resume command to herdr-core. Installation migrates legacy hook commands to `sleipnir hermod`. It keeps no state of its own, writes the token nowhere, and runs no service.

Each start hook reports the command that resumes the current session in the same working folder, keeping only the flags that shape how the agent runs. An end hook clears the command when the user quits, so herdr-core leaves the terminal at its shell.

What Hermod does differs by agent:

| Agent | How its resume command is reported |
| --- | --- |
| Claude Code | `SessionStart` and `SessionEnd` hooks in `~/.claude/settings.json`. Claude Code runs its start hooks again when a session resumes, so a resumed session reports its command at once. |
| Antigravity (`agy`) | `SessionStart` and `PreInvocation` hooks in `~/.gemini/config/hooks.json`, plus a launcher (see below). |
| OpenCode | A TUI plugin, installed when the CLI is present, at `~/.config/opencode/plugins/sleipnir-hermod/tui.js`. |
| Copilot | Copilot reports its own resume command, sandboxed or not. Hermod installs nothing and removes the hook file older images left in `~/.copilot/hooks`. |
| Codex | Codex 0.176 and later report their own resume command. Hermod removes the hooks older images added to Codex's `hooks.json`. |

Antigravity runs `SessionStart` only for a new conversation and `PreInvocation` only before a prompt. A resumed `agy` would therefore report nothing until its first prompt, and a second loss before that prompt would bring back a bare shell. Hermod reports `agy` as `sleipnir hermod exec agy --conversation …`, and `/usr/local/bin/agy` links to `sleipnir`, so every `agy` starts through that launcher. The launcher reports its own command at once, so the report covers the agent from its first moment. Then it runs the first other `agy` on `PATH` as its child, without `OSC7577_TOKEN`, and exits as the child does.

OpenCode 2 runs a top-level plugin file in its shared background service, which belongs to no terminal and holds no token, so the plugin runs in each TUI instead. The TUI API has no event for a change of the session on screen. The plugin checks once a second and reports the root session the TUI shows, in that session's own folder.

Hooks are appended after existing hooks, and installation leaves unrelated hooks in order. Hook commands call `sleipnir hermod hook <agent> <event>` directly. No zsh hook is installed.

### Who can report a resume command

herdr-core gives each terminal a token, `OSC7577_TOKEN`, and later runs whatever command was reported with it, outside any sandbox. Whoever holds the token can set that command, so Hermod keeps it away from sandboxed code:

- A hook never takes the token from its own environment. It reads it from `/proc/<pid>/environ` of the agent, or of the agent's parent when that parent is the `sleipnir hermod exec` launcher, and reports for that process.
- Agent sandboxes run in their own PID namespace, so a sandboxed command can read neither.
- agy's sandbox hands its environment unchanged to the commands it runs. The launcher keeps the token out of agy and stays alive as the process that holds it.

### Turning recovery off

Disabling `SLEIPNIR_ENABLE_HERMOD` stops the reports. Commands already reported stay with herdr-core.

An agent started with `SLEIPNIR_HERMOD_NO_RECOVERY=1` in its environment reports nothing, so herdr-core does not resume it. Use this for agents whose launcher restarts them itself, such as a job queue.
