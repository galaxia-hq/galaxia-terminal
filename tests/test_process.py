"""Terminal's backend as its own process, started as the dashboard starts it (its manifest's command, GALAXIA_APP set)
and served by galaxia_app's FakeDashboard over its stdin and stdout: its shells are ended with it -- its stdin closed (the
dashboard's stop), or SIGTERM (the dashboard's, after that) -- since each is in a session of its own, which the
dashboard's signals to the app's process group never reach."""

import os
import secrets
import signal
import subprocess
import sys
import threading
import unittest

from galaxia_app.manifest import load
from galaxia_app.protocol import Stream
from galaxia_app.testing import FakeDashboard

from helpers import FOLDER, Output, TempHome, gone, pid_of, plain_environ


class ProcessTest(TempHome):
    def setUp(self):
        super().setUp()
        env = plain_environ(self.home_dir, GALAXIA_APP="terminal")
        self.proc = subprocess.Popen([sys.executable, "-m", "galaxia_terminal.backend"], cwd=FOLDER,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                                     start_new_session=True)
        self.log = []
        threading.Thread(target=lambda: self.log.extend(self.proc.stderr), daemon=True).start()
        self.addCleanup(self._stop)
        self.dash = FakeDashboard("terminal", load(FOLDER), self.dir)
        self.dash.connect(self.proc.stdout, self.proc.stdin)

    def _stop(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait()
        self.dash.close()
        for pipe in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass

    def shell_pid(self) -> int:
        inst = self.dash.open(folder=self.work, instance_id=secrets.token_hex(8))
        got = self.dash.ask("request", {"instance": inst.to_dict(), "method": "GET", "path": "out",
                                        "query": {"_here": "1", "since": "0"}, "body": b""})
        self.assertIsInstance(got, Stream)
        self.assertEqual(got.get(10)["status"], 200)
        out = Output((i["head"], i.get("data")) for i in got)
        out.ready()

        def typed(data):
            self.dash.ask("request", {"instance": inst.to_dict(), "method": "POST", "path": "in", "query": {"_here": "1"},
                                      "body": data})
        return pid_of(out, typed)

    def test_its_stdin_closed_ends_it_and_its_shells(self):
        pids = [self.shell_pid(), self.shell_pid()]
        self.proc.stdin.close()                                   # the dashboard's stop: its connection closed
        self.assertEqual(self.proc.wait(10), 0, b"".join(self.log).decode(errors="replace"))
        for pid in pids:
            self.assertTrue(gone(pid), f"shell {pid} outlived the app")

    def test_sigterm_ends_it_and_its_shells(self):
        pid = self.shell_pid()
        os.killpg(self.proc.pid, signal.SIGTERM)                  # as the dashboard signals a process slow to end
        self.assertEqual(self.proc.wait(10), 128 + signal.SIGTERM)
        self.assertTrue(gone(pid), "the shell outlived the app")


if __name__ == "__main__":
    unittest.main()
