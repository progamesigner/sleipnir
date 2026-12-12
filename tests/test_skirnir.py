from pathlib import Path
import subprocess
import tempfile
import unittest

RUN = Path(__file__).resolve().parents[1] / 'rootfs/etc/s6-overlay/s6-rc.d/skirnir/run'


class SkirnirTest(unittest.TestCase):
    def run_service(self, tmp, *, enable='1', config='huginn: x\n', check=0):
        bin_dir = Path(tmp) / 'bin'
        bin_dir.mkdir()
        path = Path(tmp) / 'config.yaml'
        path.write_text(config)
        scripts = {
            's6-setuidgid': '#!/bin/sh\necho "as $1"\nshift\nexec "$@"\n',
            's6-svc': '#!/bin/sh\necho "s6-svc $*"\n',
            'skirnir': f'#!/bin/sh\necho "skirnir $*"\n[ "$3" = check ] && exit {check}\nexit 0\n',
        }
        for name, script in scripts.items():
            (bin_dir / name).write_text(script)
            (bin_dir / name).chmod(0o755)
        env = {
            'PATH': f'{bin_dir}:/usr/bin:/bin',
            'SLEIPNIR_ENABLE_SKIRNIR': enable,
            'SLEIPNIR_SKIRNIR_CONFIG': str(path),
        }
        result = subprocess.run(['sh', str(RUN)], env=env, capture_output=True, text=True, check=True)
        return result.stdout.strip().splitlines(), path

    def test_checks_then_serves_the_config_as_ubuntu(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, config = self.run_service(tmp)
        self.assertEqual(out, [
            'as ubuntu', f'skirnir -config {config} check', 'as ubuntu', f'skirnir -config {config} serve',
        ])

    def test_stays_down_when_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, _ = self.run_service(tmp, enable='0')
        self.assertEqual(out, ['s6-svc -O .'])

    def test_stays_down_without_a_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, _ = self.run_service(tmp, config='')
        self.assertEqual(out, ['s6-svc -O .'])

    def test_stays_down_on_an_invalid_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            out, config = self.run_service(tmp, check=1)
        self.assertEqual(out, ['as ubuntu', f'skirnir -config {config} check', 's6-svc -O .'])


if __name__ == '__main__':
    unittest.main()
