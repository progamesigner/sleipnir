from pathlib import Path
import os
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "rootfs/etc/s6-overlay/scripts"
CHECK = ROOT / "rootfs/etc/s6-overlay/s6-rc.d/ssh-agent/data/check"
SOCKET = "/run/user/1000/ssh/S.ssh-agent"


class SshUnlockTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.keys = self.root / "ssh"
        self.keys.mkdir(mode=0o700)
        self.secrets = self.root / "secrets"
        self.secrets.mkdir()
        self.socket = str(self.root / "agent.sock")
        self.env = {
            "PATH": "/usr/bin:/bin",
            "SSH_AUTH_SOCK": self.socket,
            "SLEIPNIR_SSH_PASSPHRASES": str(self.secrets),
        }
        askpass = self.root / "ssh-askpass"
        askpass.write_text((SCRIPTS / "ssh-askpass").read_text())
        askpass.chmod(0o755)
        self.script = self.root / "ssh-unlock"
        self.script.write_text((SCRIPTS / "ssh-unlock").read_text()
                               .replace("s6-setuidgid ubuntu ", "")
                               .replace("/home/ubuntu/.ssh", str(self.keys))
                               .replace("/etc/s6-overlay/scripts/ssh-askpass", str(askpass))
                               .replace(SOCKET, self.socket))
        self.check = self.root / "check"
        self.check.write_text(CHECK.read_text().replace(SOCKET, self.socket))

    def start_agent(self):
        agent = subprocess.Popen(["ssh-agent", "-D", "-a", self.socket], env=self.env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(agent.wait, 5)
        self.addCleanup(agent.terminate)
        for _ in range(50):
            if os.path.exists(self.socket):
                return
            time.sleep(0.1)
        self.fail("ssh-agent did not create its socket")

    def key(self, name, passphrase=""):
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", passphrase, "-C", name,
                        "-f", str(self.keys / name)], check=True)

    def secret(self, name, passphrase):
        (self.secrets / name).write_text(passphrase + "\n")

    def loaded(self):
        result = subprocess.run(["ssh-add", "-L"], env=self.env, capture_output=True, text=True)
        return {line.split()[-1] for line in result.stdout.splitlines() if line.startswith("ssh-")}

    def unlock(self):
        return subprocess.run(["sh", str(self.script)], env=self.env, capture_output=True,
                              text=True, timeout=20)

    def test_adds_keys_with_and_without_passphrase(self):
        self.start_agent()
        self.key("id_plain")
        self.key("id_locked", "right horse")
        self.secret("id_locked", "right horse")
        result = self.unlock()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.loaded(), {"id_plain", "id_locked"})

    def test_bad_or_missing_passphrase_skips_only_that_key(self):
        self.start_agent()
        self.key("id_plain")
        self.key("id_wrong", "right horse")
        self.secret("id_wrong", "wrong horse")
        self.key("id_nofile", "right horse")
        self.secret("id_missing", "no key has this name")
        result = self.unlock()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.loaded(), {"id_plain"})
        for name in ("id_wrong", "id_nofile", "id_missing"):
            self.assertIn(name, result.stderr)

    def test_unlocked_key_leaves_the_agent_after_the_lifetime(self):
        self.start_agent()
        self.key("id_plain")
        self.key("id_locked", "right horse")
        self.secret("id_locked", "right horse")
        self.env["SLEIPNIR_UNLOCK_TTL"] = "2"
        self.assertEqual(self.unlock().returncode, 0)
        self.assertEqual(self.loaded(), {"id_plain", "id_locked"})
        time.sleep(4)
        self.assertEqual(self.loaded(), {"id_plain"})

    def test_deletes_every_passphrase_file(self):
        self.start_agent()
        self.key("id_locked", "right horse")
        self.secret("id_locked", "right horse")
        self.secret("id_missing", "no key has this name")
        self.assertEqual(self.unlock().returncode, 0)
        self.assertEqual(list(self.secrets.iterdir()), [])

    def test_public_key_without_private_key_is_ignored(self):
        self.start_agent()
        self.key("id_plain")
        (self.keys / "id_lapras.pub").write_text((self.keys / "id_plain.pub").read_text())
        result = self.unlock()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.loaded(), {"id_plain"})

    def test_agent_down_does_not_fail_boot(self):
        self.key("id_plain")
        result = self.unlock()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_check_reports_agent_readiness(self):
        check = subprocess.run(["sh", str(self.check)], env={"PATH": "/usr/bin:/bin"}, capture_output=True)
        self.assertNotEqual(check.returncode, 0)
        self.start_agent()
        check = subprocess.run(["sh", str(self.check)], env={"PATH": "/usr/bin:/bin"}, capture_output=True)
        self.assertEqual(check.returncode, 0, check.stderr)


if __name__ == "__main__":
    unittest.main()
