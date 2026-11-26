"""Terminal's backend on FakeGalaxia (galaxia_app.testing): each instance one shell, started as it opens in its folder,
a login shell; what it prints streamed and kept, so a panel that comes back draws it again; keys typed and echoed; its
size; its environment cleaned of Galaxia's and an agent's; it hung up, with everything it runs, as a terminal window
closed hangs up its own, when its instance closes and when the app ends, not when its task sleeps; its own exit told --
a clean one closes its instance where the dashboard serves instances.close, a failed one leaves it open, its panels
told how it ended -- and started again. And the processes of a session (shell.session), read from Linux's /proc -- a
made-up one, so on any system -- and from ps."""

import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

from galaxia_app import Invalid, definition
from galaxia_app.testing import FakeGalaxia, hello

from galaxia_terminal import backend, shell
from helpers import FOLDER, Output, TempHome, gone, pid_of, plain_environ, started

#: A program that leaves the terminal's session (as a daemon does: forked, setsid) and runs on, its pid printed first.
LEAVES = ("import os, time; os.fork() and os._exit(0); os.setsid(); print(\"lf-%d -lf\" % os.getpid(), flush=True); "
          "n = os.open(os.devnull, os.O_RDWR); [os.dup2(n, fd) for fd in (0, 1, 2)]; time.sleep(300)")


def stopped(pid: int, timeout: float = 10.0) -> bool:
    """Whether process `pid` is stopped (its state T), within `timeout` seconds."""
    end = time.time() + timeout
    while time.time() < end:
        got = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if got.startswith("T"):
            return True
        time.sleep(0.05)
    return False


def end_left(pid: int, sid: int) -> None:
    """Process `pid` killed if it still runs in session `sid` (what a test left running on purpose)."""
    try:
        if os.getsid(pid) == sid:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


