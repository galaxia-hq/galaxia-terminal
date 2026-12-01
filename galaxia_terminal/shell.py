"""One shell in a pseudo-terminal of its own: the user's login shell, started in a folder as a terminal window starts
it, what it printed kept (the last KEEP bytes) for a panel that comes back, what is typed written to it, its size set,
and its end -- by itself, or hung up as a window closed is. The standard library only (Unix: AVAILABLE).

    login_shell(environ)               the user's shell: $SHELL, else the one their account names, else /bin/sh
    environment(environ, cwd, program) what the shell runs in: the app process's environment, less what ties it to
                                       Galaxia or to an agent (DROPPED, and the paths Galaxia put first), and a
                                       terminal's own
    Shell(cwd, env, program, cols, rows, on_end)
                                       one running: `write`, `resize`, `after` (what it printed after a byte),
                                       `end` (hung up, as a terminal window closed: it and everything it runs),
                                       `exited` once it has ended
    session(sid)                       the processes of a session that are still running
"""

import errno
import os
import secrets
import select
import signal
import struct
import subprocess
import threading
import warnings
from typing import Callable, Dict, List, Mapping, Optional, Tuple
from urllib.parse import urlsplit

try:                                    # a pseudo-terminal, and the user's account: Unix only
    import fcntl
    import pty
    import pwd
    import termios
    AVAILABLE = True
except ImportError:
    AVAILABLE = False

KEEP = 512 * 1024                       # how much of what a shell printed is kept, for a panel that comes back
READ_SIZE = 65536                       # the most read of what it printed at once
COLS, ROWS = (20, 500), (5, 200)        # the sizes a terminal may be: least and most columns, and rows
HANG_UP_WAIT = 2.0                      # seconds a shell hung up is waited for to end (it may not: as in a window)
PROC = "/proc"                          # Linux's processes, a folder each (elsewhere, macOS's: `ps`)

#: What Galaxia sets for an app's process (application_layer/server/apps/process.py's `environment`, galaxia_app's
#: NAME_ENV and CLOCK_ENV): the app's name, which marks a process the platform started as an app; a test platform's
#: clock; and Python's unbuffered output, the app's stdout being the protocol's. None of it the user's.
GALAXIA = ("GALAXIA_APP", "GALAXIA_CLOCK_BEHIND", "PYTHONUNBUFFERED")
#: Who an agent's commands run as, and which platform delivers their messages: an agent's, never a terminal of the
#: user's -- GALAXIA_AGENT and GALAXIA_PLATFORM since Galaxia's step 21, AG_ACTOR and AG_PLATFORM before it.
AGENT = ("GALAXIA_AGENT", "GALAXIA_PLATFORM", "AG_ACTOR", "AG_PLATFORM")
#: The variables a harness's session sets for what runs in it (harness_kit's `session_env`: Claude Code's), and the one
#: `galaxia actors` also reads an agent by (CODEX_THREAD_ID: codex's thread): a platform started in an agent's session
#: passes them on, and in the user's shell `galaxia` would take itself to run as that agent.
HARNESS = ("CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_CODE_SESSION_ID",
           "CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED",
           "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_EXECPATH", "CODEX_THREAD_ID")
#: The terminal the platform itself was started in (home_kit's ptys.OUTER_TERMINAL), and the folder its shell was in
#: before: not this terminal's.
OUTER_TERMINAL = ("TMUX", "TMUX_PANE", "STY", "TERM_PROGRAM", "TERM_PROGRAM_VERSION", "TERM_SESSION_ID", "WINDOWID",
                  "VTE_VERSION", "KITTY_WINDOW_ID", "WEZTERM_PANE", "ITERM_SESSION_ID", "OLDPWD")
DROPPED = frozenset(GALAXIA + AGENT + HARNESS + OUTER_TERMINAL)
#: What the shell is told of its terminal: xterm.js's, which draws 256 colours and 24-bit ones.
TERMINAL = {"TERM": "xterm-256color", "COLORTERM": "truecolor"}
LOOPBACK = ("127.0.0.1", "localhost", "::1")

#: Python's warning about forking a process with threads (the app's handlers each run in one): about a child that runs
#: on, which a shell's does not -- it sets its terminal's size, changes folder and execs.
FORK_WARNING = r".*use of forkpty\(\) may lead to deadlocks"


