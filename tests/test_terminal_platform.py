"""Terminal against a real platform (application_layer.testing): installed from this folder, its backend a process of
its own, started by the platform as it opens an instance as the page opens one -- a shell started in the instance's
folder; what it prints streamed to its panel over the app's own origin (frames, as galaxia.stream reads them); keys typed
and echoed; its size; its environment the platform's, less what ties it to Galaxia or to the agent session the
platform runs in; ended, with what it runs, when its instance closes, and when the app's process ends with the
platform; its own exit told -- a clean one closes its instance, where this Galaxia serves instances.close; a failed
one leaves it open, its panel told."""

import http.client
import json
import os
import re
import socket
import sys
import unittest.mock

from application_layer.testing import Platform, HomeBase, until
from galaxia_app import definition, frames

from galaxia_terminal import backend, shell
from helpers import FOLDER, Output, gone, pid_of, started

#: Variables of the user's own, the platform started with them: a shell has them as they were.
MINE = {"TERMINAL_TEST_KEPT": "a value = kept, 'as' it \"is\"", "TERMINAL_TEST_EMPTY": ""}


class Streamed:
    """A request of the panel's on the app's own origin answered with frames, read as they come."""

    def __init__(self, d, inst, path):
        port = int(d.origin("terminal").rsplit(":", 1)[1])
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        self.conn.request("GET", f"/api/w/{inst.gatherer}/{inst.id}/{path}",
                          headers={"Host": f"127.0.0.1:{port}", "Origin": d.origin("terminal")})
        self.r = self.conn.getresponse()

    def frames(self):
        reader = frames.Reader()
        while True:
            chunk = self.r.read1(65536)
            if not chunk:
                return
            yield from reader.feed(chunk)

    def close(self):
        try:                                            # what reads it woken first: closing alone waits for its read
            self.conn.sock.shutdown(socket.SHUT_RDWR)
        except (AttributeError, OSError):
            pass
        self.conn.close()


