"""What a shell runs in (shell.py's `environment`): the app process's environment, less what ties it to Galaxia or to an
agent, and a terminal's own. The app may import only galaxia_app, so it names those itself (shell.DROPPED); these say
what each list holds and how the paths Galaxia puts first for the app are taken out, on made-up environments. That a
real platform's app process gives a shell nothing of Galaxia's, and loses nothing of the user's, is
test_terminal_platform.py's `test_its_environment_is_the_platforms_less_galaxia_and_agents`."""

import os
import unittest

import galaxia_app
from galaxia_app.app import CLOCK_ENV, NAME_ENV

from galaxia_terminal import backend, shell


class ListsTest(unittest.TestCase):
    def test_what_galaxia_sets_for_an_app_is_left_out(self):
        self.assertLessEqual({NAME_ENV, CLOCK_ENV, "PYTHONUNBUFFERED"}, shell.DROPPED)

    def test_an_agents_and_a_harness_sessions_are_left_out(self):
        self.assertLessEqual({"GALAXIA_AGENT", "GALAXIA_PLATFORM", "AG_ACTOR", "AG_PLATFORM", "CLAUDECODE",
                              "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID"},
                             shell.DROPPED)

    def test_the_platforms_own_terminal_is_left_out(self):
        self.assertLessEqual({"TMUX", "TERM_PROGRAM", "TERM_SESSION_ID", "ITERM_SESSION_ID", "OLDPWD"}, shell.DROPPED)

    def test_the_backend_knows_galaxias_library_and_its_own_folder(self):
        self.assertEqual(os.path.dirname(os.path.abspath(galaxia_app.__file__)),
                         os.path.join(backend.LIBRARY, "galaxia_app"))
        self.assertTrue(os.path.isfile(os.path.join(backend.APP_FOLDER, "app.toml")))


class EnvironmentTest(unittest.TestCase):
    def test_every_name_dropped_is_left_out(self):
        env = shell.environment({**{name: "x" for name in shell.DROPPED}, "HOME": "/h"}, "/w", "/bin/sh")
        self.assertEqual(env, {"HOME": "/h", "TERM": "xterm-256color", "COLORTERM": "truecolor", "PWD": "/w",
                               "SHELL": "/bin/sh"})

    def test_what_galaxia_put_first_for_the_app_is_taken_out(self):
        app = "/apps/terminal"                                     # in an environment of its own: <app>/.venv
        env = shell.environment({"PATH": f"{app}/.venv/bin:/usr/bin", "VIRTUAL_ENV": f"{app}/.venv",
                                 "PYTHONPATH": "/galaxia/lib", "HOME": "/h"}, "/w", "/bin/zsh", "/galaxia/lib", app)
        self.assertEqual(env, {"PATH": "/usr/bin", "HOME": "/h", "TERM": "xterm-256color", "COLORTERM": "truecolor",
                               "PWD": "/w", "SHELL": "/bin/zsh"})
        env = shell.environment({"PYTHONPATH": os.pathsep.join(["/galaxia/lib", "/theirs"])}, "/w", "/bin/sh",
                                "/galaxia/lib", app)               # on Galaxia's Python: its library first
        self.assertEqual(env["PYTHONPATH"], "/theirs")

    def test_the_users_own_are_kept(self):
        env = shell.environment({"PATH": "/mine/bin:/usr/bin", "VIRTUAL_ENV": "/mine/venv", "PYTHONPATH": "/mine",
                                 "ANTHROPIC_BASE_URL": "http://localhost:4000/v1", "TERM": "dumb"}, "/w", "/bin/sh",
                                "/galaxia/lib", "/apps/terminal")
        self.assertEqual((env["PATH"], env["VIRTUAL_ENV"], env["PYTHONPATH"], env["ANTHROPIC_BASE_URL"], env["TERM"]),
                         ("/mine/bin:/usr/bin", "/mine/venv", "/mine", "http://localhost:4000/v1", "xterm-256color"))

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
