from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "rootfs/etc/s6-overlay/scripts/sleipnir-init"


class MachineIdTests(unittest.TestCase):
    def test_init_succeeds_with_and_without_dbus(self):
        script = SCRIPT.read_text()
        script = script[script.index("machine_id="):]
        for dbus in (False, True):
            with self.subTest(dbus=dbus), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                if dbus:
                    (root / "dbus").mkdir()
                local = script.replace("/home/ubuntu/.local/state/sleipnir", directory) \
                    .replace("/etc/machine-id", str(root / "etc")).replace("/var/lib/dbus", str(root / "dbus"))
                subprocess.run(["sh", "-c", "chown() { :; }\n" + local], check=True)
                saved = (root / "machine-id").read_text()
                self.assertEqual((root / "etc").read_text(), saved)
                if dbus:
                    self.assertEqual((root / "dbus/machine-id").read_text(), saved)


if __name__ == "__main__":
    unittest.main()
