# Terminal

Your own shell in a folder, beside your actors: your login shell, started where a new actor there would start (the
new-tab page's directory, or an actor's own when you add it to one), in a panel drawn by
[xterm.js](https://xtermjs.org) with the dashboard's terminal colours, light or dark. Close its panel and the shell
runs on; open it again and it draws what the shell printed. Close the Terminal and its shell is hung up, with
everything it runs, as a terminal window's is. It has no tools and tells agents nothing: it is yours.

An app of [Galaxia](https://github.com/szeighami/Galaxia) (`app.toml`: what it is, what it may do). Its backend is the
Python package `galaxia_terminal` (`python -m galaxia_terminal.backend`), its panel `panel/`.

## Install

From Galaxia's Apps page, or:

```sh
ag apps install https://github.com/szeighami/galaxia-terminal
```

Galaxia shows what the app may do and asks before it installs it.

## How it works

Each instance is one shell. The backend starts it as the instance opens -- your login shell (`$SHELL`, else your
account's), as a login shell, in the instance's folder, in a pseudo-terminal of its own -- in the environment the app
was started in, less what ties it to Galaxia or to an agent: Galaxia's own variables for the app's process
(`GALAXIA_APP`, ...) and the paths it put first for it, an agent's (`AG_ACTOR`, `AG_DASHBOARD`), a harness session's
(Claude Code's, `CODEX_THREAD_ID`), and the dashboard's own terminal's (`galaxia_terminal/shell.py`; its tests check
a real dashboard's app process passes a shell nothing of Galaxia's, and nothing of yours is lost). It keeps the last
512 KB the shell printed, so a panel that comes back draws it.

The panel reads what the shell prints as a stream of frames (`galaxia.stream`), sends what you type or paste as bytes,
and its size as it changes. Out of sight (a tab not shown) it lets its stream go, and reads on from where it was when
shown again. Esc, and Ctrl keys a shell uses, are the shell's; the dashboard's own keys (⌃Tab, and ⌘ keys the terminal
leaves alone) go to the dashboard.

When its Terminal is closed, and when the app's process ends, the shell is hung up as a terminal window closed hangs
up its own: its terminal goes, so the shell reads its end, and every process of its session (its pseudo-terminal's) --
its jobs, whatever process group each is in -- is sent SIGHUP (and SIGCONT, for one stopped). Nothing is killed: what
ignores the hang-up (a job run with `nohup`) runs on, as does what left the session (`setsid`, a daemon, tmux's
server). A task closed leaves it running. When the shell exits by itself with status 0, the Terminal closes, as a
terminal window does on a clean exit, where Galaxia lets an app close its instance (`instances.close`, protocol 1.3);
when it fails (another status, or a signal), and on a Galaxia without that, the panel shows how it ended, with **Start
again**.

## Develop

A venv with Galaxia and this app installed (Python 3.11 or newer), and the panel's and browser tests' Node packages
(Node 22, pnpm through corepack):

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install "galaxia[dashboard] @ git+https://github.com/szeighami/Galaxia"   # or: pip install -e "../Galaxia[dashboard]"
pip install -e .
corepack pnpm install --frozen-lockfile
corepack pnpm exec playwright install chromium firefox webkit
```

Galaxia installed with `-e` from a checkout builds its dashboard's page when the dashboard first starts; build it once
before the browser tests: `python -m application_layer.server.page_build`. To try the app in a dashboard of your
own, add the folder holding this one to `AG_APPS_PATH` and restart the dashboard.

The panel's terminal is xterm.js and its add-ons (fit, WebGL, web links), at the versions in `package.json` -- xterm.js
the one Galaxia's own page uses -- bundled into `panel/vendor/` and committed. After changing one, build it again and
commit what changed (CI checks the bundle matches):

```sh
corepack pnpm build
```

## Test

With the venv active (Galaxia's `application_layer/testing/README.md` says how each works):

```sh
python -m unittest discover -s tests                                              # its Python tests
python -m galaxia_app.conformance --app . -- python -m galaxia_terminal.backend   # its backend against the protocol
python -m application_layer.testing.lint_panels                                   # its panel, linted
corepack pnpm e2e                                                                 # its browser tests: Chromium, Firefox, WebKit
```

`corepack pnpm e2e --project=firefox` runs one engine; `GALAXIA_E2E_PORT` sets the test dashboard's port. The Python
tests run plain `/bin/sh` shells in homes of their own; the browser tests run your own login shell.

## CI

`.github/workflows/tests.yml` runs all of these on each pull request and push to `main` (and by hand, against a
Galaxia branch if given), and checks the panel's bundle is built from `package.json`'s versions. Galaxia's repository
is private, so CI checks it out with a deploy key:

1. `ssh-keygen -t ed25519 -N "" -C galaxia-terminal-ci -f galaxia_deploy_key`
2. In szeighami/Galaxia, Settings > Deploy keys: add `galaxia_deploy_key.pub`, read-only.
3. Here, Settings > Secrets and variables > Actions: a secret `GALAXIA_DEPLOY_KEY` holding `galaxia_deploy_key` (the
   private key). Then delete both files.

Galaxia depends on ag (szeighami/ag, private too), which pip fetches over SSH as Galaxia is installed, so CI
has a deploy key of it as well, the same way:

4. `ssh-keygen -t ed25519 -N "" -C galaxia-terminal-ag-ci -f ag_deploy_key`
5. In szeighami/ag, Settings > Deploy keys: add `ag_deploy_key.pub`, read-only.
6. Here, Settings > Secrets and variables > Actions: a secret `AG_DEPLOY_KEY` holding `ag_deploy_key` (the private
   key). Then delete both files.

With either secret missing, a run says so in a notice and runs no tests.
