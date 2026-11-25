"""Terminal's backend on FakeGalaxia (galaxia_app.testing): each instance one shell, started as it opens in its folder,
a login shell; what it prints streamed and kept, so a panel that comes back draws it again; keys typed and echoed; its
size; its environment cleaned of Galaxia's and an agent's; it ended when its instance closes and when the app ends, not
when its task sleeps; its own exit told -- its instance closed where the dashboard serves instances.close, else its
panels told it exited -- and started again."""

import os
import re
import time
import unittest
import unittest.mock

from galaxia_app import Invalid, definition
from galaxia_app.testing import FakeGalaxia, hello

from galaxia_terminal import backend, shell
from helpers import FOLDER, Output, TempHome, gone, pid_of, plain_environ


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
        first = out.heads[0]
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
        shell_id, at = first.heads[0]["shell"], first.heads[-1]["at"]
        again = self.out(inst, since=0, shell=shell_id)            # a panel opened again: everything kept
        again.until(b"kept-42\r\n")
        self.assertFalse(again.heads[0]["fresh"])
        later = self.out(inst, since=at, shell=shell_id)           # one that drew up to `at`: only what came after
        self.assertEqual(later.heads[0]["reset"], False)
        self.fake.request(inst, "POST", "in", body=b"echo after-$((1+1))\r")
        got = later.until(b"after-2\r\n")
        self.assertNotIn(b"kept-42", got)
        other = self.out(inst, since=at, shell="not-this-one")     # drew another shell: this one drawn anew
        self.assertEqual(other.heads[0]["reset"], True)
        self.assertIn(b"kept-42", other.until(b"after-2\r\n"))

    def test_only_the_last_part_is_kept(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        self.fake.request(inst, "POST", "in", body=b"yes 0123456789abcdef | head -c 700000; echo; echo done-$((2+2))\r")
        out.until(b"done-4\r\n", timeout=30)
        later = self.out(inst, since=0, shell=out.heads[0]["shell"])
        later.until(b"done-4\r\n")
        self.assertTrue(later.heads[0]["reset"])                   # from the start of what is kept, not byte 0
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
        typed(b"sleep 300 & echo bg-$! -bg\r")                # ("$! " not "$!-": no history expansion in bash)
        bg = int(re.search(rb"bg-(\d+) -bg", out.until(re.compile(rb"bg-\d+ -bg"))).group(1))
        typed(b"sleep 301\r")                                   # in the foreground
        self.fake.close(inst)
        self.assertTrue(gone(pid), "the shell still runs")
        self.assertTrue(gone(bg), "its background job still runs")
        self.assertEqual(out.exited()["exited"] is not None, True)
        self.assertNotIn("instances.close", [c for c, _ in self.fake.calls])   # closed by the dashboard: not again

    def test_a_shell_that_wont_hang_up_is_killed(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        typed = self.typer(inst)
        pid = pid_of(out, typed)
        typed(b"trap '' HUP; echo trapped-$((5+5))\r")
        out.until(b"trapped-10\r\n")
        self.fake.close(inst)
        self.assertTrue(gone(pid, timeout=shell.HANG_UP_WAIT * 3))

    def test_the_apps_end_ends_every_shell(self):
        pids = []
        for _ in range(2):
            inst = self.fake.open(folder=self.work)
            out = self.out(inst)
            out.ready()
            pids.append(pid_of(out, self.typer(inst)))
        self.fake.terminal.end_all()                             # what follows galaxia.run() in its program
        for pid in pids:
            self.assertTrue(gone(pid), f"shell {pid} still runs")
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

    def test_its_exit_is_told_its_panels_where_the_dashboard_cant_close_its_instance(self):
        served = [c for c in hello()["calls"] if c != backend.CLOSE]
        fake = self.make(calls=served)
        inst = fake.open(folder=self.work)
        out = self.out(inst, fake)
        out.ready()
        self.typer(inst, fake)(b"exit 3\r")
        self.assertEqual(out.exited()["exited"], 3)
        self.assertNotIn(backend.CLOSE, [c for c, _ in fake.calls])
        self.assertIn(inst.id, fake.dashboard.instances)          # open still, its panel saying it exited
        again = self.out(inst, fake, since=0, shell=out.heads[0]["shell"])   # a panel that comes back: the same
        self.assertEqual(again.exited()["exited"], 3)
        self.assertEqual(fake.json(inst, "POST", "in", b"ls\r")[1], {"exited": 3})

    @unittest.skipUnless(backend.CLOSE in definition.CALLS, "this Galaxia's protocol has no instances.close (1.3)")
    def test_its_exit_closes_its_instance_where_the_dashboard_can(self):
        inst = self.fake.open(folder=self.work)
        out = self.out(inst)
        out.ready()
        self.typer(inst)(b"exit 0\r")
        self.assertEqual(out.exited()["exited"], 0)
        for _ in range(100):
            if backend.CLOSE in [c for c, _ in self.fake.calls]:
                break
            time.sleep(0.05)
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
        self.assertNotEqual(got["shell"], out.heads[0]["shell"])
        again = self.out(inst, fake, since=out.heads[-1]["at"], shell=out.heads[0]["shell"])
        self.assertEqual((again.heads[0]["shell"], again.heads[0]["reset"]), (got["shell"], True))
        again.ready()
        self.typer(inst, fake)(b"echo s-$(stty size)-s\r")
        again.until(b"s-20 70-s")

    def test_a_shell_its_backend_doesnt_have_is_started_as_its_panel_asks(self):
        inst = self.fake.open(folder=self.work)
        self.fake.terminal.close(self.fake.galaxia.at(inst))     # as after the app's process started again
        out = self.out(inst, since=1234, shell="the-one-before", cols=81, rows=21)
        out.ready()
        self.assertTrue(out.heads[0]["reset"])
        self.typer(inst)(b"echo s-$(stty size)-s\r")
        out.until(b"s-21 81-s")

    def test_where_it_starts(self):
        inst = self.fake.open()                                    # no folder: the home folder
        self.assertEqual(inst.title, "~")
        with unittest.mock.patch.dict(os.environ, {"HOME": self.home_dir}):
            os.makedirs(os.path.join(self.home_dir, "proj"))
            # the new-tab page names its directory as it shows it, ~/proj, which the dashboard takes from its own folder
            inst = self.fake.open(folder=os.path.join(self.work, "~", "proj"))
            out = self.out(inst)
            out.ready()
            self.assertEqual((inst.title, out.heads[0]["path"]), ("proj", "~/proj"))
        with self.assertRaises(Exception) as caught:               # a folder that isn't there: not opened
            self.fake.open(folder=os.path.join(self.dir, "gone"))
        self.assertIn("no folder", str(caught.exception))


class EnvironmentTest(unittest.TestCase):
    """shell.environment: what a shell runs in, from the app process's environment."""

    def test_what_galaxia_put_first_for_the_app_is_taken_out(self):
        app = "/apps/terminal"
        env = shell.environment({"PATH": f"{app}/.venv/bin:/usr/bin", "VIRTUAL_ENV": f"{app}/.venv",
                                 "PYTHONPATH": "/galaxia/lib", "HOME": "/h"}, "/w", "/bin/zsh", "/galaxia/lib", app)
        self.assertEqual(env, {"PATH": "/usr/bin", "HOME": "/h", "TERM": "xterm-256color", "COLORTERM": "truecolor",
                               "PWD": "/w", "SHELL": "/bin/zsh"})

    def test_the_users_own_are_kept(self):
        env = shell.environment({"PATH": "/mine/bin:/usr/bin", "VIRTUAL_ENV": "/mine/venv", "PYTHONPATH": "/mine",
                                 "ANTHROPIC_BASE_URL": "http://localhost:4000/v1"}, "/w", "/bin/sh", "/galaxia/lib",
                                "/apps/terminal")
        self.assertEqual((env["PATH"], env["VIRTUAL_ENV"], env["PYTHONPATH"], env["ANTHROPIC_BASE_URL"]),
                         ("/mine/bin:/usr/bin", "/mine/venv", "/mine", "http://localhost:4000/v1"))

    def test_an_agents_hook_server_is_left_out(self):
        for url in ("http://127.0.0.1:4118/h/demo/", "http://localhost:9/l/50000/v1"):
            self.assertNotIn("ANTHROPIC_BASE_URL", shell.environment({"ANTHROPIC_BASE_URL": url}, "/w", "/bin/sh"))
        self.assertIn("ANTHROPIC_BASE_URL",
                      shell.environment({"ANTHROPIC_BASE_URL": "https://api.anthropic.com/h/x"}, "/w", "/bin/sh"))

    def test_login_shell(self):
        self.assertEqual(shell.login_shell({"SHELL": "/bin/sh"}), "/bin/sh")
        theirs = shell.login_shell({"SHELL": "relative/sh"})         # not a path to run: the account's
        self.assertTrue(os.path.isabs(theirs) and os.access(theirs, os.X_OK))


if __name__ == "__main__":
    unittest.main()
