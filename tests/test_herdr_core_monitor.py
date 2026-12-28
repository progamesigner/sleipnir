from pathlib import Path
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
MONITOR = ROOT / "rootfs/etc/s6-overlay/s6-rc.d/herdr-core/data/monitor"


class HerdrCoreMonitorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.override = self.root / "home/.local/bin"
        self.image = self.root / "usr/local/bin"
        self.started = self.root / "started"
        source = MONITOR.read_text().replace("/home/ubuntu", str(self.root / "home"))
        self.monitor = self.root / "monitor"
        self.monitor.write_text(source.replace("/usr/local/bin", str(self.image)))

    def install(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        core = directory / "herdr-core"
        core.write_text(f'#!/bin/sh\necho "$0 $*" > "{self.started}.new"\n'
                        f'mv "{self.started}.new" "{self.started}"\nexec sleep 30\n')
        core.chmod(0o755)
        return core

    def start(self):
        (self.root / "home").mkdir(exist_ok=True)
        env = {"PATH": f"{self.override}:{self.image}:{os.defpath}", "HOME": str(self.root / "home")}
        process = subprocess.Popen([sys.executable, str(self.monitor)], env=env, start_new_session=True)
        self.addCleanup(process.wait, 5)
        self.addCleanup(os.killpg, process.pid, signal.SIGKILL)
        deadline = time.monotonic() + 10
        while not self.started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        return self.started.read_text().strip()

    def test_a_copy_in_the_home_directory_wins_over_the_image(self):
        self.install(self.image)
        core = self.install(self.override)
        self.assertEqual(self.start(), f"{core} serve")

    def test_the_image_copy_runs_when_there_is_no_override(self):
        core = self.install(self.image)
        self.assertEqual(self.start(), f"{core} serve")


if __name__ == "__main__":
    unittest.main()
