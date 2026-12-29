import json
from pathlib import Path
import subprocess
import sys
import unittest

MODULES = Path(__file__).resolve().parents[1] / 'rootfs/usr/local/lib/sleipnir'
CLI = MODULES.parents[1] / 'bin/sleipnir'


class DispatchTests(unittest.TestCase):
    def dispatch(self, name, args):
        code = '''
import json, sys, types
sys.path.insert(0, sys.argv[1])
name, args = sys.argv[2], json.loads(sys.argv[3])
for module in ('hermod', 'healthcheck', 'agent'):
    stub = types.ModuleType(module)
    stub.main = lambda args, module=module: print(json.dumps([module, args])) or 0
    stub.exec_agent = lambda args: print(json.dumps(['exec', args])) or 0
    sys.modules[module] = stub
import cli
sys.argv[0] = name
raise SystemExit(cli.main(args))
'''
        return subprocess.run([sys.executable, '-c', code, str(MODULES), name, json.dumps(args)],
                              capture_output=True, text=True, timeout=10)

    def test_subcommands_and_wrapper_preserve_arguments(self):
        for name, args, expected in [('sleipnir', ['agent', 'update', 'agy'], ['agent', ['update', 'agy']]),
                ('sleipnir', ['healthcheck', 'ready'], ['healthcheck', ['ready']]),
                ('sleipnir', ['hermod', 'exec', 'agy', '--model', 'x'], ['hermod', ['exec', 'agy', '--model', 'x']]),
                ('agy', ['--model', 'x'], ['exec', ['agy', '--model', 'x']])]:
            with self.subTest(args=args):
                result = self.dispatch(name, args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), expected)

    def test_hot_paths_never_load_updater(self):
        for name, args in [('sleipnir', ['healthcheck', 'live']),
                           ('sleipnir', ['hermod', 'hook', 'claude', 'start']), ('agy', ['--version'])]:
            code = '''
import sys
sys.path.insert(0, sys.argv[1])
class Guard:
    def find_spec(self, fullname, *args):
        if fullname in ('agent', 'urllib.request', 'tarfile'):
            raise RuntimeError('updater imported: ' + fullname)
sys.meta_path.insert(0, Guard())
import cli
sys.argv = [sys.argv[2], *sys.argv[3:]]
if sys.argv[0] == 'agy':
    import hermod
    hermod.exec_agent = lambda argv: 0
raise SystemExit(cli.main())
'''
            result = subprocess.run([sys.executable, '-c', code, str(MODULES), name, *args],
                                    env={'PATH': '/usr/bin:/bin', 'SLEIPNIR_ENABLE_HERDR': '0',
                                         'SLEIPNIR_ENABLE_HERDR_CORE': '0', 'SLEIPNIR_ENABLE_MOSHI': '0',
                                         'SLEIPNIR_ENABLE_OSEWA': '0'}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_usage_and_removed_commands(self):
        for args, expected in [([], 2), (['unknown'], 2), (['--help'], 0), (['healthcheck', 'invalid'], 2)]:
            result = subprocess.run([sys.executable, str(CLI), *args], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, expected)
        for name in ('sleipnir-hermod', 'sleipnir-healthcheck'):
            self.assertFalse((CLI.parent / name).exists())
        self.assertEqual((CLI.parent / 'agy').readlink(), Path('sleipnir'))
