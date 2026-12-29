"""Work on a file in a process of its own, with a limit on its memory and its time.

A file can be anything: small, and still take gigabytes to open, or make a library written in C end the process it runs in. In a
process apart, that is a file which can't be read, and Dossier goes on. PDFium, which draws a PDF's pages, also has to be used by
one thread at a time, and here it is.
"""

from __future__ import annotations

import contextlib
import logging
import multiprocessing
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .copies import limits, mark
from .models import CopyRule, LimitRule
from .readers import CannotRead, Names, Read, build_reader, clean

log = logging.getLogger("dossier.apart")

MB = 1_000_000


MOST = 200_000  # facts of one version


class Ended(CannotRead):
    """The process ended while it was at it. The file can be why, and so can a computer that ran out of memory."""


class Stopped(Exception):
    """Dossier is stopping, so this wasn't done. It says nothing about the file."""


def read(
    reader: dict[str, Any], content: bytes, media: str, patterns: list[str], copies: list[CopyRule], limits_: list[LimitRule]
) -> Read:
    names = Names(patterns)
    try:
        got = build_reader(reader).read(content, media, names)
        if len(got.facts) > MOST:
            raise CannotRead(f"it says {len(got.facts):,} things, and at most {MOST:,} are kept: read a part of it")
        clean(got)
        mark(got, copies, names)
        limits(got, limits_, names)
    except (CannotRead, MemoryError):
        raise
    except Exception as e:
        if "bad_alloc" in str(e):  # how a library written in C++ says it
            raise MemoryError from e
        # A reader is a plug-in, and a file can be anything: this one only is not read
        log.exception("the reader failed")
        raise CannotRead(f"the reader failed on it ({type(e).__name__})") from e
    return got


def picture(content: bytes, media: str, page: int) -> bytes:
    from .scan import shown

    return shown(content, media, page)


WORK: dict[str, Callable[..., Any]] = {"read": read, "picture": picture}


class Apart:
    """One process, started when there is work and ended by ``rest``. Its calls wait for each other."""

    def __init__(self, memory_mb: int, seconds: float) -> None:
        self.memory_mb, self.seconds = memory_mb, seconds
        self._lock = threading.Lock()
        self._stopped = False
        self._process: Any = None
        self._line: Any = None

    def do(self, what: str, *args: Any) -> Any:
        """``CannotRead`` says what became of it when there is no answer. Any other error of the work's own is raised here."""
        if not self.memory_mb:  # in this process: for tests, and for a reader that is being written
            return WORK[what](*args)
        with self._lock:
            if self._stopped:
                raise Stopped
            if self._process is None or not self._process.is_alive():
                self._start()
            try:
                self._line.send((what, args))
                if not self._line.poll(self.seconds):
                    self._end()
                    raise CannotRead(f"it took more than {self.seconds:g} seconds")
                ok, got = self._line.recv()
            except (EOFError, OSError) as e:
                self._end()
                if self._stopped:
                    raise Stopped from e
                raise Ended(f"reading it ended the reader: it may need more than {self.memory_mb:,} MB, or be damaged") from e
            if isinstance(got, MemoryError):
                self._end()
                raise CannotRead(f"it needs more than the {self.memory_mb:,} MB that this node allows")
        if not ok:
            raise got
        return got

    def rest(self) -> None:
        """End the process unless it is at work, and give back its memory. The next work starts another."""
        if self._lock.acquire(blocking=False):
            try:
                self._end()
            finally:
                self._lock.release()

    def stop(self) -> None:
        """End it for good, whatever it is at."""
        self._stopped = True
        if (process := self._process) is not None:
            with contextlib.suppress(AttributeError):  # it is only starting, and is ended once it has
                process.kill()

    def _start(self) -> None:
        self._end()
        ctx = multiprocessing.get_context("spawn")  # a fork would have this process's threads, locks and connections
        self._line, theirs = ctx.Pipe()
        self._process = ctx.Process(target=_work, args=(theirs, self.memory_mb), name="dossier-reader", daemon=True)
        self._process.start()
        theirs.close()
        if self._stopped:  # while it was starting
            self._end()
            raise Stopped

    def _end(self) -> None:
        if self._process is not None:
            self._process.kill()
            self._process.join()
            self._line.close()
        self._process = self._line = None


def _work(line: Any, memory_mb: int) -> None:
    import signal

    for s in (signal.SIGINT, signal.SIGTERM):  # they are for the one that started it, which ends this
        signal.signal(s, signal.SIG_IGN)
    _limit(memory_mb)
    while True:
        try:
            what, args = line.recv()
        except (EOFError, OSError):  # the one that started it is gone
            return
        try:
            answer: tuple[bool, Any] = True, WORK[what](*args)
        except (MemoryError, CannotRead) as e:
            answer = False, type(e)(*map(str, e.args))
        except Exception as e:  # a reader is a plug-in, and its own errors may not travel
            log.exception("the work failed: %s", what)
            answer = False, CannotRead(f"it failed ({type(e).__name__})")
        try:
            line.send(answer)
        except (BrokenPipeError, ConnectionResetError):
            return


def _limit(memory_mb: int) -> None:
    with contextlib.suppress(ImportError, ValueError, OSError):  # where there is no such limit, the time still counts
        import resource

        resource.setrlimit(resource.RLIMIT_DATA, (memory_mb * MB, memory_mb * MB))
    with contextlib.suppress(OSError):  # when the computer itself runs out, this goes first and not Dossier
        Path("/proc/self/oom_score_adj").write_text("1000")
