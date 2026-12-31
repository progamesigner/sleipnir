from pathlib import Path
import re
import subprocess
import tempfile
import unittest


DOCKERFILE = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
RUST_SOURCE = "    tar -xz -f /tmp/rust-src.tar.gz -C /usr/local/lib/rustlib/src/rust --strip-components=1\n"


class DockerfileTests(unittest.TestCase):
    def test_rust_keeps_only_the_library_source(self):
        stage = DOCKERFILE.split(" AS lang-rust\n")[1].split("\nFROM ")[0]
        sed = re.search(r"RUN (sed .*?) \\\n && ", stage, re.S).group(1)
        with tempfile.NamedTemporaryFile("w+") as installer:
            installer.write(RUST_SOURCE)
            installer.flush()
            script = sed.replace("/tmp/devcontainers/features/rust/install.sh", installer.name)
            subprocess.run(["bash", "-c", script], check=True)
            self.assertEqual(Path(installer.name).read_text(),
                             RUST_SOURCE.rstrip("\n") + " rustc-${RUST_VERSION}-src/library\n")

    def test_copied_tools_are_not_stored_again_to_change_their_owner(self):
        self.assertNotRegex(DOCKERFILE, r"chown (-R )?ubuntu:ubuntu /usr/local/(bin|share)/")
        for source in ("codex /usr", "copilot-cli /usr", "opencode /usr", "antigravity-cli /usr", "claude-code /usr",
                       "herdr /usr", "herdr-core /usr", "osewa /usr", "tailscaled /usr", "uvx /usr", "code /usr",
                       "moshi-hook /usr"):
            with self.subTest(source=source):
                self.assertRegex(DOCKERFILE, rf"(?m)^COPY --chown=ubuntu:ubuntu --from=\S+ .*/{source}/local/")


if __name__ == "__main__":
    unittest.main()
