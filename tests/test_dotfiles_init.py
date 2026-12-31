from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "rootfs/etc/s6-overlay/scripts/dotfiles-init"


class DotfilesInitTests(unittest.TestCase):
    def run_init(self, clone):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, body in (("s6-setuidgid", 'shift; exec "$@"'), ("install", 'mkdir -p "$8"'), ("gh", "exit 1"),
                               ("git", f'cd "$4" && {clone}')):
                (root / name).write_text(f"#!/bin/sh\n{body}\n")
                (root / name).chmod(0o755)
            script = SCRIPT.read_text().replace("/home/ubuntu/.dotfiles", str(root / "dotfiles"))
            return subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=10,
                                  env={"PATH": f"{root}:/usr/bin:/bin", "SLEIPNIR_ENABLE_DOTFILES": "1"})

    def test_a_failure_is_logged_and_lets_the_boot_go_on(self):
        for clone in ("exit 128", "true", "printf '#!/bin/sh\\nexit 3\\n' > install.sh; chmod +x install.sh"):
            with self.subTest(clone=clone):
                result = self.run_init(clone)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("sleipnir: dotfiles-init failed", result.stderr)

    def test_success_logs_no_failure(self):
        result = self.run_init("printf '#!/bin/sh\\necho installed\\n' > install.sh; chmod +x install.sh")
        self.assertEqual((result.returncode, result.stdout), (0, "installed\n"))
        self.assertNotIn("failed", result.stderr)


if __name__ == "__main__":
    unittest.main()