class TerminalTest(TempHome):
    def setUp(self):
        super().setUp()
        self.env = plain_environ(self.home_dir, KEEP_ME="yes")
        self.fake = self.make()

    def make(self, calls=None):
        held = []
        fake = FakeGalaxia(lambda g: held.append(backend.setup(g, self.env)), folder=FOLDER, calls=calls)
        fake.terminal = held[0]
        self.addCleanup(fake.terminal.end_all)
        self.addCleanup(fake.close)
        return fake

    def out(self, inst, fake=None, **query):
        r = (fake or self.fake).request(inst, "GET", "out", {k: str(v) for k, v in query.items()})
        self.assertEqual((r.status, r.headers["Content-Type"]), (200, definition.FRAMES))
        return Output(r.stream)

    def typer(self, inst, fake=None):
        return lambda data: (fake or self.fake).request(inst, "POST", "in", body=data)

    def test_a_login_shell_in_the_instance_folder_its_keys_echoed(self):
        inst = self.fake.open(folder=self.work)
        self.assertEqual(inst.title, "work")
        out = self.out(inst)
        out.ready()
        first = out.first()
        self.assertEqual((first["path"], first["fresh"], first["at"] >= 0), (self.work, True, True))
        self.fake.request(inst, "POST", "in", body=b"echo m-$((40+2)) $0; pwd\r")
        got = out.until(re.compile(rb"m-42 \S+\r\n"))
        self.assertIn(b"echo m-$((40+2))", got)                  # what was typed, echoed by the terminal
        self.assertRegex(got, rb"m-42 -sh\r\n")                    # a login shell: "-sh"
        out.until(f"\r\n{self.work}\r\n".encode())

    def test_what_it_printed_is_kept_for_a_panel_that_comes_back(self):
        inst = self.fake.open(folder=self.work)
        first = self.out(inst)
        first.ready()
        self.fake.request(inst, "POST", "in", body=b"echo kept-$((6*7))\r")
        first.until(b"kept-42\r\n")
        shell_id, at = first.first()["shell"], first.heads[-1]["at"]
        again = self.out(inst, since=0, shell=shell_id)            # a panel opened again: everything kept
        again.until(b"kept-42\r\n")
        self.assertFalse(again.first()["fresh"])
        later = self.out(inst, since=at, shell=shell_id)           # one that drew up to `at`: only what came after
        self.assertEqual(later.first()["reset"], False)
        self.fake.request(inst, "POST", "in", body=b"echo after-$((1+1))\r")
        got = later.until(b"after-2\r\n")
        self.assertNotIn(b"kept-42", got)
        other = self.out(inst, since=at, shell="not-this-one")     # drew another shell: this one drawn anew
        self.assertEqual(other.first()["reset"], True)
        self.assertIn(b"kept-42", other.until(b"after-2\r\n"))

    def test_only_the_last_part_is_kept(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        self.fake.request(inst, "POST", "in", body=b"yes 0123456789abcdef | head -c 700000; echo; echo done-$((2+2))\r")
        out.until(b"done-4\r\n", timeout=30)
        later = self.out(inst, since=0, shell=out.first()["shell"])
        later.until(b"done-4\r\n")
        self.assertTrue(later.first()["reset"])                   # from the start of what is kept, not byte 0
        self.assertLessEqual(len(later.out), shell.KEEP)

    def test_its_size(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        self.assertEqual(self.fake.json(inst, "POST", "size", {"cols": 99, "rows": 33}), (200, {"cols": 99, "rows": 33}))
        self.fake.request(inst, "POST", "in", body=b"echo s-$(stty size)-s\r")
        out.until(b"s-33 99-s")
        self.assertEqual(self.fake.json(inst, "POST", "size", {"cols": 3, "rows": 9000}), (200, {"cols": 20, "rows": 200}))
        status, got = self.fake.json(inst, "POST", "size", {"cols": "wide"})
        self.assertEqual((status, got["error"]), (400, "invalid"))

    def test_its_environment_has_nothing_of_galaxia_nor_of_an_agent(self):
        self.env.update({name: "x" for name in shell.DROPPED})
        self.env.update({
            "ANTHROPIC_BASE_URL": "http://127.0.0.1:4118/h/g/",         # an agent's model, through ag's hook server
            "PYTHONPATH": os.pathsep.join([backend.LIBRARY, "/theirs"]),  # Galaxia's galaxia_app first, for the app
            "TERM": "dumb",
        })
        fake = self.make()
        inst = fake.open(folder=self.work)
        out = self.out(inst, fake)
        out.ready()
        fake.request(inst, "POST", "in", body=b"env | sort | sed 's/^/ENV:/'; echo env-$((3*3))-done\r")
        lines = [ln for ln in out.until(b"env-9-done\r\n").decode().split("\r\n") if ln.startswith("ENV:")]
        env = dict(ln[4:].split("=", 1) for ln in lines if "=" in ln)
        self.assertEqual(sorted(set(env) & shell.DROPPED), [])
        self.assertNotIn("ANTHROPIC_BASE_URL", env)
        self.assertEqual(env["PYTHONPATH"], "/theirs")
        self.assertEqual((env["KEEP_ME"], env["TERM"], env["COLORTERM"], env["SHELL"]),
                         ("yes", "xterm-256color", "truecolor", "/bin/sh"))
        self.assertEqual(os.path.realpath(env["PWD"]), self.work)

    def test_closing_the_instance_ends_its_shell_and_what_it_runs(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        typed = self.typer(inst)
        pid = pid_of(out, typed)
        runs = {
            "a background job": started(out, typed, "sleep 300 & echo bg-$! -bg", "bg"),   # a group of its own
            "a stopped job": started(out, typed, "sh -c 'kill -STOP $$; exec sleep 301' & echo st-$! -st", "st"),
            "one the shell let go of": started(out, typed, "(sleep 302 & echo lg-$! -lg)", "lg"),   # no job of its
        }
        stays = {                                               # as a terminal window closed leaves them
            "one run with nohup": started(out, typed, "nohup sleep 303 </dev/null >/dev/null 2>&1 & echo nh-$! -nh",
                                          "nh"),                # deaf to the hang-up
            "one that left its session": started(out, typed, f"'{sys.executable}' -c '{LEAVES}'", "lf"),
        }
        for job in stays.values():
            self.addCleanup(end_left, job, os.getsid(job))
        self.assertTrue(stopped(runs["a stopped job"]), "it didn't stop")   # (stopped as it runs, not as it starts)
        typed(b"sleep 304\r")                                   # in the foreground
        self.fake.close(inst)
        self.assertTrue(gone(pid), "the shell still runs")
        for what, job in runs.items():
            self.assertTrue(gone(job), f"{what} still runs")
        for what, job in stays.items():
            self.assertFalse(gone(job, timeout=0.5), f"{what} was ended")
        self.assertEqual(out.exited()["exited"] is not None, True)
        self.assertNotIn("instances.close", [c for c, _ in self.fake.calls])   # closed by the dashboard: not again

    def test_a_shell_deaf_to_the_hang_up_ends_as_its_terminal_goes(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        typed = self.typer(inst)
        pid = pid_of(out, typed)
        typed(b"trap '' HUP; echo trapped-$((5+5))\r")
        out.until(b"trapped-10\r\n")
        self.fake.close(inst)
        self.assertTrue(gone(pid), "the shell still runs")         # its terminal gone: it read its end

    def test_the_apps_end_ends_every_shell(self):
        pids = []
        for _ in range(2):
            inst = self.fake.open(folder=self.work)
            out = self.out(inst)
            out.ready()
            typed = self.typer(inst)
            pids += [pid_of(out, typed), started(out, typed, "(sleep 300 & echo lg-$! -lg)", "lg")]
        self.fake.terminal.end_all()                             # what follows galaxia.run() in its program
        for pid in pids:
            self.assertTrue(gone(pid), f"{pid} still runs")
        self.assertRaises(Invalid, self.fake.terminal.start, self.fake.galaxia.at(inst))   # and none started after

    def test_a_task_closed_leaves_its_shell_running(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        pid = pid_of(out, self.typer(inst))
        self.fake.sleep(inst)
        self.assertFalse(gone(pid, timeout=0.5))
        self.typer(inst)(b"echo still-$((8+1))\r")
        out.until(b"still-9\r\n")

    def ended(self, fake, inst, typed: bytes) -> Output:
        """`typed` into the instance's shell, which ends -> what its stream said, once the app has done what it does as
        the shell ends (on_end, in the shell's reader, which ends after it)."""
        out = self.out(inst, fake)
        out.ready()
        held = fake.terminal.shells[inst.id]
        self.typer(inst, fake)(typed)
        out.exited()
        held.reader.join(10)
        return out

    def test_a_failed_exit_leaves_its_instance_open_its_panels_told(self):
        for typed, code in ((b"exit 3\r", 3), (b"kill -9 $$\r", -signal.SIGKILL)):   # a status, a signal
            inst = self.fake.open(folder=self.work)
            out = self.ended(self.fake, inst, typed)
            self.assertEqual(out.exited()["exited"], code)
            self.assertNotIn(backend.CLOSE, [c for c, _ in self.fake.calls])
            self.assertIn(inst.id, self.fake.dashboard.instances)    # open still, its panel saying how it ended
            again = self.out(inst, since=0, shell=out.first()["shell"])   # a panel that comes back: the same
            self.assertEqual(again.exited()["exited"], code)
            self.assertEqual(self.fake.json(inst, "POST", "in", b"ls\r")[1], {"exited": code})

    def test_any_exit_leaves_its_instance_open_where_the_dashboard_cant_close_it(self):
        fake = self.make(calls=[c for c in hello()["calls"] if c != backend.CLOSE])
        inst = fake.open(folder=self.work)
        self.assertEqual(self.ended(fake, inst, b"exit 0\r").exited()["exited"], 0)
        self.assertNotIn(backend.CLOSE, [c for c, _ in fake.calls])
        self.assertIn(inst.id, fake.dashboard.instances)

    @unittest.skipUnless(backend.CLOSE in definition.CALLS, "this Galaxia's protocol has no instances.close (1.3)")
    def test_a_clean_exit_closes_its_instance_where_the_dashboard_can(self):
        inst = self.fake.open(folder=self.work)
        self.assertEqual(self.ended(self.fake, inst, b"exit 0\r").exited()["exited"], 0)
        self.assertEqual([a["instance"] for c, a in self.fake.calls if c == backend.CLOSE], [inst.id])

    def test_a_shell_that_ended_is_started_again(self):
        fake = self.make(calls=[c for c in hello()["calls"] if c != backend.CLOSE])
        inst = fake.open(folder=self.work)
        out = self.out(inst, fake)
        out.ready()
        self.typer(inst, fake)(b"exit 0\r")
        out.exited()
        status, got = fake.json(inst, "POST", "start", {"cols": 70, "rows": 20})
        self.assertEqual((status, got["path"]), (200, self.work))
        self.assertNotEqual(got["shell"], out.first()["shell"])
        again = self.out(inst, fake, since=out.heads[-1]["at"], shell=out.first()["shell"])
        self.assertEqual((again.first()["shell"], again.first()["reset"]), (got["shell"], True))
        again.ready()
        self.typer(inst, fake)(b"echo s-$(stty size)-s\r")
        again.until(b"s-20 70-s")

    def test_a_shell_its_backend_doesnt_have_is_started_as_its_panel_asks(self):
        inst = self.fake.open(folder=self.work)
        self.fake.terminal.close(self.fake.galaxia.at(inst))     # as after the app's process started again
        out = self.out(inst, since=1234, shell="the-one-before", cols=81, rows=21)
        out.ready()
        self.assertTrue(out.first()["reset"])
        self.typer(inst)(b"echo s-$(stty size)-s\r")
        out.until(b"s-21 81-s")

    def test_where_it_starts(self):
        inst = self.fake.open()                                    # no folder: the home folder
        self.assertEqual(inst.title, "~")
        with unittest.mock.patch.dict(os.environ, {"HOME": self.home_dir}):
            os.makedirs(os.path.join(self.home_dir, "proj"))
            # (a defence: the new-tab page names its directory as it shows it, ~/proj, which a dashboard older than
            # Galaxia f213e639 took as a path from its own folder)
            inst = self.fake.open(folder=os.path.join(self.work, "~", "proj"))
            out = self.out(inst)
            out.ready()
            self.assertEqual((inst.title, out.first()["path"]), ("proj", "~/proj"))
        with self.assertRaises(Exception) as caught:               # a folder that isn't there: not opened
            self.fake.open(folder=os.path.join(self.dir, "gone"))
        self.assertIn("no folder", str(caught.exception))


class SessionTest(unittest.TestCase):
    """shell.session: the processes of a session still running -- on Linux from /proc, elsewhere from ps."""

    def test_from_proc(self):                                    # a made-up /proc: each process's stat
        stats = {
            "101": "101 (sh) S 1 101 101 34816 101 4194560 0 0",            # the session's leader
            "102": "102 (sleep) S 101 102 101 34816 104 1077936128 0 0",    # a job: a group of its own
            "103": "103 (a (b) c) R 101 103 101 34816 104 4194304 0 0",     # its name with spaces and ")"
            "104": "104 (sleep) Z 102 102 101 34816 104 4227084 0 0",       # ended, not reaped
            "105": "105 (other) S 1 105 105 0 -1 4194560 0 0",              # another session
            "106": "",                                                      # ended as it was read
        }
        with tempfile.TemporaryDirectory() as proc:
            for name in ("self", "net", "107"):                  # not a process, or one gone (no stat)
                os.makedirs(os.path.join(proc, name))
            for pid, stat in stats.items():
                os.makedirs(os.path.join(proc, pid))
                with open(os.path.join(proc, pid, "stat"), "w") as fh:
                    fh.write(stat + "\n")
            with unittest.mock.patch.object(shell, "PROC", proc):
                self.assertEqual(sorted(shell.session(101)), [101, 102, 103])
                self.assertEqual(shell.session(105), [105])

    def test_from_ps_and_from_this_system(self):
        leader = subprocess.Popen(["/bin/sh", "-c", "sleep 30 & echo $!; wait"], stdout=subprocess.PIPE,
                                  start_new_session=True, text=True)
        self.addCleanup(leader.wait)
        self.addCleanup(os.killpg, leader.pid, signal.SIGKILL)
        self.addCleanup(leader.stdout.close)
        job = int(leader.stdout.readline())
        with unittest.mock.patch.object(shell, "PROC", os.path.join(tempfile.gettempdir(), "no-such-proc")):
            self.assertEqual(sorted(shell.session(leader.pid)), sorted([leader.pid, job]))
        self.assertEqual(sorted(shell.session(leader.pid)), sorted([leader.pid, job]))   # /proc where there is one
        self.assertEqual(shell.session(os.getsid(0)).count(os.getpid()), 1)


if __name__ == "__main__":
    unittest.main()
