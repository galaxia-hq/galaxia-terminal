"""Terminal's backend: a plain program written with galaxia_app (`setup(galaxia)`, `connect()`, `galaxia.run()`), its
manifest's command (`python -m galaxia_terminal.backend`). Each instance is one shell (shell.py's Shell): the user's
login shell, started as the instance opens, in the instance's folder -- where a new agent there would start, as the page
opens one -- in a pseudo-terminal of its own. Its panel reads what it prints, types into it and sizes it:

    GET  out?since=N&shell=S&cols=C&rows=R
                                     what it printed after byte N, then as it prints (Response.stream's frames): each
                                     head {at, reset} and its bytes -- `at` where they end, `reset` when they start
                                     further back than N (the start of what is kept: the panel draws it anew); the
                                     first head also {shell, path, fresh} (the shell's id -- one other than S, the one
                                     the panel drew, is drawn anew from its start --, its folder, ~ for the home, and
                                     whether it is the shell's first panel); its end a head {at, exited} (its exit
                                     code), no bytes. A shell the backend doesn't have (its process started again since
                                     the instance opened) is started first, at C x R.
    POST in                          what was typed or pasted: the body's bytes, as they came (a raw route)
    POST size {cols, rows}           its terminal's size
    POST start {cols, rows}          a shell that ended started again, in the same folder -> {shell, path}

The shell is hung up, as a terminal window closed hangs up its own -- it and every process of its session (shell.py's
Shell): what is deaf to the hang-up runs on -- when its instance closes, and when the app's process ends (after
`galaxia.run()`, or on SIGTERM). When it exits by itself, cleanly (status 0), the app closes its instance
(`instances.close`, protocol 1.3) where the dashboard offers it, as a terminal window closes on a clean exit; else (a
failure: another status, or a signal), and on a dashboard without it, the instance stays, its panel showing how the
shell ended, with Start again. A task closed (the instance put to sleep) leaves it running: it comes back as it was."""

import os
import signal
import threading
import time
from typing import Any, Dict, Optional

import galaxia_app
from galaxia_app import GalaxiaError, Invalid, Response, connect

from . import shell as shells

#: The app's own folder (its app.toml's): its environment, if it has one, is <it>/.venv.
APP_FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: The folder the galaxia_app it runs on is in: what Galaxia puts first on PYTHONPATH for an app on its own Python.
LIBRARY = os.path.dirname(os.path.dirname(os.path.abspath(galaxia_app.__file__)))
#: The call that closes an instance (protocol 1.3), used only where the dashboard says it serves it.
CLOSE = "instances.close"
WAIT = 25.0                       # seconds a stream waits for output before it looks again whether it is still read
SIZE = (120, 32)                  # a shell's size until its panel says (the page's own default)


def tilde(path: str) -> str:
    """`path` as a person reads it: the home folder as ~."""
    home = os.path.expanduser("~")
    if path == home:
        return "~"
    return "~" + path[len(home):] if path.startswith(home.rstrip(os.sep) + os.sep) else path


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class Follow:
    """A panel's stream of what its shell prints (the items of `out`'s Response.stream): from byte `since`, each frame
    as it prints, then its end. `close()` -- the panel gone, its stream cancelled -- stops it waiting."""

    def __init__(self, shell: shells.Shell, since: int, first: Dict[str, Any], anew: bool = False):
        self.shell, self.at, self.first = shell, since, dict(first)
        self.anew = anew                         # its first frame drawn anew (the panel drew another shell)
        self.started = False
        self.stopped = False
        self.told_end = False

    def __iter__(self) -> "Follow":
        return self

    def __next__(self):
        while not self.stopped:
            data, end, reset, exited = self.shell.after(self.at, WAIT if self.started else 0)
            if not self.started or data:
                head = {"at": end, "reset": reset or (self.anew and not self.started),
                        **({} if self.started else self.first)}
                self.started, self.at = True, end
                return head, data
            if exited is not None:
                if self.told_end:
                    break
                self.told_end = True
                return {"at": end, "exited": exited}, None
        raise StopIteration

    def close(self) -> None:
        self.stopped = True
        with self.shell.changed:
            self.shell.changed.notify_all()