class PlatformTest(HomeBase):
    def setUp(self):
        super().setUp()
        self.work = os.path.realpath(os.path.join(self.tmp.name, "work"))
        os.makedirs(self.work)
        home = os.path.join(self.tmp.name, "user")
        os.makedirs(home)
        agent = {"AG_ACTOR": "c1", "AG_PLATFORM": "http://127.0.0.1:1", "CLAUDECODE": "1",
                 "GALAXIA_AGENT": "c1", "GALAXIA_PLATFORM": "http://127.0.0.1:1",
                 "CLAUDE_CODE_SESSION_ID": "s-1", "CODEX_THREAD_ID": "t-1", "TERM_PROGRAM": "tmux", "TMUX": "x",
                 "ANTHROPIC_BASE_URL": "http://127.0.0.1:1/h/g/"}          # (its model through ag's hook server)
        env = unittest.mock.patch.dict(os.environ, {"SHELL": "/bin/sh", "HOME": home, "ENV": "", **agent, **MINE})
        env.start()                                     # what the platform, and so the app's process, is started with
        self.addCleanup(env.stop)
        self.d = Platform(apps=[FOLDER]).within(self)
        self.inst = self.d.open("terminal", "g", self.work)
        self.reading, self.outs = [], []               # the streams open, and what each said

    def tearDown(self):
        # its streams ended before the platform stops (HomeBase's): the instance closed, so its shell ends and they
        # say so -- a stream the platform is still relaying as it stops is cut off, which uvicorn logs
        if not self.d.closed and self.inst.id in [i.id for i in self.d.instances("g", "terminal")]:
            self.d.post("/api/apps/close", {"gatherer": "g", "instance": self.inst.id})
        for out in self.outs:
            out.ended.wait(10)
        for s in self.reading:
            s.close()
        super().tearDown()

    def stream(self, query="since=0"):
        s = Streamed(self.d, self.inst, f"out?{query}")
        self.reading.append(s)
        self.assertEqual((s.r.status, s.r.getheader("Content-Type")), (200, definition.FRAMES))
        out = Output(s.frames())
        self.outs.append(out)
        out.ready()
        return out

    def type(self, data: bytes):
        status, got, _ = self.d.app_ask("terminal", self.inst, "POST", "in", data,
                                        headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(status, 200, got)

    def test_a_shell_in_its_folder_streamed_typed_into_and_sized(self):
        self.assertEqual(self.inst.title, "work")
        self.assertNotIn(self.d.backend_pid("terminal"), (None, self.d.pid))           # a process of its own
        out = self.stream()
        self.assertEqual(out.first()["path"], self.work)
        self.type(b"echo m-$((40+2)); pwd\r")
        got = out.until(f"m-42\r\n{self.work}\r\n".encode())
        self.assertIn(b"echo m-$((40+2)); pwd", got)                               # echoed as typed
        status, size, _ = self.d.app_ask("terminal", self.inst, "POST", "size", {"cols": 90, "rows": 30})
        self.assertEqual((status, size), (200, {"cols": 90, "rows": 30}))
        self.type(b"echo s-$(stty size)-s\r")
        out.until(b"s-30 90-s")

    def test_its_environment_is_the_platforms_less_galaxia_and_agents(self):
        out = self.stream()
        self.type(f"'{sys.executable}' -c 'import json, os; print(\"ENV:\" + json.dumps(dict(os.environ)))'\r".encode())
        got = re.search(rb"\nENV:(\{.*\})\r\n", out.until(re.compile(rb"\nENV:\{.*\}\r\n")))
        env = json.loads(got.group(1))
        # what the app takes out of what the platform runs in: shell.DROPPED -- the agent session the platform was
        # started in (above, among it), what Galaxia set for the app's process (GALAXIA_APP, ...) --, an
        # ANTHROPIC_BASE_URL pointed at ag's hook server, and Galaxia's library, which it put first on PYTHONPATH
        self.assertEqual(sorted(set(env) & shell.DROPPED), [])
        self.assertNotIn("ANTHROPIC_BASE_URL", env)
        library = os.path.realpath(backend.LIBRARY)
        self.assertNotIn(library, [os.path.realpath(p) for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
        # what it sets: a terminal's own; and the platform's homes, `galaxia` and `ag` in it on them: Galaxia's, and
        # ag's in it (GALAXIA_HOME, AG_HOME)
        self.assertEqual((env["TERM"], env["COLORTERM"], env["SHELL"], os.path.realpath(env["PWD"])),
                         ("xterm-256color", "truecolor", "/bin/sh", self.work))
        self.assertEqual(env["GALAXIA_HOME"], self.home)
        if self.ag_home != self.home:                                      # ag's in it, before Galaxia's step 21
            self.assertEqual(env["AG_HOME"], self.ag_home)
        # and the rest is what the platform runs in, the user's own as they were -- what else is there is the
        # machine's: what a login shell's startup files add or change (/etc/profile orders PATH; Ubuntu's adds
        # XDG_DATA_DIRS), and what the platform keeps from its apps (a harness session's own variables)
        self.assertEqual(({k: env.get(k) for k in MINE}, env["HOME"]), (MINE, os.environ["HOME"]))

    def test_closing_its_instance_ends_its_shell_and_what_it_runs(self):
        out = self.stream()
        pid = pid_of(out, self.type)
        job = started(out, self.type, "(sleep 300 & echo lg-$! -lg)", "lg")    # in no group the shell signals
        self.d.post("/api/apps/close", {"gatherer": "g", "instance": self.inst.id})
        self.assertTrue(gone(pid), "the shell outlived its instance")
        self.assertTrue(gone(job), "what it ran outlived its instance")
        out.exited()

    def test_the_apps_end_ends_its_shells(self):
        out = self.stream()
        pid = pid_of(out, self.type)
        app = self.d.backend_pid("terminal")
        for s in self.reading:                                                      # (its panel gone first)
            s.close()
        self.reading = []
        self.d.close()                                                              # the platform stopped: its apps
        self.assertTrue(gone(app), "the app's process outlived the platform")
        self.assertTrue(gone(pid), "the shell outlived the app")

    def listed(self):
        return [i.id for i in self.d.instances("g", "terminal")]

    def test_a_failed_exit_is_told_its_instance_kept(self):
        out = self.stream()
        self.type(b"exit 3\r")
        self.assertEqual(out.exited()["exited"], 3)
        again = self.stream(f"since=0&shell={out.first()['shell']}")                # a panel that comes back
        self.assertEqual(again.exited()["exited"], 3)
        self.assertIn(self.inst.id, self.listed())                                  # open still, saying so

    def test_a_clean_exit_closes_its_instance(self):
        out = self.stream()
        self.type(b"exit 0\r")
        self.assertEqual(out.exited()["exited"], 0)
        if backend.CLOSE in definition.CALLS:                                       # 1.3: its instance closed
            self.assertTrue(until(lambda: self.inst.id not in self.listed()), "its instance is still open")
        else:                                                                       # 1.2: open, its panel says so
            self.assertIn(self.inst.id, self.listed())


if __name__ == "__main__":
    unittest.main()
