"""What a shell's environment leaves out (shell.py's DROPPED, and the paths Galaxia puts first), held to Galaxia's own
lists: the app may import only galaxia_app, so it names them itself, and these tests -- which may import the rest of the
Galaxia installed -- say when Galaxia's lists grow. What the dashboard's page left out of its shells (agent_layer's
`without_agent`, home_kit's ptys.OUTER_TERMINAL), and what the dashboard adds for an app's process
(application_layer/dashboard/apps/process.py's `environment`): a shell started from it runs in the environment the app
was started from, less what ties it to an agent -- AG_HOME, the dashboard's home, kept, as the page's shells had it."""

import os
import tempfile
import unittest

from galaxia_terminal import backend, shell


class GalaxiaListsTest(unittest.TestCase):
    def test_every_harness_session_variable_galaxia_knows_is_left_out(self):
        from agent_layer.runtime.launch import PARENT_SESSION
        self.assertEqual(sorted(set(PARENT_SESSION) - set(shell.HARNESS)), [])

    def test_an_agents_own_variables_are_left_out(self):
        from agent_layer.api.environment import ACTOR_VAR, DASHBOARD_VAR
        self.assertEqual(set(shell.AGENT), {ACTOR_VAR, DASHBOARD_VAR})
        from ag.cli.actors import ACTOR_VARS                    # what `ag actors` reads an agent by
        self.assertEqual(sorted(set(ACTOR_VARS) - set(shell.DROPPED)), [])

    def test_the_dashboards_own_terminal_is_left_out(self):
        from home_kit.ptys import OUTER_TERMINAL
        self.assertEqual(sorted(set(OUTER_TERMINAL) - set(shell.OUTER_TERMINAL)), [])
        self.assertIn("OLDPWD", shell.OUTER_TERMINAL)

    def test_galaxia_apps_own_variables_are_left_out(self):
        from galaxia_app.app import CLOCK_ENV, NAME_ENV
        self.assertLessEqual({NAME_ENV, CLOCK_ENV}, set(shell.GALAXIA))

    def check_undone(self, folder, base):
        """What the dashboard starts an app's process with, from `base`: a shell's environment made from it is `base`
        again, but for AG_HOME and a terminal's own."""
        from application_layer.dashboard.apps import process
        started = process.environment("terminal", folder, base)
        library = process.library_root()
        got = shell.environment(started, "/w", "/bin/sh", library, folder)
        terminal = {**shell.TERMINAL, "PWD": "/w", "SHELL": "/bin/sh"}
        self.assertEqual({k: v for k, v in got.items() if k not in terminal and k != "AG_HOME"}, base)
        self.assertEqual(got["AG_HOME"], started["AG_HOME"])

    def test_what_the_dashboard_adds_for_an_app_on_its_own_python_is_undone(self):
        with tempfile.TemporaryDirectory() as folder:
            self.check_undone(folder, {"PATH": "/usr/bin:/bin", "PYTHONPATH": "/theirs", "HOME": "/h", "LANG": "C"})
            self.check_undone(folder, {"PATH": "/usr/bin:/bin", "HOME": "/h"})

    def test_what_the_dashboard_adds_for_an_app_in_its_own_environment_is_undone(self):
        with tempfile.TemporaryDirectory() as folder:
            os.makedirs(os.path.join(folder, ".venv", "bin"))
            open(os.path.join(folder, ".venv", "bin", "python"), "w").close()
            self.check_undone(folder, {"PATH": "/usr/bin:/bin", "HOME": "/h"})

    def test_an_agent_session_the_dashboard_was_started_in_is_left_out(self):
        from application_layer.dashboard.apps import process
        with tempfile.TemporaryDirectory() as folder:
            base = {"PATH": "/usr/bin", "AG_ACTOR": "c1", "AG_DASHBOARD": "http://127.0.0.1:4200",
                    "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "s", "CODEX_THREAD_ID": "t", "TERM_PROGRAM": "tmux"}
            got = shell.environment(process.environment("terminal", folder, base), "/w", "/bin/sh",
                                    process.library_root(), folder)
            self.assertEqual(sorted(set(got) & set(base)), ["PATH"])

    def test_the_backend_knows_galaxias_library_and_its_own_folder(self):
        import galaxia_app
        self.assertTrue(os.path.isdir(os.path.join(backend.LIBRARY, "galaxia_app")))
        self.assertEqual(os.path.realpath(galaxia_app.__file__).startswith(os.path.realpath(backend.LIBRARY)), True)
        self.assertTrue(os.path.isfile(os.path.join(backend.APP_FOLDER, "app.toml")))


if __name__ == "__main__":
    unittest.main()
