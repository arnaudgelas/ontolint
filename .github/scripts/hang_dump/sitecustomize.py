"""Make a Python process of the mutation job print its threads' stacks when it gets SIGUSR1 (issue #357).

``mutation_watchdog.py`` sets ``HANG_DUMP_DIR`` and puts this directory on ``PYTHONPATH`` for the supervised command.
A process that loads this module opens ``<HANG_DUMP_DIR>/<pid>.dump``, locks it, and registers SIGUSR1 to write the
stacks there.  The lock is how the watchdog knows which processes can take the signal (any other process would be
killed by it): it lasts as long as this process, is not inherited by a fork and is dropped by an exec, so a pid reused
by an unrelated process is not mistaken for a registered one.  This also holds in a new session, where pytest-gremlins
runs its test commands.  The file is the process's own, so a dump does not depend on its captured standard error.

Before that it appends one line, ``<kind> <pid> <monotonic nanoseconds>``, to the file ``starts`` when the watchdog made
one, so the watchdog can say how many processes started after the last output, and of which kind (#485): ``mutant`` and
``unmutated`` are the test commands of pytest-gremlins (its ``gremlin_bootstrap.py``, with and without
``ACTIVE_GREMLIN``), ``other`` is the rest, such as the processes the tests start, which inherit ``ACTIVE_GREMLIN``.
The line comes first so that a dump file without one says that the line could not be written.
Only the standard library is used, so nothing is installed.
"""

import faulthandler
import fcntl
import os
import signal
import sys
import time

_directory = os.environ.get("HANG_DUMP_DIR")
if _directory:
    try:
        # orig_argv: this module runs before Python sets sys.argv.
        _kind = "other"
        if "gremlin_bootstrap.py" in (os.path.basename(argument) for argument in sys.orig_argv[1:3]):
            _kind = "mutant" if os.environ.get("ACTIVE_GREMLIN") else "unmutated"
        # One short write in append mode: the lines of processes that start together do not mix.  The monotonic clock
        # is the watchdog's too.
        _starts = os.open(os.path.join(_directory, "starts"), os.O_WRONLY | os.O_APPEND)
        try:
            os.write(_starts, f"{_kind} {os.getpid()} {time.monotonic_ns()}\n".encode())
        finally:
            os.close(_starts)
    except OSError:
        pass  # an uncounted process is better than a failed start; the watchdog says that it is missing
    try:
        # A descriptor, not a file object: an object left open for the life of the process is reported at exit as a
        # ResourceWarning on stderr under ``-W error``, which fails any test that runs a child and expects it silent.
        _dump = os.open(os.path.join(_directory, f"{os.getpid()}.dump"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        faulthandler.register(signal.SIGUSR1, file=_dump, all_threads=True, chain=False)
        fcntl.lockf(_dump, fcntl.LOCK_EX | fcntl.LOCK_NB)  # last: a lock held means the handler is in place
    except OSError:
        pass  # no dump is better than a failed start
