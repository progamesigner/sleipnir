# Working on Sleipnir

Sleipnir is a container image that hosts coding agents and the services people use to reach them. Read README.md for what it promises, then docs/recovery.md for what a restart does to people's work.

## What good work looks like here

- People leave agents working here for days, and a new image replaces the container often. The worst failure is a restart that loses a sign-in, a paired phone, a terminal or a conversation. Everything outside the volumes is new at each start. When a change adds or moves state, work out where it lives, whether docs/deployment.md lists that path, and how the new image reads a volume the previous one wrote. A small cause is enough: herdr-core forgets every terminal when the machine ID changes.
- A person must always be able to get in and fix things. A startup step for an optional feature logs a line that starts with `sleipnir:` and lets the boot go on. Only herdr or tailscaled dying stops the container.
- Agents run code nobody has read, so the key passphrases, the Tailscale auth key and each terminal's resume token stay out of their sandboxes. When a change hands an environment or a file to an agent, check what a sandboxed command could then read.
- There is no systemd, so tools that expect it run in the foreground under s6 as `ubuntu`. Check what your service does when it exits at once and when another copy is already running.
- The agent CLIs are installed at their latest version, so check a hook or flag against the installed CLI before relying on it.

## How to know a change is right

- `python3 -m unittest discover -s tests` takes about a minute and a half. `test.yaml` runs it on pushes and pull requests, and the daily update and the image build wait for it. Run it yourself before you send a change.
- For a bug, first write a test that fails because of it. The tests run the real scripts with their fixed paths swapped for temporary ones, so change the test when you change how a script spells a path.
- The tests start neither s6 nor a container. For a change to a service or the Dockerfile, build the image as docs/building.md describes and start it twice: with empty volumes, and with volumes from the previous image. Say plainly what you could not check.
- Never try a change on a container people are using, because restarting it ends their agents. Use a separate container with its own volumes and ports.

## Writing the documentation

- The table in README.md lists the pages by task. When a user or operator would see a difference, update the page in the same change.
- Say what does not come back after a restart as plainly as what does.
- Log lines are documentation for an operator reading the container log. Name the key, file or service, and say what happens next.
- Examples use placeholders such as `<TS_HOSTNAME>`, never a real machine, pod or account.