def login_shell(environ: Optional[Mapping[str, str]] = None) -> str:
    """The user's shell, as Galaxia's page started one: $SHELL (`environ`'s; None: this process's), else the one their
    account names (pwd), else /bin/sh -- the first that can be run. OSError: none."""
    try:
        theirs = pwd.getpwuid(os.getuid()).pw_shell
    except (KeyError, NameError):
        theirs = ""
    for program in ((os.environ if environ is None else environ).get("SHELL"), theirs, "/bin/sh"):
        if program and os.path.isabs(program) and os.access(program, os.X_OK):
            return program
    raise OSError(errno.ENOENT, "no shell to run: set SHELL")


def _same(a: str, b: str) -> bool:
    return bool(a) and bool(b) and os.path.realpath(a) == os.path.realpath(b)


def _hooked(url: str) -> bool:
    """Whether an ANTHROPIC_BASE_URL is ag's hook server, which an agent's session talks to the model through: on this
    machine, its path naming a group (/h/<group>/) or a limit (/l/<n>/)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.hostname in LOOPBACK and ("/h/" in parts.path or "/l/" in parts.path)


def environment(environ: Mapping[str, str], cwd: str, program: str, library: Optional[str] = None,
                app_folder: Optional[str] = None) -> Dict[str, str]:
    """The shell's environment: `environ` (the app process's) less DROPPED; less what Galaxia put first for the app --
    `library` (the folder its galaxia_app is in) first on PYTHONPATH, for an app on Galaxia's own Python; the app's own
    environment (`app_folder`/.venv) as VIRTUAL_ENV, its bin first on PATH -- and an ANTHROPIC_BASE_URL pointed at ag's
    hook server; with a terminal's own: TERM, COLORTERM, PWD, SHELL."""
    env = {k: v for k, v in environ.items() if k not in DROPPED}
    if library and env.get("PYTHONPATH"):
        first, _, rest = env["PYTHONPATH"].partition(os.pathsep)
        if _same(first, library):
            if rest:
                env["PYTHONPATH"] = rest
            else:
                del env["PYTHONPATH"]
    venv = os.path.join(app_folder, ".venv") if app_folder else ""
    if venv and _same(env.get("VIRTUAL_ENV", ""), venv):
        del env["VIRTUAL_ENV"]
        first, _, rest = env.get("PATH", "").partition(os.pathsep)
        if _same(first, os.path.join(venv, "bin")):
            env["PATH"] = rest
    if _hooked(env.get("ANTHROPIC_BASE_URL", "")):
        del env["ANTHROPIC_BASE_URL"]
    env.update(TERMINAL)
    env.update({"PWD": cwd, "SHELL": program})
    return env


def _processes() -> List[Tuple[int, int, str]]:
    """Every process: (its id, its session's, its state -- Z or X: ended, not yet reaped). Linux's /proc (each one's
    stat); elsewhere `ps`, each one's session asked of the system (macOS's `ps -o sess` doesn't say it)."""
    found = []
    if os.path.isdir(os.path.join(PROC, "self")):
        for name in os.listdir(PROC):
            if not name.isdigit():
                continue
            try:
                with open(os.path.join(PROC, name, "stat"), "rb") as fh:
                    stat = fh.read().decode(errors="replace")
                rest = stat[stat.rindex(")") + 2:].split()      # after its name, which may hold spaces and ")"
                found.append((int(name), int(rest[3]), rest[0]))  # state, ppid, pgrp, session, ...
            except (OSError, ValueError, IndexError):           # gone meanwhile
                pass
        return found
    try:
        listed = subprocess.run(["ps", "-A", "-o", "pid=,stat="], capture_output=True, text=True, check=False).stdout
    except OSError:
        return found
    for line in listed.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit():
            try:
                found.append((int(parts[0]), os.getsid(int(parts[0])), parts[1][:1]))
            except OSError:                                     # gone meanwhile
                pass
    return found


def session(sid: int) -> List[int]:
    """The processes of session `sid` that are still running (not ended, waiting to be reaped)."""
    return [pid for pid, s, state in _processes() if s == sid and state not in ("Z", "X")]


