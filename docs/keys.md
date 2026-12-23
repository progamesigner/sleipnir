# Unlock GnuPG and SSH keys at startup

Agents sign commits and push over SSH without anyone typing a passphrase. Sleipnir runs one agent for GnuPG and one for OpenSSH, and unlocks keys at startup from passphrase files you provide.

## Provide the passphrases

Mount one file per key. The file holds the passphrase and nothing else.

| | GnuPG | OpenSSH |
| --- | --- | --- |
| Directory | `/run/secrets/gpg` (`SLEIPNIR_GPG_PASSPHRASES`) | `/run/secrets/ssh` (`SLEIPNIR_SSH_PASSPHRASES`) |
| File name | the key's keygrip, from `gpg -K --with-keygrip` | the private key's file name, such as `id_ed25519` |
| Private keys | `~/.gnupg/private-keys-v1.d` | `~/.ssh`, keys with a `.pub` file beside them |
| Unlock lifetime | `SLEIPNIR_UNLOCK_TTL` | `SLEIPNIR_UNLOCK_TTL` |

`SLEIPNIR_UNLOCK_TTL` is in seconds and defaults to 604800, seven days. After that a GnuPG key locks again and an SSH key that has a passphrase leaves the agent, until the container restarts.

Both unlock services delete the passphrase files when they finish. Where the mount is writable, whatever supplies the files has to write them again before the next start.

A wrong passphrase, a missing key or a file with the wrong name affects only that key. The service logs a line that starts with `sleipnir:` and the container starts normally.

## How the two agents are arranged

| | GnuPG | OpenSSH |
| --- | --- | --- |
| Agent | started by `gpg-unlock` (`gpg-agent --daemon`), otherwise by `gpg` on first use | `ssh-agent` longrun (`ssh-agent -D`) |
| Socket | `/run/user/1000/gnupg/S.gpg-agent` | `/run/user/1000/ssh/S.ssh-agent` |
| How clients find it | GnuPG's built-in rule | `IdentityAgent` in `/etc/ssh/ssh_config.d/60-sleipnir.conf` |
| Unlock service | `gpg-unlock` | `ssh-unlock` |

Neither agent needs an environment variable. GnuPG has no option and no variable for its socket: it uses `/run/user/<uid>/gnupg` when `/run/user/<uid>` belongs to the user and only the user can reach it, and `GNUPGHOME` otherwise. OpenSSH follows the same rule through `IdentityAgent /run/user/%i/ssh/S.ssh-agent`, where `%i` is the user's uid, so `ssh` and `git` find the agent in every service, terminal and agent session. A `~/.ssh/config` entry still overrides it.

Only `ssh-add` and `ssh-keygen -Y` ignore `ssh_config`. Run them with `SSH_AUTH_SOCK=/run/user/1000/ssh/S.ssh-agent`.

`sleipnir-init` creates `/run/user/1000` and the `gnupg` and `ssh` directories in it, owned by `ubuntu` with mode `0700`, on the container's memory-backed `/run`. No socket sits on a volume or outlives the container. `ssh-agent` first removes a socket left by an earlier run.

GnuPG has no longrun service. `gpg-agent` forks even with `--no-detach`, so s6 would see a longrun exit and restart it every second, and `gpg` starts an agent on first use anyway. Nothing starts `ssh-agent` on demand, so it stays a longrun in the foreground with `-D`.

## gpg-unlock

`gpg-unlock` runs after `permissions-init`, and only when passphrase files are present. It first kills any agent that `dotfiles-init` or an SSH login autostarted without preset support. Then it starts `gpg-agent --daemon`, which forks and stays running after the service ends.

The service checks each passphrase against its key with `PASSWD --verify` and presets the ones that match. `gpg-agent` starts with `--allow-preset-passphrase` and `--max-cache-ttl` set to the unlock lifetime, because a preset passphrase is otherwise dropped two hours after it is set.

When two keys share a passphrase, `gpg-agent` unlocks both with it, even if only one of them has a passphrase file.

If the agent it started dies later, the next `gpg` call starts a new one, and keys stay locked until the container restarts.

## ssh-unlock

`ssh-unlock` runs after `ssh-agent` and `permissions-init`, and adds each private key in `~/.ssh` that has a matching `.pub` file. A key without a passphrase is added with no lifetime. A key with one needs its passphrase file and is added with `-t` set to the unlock lifetime.

`ssh-add` reads the passphrase through an askpass helper that answers once, so a wrong passphrase fails instead of looping.

`ssh` and `git` then authenticate through the socket, so a sandbox can hide the private key files while still allowing the socket.

When s6 restarts `ssh-agent`, `ssh-unlock` does not run again, so keys stay out of the agent until the container restarts.

## Permissions on key directories

`permissions-init` runs after `dotfiles-init`. It sets `~/.gnupg`, `~/.ssh` and `~/.config/osewa` to `0700`, and the files directly in them to owner-only.

On Kubernetes these directories are volume mounts, so they arrive as `0775` with the fsGroup setgid bit, and kubelet's fsGroup ownership change adds group write access to the files in them. GnuPG and OpenSSH both refuse a home directory anyone but the owner can reach. Without this step `gpg -k` warns about unsafe permissions and `ssh` rejects `~/.ssh/config`.
