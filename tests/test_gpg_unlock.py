from pathlib import Path
import os
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
S6 = ROOT / "rootfs/etc/s6-overlay"
UNLOCK = S6 / "scripts/gpg-unlock"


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

    def agent_answers(self):
        return subprocess.run(["gpg-connect-agent", "--no-autostart", "/bye"], env=self.env,
                              capture_output=True).returncode == 0

    def unlock(self, ttl=None, path=None):
        env = dict(self.env)
        if ttl is not None:
            env["SLEIPNIR_UNLOCK_TTL"] = str(ttl)
        if path is not None:
            env["PATH"] = f"{path}:{env['PATH']}"
        return subprocess.run(["sh", str(self.unlock_script)], env=env, capture_output=True,
                              text=True, timeout=30)

    def signs(self, name):
        result = subprocess.run(["gpg", "--batch", "--pinentry-mode", "error", "-u", f"{name}@example.com",
                                 "--clearsign"], input=b"hello", env=self.env, capture_output=True)
        return result.returncode == 0

    def test_key_without_passphrase_signs_with_no_unlock(self):
        self.key("plain")
        self.assertEqual(self.unlock().returncode, 0)
        self.assertTrue(self.signs("plain"))

    def test_each_key_unlocks_with_its_own_passphrase(self):
        first = self.key("first", "right horse")
        second = self.key("second", "battery staple")
        self.secret(first, "right horse")
        self.secret(second.lower(), "battery staple")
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
        self.assertEqual(self.unlock().returncode, 0)
        self.assertEqual(list(self.secrets.iterdir()), [])

    def test_unlocked_key_locks_again_after_the_lifetime(self):
        grip = self.key("locked", "right horse")
        self.secret(grip, "right horse")
        self.assertEqual(self.unlock(ttl=2).returncode, 0)
        self.assertTrue(self.signs("locked"))
        time.sleep(4)
        self.assertFalse(self.signs("locked"))

    def test_agent_that_cannot_start_does_not_fail_boot(self):
        grip = self.key("locked", "right horse")
        self.secret(grip, "right horse")
        broken = self.root / "bin"
        broken.mkdir()
        (broken / "gpg-agent").write_text("#!/bin/sh\nexit 2\n")
        (broken / "gpg-agent").chmod(0o755)
        result = self.unlock(path=broken)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("could not start gpg-agent", result.stderr)
        self.assertEqual(list(self.secrets.iterdir()), [])

    def test_replaces_an_autostarted_agent_and_leaves_it_running(self):
        grip = self.key("locked", "right horse")
        self.assertFalse(self.signs("locked"))
        self.assertTrue(self.agent_answers())
        self.secret(grip, "right horse")
        self.assertEqual(self.unlock().returncode, 0)
        # The agent must outlive the oneshot that started it, with presets allowed.
        self.assertTrue(self.agent_answers())
        self.assertTrue(self.signs("locked"))


if __name__ == "__main__":
    unittest.main()
