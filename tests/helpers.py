"""What the Terminal app's Python tests share: its folder (where its app.toml is), an environment that starts a plain,
predictable shell (/bin/sh, in a home of the test's own: no one's rc files), what a shell's stream of frames has said
(`Output`), whether a process is gone, and a shell's pid -- or one it started -- read from what it prints."""

import os
import queue
import re
import shutil
import tempfile
import threading
import time
import unittest
from typing import Callable, Iterable, Optional, Tuple

FOLDER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WAIT = 15.0                             # seconds a test waits for a shell to print what it expects


def plain_environ(home: str, **more: str) -> dict:
    """This process's environment for a plain shell: /bin/sh, its home `home` (nothing of the user's read as it
    starts), and `more`."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BASH_", "ZDOTDIR"))}
    env.update({"SHELL": "/bin/sh", "HOME": home, "ENV": "", "PS1": "$ "}, **more)
    return env


class Output:
    """What a shell's stream said, read in a thread as it comes: each frame's head (`heads`) and all its bytes (`out`)."""

    def __init__(self, frames: Iterable[Tuple[dict, Optional[bytes]]]):
        self.heads: list = []
        self.out = b""
        self.ended = threading.Event()
        self._q: "queue.Queue" = queue.Queue()
        self._lock = threading.Lock()
        threading.Thread(target=self._pump, args=(frames,), daemon=True).start()

    def _pump(self, frames) -> None:
        try:
            for head, data in frames:
                with self._lock:
                    self.heads.append(head)
                    if head.get("reset"):
                        self.out = b""
                    self.out += data or b""
                self._q.put(True)
        except Exception:  # noqa: BLE001 - the stream cut off (the fake closed): its end
            pass
        self.ended.set()
        self._q.put(None)

    def until(self, want, timeout: float = WAIT) -> bytes:
        """All it printed, once `want` (bytes, a compiled pattern, or a function of the bytes) is in it.
        AssertionError: not within `timeout` seconds."""
        test: Callable[[bytes], bool] = (want if callable(want) else
                                         (lambda b: bool(want.search(b))) if hasattr(want, "search") else
                                         (lambda b: want in b))
        end = time.time() + timeout
        while True:
            with self._lock:
                if test(self.out):
                    return self.out
            if time.time() > end:
                raise AssertionError(f"not printed within {timeout:g} s: {want!r}; it printed {self.out[-600:]!r}")
            try:
                self._q.get(timeout=0.1)
            except queue.Empty:
                pass

    def ready(self, quiet: float = 0.4, timeout: float = WAIT) -> None:
        """Once the shell has printed something (its prompt) and then nothing for `quiet` seconds: ready for keys."""
        self.until(lambda b: len(b) > 0, timeout)
        end = time.time() + timeout
        while time.time() < end:
            try:
                self._q.get(timeout=quiet)
            except queue.Empty:
                return

    def first(self, timeout: float = WAIT) -> dict:
        """Its first frame's head (the shell's id, its folder, ...), once it has come."""
        self.until(lambda _: bool(self.heads), timeout)
        return self.heads[0]

    def exited(self, timeout: float = WAIT) -> dict:
        """The head that said the shell ended."""
        end = time.time() + timeout
        while time.time() < end:
            with self._lock:
                got = [h for h in self.heads if "exited" in h]
            if got:
                return got[0]
            try:
                self._q.get(timeout=0.1)
            except queue.Empty:
                pass
        raise AssertionError(f"no end said within {timeout:g} s; heads {self.heads[-3:]}")


def pid_of(out: Output, typed: Callable[[bytes], object]) -> int:
    """The shell's pid, as it prints it (`echo` of $$, typed with `typed`)."""
    typed(b"echo pid-$$-pid\r")
    got = re.search(rb"pid-(\d+)-pid", out.until(re.compile(rb"pid-\d+-pid")))
    return int(got.group(1))


def started(out: Output, typed: Callable[[bytes], object], command: str, tag: str) -> int:
    """`command` typed into the shell, ending with its echo of `tag`-<a pid> -`tag` -> that pid. ("$! " not "$!-" nor
    "$!;": no history expansion in bash.)"""
    typed(f"{command}\r".encode())
    pattern = re.compile(rf"{tag}-(\d+) -{tag}".encode())               # (what was typed, echoed, has no digits there)
    return int(pattern.search(out.until(pattern)).group(1))


def gone(pid: int, timeout: float = 10.0) -> bool:
    """Whether process `pid` is gone (or a zombie no one has reaped yet) within `timeout` seconds."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        try:                                    # a zombie: ended, its parent not having reaped it yet
            with os.popen(f"ps -o stat= -p {pid}") as ps:
                if ps.read().strip().startswith("Z"):
                    return True
        except OSError:
            pass
        time.sleep(0.05)
    return False


class TempHome(unittest.TestCase):
    """A test with a folder of its own (`self.dir`, its real path) and a home in it (`self.home_dir`)."""

    def setUp(self):
        super().setUp()
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="galaxia-terminal-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.home_dir = os.path.join(self.dir, "home")
        self.work = os.path.join(self.dir, "work")
        os.makedirs(self.home_dir)
        os.makedirs(self.work)
