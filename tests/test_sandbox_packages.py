from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class SandboxPackageTests(unittest.TestCase):
    def test_image_installs_what_agent_sandboxes_need_on_linux(self):
        dockerfile = (ROOT / "Dockerfile").read_text()
        install = re.search(r"apt-get install --no-install-recommends --yes \\\n((?:\s+\S+ \\\n)+)", dockerfile)
        self.assertIsNotNone(install)
        packages = set(install.group(1).replace("\\", " ").split())
        # Claude Code and Codex need bubblewrap; Copilot CLI's network sandbox also needs the rest.
        for package in ("bubblewrap", "iproute2", "iptables", "slirp4netns"):
            self.assertIn(package, packages)


if __name__ == "__main__":
    unittest.main()
