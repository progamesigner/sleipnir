from pathlib import Path
import stat
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
S6 = ROOT / "rootfs/etc/s6-overlay"
ENV_DIR = "/run/s6/container_environment"
KEY_FILE = "/run/s6/ts-authkey"


class TsAuthkeyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.key = self.root / "ts-authkey"

    def run_init_lines(self):
        # Run sleipnir-init's lines about the saved container environment against a scratch copy of it.
        script = (S6 / "scripts/sleipnir-init").read_text()
        lines = [line for line in script.splitlines() if ENV_DIR in line]
        self.assertTrue(lines, "sleipnir-init does not touch the saved container environment")
        script = "\n".join(lines).replace(ENV_DIR, str(self.root / "env")).replace(KEY_FILE, str(self.key))
        subprocess.run(["sh", "-ec", script], check=True)

    def run_tailscale_up(self):
        for name, body in (("tailscale", 'echo "$@"'), ("s6-setuidgid", 'echo "as $1"; shift; exec "$@"')):
            (self.root / name).write_text(f"#!/bin/sh\n{body}\n")
            (self.root / name).chmod(0o755)
        script = (S6 / "scripts/tailscale-up").read_text().replace(KEY_FILE, str(self.key))
        script = script.replace('[ ! -S /run/tailscale/tailscaled.sock ]', 'false')
        return subprocess.run(["sh", "-c", script], check=True, capture_output=True, text=True, timeout=10,
                              env={"PATH": f"{self.root}:/usr/bin:/bin", "SLEIPNIR_ENABLE_TAILSCALE": "1"})

    def test_init_moves_the_auth_key_out_of_the_services_environment(self):
        (self.root / "env").mkdir()
        for name in ("TS_AUTHKEY", "TZ"):
            (self.root / "env" / name).write_text("value")
            (self.root / "env" / name).chmod(0o644)
        self.run_init_lines()
        self.assertEqual([path.name for path in (self.root / "env").iterdir()], ["TZ"])
        self.assertEqual(self.key.read_text(), "value")
        self.assertEqual(stat.S_IMODE(self.key.stat().st_mode), 0o600)

    def test_init_does_not_fail_without_an_auth_key(self):
        self.run_init_lines()

    def test_services_read_the_saved_environment_after_init(self):
        # With S6_KEEP_ENV, with-contenv does nothing and every service inherits the key.
        self.assertNotIn("S6_KEEP_ENV", (ROOT / "Dockerfile").read_text())
        for run in (S6 / "s6-rc.d").glob("*/run"):
            with self.subTest(service=run.parent.name):
                self.assertTrue((run.parent / "dependencies.d/sleipnir-init").exists())

    def test_tailscale_reads_the_key_from_the_file_as_root(self):
        self.key.write_text("secret")
        output = self.run_tailscale_up().stdout
        self.assertIn(f"--auth-key=file:{self.key}", output)
        self.assertIn("--timeout=60s", output)
        self.assertNotIn("as ubuntu", output)
        self.assertNotIn("secret", output)

    def test_tailscale_up_is_skipped_without_a_key(self):
        self.key.touch()
        result = self.run_tailscale_up()
        self.assertEqual(result.stdout, "")
        self.assertIn("TS_AUTHKEY is empty", result.stderr)


if __name__ == "__main__":
    unittest.main()
