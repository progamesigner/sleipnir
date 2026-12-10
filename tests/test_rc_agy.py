from pathlib import Path
import subprocess
import tempfile
import unittest

RUN = Path(__file__).resolve().parents[1] / 'rootfs/etc/s6-overlay/s6-rc.d/rc-agy/run'


class RcAgyTest(unittest.TestCase):
    def test_agy_starts_without_secrets_in_its_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp)
            (bin_dir / 's6-setuidgid').write_text('#!/bin/sh\nshift\nexec "$@"\n')
            (bin_dir / 'agy').write_text('#!/bin/sh\nenv | cut -d= -f1 | sort\necho "args: $*"\n')
            for name in ('s6-setuidgid', 'agy'):
                (bin_dir / name).chmod(0o755)
            env = {
                'PATH': f'{bin_dir}:/usr/bin:/bin',
                'SLEIPNIR_ENABLE_RC_AGY': '1',
                'SLEIPNIR_WORKSPACE': tmp,
                'MUNINN_API_KEY': 'x',
                'GH_TOKEN': 'x',
                'GCP_MCP_OAUTH_CLIENT_SECRET': 'x',
                'MUNINN_SCOPE_USER': 'swag',
            }
            out = subprocess.run(['sh', str(RUN)], env=env, capture_output=True, text=True, check=True).stdout
        names = set(out.splitlines())
        self.assertIn('args: remote-control serve', names)
        self.assertIn('MUNINN_SCOPE_USER', names)
        for secret in ('MUNINN_API_KEY', 'GH_TOKEN', 'GCP_MCP_OAUTH_CLIENT_SECRET'):
            self.assertNotIn(secret, names)


if __name__ == '__main__':
    unittest.main()
