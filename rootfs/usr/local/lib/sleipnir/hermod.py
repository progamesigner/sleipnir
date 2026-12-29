#!/usr/bin/env python3
"""Agent session recovery. Hooks report each agent's resume command to herdr-core over OSC 7577."""
import argparse
import base64
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import tempfile
import time

SWITCH, VALUE, VALUES = 'switch', 'value', 'values'


def _rules(switches=(), value=(), values=()):
    return {**dict.fromkeys(switches, SWITCH), **dict.fromkeys(value, VALUE), **dict.fromkeys(values, VALUES)}


# Flags that shape how an agent runs and that its resume command accepts. Session pickers,
# prompts and unknown flags are dropped.
RESUME_FLAGS = {
    'claude': _rules(
        switches=('--dangerously-skip-permissions', '--allow-dangerously-skip-permissions', '--ide',
                  '--verbose', '--strict-mcp-config', '--chrome', '--no-chrome', '--brief',
                  '--disable-slash-commands'),
        value=('--model', '--fallback-model', '--permission-mode', '--agent', '--agents', '--settings',
               '--setting-sources', '--append-system-prompt', '--system-prompt', '--effort',
               '--autocompact', '--plugin-dir'),
        values=('--add-dir', '--allowedTools', '--allowed-tools', '--disallowedTools', '--disallowed-tools',
                '--mcp-config', '--tools', '--betas')),
    'agy': _rules(
        switches=('--dangerously-skip-permissions', '--disable-slash-commands', '--sandbox', '--remote-control'),
        value=('--agent', '--effort', '--log-file', '--mode', '--model', '--project', '--settings'),
        values=('--add-dir',)),
    'opencode': _rules(value=('--model', '-m', '--agent')),
}
MAX_ARGS = 64
MAX_ARG_LEN = 1024


def launch_flags(agent, args):
    """Groups such as [flag] or [flag, value, ...] from an argv (without argv[0]) to repeat on resume."""
    rules = RESUME_FLAGS[agent]
    words = [word for word in args or [] if isinstance(word, str)]
    groups, position = [], 0
    while position < len(words):
        word = words[position]
        position += 1
        if word == '--':
            break
        flag, inline, _ = word.partition('=')
        rule = rules.get(flag) if flag.startswith('-') else None
        if rule is None or (inline and rule == SWITCH):
            continue
        if inline or rule == SWITCH:
            groups.append([word])
            continue
        values = []
        while position < len(words) and not words[position].startswith('-') and (rule == VALUES or not values):
            values.append(words[position])
            position += 1
        if values:
            groups.append([word, *values])
    kept, total = [], 0
    for group in groups:
        if total + len(group) <= MAX_ARGS and all(len(word) <= MAX_ARG_LEN for word in group):
            kept.append(group)
            total += len(group)
    return kept


def flat(groups):
    return [word for group in groups for word in group]


AGENTS = {'claude', 'agy', 'opencode'}
SESSION_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{7,127}$')
# Agents that run no hook when a session resumes: `exec` reports their command before they start.
WRAPPED = {'agy'}


def enabled():
    # A launcher that restarts its own agents (a job queue) opts the session out of recovery.
    return (os.environ.get('SLEIPNIR_ENABLE_HERMOD', '0') == '1'
            and os.environ.get('SLEIPNIR_HERMOD_NO_RECOVERY') != '1')


def exits(agent, reason):
    """Whether a session end means the user left, so the terminal must not resume the agent."""
    return agent == 'claude' and reason in {'prompt_input_exit', 'logout'}


def resume_argv(agent, session, args):
    if agent not in AGENTS or not SESSION_RE.fullmatch(session or ''):
        raise ValueError('invalid agent or session')
    selectors = {'claude': '--resume', 'agy': '--conversation', 'opencode': '--session'}
    result = [agent, selectors[agent], session, *flat(launch_flags(agent, args))]
    return ['sleipnir', 'hermod', 'exec', *result] if agent in WRAPPED else result