class Terminal:
    """The app's shells, one per open instance, by its id (module doc). `environ`: what each shell's environment is made
    from (shell.py's `environment`): the app process's, as it started."""

    def __init__(self, galaxia: Any, environ: Optional[Dict[str, str]] = None):
        self.galaxia = galaxia
        self.environ = dict(os.environ if environ is None else environ)
        self.lock = threading.Lock()
        self.shells: Dict[str, shells.Shell] = {}
        self.ending = False                      # the app's process ending: no shell started, none's end acted on

    def folder(self, here: Any) -> str:
        """The folder the instance's shell starts in: its own (where the page opened it), else the home folder. Invalid:
        no such folder."""
        folder = os.path.abspath(os.path.expanduser(here.instance.folder or "~"))
        if not os.path.isdir(folder):
            # A defence, for a dashboard older than Galaxia f213e639: the new-tab page names its directory as it shows
            # it, ~/..., which such a dashboard took as a path from its own folder, <its folder>/~/... -- that folder of
            # the home is meant. Galaxia now expands ~ itself, so a folder never comes so.
            parts = folder.split(os.sep)
            if "~" in parts:
                home = os.path.join(os.path.expanduser("~"), *parts[len(parts) - parts[::-1].index("~"):])
                folder = home if os.path.isdir(home) else folder
        if not os.path.isdir(folder):
            raise Invalid(f"no folder {folder}")
        return folder

    def start(self, here: Any, cols: int = SIZE[0], rows: int = SIZE[1]) -> shells.Shell:
        """The instance's shell started: its user's login shell, in its folder (module doc). Invalid: it can't be."""
        cwd = self.folder(here)
        with self.lock:
            if self.ending:
                raise Invalid("the Terminal app is ending")
            had = self.shells.get(here.instance.id)
            if had is not None and had.exited is None:
                return had
            try:
                program = shells.login_shell(self.environ)
                env = shells.environment(self.environ, cwd, program, LIBRARY, APP_FOLDER)
                got = shells.Shell(cwd, env, program, cols, rows, on_end=lambda s: self._ended(here, s))
            except OSError as exc:
                raise Invalid(f"could not start a shell: {exc.strerror or exc}") from exc
            self.shells[here.instance.id] = got
            return got

    def of(self, here: Any, cols: Optional[int] = None, rows: Optional[int] = None) -> shells.Shell:
        """The instance's shell -- one that ended too -- started if the backend has none (its process started again
        since the instance opened)."""
        with self.lock:
            got = self.shells.get(here.instance.id)
        return got if got is not None else self.start(here, cols or SIZE[0], rows or SIZE[1])

    def close(self, here: Any) -> None:
        """The instance closed: its shell ended, and forgotten."""
        with self.lock:
            got = self.shells.pop(here.instance.id, None)
        if got is not None:
            got.end()

    def end_all(self) -> None:
        """The app's process ending: every shell hung up at once, with what it runs (shell.py's Shell.end). Returns once
        each has ended, or after shells.HANG_UP_WAIT (one deaf to its end runs on)."""
        with self.lock:
            self.ending = True
            running = list(self.shells.values())
            self.shells.clear()
        for s in running:
            s.hang_up()
        until = time.time() + shells.HANG_UP_WAIT
        for s in running:
            s.reader.join(max(0.0, until - time.time()))

    def _ended(self, here: Any, s: shells.Shell) -> None:
        """The instance's shell ended (shell.py's on_end): by itself and cleanly (status 0), its instance closed where
        the dashboard serves instances.close; else (a failure, ended here, or no instances.close) nothing more -- its
        panels' streams say how it ended, and Start again starts another."""
        if s.ended_by_us or self.ending or s.exited != 0:
            return
        with self.lock:
            if self.shells.get(here.instance.id) is not s:
                return
        close = getattr(here.instances, "close", None) if self.galaxia.has(CLOSE) else None
        if close is None:
            return
        try:
            close()
        except GalaxiaError:
            pass                                 # refused, or the dashboard gone: its panel shows it exited


def setup(galaxia: Any, environ: Optional[Dict[str, str]] = None) -> Terminal:
    """Terminal's handlers registered on `galaxia` (module doc) -> its Terminal, whose `end_all()` the program calls as
    it ends."""
    terminal = Terminal(galaxia, environ)

    @galaxia.instances.on_open
    def opened(here, args):
        s = terminal.start(here)
        shown = tilde(s.cwd)                      # its title: the folder's own name, as the page's list named a shell's
        return {"title": shown.rstrip(os.sep).rsplit(os.sep, 1)[-1] or shown}

    @galaxia.instances.on_close
    def closed(here):
        terminal.close(here)

    @galaxia.requests.get("out")
    def out(here, query):
        s = terminal.of(here, _int(query.get("cols"), 0), _int(query.get("rows"), 0))
        with terminal.lock:
            fresh = s.streams == 0
            s.streams += 1
        mine = query.get("shell") == s.id                 # the shell the panel drew: read on after it
        since = max(0, _int(query.get("since"), 0)) if mine else 0
        return Response.stream(Follow(s, since, {"shell": s.id, "path": tilde(s.cwd), "fresh": fresh}, anew=not mine))

    @galaxia.requests.post("in", raw=True)
    def typed(here, data):
        s = terminal.of(here)
        try:
            s.write(bytes(data))
        except OSError:
            return {"exited": s.exited}
        return {}

    @galaxia.requests.post("size")
    def size(here, body):
        if not isinstance(body, dict):
            raise Invalid("size: {cols, rows}")
        cols, rows = _int(body.get("cols"), 0), _int(body.get("rows"), 0)
        if cols <= 0 or rows <= 0:
            raise Invalid("size: {cols, rows}, each a whole number above 0")
        s = terminal.of(here, cols, rows)
        try:
            cols, rows = s.resize(cols, rows)
        except OSError:
            return {"exited": s.exited}
        return {"cols": cols, "rows": rows}

    @galaxia.requests.post("start")
    def again(here, body):
        body = body if isinstance(body, dict) else {}
        s = terminal.start(here, _int(body.get("cols"), SIZE[0]) or SIZE[0], _int(body.get("rows"), SIZE[1]) or SIZE[1])
        return {"shell": s.id, "path": tilde(s.cwd)}

    return terminal


def main() -> None:
    galaxia = connect()
    terminal = setup(galaxia)

    def stopped(signum, frame):                  # SIGTERM (the dashboard's, after its stdin was closed): run's end
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, stopped)
    try:
        galaxia.run()                            # served until the dashboard closes the connection
    finally:
        terminal.end_all()


if __name__ == "__main__":
    main()
