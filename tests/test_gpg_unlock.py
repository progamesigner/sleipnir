from pathlib import Path
import os
import re
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
S6 = ROOT / "rootfs/etc/s6-overlay"
UNLOCK = S6 / "scripts/gpg-unlock"
RUN = S6 / "s6-rc.d/gpg-agent/run"
CHECK = S6 / "s6-rc.d/gpg-agent/data/check"


def local(text, home):
    return (text.replace("s6-setuidgid ubuntu ", "")
            .replace("#!/command/with-contenv sh", "#!/bin/sh")
            .replace("export HOME=/home/ubuntu", "")
            .replace("/home/ubuntu/.gnupg", str(home)))


class GpgUnlockTests(unittest.TestCase):
    def setUp(self):
        # gpg-agent puts its socket in GNUPGHOME here, and a Unix socket path must stay short.
        self.directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.home = self.root / "g"
        self.home.mkdir(mode=0o700)
        self.secrets = self.root / "secrets"
        self.secrets.mkdir()
        self.env = {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.root),
            "GNUPGHOME": str(self.home),
            "SLEIPNIR_GPG_PASSPHRASES": str(self.secrets),
        }
        self.unlock_script = self.root / "gpg-unlock"
        self.unlock_script.write_text(local(UNLOCK.read_text(), self.home))
        run = local(RUN.read_text(), self.home)
        # s6-notifyoncheck only reports readiness; the agent command after it is what runs.
        run = re.sub(r"exec s6-notifyoncheck .*\\\n\s*", "exec ", run)
        self.run_script = self.root / "gpg-agent"
        self.run_script.write_text(run)
        self.addCleanup(self.gpgconf, "--kill", "gpg-agent")

    def gpgconf(self, *args):
        subprocess.run(["gpgconf", *args], env=self.env, capture_output=True)

    def key(self, name, passphrase=""):
        subprocess.run(["gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", passphrase,
                        "--quick-gen-key", f"{name} <{name}@example.com>", "ed25519", "sign", "never"],
                       env=self.env, check=True, capture_output=True)
        listing = subprocess.run(["gpg", "--with-colons", "--with-keygrip", "-K", f"{name}@example.com"],
                                 env=self.env, check=True, capture_output=True, text=True).stdout
        return next(line.split(":")[9] for line in listing.splitlines() if line.startswith("grp:"))

    def secret(self, name, passphrase):
        (self.secrets / name).write_text(passphrase + "\n")

    def start_agent(self, ttl=None):
        env = dict(self.env)
        if ttl is not None:
            env["SLEIPNIR_UNLOCK_TTL"] = str(ttl)
        agent = subprocess.Popen(["sh", str(self.run_script)], env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(agent.wait, 5)
        self.addCleanup(agent.terminate)
        for _ in range(50):
            if self.check() == 0:
                return
            time.sleep(0.1)
        self.fail("gpg-agent did not start")

    def check(self):
        return subprocess.run(["sh", str(CHECK)], env=self.env, capture_output=True).returncode

    def unlock(self):
        return subprocess.run(["sh", str(self.unlock_script)], env=self.env, capture_output=True,
                              text=True, timeout=30)

    def signs(self, name):
        result = subprocess.run(["gpg", "--batch", "--pinentry-mode", "error", "-u", f"{name}@example.com",
                                 "--clearsign"], input=b"hello", env=self.env, capture_output=True)
        return result.returncode == 0

    def test_key_without_passphrase_signs_with_no_unlock(self):
        self.key("plain")
        self.start_agent()
        self.assertEqual(self.unlock().returncode, 0)
        self.assertTrue(self.signs("plain"))

    def test_each_key_unlocks_with_its_own_passphrase(self):
        first = self.key("first", "right horse")
        second = self.key("second", "battery staple")
        self.secret(first, "right horse")
        self.secret(second.lower(), "battery staple")
        self.start_agent()
        self.assertFalse(self.signs("first"))
        result = self.unlock()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.signs("first"))
        self.assertTrue(self.signs("second"))

    def test_bad_passphrase_or_name_locks_only_that_key(self):
        good = self.key("good", "right horse")
        wrong = self.key("wrong", "other horse")
        self.secret(good, "right horse")
        self.secret(wrong, "wrong horse")
        self.secret("0" * 40, "no key has this keygrip")
        self.secret("id_ed25519", "not a keygrip")
        self.start_agent()
        result = self.unlock()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.signs("good"))
        self.assertFalse(self.signs("wrong"))
        for name in (wrong, "0" * 40, "id_ed25519"):
            self.assertIn(name, result.stderr)

    def test_deletes_every_passphrase_file(self):
        grip = self.key("locked", "right horse")
        self.secret(grip, "right horse")
        self.secret("id_ed25519", "not a keygrip")
        self.start_agent()
        self.assertEqual(self.unlock().returncode, 0)
        self.assertEqual(list(self.secrets.iterdir()), [])

    def test_unlocked_key_locks_again_after_the_lifetime(self):
        grip = self.key("locked", "right horse")
        self.secret(grip, "right horse")
        self.start_agent(ttl=2)
        self.assertEqual(self.unlock().returncode, 0)
        self.assertTrue(self.signs("locked"))
        time.sleep(4)
        self.assertFalse(self.signs("locked"))

    def test_agent_down_does_not_fail_boot(self):
        grip = self.key("locked", "right horse")
        self.gpgconf("--kill", "gpg-agent")
        self.secret(grip, "right horse")
        result = self.unlock()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("gpg-agent", result.stderr)

    def test_run_replaces_an_autostarted_agent(self):
        self.key("plain")
        self.assertEqual(self.check(), 0)
        self.start_agent()
        self.assertEqual(self.check(), 0)
        self.assertTrue(self.signs("plain"))


if __name__ == "__main__":
    unittest.main()
