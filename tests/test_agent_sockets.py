from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
INIT = ROOT / "rootfs/etc/s6-overlay/scripts/sleipnir-init"


class AgentSocketTests(unittest.TestCase):
    def private_directories(self):
        script = INIT.read_text()
        loop = re.search(r"for DIRECTORY in \\\n(.*?)\ndo\n    install -d -o ubuntu -g ubuntu -m 0700", script, re.S)
        self.assertIsNotNone(loop)
        return [line.strip(" \\") for line in loop.group(1).splitlines()]

    def test_both_agent_sockets_live_in_the_private_runtime_directory(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertIn("ENV SSH_AUTH_SOCK=/run/user/1000/ssh/S.ssh-agent", dockerfile)
        directories = self.private_directories()
        # GnuPG uses /run/user/<uid>/gnupg only when /run/user/<uid> belongs to the user and is 0700.
        for directory in ("/run/user/1000", "/run/user/1000/gnupg", "/run/user/1000/ssh"):
            self.assertIn(directory, directories)
        self.assertLess(directories.index("/run/user/1000"), directories.index("/run/user/1000/ssh"))

    def test_both_agents_use_the_same_unlock_lifetime(self):
        run = (ROOT / "rootfs/etc/s6-overlay/s6-rc.d/gpg-agent/run").read_text()
        unlock = (ROOT / "rootfs/etc/s6-overlay/scripts/ssh-unlock").read_text()
        self.assertIn('--max-cache-ttl "${SLEIPNIR_UNLOCK_TTL:-604800}"', run)
        self.assertIn("ttl=${SLEIPNIR_UNLOCK_TTL:-604800}", unlock)


if __name__ == "__main__":
    unittest.main()
