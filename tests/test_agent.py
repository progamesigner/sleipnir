import base64
import contextlib
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

MODULES = Path(__file__).resolve().parents[1] / 'rootfs/usr/local/lib/sleipnir'
spec = importlib.util.spec_from_file_location('agent', MODULES / 'agent.py')
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = self.root / 'agent-cli'
        (self.store / 'bin').mkdir(parents=True)
        self.addCleanup(patch.stopall)
        patch.object(a, 'ROOT', self.store).start()
        patch.dict(os.environ, PATH=str(self.store / 'bin')).start()

    def binary(self, path, target='1.2.3', code=0):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f'#!/bin/sh\necho "agent {target}"\nexit {code}\n')
        path.chmod(0o755)
        return path

    def installer(self, name, target, url, digest, directory):
        return self.binary(directory / 'bin' / name, target)

    def test_version_match_accepts_a_trailing_period(self):
        self.assertTrue(a.matches('GitHub Copilot CLI 1.0.129.', '1.0.129'))
        self.assertFalse(a.matches('GitHub Copilot CLI 1.0.129.', '1.0.12'))
        self.assertFalse(a.matches('GitHub Copilot CLI 1.0.129.1', '1.0.129'))

    def test_update_atomically_selects_candidate_and_keeps_previous(self):
        old = self.binary(self.store / 'versions/agy/1.0/bin/agy', '1.0')
        older = self.binary(self.store / 'versions/agy/0.9/bin/agy', '0.9')
        link = self.store / 'bin/agy'
        link.symlink_to(old)
        real_replace = os.replace
        def replace(source, destination):
            self.assertEqual(link.resolve(), old)
            self.assertTrue(Path(source).resolve().is_file())
            real_replace(source, destination)
        with patch.object(a, 'release', return_value=('1.2.3', None, None)), \
                patch.object(a, 'install_version', side_effect=self.installer), \
                patch.object(a.os, 'replace', side_effect=replace):
            self.assertTrue(a.update_one('agy'))
        self.assertEqual(link.resolve(), self.store / 'versions/agy/1.2.3/bin/agy')
        self.assertTrue(old.exists())
        self.assertFalse(older.exists())
        self.assertFalse(list((self.store / 'versions/agy').glob('.install-*')))

    def test_update_keeps_a_version_that_is_still_running(self):
        running = self.store / 'versions/agy/0.9/bin/helper'
        running.parent.mkdir(parents=True)
        shutil.copy('/usr/bin/python3', running)
        process = subprocess.Popen([running, '-S', '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE,
                                   env={'PYTHONHOME': '/usr'})
        with patch.object(a, 'install_version', side_effect=self.installer):
            with process, patch.object(a, 'release', return_value=('1.0', None, None)):
                a.update_one('agy')
                self.assertTrue(running.exists())
            with patch.object(a, 'release', return_value=('1.1', None, None)):
                a.update_one('agy')
            self.assertFalse(running.exists())

    def test_latest_skips_download_and_preserves_previous(self):
        old = self.binary(self.store / 'versions/agy/1.2.3/bin/agy')
        (self.store / 'bin/agy').symlink_to(old)
        with patch.object(a, 'release', return_value=('1.2.3', None, None)), \
                patch.object(a, 'install_version') as install:
            self.assertFalse(a.update_one('agy'))
            install.assert_not_called()

    def test_update_replaces_a_broken_cli(self):
        broken = self.binary(self.store / 'versions/agy/1.0/bin/agy', '1.0', code=1)
        link = self.store / 'bin/agy'
        link.symlink_to(broken)
        with patch.object(a, 'release', return_value=('1.2.3', None, None)), \
                patch.object(a, 'install_version', side_effect=self.installer):
            self.assertTrue(a.update_one('agy'))
        self.assertEqual(link.resolve(), self.store / 'versions/agy/1.2.3/bin/agy')

    def test_failed_candidate_preserves_link_and_versions(self):
        old = self.binary(self.store / 'versions/agy/1.0/bin/agy', '1.0')
        link = self.store / 'bin/agy'
        link.symlink_to(old)
        for output, code in [('wrong', 0), ('1.2.3', 1), ('', 0)]:
            with self.subTest(output=output, code=code), \
                    patch.object(a, 'release', return_value=('1.2.3', None, None)), \
                    patch.object(a, 'install_version', side_effect=lambda n, t, u, d, p: self.binary(p / n, output, code)):
                with self.assertRaises((ValueError, subprocess.SubprocessError)):
                    a.update_one('agy')
                self.assertEqual(link.resolve(), old)
                self.assertFalse((self.store / 'versions/agy/1.2.3').exists())

    def test_per_agent_failure_continues_and_refreshes_hooks(self):
        import types
        hermod = types.SimpleNamespace(install=unittest.mock.Mock())
        with patch.dict(sys.modules, hermod=hermod), \
                patch.object(a, 'update_one', side_effect=[OSError('offline'), True, False, False, False]) as update:
            self.assertEqual(a.main(['update']), 1)
            self.assertEqual([call.args[0] for call in update.call_args_list], list(a.IMAGE))
            hermod.install.assert_called_once_with()
        with patch.dict(sys.modules, hermod=hermod), patch.object(a, 'update_one', return_value=False):
            hermod.install.reset_mock()
            self.assertEqual(a.main(['update', 'agy']), 0)
            hermod.install.assert_not_called()

    def test_hook_failure_is_reported(self):
        import types
        hermod = types.SimpleNamespace(install=unittest.mock.Mock(side_effect=RuntimeError('bad config')))
        with patch.dict(sys.modules, hermod=hermod), patch.object(a, 'update_one', return_value=True):
            self.assertEqual(a.main(['update', 'agy']), 1)

    def test_reset_only_removes_selected_symlinks(self):
        binary = self.binary(self.store / 'versions/agy/1/bin/agy')
        (self.store / 'bin/agy').symlink_to(binary)
        regular = self.binary(self.store / 'bin/claude')
        self.assertEqual(a.main(['reset', 'agy']), 0)
        self.assertFalse((self.store / 'bin/agy').is_symlink())
        self.assertTrue(binary.exists())
        self.assertTrue(regular.exists())
        self.assertEqual(a.main(['reset', 'all']), 0)
        self.assertTrue(regular.exists())

    def test_unknown_agents_are_rejected_before_mutating(self):
        for args in (['update', '../oops'], ['reset', 'all', 'agy']):
            with self.assertRaises(SystemExit) as result:
                a.main(args)
            self.assertEqual(result.exception.code, 2)
        self.assertFalse((self.store / '.update.lock').exists())

    def test_status_sources_and_wrapper_resolution(self):
        pvc = self.binary(self.store / 'bin/agy')
        override = self.binary(self.root / 'override/claude')
        paths = {'agy': pvc, 'claude': override, 'codex': Path('/usr/local/share/codex/bin/codex'),
                 'copilot': None, 'opencode': None}
        with patch.object(a, 'active', side_effect=paths.get), patch.object(a, 'version', return_value='1.2.3'), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(a.main(['status']), 0)
        self.assertIn(f'agy\t{pvc}\tpvc\t1.2.3', output.getvalue())
        self.assertIn(f'claude\t{override}\toverride', output.getvalue())
        self.assertIn('codex\t/usr/local/share/codex/bin/codex\timage', output.getvalue())

    def test_architectures_and_official_sources(self):
        for machine, arch in [('x86_64', 'amd64'), ('aarch64', 'arm64')]:
            with patch.object(a.platform, 'machine', return_value=machine), \
                    patch.object(a, 'metadata', return_value={'version': 'v1.2.3', 'url': 'https://example/agy', 'sha512': 'ab' * 64}) as meta:
                self.assertEqual(a.release('agy'), ('1.2.3', 'https://example/agy', 'ab' * 64))
                self.assertTrue(meta.call_args.args[0].endswith(f'/manifests/linux_{arch}.json'))
            with patch.object(a.platform, 'machine', return_value=machine), \
                    patch.object(a, 'metadata', return_value={'tag_name': 'v1.2.3'}):
                result = a.release('copilot')
                expected = 'x64' if arch == 'amd64' else arch
                self.assertEqual(result[1], f'https://github.com/github/copilot-cli/releases/download/v1.2.3/copilot-linux-{expected}.tar.gz')
        with patch.object(a.platform, 'machine', return_value='s390x'):
            with self.assertRaises(ValueError):
                a.architecture()

    def test_opencode_scope_fallback_baseline_and_integrity(self):
        digest = hashlib.sha512(b'payload').digest()
        for machine, cpu, suffix in [('x86_64', 'flags : avx2', 'x64'),
                                      ('x86_64', 'flags : sse2', 'x64-baseline'), ('aarch64', '', 'arm64')]:
            with patch.object(a.platform, 'machine', return_value=machine), \
                    patch.object(a.Path, 'read_text', return_value=cpu), \
                    patch.object(a, 'metadata', return_value={'version': '1.2.3', 'metadata': {'package': '@opencode/cli'}}), \
                    patch.object(a, 'npm', side_effect=[OSError('missing'), {'dist': {'tarball': 'https://example/pkg', 'integrity': 'sha512-' + base64.b64encode(digest).decode()}}]) as npm:
                self.assertEqual(a.release('opencode'), ('1.2.3', 'https://example/pkg', digest.hex()))
                self.assertEqual(npm.call_args_list[0].args, ('@opencode/cli-linux-' + suffix, '1.2.3'))
                self.assertEqual(npm.call_args_list[1].args, ('@opencode-ai/cli-linux-' + suffix, '1.2.3'))

    def test_npm_source_and_isolated_prefix(self):
        for name, package in a.PACKAGES.items():
            with patch.object(a, 'npm', return_value={'version': '1.2.3'}) as npm:
                self.assertEqual(a.release(name), ('1.2.3', None, None))
                npm.assert_called_once_with(package)
            with patch.object(a.subprocess, 'run') as run:
                self.assertEqual(a.install_version(name, '1.2.3', None, None, self.root), self.root / 'bin' / name)
                self.assertEqual(run.call_args.args[0], ['npm', 'install', '-g', '--prefix', str(self.root), package + '@1.2.3'])

    def test_sha512_and_archive_traversal(self):
        with patch.object(a, 'fetch', return_value=b'corrupted'):
            with self.assertRaisesRegex(ValueError, 'SHA512 mismatch'):
                a.install_version('agy', '1', 'url', '00', self.root)
        archive = self.root / 'unsafe.tgz'
        with tarfile.open(archive, 'w:gz') as stream:
            info = tarfile.TarInfo('../escaped')
            stream.addfile(info)
        with self.assertRaises(tarfile.FilterError):
            a.extract(archive, self.root / 'extract')
        self.assertFalse((self.root.parent / 'escaped').exists())

    def test_successful_archives_install_expected_binary(self):
        for name, member in [('agy', 'antigravity'), ('copilot', 'copilot'),
                             ('opencode', 'package/bin/opencode')]:
            payload = io.BytesIO()
            with tarfile.open(fileobj=payload, mode='w:gz') as stream:
                content = b'#!/bin/sh\necho 1.2.3\n'
                info = tarfile.TarInfo(member)
                info.size = len(content)
                stream.addfile(info, io.BytesIO(content))
            data = payload.getvalue()
            destination = self.root / name
            destination.mkdir()
            with patch.object(a, 'fetch', return_value=data):
                binary = a.install_version(name, '1.2.3', 'url', hashlib.sha512(data).hexdigest(), destination)
            self.assertEqual(binary, destination / member)
            self.assertEqual(a.version(binary), '1.2.3')
            self.assertFalse((destination / 'download.tgz').exists())

    def test_update_and_reset_take_the_exclusive_lock(self):
        for command in (['update', 'agy'], ['reset', 'agy']):
            with patch.object(a.fcntl, 'flock', wraps=a.fcntl.flock) as lock, \
                    patch.object(a, 'update_one', return_value=False):
                self.assertEqual(a.main(command), 0)
                self.assertEqual(lock.call_count, 1)
                self.assertEqual(lock.call_args.args[1], a.fcntl.LOCK_EX)
        self.assertTrue((self.store / '.update.lock').exists())

    def test_prune_failure_keeps_the_previous_link(self):
        old = self.binary(self.store / 'versions/agy/1.0/bin/agy', '1.0')
        self.binary(self.store / 'versions/agy/0.9/bin/agy', '0.9')
        link = self.store / 'bin/agy'
        link.symlink_to(old)
        original = a.shutil.rmtree
        def remove(path, *args, **kwargs):
            if Path(path).name == '0.9':
                raise PermissionError('cannot prune')
            return original(path, *args, **kwargs)
        with patch.object(a, 'release', return_value=('1.2.3', None, None)), \
                patch.object(a, 'install_version', side_effect=self.installer), \
                patch.object(a.shutil, 'rmtree', side_effect=remove):
            with self.assertRaises(PermissionError):
                a.update_one('agy')
        self.assertEqual(link.resolve(), old)

    def test_version_path_traversal_is_rejected(self):
        with patch.object(a, 'release', return_value=('../escape', None, None)):
            with self.assertRaises(ValueError):
                a.update_one('agy')
        self.assertFalse((self.store / 'versions').exists())


if __name__ == '__main__':
    unittest.main()
