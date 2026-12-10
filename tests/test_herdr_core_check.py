from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "rootfs/etc/s6-overlay/s6-rc.d/herdr-core/data/check"

# Stands in for `herdr-core serve`: holds core.lock and listens where it was told to.
FAKE_CORE = r"""
import fcntl, socket, sys
lock = open(sys.argv[1], "a")
if sys.argv[3] != "unlocked":
    fcntl.flock(lock, fcntl.LOCK_EX)
server = socket.socket(socket.AF_UNIX)
server.bind(sys.argv[2])
server.listen()
print("ready", flush=True)
while True:
    conn = server.accept()[0]
    if sys.argv[3] == "answers":
        conn.makefile("rb").readline()
        conn.sendall(b'{"jsonrpc":"2.0","id":1,"result":{}}\n')
    conn.close()
"""


class HerdrCoreCheckTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.home = self.root / "home"
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home)}

    def core(self, socket_path, mode="answers", session="default"):
        lock = self.home / ".local/state/herdr-core" / session / "core.lock"
        lock.parent.mkdir(parents=True, exist_ok=True)
        Path(socket_path).parent.mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen([sys.executable, "-c", FAKE_CORE, str(lock), str(socket_path), mode],
                                   stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.wait, 5)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline().strip(), "ready")

    def run_check(self):
        return subprocess.run([sys.executable, str(CHECK)], env=self.env, capture_output=True,
                              text=True, timeout=10).returncode

    def test_core_is_found_wherever_it_listens(self):
        # The socket moved once when /run/user/<uid> appeared; the check must not care where it is.
        for place in ("run/user/1000/herdr-core/default.sock", "home/.local/state/herdr-core/default/default.sock",
                      "elsewhere/any.sock"):
            with self.subTest(place=place):
                self.setUp()
                self.core(self.root / place)
                self.assertEqual(self.run_check(), 0)

    def test_session_picks_its_own_lock(self):
        self.env["HC_SESSION"] = "work"
        self.core(self.root / "work.sock", session="work")
        self.assertEqual(self.run_check(), 0)
        self.env["HC_SESSION"] = "default"
        self.assertEqual(self.run_check(), 1)

    def test_no_core_fails(self):
        self.assertEqual(self.run_check(), 1)

    def test_a_socket_without_the_lock_does_not_count(self):
        self.core(self.root / "stray.sock", mode="unlocked")
        self.assertEqual(self.run_check(), 1)

    def test_a_core_that_does_not_answer_fails(self):
        self.core(self.root / "silent.sock", mode="silent")
        self.assertEqual(self.run_check(), 1)


if __name__ == "__main__":
    unittest.main()
