import base64
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'rootfs/usr/local/lib/sleipnir/hermod.py'
CLI = SCRIPT.parents[2] / 'bin/sleipnir'
loader = importlib.machinery.SourceFileLoader('hermod', str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
h = importlib.util.module_from_spec(spec)
loader.exec_module(h)


class HermodTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.cwd = self.path / 'project'
        self.cwd.mkdir()
        self.tty = self.path / 'pts0'
        self.tty.write_bytes(b'')
        self.written = b''
        self.event = dict(session_id='session-123', cwd=str(self.cwd))

    def hook(self, agent, event, value, argv, env=None, procs=None):
        # The hook's own environment never supplies the token; only the agent's /proc entries do.
        environ = {'SLEIPNIR_ENABLE_HERMOD': '1', 'OSC7577_TOKEN': 'tok-hook', **(env or {})}
        procs = {4242: ({'OSC7577_TOKEN': 'tok-abc'}, argv, 4241), **(procs or {})}
        with patch.dict(os.environ, environ), \
                patch.object(h, 'agent_process', return_value=(4242, argv)), \
                patch.object(h, 'process_env', side_effect=lambda pid: procs.get(pid, ({}, [], 1))[0]), \
                patch.object(h, 'proc_args', side_effect=lambda pid: procs.get(pid, ({}, [], 1))[1]), \
                patch.object(h, 'parent_pid', side_effect=lambda pid: procs.get(pid, ({}, [], 1))[2]), \
                patch.object(h, 'process_tty', return_value=str(self.tty)):
            return h.handle_hook(agent, event, json.dumps(value))

    def frames(self):
        # A real TTY is a stream; the stand-in file is rewritten from the start on every open.
        self.written += self.tty.read_bytes()
        self.tty.write_bytes(b'')
        return [frame for frame in self.written.split(b'\x07') if frame]

    def signed_with(self, frame, token):
        body, mac = frame[len(b'\x1b]7577;'):].rsplit(b':mac=', 1)
        return hashlib.sha256(body + b':' + token.encode()).hexdigest().encode() == mac

    def argv(self, frame):
        field = next(part for part in frame.split(b':') if part.startswith(b'argv='))
        return [base64.b64decode(word).decode() for word in field[5:].split(b',')]

    def test_upgrade_migrates_legacy_commands_preserving_other_hooks(self):
        claude = self.path / '.claude/settings.json'
        claude.parent.mkdir()
        claude.write_text(json.dumps({'hooks': {'SessionStart': [{'hooks': [
            {'type': 'command', 'command': 'echo user-hook'},
            {'type': 'command', 'command': 'sleipnir-hermod hook claude start'}]}]}}))
        agy = self.path / '.gemini/config/hooks.json'
        agy.parent.mkdir(parents=True)
        agy.write_text(json.dumps({'sleipnir-hermod': {'SessionStart': [
            {'type': 'command', 'command': 'sleipnir-hermod hook agy start'}]}}))
        h.install_hooks(claude, 'claude', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        h.install_agy_hooks(agy)
        first = (claude.read_text(), agy.read_text())
        self.assertNotIn('sleipnir-hermod hook', first[0] + first[1])
        self.assertIn('echo user-hook', first[0])
        h.install_hooks(claude, 'claude', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        h.install_agy_hooks(agy)
        self.assertEqual(first, (claude.read_text(), agy.read_text()))

    def test_install_preserves_hook_order(self):
        path = self.path / 'hooks.json'
        path.write_text(json.dumps({'hooks': {'SessionStart': [
            {'matcher': 'startup', 'hooks': [{'type': 'command', 'command': 'user-first'}]},
            {'hooks': [{'command': 'user-second'}]}]}}))
        h.install_hooks(path, 'claude', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        first = path.read_text()
        h.install_hooks(path, 'claude', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        self.assertEqual(path.read_text(), first)
        hooks = json.loads(first)['hooks']
        self.assertEqual(hooks['SessionStart'][0]['hooks'][0]['command'], 'user-first')
        self.assertEqual(hooks['SessionStart'][1]['hooks'][0]['command'], 'user-second')
        self.assertNotIn('matcher', hooks['SessionStart'][-1])
        self.assertEqual(h.hook_command('claude', 'start'), 'sleipnir hermod hook claude start')
        result = subprocess.run(['python3', str(SCRIPT), 'hook', 'claude', 'start'],
                                input=b'invalid json', env=dict(os.environ, SLEIPNIR_ENABLE_HERMOD='1'),
                                capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))

    def test_install_sets_three_second_hook_timeouts(self):
        path = self.path / 'hooks.json'
        path.write_text(json.dumps({'hooks': {'SessionEnd': [{'hooks': [
            {'type': 'command', 'command': 'sleipnir hermod hook claude end', 'timeout': 10}]}]}}))
        h.install_hooks(path, 'claude', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        hooks = json.loads(path.read_text())['hooks']
        self.assertEqual(len(hooks['SessionEnd']), 1)
        self.assertEqual([hook['timeout'] for name in ('SessionStart', 'SessionEnd')
                          for group in hooks[name] for hook in group['hooks']], [3, 3])

    def test_launch_flags_keep_resume_flags_only(self):
        args = ['--model', 'opus', '--add-dir', 'a', 'b', '-p', 'prompt', '--resume', 'old', '--verbose',
                '--verbose=yes', '--settings=s.json', '--', '--model', 'later']
        self.assertEqual(h.launch_flags('claude', args),
                         [['--model', 'opus'], ['--add-dir', 'a', 'b'], ['--verbose'], ['--settings=s.json']])
        self.assertEqual(h.launch_flags('claude', ['--model']), [])

    def test_install_removes_old_codex_hooks(self):
        # Codex reports OSC 7577 itself from 0.176, so Hermod's hooks would report twice.
        codex_home = self.path / '.codex'
        codex_home.mkdir()
        (codex_home / 'hooks.json').write_text(json.dumps({'hooks': {
            'SessionStart': [
                {'hooks': [{'type': 'command', 'command': 'user-start'}]},
                {'matcher': 'startup|resume|clear|compact|new',
                 'hooks': [{'type': 'command', 'command': 'sleipnir-hermod hook codex start', 'timeout': 3}]}],
            'SessionEnd': [{'hooks': [{'type': 'command', 'command': 'sleipnir hermod hook codex end'}]}]}}))
        with patch.object(h.Path, 'home', return_value=self.path), \
                patch.object(h.shutil, 'which', return_value=None), \
                patch.dict(os.environ, {'CODEX_HOME': str(codex_home)}):
            h.install()
        hooks = json.loads((codex_home / 'hooks.json').read_text())['hooks']
        self.assertEqual(hooks, {'SessionStart': [{'hooks': [{'type': 'command', 'command': 'user-start'}]}]})
        self.assertNotIn('codex', h.AGENTS)

    def test_install_leaves_copilot_to_its_own_resume_report(self):
        # Copilot reports OSC 7577 itself; a Hermod hook fails inside its sandbox.
        legacy = self.path / '.copilot/hooks/sleipnir-hermod.json'
        legacy.parent.mkdir(parents=True)
        legacy.write_text('{"version": 1, "hooks": {}}')
        other = legacy.parent / 'moshi-hooks.json'
        other.write_text('{}')

        def which(name):
            return '/usr/bin/copilot' if name == 'copilot' else None

        with patch.object(h.Path, 'home', return_value=self.path), \
                patch.object(h.shutil, 'which', side_effect=which), \
                patch.dict(os.environ, {'CODEX_HOME': str(self.path / '.codex')}):
            h.install()
            h.install()

        self.assertFalse(legacy.exists())
        self.assertTrue(other.exists())
        self.assertNotIn('copilot', h.AGENTS)

    def test_install_writes_opencode_tui_plugin_and_removes_server_plugin(self):
        plugins = self.path / '.config/opencode/plugins'
        plugins.mkdir(parents=True)
        legacy = plugins / 'sleipnir-hermod.js'
        legacy.write_text('old server plugin')

        def which(name):
            return '/usr/bin/opencode' if name == 'opencode' else None

        with patch.object(h.Path, 'home', return_value=self.path), \
                patch.object(h.shutil, 'which', side_effect=which), \
                patch.dict(os.environ, {'CODEX_HOME': str(self.path / '.codex')}):
            h.install()
            h.install()

        # A top-level file would run in OpenCode's background service, which holds no terminal.
        self.assertFalse(legacy.exists())
        self.assertEqual(sorted(p.name for p in (plugins / 'sleipnir-hermod').iterdir()), ['tui.js'])
        self.assertEqual((plugins / 'sleipnir-hermod/tui.js').read_text(), h.opencode_plugin_source())

    def test_install_writes_flat_named_agy_hook_and_cleans_legacy(self):
        hooks_path = self.path / '.gemini/config/hooks.json'
        hooks_path.parent.mkdir(parents=True)
        hooks_path.write_text(json.dumps({
            'moshi-hook': {'Stop': [{'type': 'command', 'command': 'moshi-hook'}]},
            'hooks': {'SessionStart': [{'hooks': [
                {'type': 'command', 'command': 'sleipnir-hermod hook agy start', 'timeout': 3}]}]},
        }))

        def which(name):
            return '/usr/bin/agy' if name == 'agy' else None

        with patch.object(h.Path, 'home', return_value=self.path), \
                patch.object(h.shutil, 'which', side_effect=which), \
                patch.dict(os.environ, {'CODEX_HOME': str(self.path / '.codex')}):
            h.install()
            first = hooks_path.read_text()
            h.install()

        self.assertEqual(hooks_path.read_text(), first)
        data = json.loads(first)
        self.assertNotIn('hooks', data)
        self.assertIn('moshi-hook', data)
        self.assertEqual(data['sleipnir-hermod'], {
            'SessionStart': [
                {'type': 'command', 'command': 'sleipnir hermod hook agy start', 'timeout': 3},
            ],
            'PreInvocation': [
                {'type': 'command', 'command': 'sleipnir hermod hook agy start', 'timeout': 3},
            ],
        })

    def test_osc7577_frame_matches_herdr_core_vectors(self):
        token = 'dummy-token-replace-me'
        frame = h.osc7577_frame(74877, token, argv=['lazygit'], cwd='/home/user/src/project',
                                timestamp=1795543200)
        self.assertEqual(
            frame,
            b'\x1b]7577;pid=74877:time=1795543200:argv=bGF6eWdpdA==:'
            b'cwd=L2hvbWUvdXNlci9zcmMvcHJvamVjdA==:'
            b'mac=35cb909805c380336efd3689a125acc774a9dec8422a1d21492ebec06ca758e1\x07',
        )
        clear = h.osc7577_frame(74877, token, clear=True, timestamp=1795543200)
        self.assertEqual(
            clear,
            b'\x1b]7577;pid=74877:time=1795543200:clear=1:'
            b'mac=c30603369f98fef581a4098be889175b0c74f0641e49f8b25f4326cb38f97c93\x07',
        )

    @unittest.skipUnless(shutil.which('node'), 'node is not installed')
    def test_opencode_tui_plugin_reports_each_root_session_it_shows(self):
        plugin = self.path / 'tui.mjs'
        plugin.write_text(h.opencode_plugin_source())
        log = self.path / 'hooks.log'
        bin_dir = self.path / 'bin'
        bin_dir.mkdir()
        fake = bin_dir / 'sleipnir'
        fake.write_text(f'#!/bin/sh\nprintf "%s|" "$*" >> {log}\ncat >> {log}\necho >> {log}\n')
        fake.chmod(0o755)
        harness = self.path / 'harness.mjs'
        harness.write_text('''
const plugin = (await import(process.argv[2])).default
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
let route = { type: "session", sessionID: "ses_child123" }
let loaded = false
const api = {
  ui: { router: { current: () => route } },
  data: { session: {
    root: (id) => (id === "ses_child123" ? "ses_root1234" : id),
    get: (id) => (loaded ? { location: { directory: "/work/" + id } } : undefined),
  } },
}
const dispose = plugin.setup(api)
await sleep(300)
loaded = true
await sleep(1300)
route = { type: "home" }
await sleep(1100)
route = { type: "session", sessionID: "ses_other123" }
await sleep(1300)
dispose()
console.log(plugin.id)
''')
        env = {**os.environ, 'PATH': f'{bin_dir}{os.pathsep}{os.environ["PATH"]}'}
        result = subprocess.run(['node', str(harness), plugin.as_uri()], cwd=self.cwd, env=env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'sleipnir-hermod')
        # The subagent's root, again once its directory loads, then each new session; home reports nothing.
        lines = [line.split('|', 1) for line in log.read_text().splitlines()]
        self.assertEqual([args for args, _ in lines], ['hermod hook opencode start'] * 3)
        self.assertEqual([json.loads(body) for _, body in lines], [
            {'session_id': 'ses_root1234', 'cwd': str(self.cwd)},
            {'session_id': 'ses_root1234', 'cwd': '/work/ses_root1234'},
            {'session_id': 'ses_other123', 'cwd': '/work/ses_other123'},
        ])

    def test_resume_argv(self):
        argv = h.resume_argv('claude', 'session-123', ['--model', 'opus', '--resume', 'other', 'prompt'])
        self.assertEqual(argv, ['claude', '--resume', 'session-123', '--model', 'opus'])
        self.assertEqual(h.resume_argv('agy', 'session-123', ['--mode', 'auto', 'prompt']),
                         ['sleipnir', 'hermod', 'exec', 'agy', '--conversation', 'session-123', '--mode', 'auto'])
        with self.assertRaises(ValueError):
            h.resume_argv('claude', "';rm -rf", [])

    def test_start_hook_reports_resume_command(self):
        self.assertTrue(self.hook('claude', 'start', self.event, ['claude', '--model', 'haiku', 'prompt']))
        frame, = self.frames()
        self.assertTrue(frame.startswith(b'\x1b]7577;pid=4242:'))
        self.assertTrue(self.signed_with(frame, 'tok-abc'))
        self.assertEqual(self.argv(frame), ['claude', '--resume', 'session-123', '--model', 'haiku'])

    def test_hook_reports_for_the_launcher_that_holds_the_token(self):
        # agy runs without the token; its `sleipnir hermod exec` parent keeps it and is what herdr-core resumes.
        procs = {4242: ({}, ['agy'], 4241),
                 4241: ({'OSC7577_TOKEN': 'tok-launcher'}, ['python3', '/usr/local/bin/sleipnir', 'hermod', 'exec', 'agy'], 4240)}
        self.assertTrue(self.hook('agy', 'start', self.event, ['agy', '--mode', 'auto'], procs=procs))
        frame, = self.frames()
        self.assertTrue(frame.startswith(b'\x1b]7577;pid=4241:'))
        self.assertTrue(self.signed_with(frame, 'tok-launcher'))
        self.assertEqual(self.argv(frame), ['sleipnir', 'hermod', 'exec', 'agy', '--conversation', 'session-123', '--mode', 'auto'])

    def test_hook_reports_for_a_launcher_started_through_the_agy_link(self):
        # A plain `agy` runs the launcher as `python3 /usr/local/bin/agy`, with no `sleipnir hermod exec`.
        link = self.path / 'agy'
        link.symlink_to(CLI)
        procs = {4242: ({}, ['agy'], 4241),
                 4241: ({'OSC7577_TOKEN': 'tok-launcher'}, ['python3', str(link), '--mode', 'auto'], 4240)}
        self.assertTrue(self.hook('agy', 'start', self.event, ['agy', '--mode', 'auto'], procs=procs))
        frame, = self.frames()
        self.assertTrue(frame.startswith(b'\x1b]7577;pid=4241:'))
        self.assertTrue(self.signed_with(frame, 'tok-launcher'))
        # Another program named agy that is not this launcher is not trusted with the token.
        (self.path / 'other').mkdir()
        (self.path / 'other/agy').write_text('')
        procs[4241] = ({'OSC7577_TOKEN': 'tok-other'}, ['python3', str(self.path / 'other/agy')], 4240)
        self.assertFalse(self.hook('agy', 'start', self.event, ['agy'], procs=procs))

    def test_hook_reports_nothing_without_token_or_when_disabled(self):
        # The hook's own token is ignored, and a parent that is not a Hermod launcher is not trusted.
        procs = {4242: ({}, ['claude'], 4241), 4241: ({'OSC7577_TOKEN': 'tok-shell'}, ['zsh'], 1)}
        self.assertFalse(self.hook('claude', 'start', self.event, ['claude'], procs=procs))
        self.assertFalse(self.hook('claude', 'start', self.event, ['claude'], {'SLEIPNIR_ENABLE_HERMOD': '0'}))
        self.assertFalse(self.hook('claude', 'start', self.event, ['claude'], {'SLEIPNIR_HERMOD_NO_RECOVERY': '1'}))
        self.assertEqual(self.frames(), [])

    def test_subagent_and_invalid_input_report_nothing(self):
        self.assertFalse(self.hook('claude', 'start', dict(self.event, agent_id='child'), ['claude']))
        self.assertFalse(self.hook('claude', 'start', dict(self.event, session_id="';rm -rf"), ['claude']))
        self.assertEqual(self.frames(), [])
        result = subprocess.run(['python3', str(SCRIPT), 'hook', 'claude', 'start'],
                                input=b'invalid json', env=dict(os.environ, SLEIPNIR_ENABLE_HERMOD='1'),
                                capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))

    def test_end_hook_clears_only_on_exit(self):
        self.hook('claude', 'end', dict(self.event, reason='other'), ['claude'])
        self.assertEqual(self.frames(), [])
        for reason in ('prompt_input_exit', 'logout'):
            self.hook('claude', 'end', dict(self.event, reason=reason), ['claude'])
            frames = self.frames()
        self.assertEqual(len(frames), 2)
        self.assertTrue(all(b':clear=1:' in frame for frame in frames))

    def test_exec_reports_resume_command_before_the_agent_starts(self):
        # agy runs no hook when a conversation resumes, so a resumed agy lost before
        # its first prompt must already be recoverable.
        argv = ['agy', '--conversation', 'session-123', '--mode', 'auto']
        with patch.dict(os.environ, {'SLEIPNIR_ENABLE_HERMOD': '1', 'OSC7577_TOKEN': 'tok-abc'}), \
                patch.object(h, 'process_env', return_value={'OSC7577_TOKEN': 'tok-abc'}), \
                patch.object(h, 'process_tty', return_value=str(self.tty)), \
                patch.object(h, 'find_agent', return_value='/opt/agy'), \
                patch.object(h, 'supervise', return_value=0) as supervise:
            self.assertEqual(h.exec_agent(argv), 0)
        frame, = self.frames()
        self.assertTrue(frame.startswith(f'\x1b]7577;pid={os.getpid()}:'.encode()))
        self.assertEqual(self.argv(frame), ['sleipnir', 'hermod', 'exec', *argv])
        path, child_argv, env = supervise.call_args.args
        self.assertEqual((path, child_argv), ('/opt/agy', argv))
        self.assertNotIn('OSC7577_TOKEN', env)

    def test_exec_starts_the_agent_without_the_token_when_disabled(self):
        argv = ['agy', '--conversation', 'session-123']
        with patch.dict(os.environ, {'SLEIPNIR_ENABLE_HERMOD': '0', 'OSC7577_TOKEN': 'tok-abc'}), \
                patch.object(h, 'process_tty', return_value=str(self.tty)), \
                patch.object(h, 'find_agent', return_value='/opt/agy'), \
                patch.object(h.os, 'execve') as execve:
            h.exec_agent(argv)
        self.assertEqual(self.frames(), [])
        path, child_argv, env = execve.call_args.args
        self.assertEqual((path, child_argv), ('/opt/agy', argv))
        self.assertNotIn('OSC7577_TOKEN', env)

    def test_exec_keeps_the_token_from_the_agent_and_its_exit_status(self):
        agent = self.path / 'agy'
        agent.write_text('#!/bin/sh\necho "token=${OSC7577_TOKEN:-unset} parent=$PPID"\nexit 3\n')
        agent.chmod(0o755)
        process = subprocess.Popen([sys.executable, str(SCRIPT), 'exec', 'agy'], stdout=subprocess.PIPE, text=True,
                                   env=dict(os.environ, SLEIPNIR_ENABLE_HERMOD='1', OSC7577_TOKEN='tok-abc',
                                            PATH=f'{self.path}:{os.environ["PATH"]}'))
        out, _ = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 3)
        # The launcher stays as the agent's parent, so the token stays in its /proc environ for hooks.
        self.assertEqual(out.split(), ['token=unset', f'parent={process.pid}'])

    def test_agy_link_starts_the_real_agy_further_along_path(self):
        links, real = self.path / 'links', self.path / 'real'
        links.mkdir()
        real.mkdir()
        (links / 'agy').symlink_to(CLI)
        (real / 'agy').write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@"\n')
        (real / 'agy').chmod(0o755)
        result = subprocess.run([str(links / 'agy'), '--mode', 'auto'], capture_output=True, text=True,
                                env=dict(os.environ, SLEIPNIR_ENABLE_HERMOD='0', PATH=f'{links}:{real}:{os.environ["PATH"]}'))
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout.split(), [str(real / 'agy'), '--mode', 'auto'])

    def test_exec_command_line_keeps_agent_flags(self):
        agent = self.path / 'agy'
        agent.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@"\n')
        agent.chmod(0o755)
        result = subprocess.run([sys.executable, str(SCRIPT), 'exec', 'agy', '--conversation', 'session-123', '--mode', 'auto'],
                                env=dict(os.environ, SLEIPNIR_ENABLE_HERMOD='0', PATH=str(self.path)),
                                capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertEqual(result.stdout.split(), [str(agent), '--conversation', 'session-123', '--mode', 'auto'])

if __name__ == '__main__':
    unittest.main()
