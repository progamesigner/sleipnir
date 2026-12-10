import base64
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'rootfs/usr/local/bin/sleipnir-hermod'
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

    def hook(self, agent, event, value, argv, env=None):
        environ = {'SLEIPNIR_ENABLE_HERMOD': '1', 'OSC7577_TOKEN': 'tok-abc', **(env or {})}
        with patch.dict(os.environ, environ), \
                patch.object(h, 'agent_process', return_value=(4242, argv)), \
                patch.object(h, 'process_tty', return_value=str(self.tty)):
            return h.handle_hook(agent, event, json.dumps(value))

    def frames(self):
        # A real TTY is a stream; the stand-in file is rewritten from the start on every open.
        self.written += self.tty.read_bytes()
        self.tty.write_bytes(b'')
        return [frame for frame in self.written.split(b'\x07') if frame]

    def argv(self, frame):
        field = next(part for part in frame.split(b':') if part.startswith(b'argv='))
        return [base64.b64decode(word).decode() for word in field[5:].split(b',')]

    def test_install_preserves_hook_order(self):
        path = self.path / 'hooks.json'
        path.write_text(json.dumps({'hooks': {'SessionStart': [
            {'matcher': 'startup', 'hooks': [{'type': 'command', 'command': 'user-first'}]},
            {'hooks': [{'command': 'user-second'}]}]}}))
        h.install_hooks(path, 'codex', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        first = path.read_text()
        h.install_hooks(path, 'codex', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        self.assertEqual(path.read_text(), first)
        hooks = json.loads(first)['hooks']
        self.assertEqual(hooks['SessionStart'][0]['hooks'][0]['command'], 'user-first')
        self.assertEqual(hooks['SessionStart'][1]['hooks'][0]['command'], 'user-second')
        self.assertNotIn('matcher', hooks['SessionStart'][-1])
        self.assertEqual(h.hook_command('claude', 'start'), 'sleipnir-hermod hook claude start')
        result = subprocess.run(['python3', str(SCRIPT), 'hook', 'claude', 'start'],
                                input=b'invalid json', env=dict(os.environ, SLEIPNIR_ENABLE_HERMOD='1'),
                                capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))

    def test_install_sets_three_second_hook_timeouts(self):
        path = self.path / 'hooks.json'
        path.write_text(json.dumps({'hooks': {'SessionEnd': [{'hooks': [
            {'type': 'command', 'command': 'sleipnir-hermod hook codex end', 'timeout': 10}]}]}}))
        h.install_hooks(path, 'codex', [('SessionStart', 'start'), ('SessionEnd', 'end')])
        hooks = json.loads(path.read_text())['hooks']
        self.assertEqual(len(hooks['SessionEnd']), 1)
        self.assertEqual([hook['timeout'] for name in ('SessionStart', 'SessionEnd')
                          for group in hooks[name] for hook in group['hooks']], [3, 3])

    def test_launch_flags_keep_resume_flags_only(self):
        args = ['--model', 'opus', '--add-dir', 'a', 'b', '-p', 'prompt', '--resume', 'old', '--verbose',
                '--verbose=yes', '--settings=s.json', '--', '--model', 'later']
        self.assertEqual(h.launch_flags('claude', args),
                         [['--model', 'opus'], ['--add-dir', 'a', 'b'], ['--verbose'], ['--settings=s.json']])
        self.assertEqual(h.launch_flags('codex', ['-m', 'gpt', 'resume', 'id', '--no-daemon']),
                         [['-m', 'gpt'], ['--no-daemon']])
        self.assertEqual(h.launch_flags('claude', ['--model']), [])

    def test_codex_session_start_hook_matches_resume(self):
        path = self.path / 'codex-hooks.json'
        path.write_text(json.dumps({'hooks': {'SessionStart': [{'hooks': [
            {'type': 'command', 'command': 'sleipnir-hermod hook codex start', 'timeout': 3}]}]}}))
        h.install_hooks(path, 'codex', [('SessionStart', 'start', 'startup|resume|clear|compact|new'), ('SessionEnd', 'end')])
        hooks = json.loads(path.read_text())['hooks']
        self.assertEqual(len(hooks['SessionStart']), 1)
        self.assertEqual(hooks['SessionStart'][0]['matcher'], 'startup|resume|clear|compact|new')
        self.assertNotIn('matcher', hooks['SessionEnd'][0])

    def test_install_codex_matcher_includes_new(self):
        codex_home = self.path / '.codex'
        with patch.object(h.Path, 'home', return_value=self.path), \
                patch.object(h.shutil, 'which', return_value=None), \
                patch.object(h, 'codex_supports_end', return_value=True), \
                patch.dict(os.environ, {'CODEX_HOME': str(codex_home)}):
            h.install()
        hooks = json.loads((codex_home / 'hooks.json').read_text())['hooks']
        self.assertEqual(hooks['SessionStart'][0]['matcher'], 'startup|resume|clear|compact|new')
        self.assertEqual(hooks['SessionEnd'][0]['hooks'][0]['command'], 'sleipnir-hermod hook codex end')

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
                patch.object(h, 'codex_supports_end', return_value=False), \
                patch.dict(os.environ, {'CODEX_HOME': str(self.path / '.codex')}):
            h.install()
            h.install()

        self.assertFalse(legacy.exists())
        self.assertTrue(other.exists())
        self.assertNotIn('copilot', h.AGENTS)

    def test_install_writes_v2_opencode_plugin(self):
        def which(name):
            return '/usr/bin/opencode' if name == 'opencode' else None

        with patch.object(h.Path, 'home', return_value=self.path), \
                patch.object(h.shutil, 'which', side_effect=which), \
                patch.object(h, 'codex_supports_end', return_value=False), \
                patch.dict(os.environ, {'CODEX_HOME': str(self.path / '.codex')}):
            h.install()

        plugin = (self.path / '.config/opencode/plugins/sleipnir-hermod.js').read_text()
        self.assertIn('import { Plugin } from "@opencode/plugin"', plugin)
        self.assertIn('export default Plugin.define({', plugin)
        self.assertIn('id: "sleipnir-hermod"', plugin)
        self.assertIn('ctx.event.subscribe({', plugin)
        self.assertIn('types: ["session.created", "session.updated"]', plugin)
        self.assertIn('event.data?.sessionID', plugin)
        self.assertIn('event.location?.directory', plugin)
        self.assertIn('lastKey', plugin)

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
                patch.object(h, 'codex_supports_end', return_value=False), \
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
                {'type': 'command', 'command': 'sleipnir-hermod hook agy start', 'timeout': 3},
            ],
            'PreInvocation': [
                {'type': 'command', 'command': 'sleipnir-hermod hook agy start', 'timeout': 3},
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

    def test_opencode_plugin_reports_resumed_session_argv(self):
        plugin = h.opencode_plugin_source()
        self.assertIn('process.argv', plugin)
        self.assertIn('--session', plugin)

    def test_resume_argv(self):
        argv = h.resume_argv('codex', 'session-123', ['-m', 'model', '--resume', 'other', 'prompt'])
        self.assertEqual(argv, ['codex', 'resume', 'session-123', '-m', 'model', '--no-daemon'])
        self.assertEqual(h.resume_argv('agy', 'session-123', ['--mode', 'auto', 'prompt']),
                         ['sleipnir-hermod', 'exec', 'agy', '--conversation', 'session-123', '--mode', 'auto'])
        with self.assertRaises(ValueError):
            h.resume_argv('claude', "';rm -rf", [])

    def test_start_hook_reports_resume_command(self):
        self.assertTrue(self.hook('claude', 'start', self.event, ['claude', '--model', 'haiku', 'prompt']))
        frame, = self.frames()
        self.assertTrue(frame.startswith(b'\x1b]7577;pid=4242:'))
        self.assertEqual(self.argv(frame), ['claude', '--resume', 'session-123', '--model', 'haiku'])

    def test_hook_reports_nothing_without_token_or_when_disabled(self):
        env = {key: value for key, value in os.environ.items() if key != 'OSC7577_TOKEN'}
        with patch.dict(os.environ, env, clear=True), \
                patch.object(h, 'agent_process', return_value=(4242, ['claude'])), \
                patch.object(h, 'process_env', return_value={}):
            os.environ['SLEIPNIR_ENABLE_HERMOD'] = '1'
            self.assertFalse(h.handle_hook('claude', 'start', json.dumps(self.event)))
        self.assertFalse(self.hook('claude', 'start', self.event, ['claude'], {'SLEIPNIR_ENABLE_HERMOD': '0'}))
        self.assertFalse(self.hook('claude', 'start', self.event, ['claude'], {'SLEIPNIR_HERMOD_NO_RECOVERY': '1'}))
        self.assertEqual(self.frames(), [])

    def test_subagent_and_invalid_input_report_nothing(self):
        self.assertFalse(self.hook('claude', 'start', dict(self.event, agent_id='child'), ['claude']))
        self.assertFalse(self.hook('codex', 'start', self.event, ['codex'], {'CODEX_THREAD_ID': 'parent-session'}))
        self.assertFalse(self.hook('claude', 'start', dict(self.event, session_id="';rm -rf"), ['claude']))
        self.assertEqual(self.frames(), [])
        result = subprocess.run(['python3', str(SCRIPT), 'hook', 'claude', 'start'],
                                input=b'invalid json', env=dict(os.environ, SLEIPNIR_ENABLE_HERMOD='1'),
                                capture_output=True)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b'', b''))

    def test_end_hook_clears_only_on_exit(self):
        self.hook('codex', 'end', dict(self.event, reason='clear'), ['codex'])
        self.hook('claude', 'end', dict(self.event, reason='other'), ['claude'])
        self.assertEqual(self.frames(), [])
        for agent, reason in (('codex', 'other'), ('claude', 'prompt_input_exit')):
            self.hook(agent, 'end', dict(self.event, reason=reason), [agent])
            frames = self.frames()
        self.assertEqual(len(frames), 2)
        self.assertTrue(all(b':clear=1:' in frame for frame in frames))

    def test_exec_reports_resume_command_before_the_agent_starts(self):
        # agy runs no hook when a conversation resumes, so a resumed agy lost before
        # its first prompt must already be recoverable.
        argv = ['agy', '--conversation', 'session-123', '--mode', 'auto']
        with patch.dict(os.environ, {'SLEIPNIR_ENABLE_HERMOD': '1', 'OSC7577_TOKEN': 'tok-abc'}), \
                patch.object(h, 'process_tty', return_value=str(self.tty)), \
                patch.object(h.os, 'execvp') as execvp:
            h.exec_agent(argv)
        frame, = self.frames()
        self.assertTrue(frame.startswith(f'\x1b]7577;pid={os.getpid()}:'.encode()))
        self.assertEqual(self.argv(frame), ['sleipnir-hermod', 'exec', *argv])
        execvp.assert_called_once_with('agy', argv)

    def test_exec_starts_the_agent_without_reporting_when_disabled(self):
        argv = ['agy', '--conversation', 'session-123']
        with patch.dict(os.environ, {'SLEIPNIR_ENABLE_HERMOD': '0', 'OSC7577_TOKEN': 'tok-abc'}), \
                patch.object(h, 'process_tty', return_value=str(self.tty)), \
                patch.object(h.os, 'execvp') as execvp:
            h.exec_agent(argv)
        self.assertEqual(self.frames(), [])
        execvp.assert_called_once_with('agy', argv)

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
