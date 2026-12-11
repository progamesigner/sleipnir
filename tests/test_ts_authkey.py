from pathlib import Path
import re
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
S6 = ROOT / "rootfs/etc/s6-overlay"
ENV_DIR = "/run/s6/basedir/env"


class TsAuthkeyTests(unittest.TestCase):
    def run_init_lines(self, env_dir):
        # Run sleipnir-init's lines about the saved pod environment against a scratch copy of it.
        script = (S6 / "scripts/sleipnir-init").read_text()
        lines = [line for line in script.splitlines() if ENV_DIR in line]
        self.assertTrue(lines, "sleipnir-init does not touch the saved pod environment")
        subprocess.run(["sh", "-ec", "\n".join(lines).replace(ENV_DIR, str(env_dir))], check=True)

    def test_the_tailscale_auth_key_is_private_to_root(self):
        with tempfile.TemporaryDirectory() as directory:
            env_dir = Path(directory)
            for name in ("TS_AUTHKEY", "TZ"):
                (env_dir / name).write_text("value")
                (env_dir / name).chmod(0o644)
            self.run_init_lines(env_dir)
            self.assertEqual(stat.S_IMODE((env_dir / "TS_AUTHKEY").stat().st_mode), 0o600)
            # Other saved variables stay readable for the SSH login import in /etc/zsh/zshenv.
            self.assertEqual(stat.S_IMODE((env_dir / "TZ").stat().st_mode), 0o644)

    def test_init_does_not_fail_without_an_auth_key(self):
        with tempfile.TemporaryDirectory() as directory:
            self.run_init_lines(Path(directory))

    def test_tailscale_reads_the_key_as_root_before_dropping_to_ubuntu(self):
        script = (S6 / "scripts/tailscale-up").read_text()
        self.assertTrue(script.startswith("#!/command/with-contenv sh\n"))
        self.assertRegex(script, re.compile(r"exec s6-setuidgid ubuntu tailscale .*--authkey=\"\$\{TS_AUTHKEY\}\"", re.S))


if __name__ == "__main__":
    unittest.main()