def proc_args(pid):
    try:
        return Path(f'/proc/{pid}/cmdline').read_bytes().decode(errors='replace').strip('\0').split('\0')
    except OSError:
        return []


def agent_process(agent):
    pid = os.getppid()
    for _ in range(20):
        args = proc_args(pid)
        try:
            name = Path(f'/proc/{pid}/comm').read_text().strip()
            stat = Path(f'/proc/{pid}/stat').read_text()
            parent = int(stat[stat.rindex(')') + 2:].split()[1])
        except (OSError, ValueError, IndexError):
            break
        if name == agent or any(Path(arg).name == agent for arg in args[:3]):
            return pid, args
        if parent <= 1 or parent == pid:
            break
        pid = parent
    return None, []


def process_env(pid):
    try:
        raw = Path(f'/proc/{pid}/environ').read_bytes()
    except OSError:
        return {}
    result = {}
    for entry in raw.split(b'\0'):
        key, sep, value = entry.partition(b'=')
        if sep and key:
            result[key.decode(errors='replace')] = value.decode(errors='replace')
    return result


def parent_pid(pid):
    try:
        stat = Path(f'/proc/{pid}/stat').read_text()
        return int(stat[stat.rindex(')') + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def is_launcher(pid):
    args = proc_args(pid)
    if any(Path(arg).name == 'sleipnir' and args[i + 1:i + 3] == ['hermod', 'exec']
           for i, arg in enumerate(args[:2])):
        return True
    # A plain `agy` starts the launcher through its link, as `python3 /usr/local/bin/agy`.
    script = str(Path(__file__).resolve().parents[2] / 'bin/sleipnir')
    return any(Path(arg).name in WRAPPED and os.path.realpath(arg) == script for arg in args[:2])


def token_holder(pid):
    """The process that holds the terminal's OSC 7577 token for an agent, and the token.

    The token is read only from /proc: from the agent itself, or from the `sleipnir hermod exec`
    launcher that started it without the token. Agent sandboxes run in their own PID namespace,
    so nothing sandboxed can read either environment.
    """
    token = process_env(pid).get('OSC7577_TOKEN')
    if token:
        return pid, token
    parent = parent_pid(pid)
    if parent and parent > 1 and is_launcher(parent):
        token = process_env(parent).get('OSC7577_TOKEN')
        if token:
            return parent, token
    return None, None


def process_tty(pid):
    fallback = None
    for fd in ('0', '1', '2'):
        try:
            target = os.readlink(f'/proc/{pid}/fd/{fd}')
        except OSError:
            continue
        if target.startswith('/dev/pts/'):
            return target
        if target.startswith('/dev/tty') and fallback is None:
            fallback = target
    if fallback:
        return fallback
    return '/dev/tty' if os.path.exists('/dev/tty') else None


def osc7577_frame(pid, token, argv=None, cwd=None, clear=False, timestamp=None):
    ts = int(time.time()) if timestamp is None else int(timestamp)
    if not token or int(pid) <= 0 or ts <= 0:
        return None
    if clear:
        body = f'pid={int(pid)}:time={ts}:clear=1'
    else:
        if not argv or len(argv) > MAX_ARGS:
            return None
        b64 = lambda value: base64.b64encode(value.encode('utf-8')).decode('ascii')
        body = f"pid={int(pid)}:time={ts}:argv={','.join(b64(arg) for arg in argv)}"
        if cwd and os.path.isabs(cwd):
            body += f':cwd={b64(cwd)}'
    mac = hashlib.sha256(f'{body}:{token}'.encode('utf-8')).hexdigest()
    frame = f'\x1b]7577;{body}:mac={mac}\x07'.encode('ascii')
    return frame if len(frame) <= 8192 else None


def emit_osc7577(pid, argv=None, cwd=None, clear=False):
    if not pid:
        return False
    pid, token = token_holder(pid)
    if not token:
        return False
    tty = process_tty(pid)
    if not tty:
        return False
    frame = osc7577_frame(pid, token, argv=argv, cwd=cwd, clear=clear)
    if not frame:
        return False
    try:
        fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY)
        try:
            os.write(fd, frame)
        finally:
            os.close(fd)
        return True
    except OSError:
        return False


def read_hook(agent, raw):
    data = json.loads(raw or '{}')
    if not isinstance(data, dict):
        return None
    if data.get('agent_id') or data.get('agentId') or data.get('subagent_type') or data.get('subagentType'):
        return None
    session = (data.get('session_id') or data.get('sessionId') or
               data.get('conversation_id') or data.get('conversationId'))
    if not SESSION_RE.fullmatch(session or ''):
        return None
    return {'session_id': session, 'reason': data.get('reason'),
            'cwd': data.get('cwd') or next(iter(data.get('workspacePaths') or []), None) or os.getcwd()}


def handle_hook(agent, event, raw):
    if not enabled():
        return False
    value = read_hook(agent, raw)
    pid, args = agent_process(agent)
    if not value or not pid:
        return False
    if event == 'start':
        return emit_osc7577(pid, argv=resume_argv(agent, value['session_id'], args[1:]), cwd=value['cwd'])
    return exits(agent, value['reason']) and emit_osc7577(pid, clear=True)


def find_agent(name):
    """The first `name` on PATH that is not this script, so a link named after the agent can start it."""
    self = str(Path(__file__).resolve().parents[2] / 'bin/sleipnir')
    for directory in os.environ.get('PATH', '').split(os.pathsep):
        candidate = os.path.join(directory or '.', name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK) and os.path.realpath(candidate) != self:
            return candidate
    raise SystemExit(f'sleipnir hermod: {name} is not installed')


def supervise(path, argv, env):
    """Runs the agent as a child and exits as it did, so this launcher keeps the token for its hooks."""
    child = os.fork()
    if child == 0:
        try:
            os.execve(path, argv, env)
        finally:
            os._exit(127)
    # The terminal's keys reach the whole process group; the agent decides what they mean.
    for sig in (signal.SIGINT, signal.SIGQUIT):
        signal.signal(sig, signal.SIG_IGN)
    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, lambda number, _frame: os.kill(child, number))
    while True:
        try:
            _, status = os.waitpid(child, 0)
            break
        except ChildProcessError:
            return 1
        except InterruptedError:
            continue
    if os.WIFSIGNALED(status):
        number = os.WTERMSIG(status)
        signal.signal(number, signal.SIG_DFL)
        os.kill(os.getpid(), number)
    return os.waitstatus_to_exitcode(status)