def _exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def clamp(cols: int, rows: int) -> Tuple[int, int]:
    """A terminal's size as it may be."""
    return max(COLS[0], min(int(cols), COLS[1])), max(ROWS[0], min(int(rows), ROWS[1]))


class Shell:
    """One shell, running (module doc): `pid` its process (and its process group, and its session's: its terminal's
    own), what it printed (`out`, the last KEEP bytes, ending at byte `printed` of all it printed), and `exited`, its exit
    code once it has ended (-1: not known). `changed` is notified at each change of them. `on_end(shell)` is told once
    it has ended, by itself or hung up (`ended_by_us`: hung up or killed here). `streams`: how many panels' streams it
    has served (the backend's count); `id`, its own, which a shell started in its place has another of.

    It is ended as a terminal window closed ends its own (`hang_up`): its terminal let go of, so a shell reading from
    it reads its end, and every process of its session hung up -- the shell, and each process it started that has not
    left the session (setsid), whatever process group each is in. A shell with job control puts each job in a group of
    its own, and not every shell passes a hang-up on to its jobs (dash, Linux's /bin/sh, doesn't), so hanging up only
    the shell's group, and its terminal's foreground one, would leave them running. Nothing is killed: what is deaf to
    the hang-up (a job run with nohup) runs on, as it would, and so does what left the session (a daemon, tmux's
    server)."""

    def __init__(self, cwd: str, env: Dict[str, str], program: str, cols: int = 120, rows: int = 32,
                 on_end: Optional[Callable[["Shell"], None]] = None):
        if not AVAILABLE:
            raise OSError(errno.ENOSYS, "a terminal needs a Unix pseudo-terminal, which this system does not have")
        self.cwd, self.program, self.on_end = cwd, program, on_end
        self.out = bytearray()
        self.printed = 0                         # how many bytes it printed in all
        self.exited: Optional[int] = None
        self.ended_by_us = False
        self.reaped = False                      # its process reaped: its number free for another one
        self.changed = threading.Condition()
        self.fd_lock = threading.Lock()          # its fd used (`_use_fd`) or closed (`_finish`) by one at a time
        self.closed = False                      # its fd closed: its terminal let go of, or gone with the shell
        self.streams = 0
        self.id = secrets.token_hex(6)           # this shell's, not another's started in its place
        cols, rows = clamp(cols, rows)
        self.pid, self.fd = self._spawn(cwd, env, program, cols, rows)
        self._wake = os.pipe()                   # its reader woken to let its terminal go (`hang_up`)
        self.reader = threading.Thread(target=self._follow, name=f"terminal-{self.pid}", daemon=True)
        self.reader.start()

    @staticmethod
    def _spawn(cwd: str, env: Dict[str, str], program: str, cols: int, rows: int) -> Tuple[int, int]:
        """The shell started as a login shell ("-zsh"), in a new pseudo-terminal sized before it runs, its own session's
        leader (pty.fork: setsid, the terminal its controlling one) -> (its pid, the terminal's fd). A shell that can't
        run exits 127."""
        argv = ["-" + os.path.basename(program)]
        size = struct.pack("HHHH", rows, cols, 0, 0)
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=FORK_WARNING, category=DeprecationWarning)
            pid, fd = pty.fork()
        if pid == 0:                             # the child: its terminal sized, its folder, then the shell
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, size)
                os.chdir(cwd)
                os.execve(program, argv, env)
            finally:
                os._exit(127)
        return pid, fd

    # -- what the panels do

    def _use_fd(self, act: Callable[[int], object]) -> object:
        """act(fd) while the terminal is open; once it is closed, OSError, and act not called (its number may be
        another file's by then)."""
        with self.fd_lock:
            if self.closed:
                raise OSError(errno.EBADF, "the shell has ended")
            return act(self.fd)

    def write(self, data: bytes) -> None:
        """What was typed or pasted, to the shell, all of it; OSError once it has ended."""
        while data:
            data = data[self._use_fd(lambda fd: os.write(fd, data)):]

    def resize(self, cols: int, rows: int) -> Tuple[int, int]:
        """Its terminal made `cols` x `rows` (clamped), its programs told (SIGWINCH) -> the size set. OSError once it
        has ended."""
        cols, rows = clamp(cols, rows)
        self._use_fd(lambda fd: fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0)))
        return cols, rows

    def size(self) -> Tuple[int, int]:
        """(cols, rows), as its terminal is now; OSError once it has ended."""
        got = self._use_fd(lambda fd: fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
        rows, cols = struct.unpack("HHHH", got)[:2]
        return cols, rows

    def after(self, since: int, wait: float = 0.0) -> Tuple[bytes, int, bool, Optional[int]]:
        """What it printed after byte `since`, waiting up to `wait` seconds for something -> (the bytes, where they end,
        whether they start further back than asked -- all that is kept, from its start: the reader draws it anew --,
        its exit code or None)."""
        with self.changed:
            if self.printed <= since and self.exited is None and wait > 0:
                self.changed.wait(wait)
            start = self.printed - len(self.out)
            reset = since < start or since > self.printed
            data = bytes(self.out) if reset else bytes(self.out[since - start:])
            return data, self.printed, reset, self.exited

    # -- its end

    def _session(self) -> List[int]:
        """What is left of its session, running (`session`). Nothing once its number is another process's: a session
        lasts while anything is in it, and the system gives no new process the number of a session that lasts, so a
        process numbered as the shell after it was reaped means its session is gone -- one of that number is someone
        else's."""
        if self.reaped and _exists(self.pid):
            return []
        return session(self.pid)

    def _signal(self, pids: List[int], *sigs: int) -> None:
        for pid in pids:
            for sig in sigs:
                try:
                    os.kill(pid, sig)
                except OSError:
                    pass

    def hang_up(self) -> None:
        """Hung up, as a terminal window closed is (class doc): SIGHUP, and SIGCONT for one stopped, to every process of
        its session -- also when the shell has ended by itself, to what it left running -- and its terminal let go of."""
        if self.exited is None:
            self.ended_by_us = True
        self._signal(self._session(), signal.SIGHUP, signal.SIGCONT)
        with self.fd_lock:
            if not self.closed:
                os.write(self._wake[1], b"x")

    def end(self, wait: float = HANG_UP_WAIT) -> None:
        """Ended, with everything it runs, as a terminal window closed ends it (`hang_up`). Returns once the shell has
        ended and is reaped, or after `wait` seconds (one deaf to its end runs on)."""
        self.hang_up()
        self.reader.join(wait)

    def _follow(self) -> None:
        """What it prints, until it ends or its terminal is let go of: kept, its readers woken; then its end (`_finish`),
        and `on_end` told."""
        while True:
            try:
                ready, _, _ = select.select([self.fd, self._wake[0]], [], [])
            except (OSError, ValueError):
                ready = [self.fd]
            if self._wake[0] in ready:           # let go of (`hang_up`)
                break
            try:
                chunk = os.read(self.fd, READ_SIZE)
            except OSError:                      # EIO: the shell and its terminal are gone
                chunk = b""
            if not chunk:
                break
            with self.changed:
                self.out += chunk
                self.printed += len(chunk)
                if len(self.out) > KEEP:
                    del self.out[:len(self.out) - KEEP]
                self.changed.notify_all()
        self._finish()
        if self.on_end is not None:
            try:
                self.on_end(self)
            except Exception:  # noqa: BLE001 - what is told of its end is not the shell's trouble
                import traceback
                traceback.print_exc()

    def _finish(self) -> None:
        """Once what it prints has ended, or its terminal is let go of: its fd closed -- the terminal hung up, as a
        window closed hangs up its own: a shell reading from it reads its end --, then its process reaped (waited for:
        one deaf to its end is left to run on), its exit code kept and told."""
        with self.fd_lock:
            self.closed = True
            for fd in (self.fd, *self._wake):
                try:
                    os.close(fd)
                except OSError:
                    pass
        try:
            _, status = os.waitpid(self.pid, 0)
            code = os.waitstatus_to_exitcode(status)
        except ChildProcessError:
            code = -1
        self.reaped = True
        with self.changed:
            self.exited = code
            self.changed.notify_all()


__all__ = ["AVAILABLE", "KEEP", "COLS", "ROWS", "HANG_UP_WAIT", "GALAXIA", "AGENT", "HARNESS", "OUTER_TERMINAL",
           "DROPPED", "TERMINAL", "login_shell", "environment", "clamp", "session", "Shell"]
