from pathlib import Path
import re
import subprocess
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
S6 = ROOT / "rootfs/etc/s6-overlay"
SSH_CONFIG = ROOT / "rootfs/etc/ssh/ssh_config.d/60-sleipnir.conf"


class AgentSocketTests(unittest.TestCase):
    def private_directories(self):
        script = (S6 / "scripts/sleipnir-init").read_text()
        loop = re.search(r"for DIRECTORY in \\\n(.*?)\ndo\n    install -d -o ubuntu -g ubuntu -m 0700", script, re.S)
        self.assertIsNotNone(loop)
        return [line.strip(" \\") for line in loop.group(1).splitlines()]

    def test_ssh_finds_its_agent_by_the_same_rule_as_gnupg(self):
        # GnuPG uses /run/user/<uid>/gnupg/S.gpg-agent; ssh must resolve /run/user/<uid>/ssh/S.ssh-agent.
        resolved = subprocess.run(["ssh", "-G", "-F", str(SSH_CONFIG), "example.com"],
                                  capture_output=True, text=True, check=True).stdout
        uid = subprocess.run(["id", "-u"], capture_output=True, text=True, check=True).stdout.strip()
        self.assertIn(f"identityagent /run/user/{uid}/ssh/S.ssh-agent\n", resolved)

    def test_no_agent_needs_an_environment_variable(self):
        self.assertNotIn("SSH_AUTH_SOCK", (ROOT / "Dockerfile").read_text())

    def test_ssh_services_use_the_socket_ssh_resolves_for_ubuntu(self):
        socket = "/run/user/1000/ssh/S.ssh-agent"
        for path in ("s6-rc.d/ssh-agent/run", "s6-rc.d/ssh-agent/data/check", "scripts/ssh-unlock"):
            self.assertIn(socket, (S6 / path).read_text(), path)

    def test_both_socket_directories_are_private_to_ubuntu(self):
        directories = self.private_directories()
        # GnuPG uses /run/user/<uid>/gnupg only when /run/user/<uid> belongs to the user and is 0700.
        for directory in ("/run/user/1000", "/run/user/1000/gnupg", "/run/user/1000/ssh"):
            self.assertIn(directory, directories)
        self.assertLess(directories.index("/run/user/1000"), directories.index("/run/user/1000/gnupg"))
        self.assertLess(directories.index("/run/user/1000"), directories.index("/run/user/1000/ssh"))

    def test_ssh_agent_stays_in_the_foreground_for_s6(self):
        # A longrun whose command forks looks dead to s6, which then restarts it every second.
        run = (S6 / "s6-rc.d/ssh-agent/run").read_text()
        command = re.search(r"s6-setuidgid ubuntu (ssh-agent .*)$", run, re.M).group(1)
        with tempfile.TemporaryDirectory(dir="/tmp") as directory:
            agent = subprocess.Popen(command.replace("/run/user/1000/ssh", directory).split(),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                time.sleep(2)
                self.assertIsNone(agent.poll())
            finally:
                agent.terminate()
                agent.wait(5)

    def test_both_agents_use_the_same_unlock_lifetime(self):
        gpg = (S6 / "scripts/gpg-unlock").read_text()
        unlock = (S6 / "scripts/ssh-unlock").read_text()
        self.assertIn('--max-cache-ttl "${SLEIPNIR_UNLOCK_TTL:-604800}"', gpg)
        self.assertIn("ttl=${SLEIPNIR_UNLOCK_TTL:-604800}", unlock)


if __name__ == "__main__":
    unittest.main()