def exec_agent(argv):
    """Starts an agent whose sandbox would hand the terminal's OSC 7577 token to the commands it runs."""
    path = find_agent(argv[0])
    env = {key: value for key, value in os.environ.items() if key != 'OSC7577_TOKEN'}
    if not enabled() or not os.environ.get('OSC7577_TOKEN'):
        os.execve(path, argv, env)
        return 127
    # This PID holds the token and is what herdr-core resumes, so report before the agent starts.
    with contextlib.suppress(Exception):
        emit_osc7577(os.getpid(), argv=['sleipnir', 'hermod', 'exec', *argv], cwd=os.getcwd())
    return supervise(path, argv, env)


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(prefix='.tmp-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)


def hook_command(agent, event):
    return f'sleipnir hermod hook {agent} {event}'


def migrate_hooks(value):
    if isinstance(value, dict):
        command = value.get('command')
        if isinstance(command, str) and command.startswith('sleipnir-hermod hook '):
            value['command'] = command.replace('sleipnir-hermod hook ', 'sleipnir hermod hook ', 1)
        for child in value.values():
            migrate_hooks(child)
    elif isinstance(value, list):
        for child in value:
            migrate_hooks(child)


def install_hooks(path, agent, events):
    config = json.loads(path.read_text()) if path.exists() else {}
    migrate_hooks(config)
    hooks = config.setdefault('hooks', {})
    if not isinstance(hooks, dict):
        raise ValueError('hooks must be an object')
    for name, entries in hooks.items():
        if not isinstance(entries, list):
            raise ValueError(f'{name} must be an array')
    for name, event in events:
        entries = hooks.setdefault(name, [])
        command = hook_command(agent, event)
        found = [(group, h) for group in entries if isinstance(group, dict)
                 for h in group.get('hooks', []) if isinstance(h, dict) and h.get('command') == command]
        for _, h in found:
            h['timeout'] = 3
        if not found:
            entries.append({'hooks': [{'type': 'command', 'command': command, 'timeout': 3}]})
    atomic_json(path, config)


def install_agy_hooks(path):
    config = json.loads(path.read_text()) if path.exists() else {}
    migrate_hooks(config)
    if not isinstance(config, dict):
        raise ValueError('hooks.json must be an object')
    command = hook_command('agy', 'start')
    # Remove the old Claude-style wrapper that broke agy's hooks.json parser.
    legacy = config.get('hooks')
    if isinstance(legacy, dict) and isinstance(legacy.get('SessionStart'), list):
        kept = []
        for group in legacy['SessionStart']:
            if isinstance(group, dict) and isinstance(group.get('hooks'), list):
                rest = [h for h in group['hooks'] if not (isinstance(h, dict) and h.get('command') == command)]
                if rest:
                    kept.append({**group, 'hooks': rest})
            else:
                kept.append(group)
        if kept:
            legacy['SessionStart'] = kept
        else:
            legacy.pop('SessionStart', None)
        if not legacy:
            config.pop('hooks', None)
    named = config.setdefault('sleipnir-hermod', {})
    if not isinstance(named, dict):
        raise ValueError('sleipnir-hermod must be an object')
    for event_name in ('SessionStart', 'PreInvocation'):
        entries = named.setdefault(event_name, [])
        if not isinstance(entries, list):
            raise ValueError(f'{event_name} must be an array')
        found = [h for h in entries if isinstance(h, dict) and h.get('command') == command]
        for h in found:
            h['type'] = 'command'
            h['timeout'] = 3
        if not found:
            entries.append({'type': 'command', 'command': command, 'timeout': 3})
    atomic_json(path, config)


def remove_hooks(path, agent):
    """Drop this script's hooks for an agent that now reports OSC 7577 itself."""
    if not path.exists():
        return
    config = json.loads(path.read_text())
    migrate_hooks(config)
    hooks = config.get('hooks') if isinstance(config, dict) else None
    if not isinstance(hooks, dict):
        return
    prefix = f'sleipnir hermod hook {agent} '
    changed = False
    for name, entries in list(hooks.items()):
        if not isinstance(entries, list):
            continue
        kept = []
        for group in entries:
            inner = group.get('hooks') if isinstance(group, dict) else None
            if not isinstance(inner, list):
                kept.append(group)
                continue
            rest = [h for h in inner if not (isinstance(h, dict) and str(h.get('command', '')).startswith(prefix))]
            changed |= len(rest) != len(inner)
            if rest:
                kept.append({**group, 'hooks': rest})
        if kept:
            hooks[name] = kept
        else:
            del hooks[name]
    if changed:
        atomic_json(path, config)


def opencode_plugin_source():
    # OpenCode 2 runs a plugin's server part in one background service outside every terminal, so
    # only the TUI part runs in the process that holds the terminal's token and TTY.
    return '''// Written by `sleipnir hermod install`.
import { spawn } from "node:child_process"

const POLL_MS = 1000

function shownSession(api) {
  const route = api.ui.router.current()
  if (!route || route.type !== "session" || !route.sessionID) return ""
  // A subagent's view resumes through its root conversation.
  try { return api.data.session.root(route.sessionID) || route.sessionID } catch { return route.sessionID }
}

function report(sessionID, cwd) {
  return new Promise((resolve) => {
    try {
      const child = spawn("sleipnir", ["hermod", "hook", "opencode", "start"], { stdio: ["pipe", "ignore", "ignore"] })
      child.once("error", () => resolve(false))
      child.once("exit", (code) => resolve(code === 0))
      child.stdin.on("error", () => {})
      child.stdin.end(JSON.stringify({ session_id: sessionID, cwd }))
    } catch {
      resolve(false)
    }
  })
}

function setup(api) {
  let reported = ""
  let busy = false
  const sync = async () => {
    if (busy) return
    let sessionID = ""
    try { sessionID = shownSession(api) } catch { return }
    if (!sessionID) return
    // The session's own directory replaces the launch directory once the TUI has loaded it.
    let cwd = process.cwd()
    try { cwd = api.data.session.get(sessionID)?.location?.directory || cwd } catch {}
    const key = `${sessionID}\\0${cwd}`
    if (key === reported) return
    busy = true
    try {
      if (await report(sessionID, cwd)) reported = key
    } finally {
      busy = false
    }
  }
  const timer = setInterval(() => void sync(), POLL_MS)
  timer.unref?.()
  void sync()
  return () => clearInterval(timer)
}

export default { id: "sleipnir-hermod", setup }
'''


def install():
    home = Path.home()
    errors = []
    try:
        install_hooks(home / '.claude/settings.json', 'claude', [('SessionStart', 'start'), ('SessionEnd', 'end')])
    except (OSError, ValueError, TypeError) as error:
        errors.append(f'claude: {error}')
    # Codex 0.176 and later report OSC 7577 themselves, so the old hooks would report twice.
    try:
        remove_hooks(Path(os.environ.get('CODEX_HOME', str(home / '.codex'))) / 'hooks.json', 'codex')
    except (OSError, ValueError, TypeError) as error:
        errors.append(f'codex: {error}')
    # Copilot reports OSC 7577 itself; the old hook failed inside its sandbox.
    with contextlib.suppress(FileNotFoundError):
        (home / '.copilot/hooks/sleipnir-hermod.json').unlink()
    if shutil.which('agy'):
        try:
            install_agy_hooks(home / '.gemini/config/hooks.json')
        except (OSError, ValueError, TypeError) as error:
            errors.append(f'agy: {error}')
    if shutil.which('opencode'):
        plugins = home / '.config/opencode/plugins'
        # A top-level plugin file runs in OpenCode's background service, which holds no terminal.
        with contextlib.suppress(FileNotFoundError):
            (plugins / 'sleipnir-hermod.js').unlink()
        plugin = plugins / 'sleipnir-hermod/tui.js'
        plugin.parent.mkdir(parents=True, exist_ok=True)
        plugin.write_text(opencode_plugin_source())
    if errors:
        raise RuntimeError('; '.join(errors))


def main(argv=None):
    # /usr/local/bin/agy links here, so `agy` always starts through the launcher.
    name = Path(sys.argv[0]).name
    if name in WRAPPED:
        return exec_agent([name, *sys.argv[1:]])
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('install')
    hook = sub.add_parser('hook')
    hook.add_argument('agent', choices=sorted(AGENTS))
    hook.add_argument('event', choices=('start', 'end'))
    run = sub.add_parser('exec')
    run.add_argument('agent', choices=sorted(WRAPPED))
    run.add_argument('args', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    if args.command == 'hook':
        with contextlib.suppress(Exception):
            handle_hook(args.agent, args.event, sys.stdin.read(1024 * 1024))
        return 0
    if args.command == 'exec':
        return exec_agent([args.agent, *args.args])
    install()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print(f'hermod: {error}', file=sys.stderr)
        sys.exit(1)
