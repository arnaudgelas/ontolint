"""Make a Python process of the mutation job print its threads' stacks when it gets SIGUSR1 (issue #357).

``mutation_watchdog.py`` sets ``HANG_DUMP_DIR`` and puts this directory on ``PYTHONPATH`` for the supervised command.
A process that loads this module opens ``<HANG_DUMP_DIR>/<pid>.dump`` and registers SIGUSR1 to write the stacks there:
the file's existence is how the watchdog knows which processes can take the signal (any other process would be killed
by it), and the file is its own, so a dump does not depend on the process's standard error being kept.  Only the
standard library is used, so nothing is installed.
"""

import faulthandler
import os
import signal

_directory = os.environ.get("HANG_DUMP_DIR")
if _directory:
    try:
        _dump = open(os.path.join(_directory, f"{os.getpid()}.dump"), "w")  # noqa: PTH123, SIM115
        faulthandler.register(signal.SIGUSR1, file=_dump, all_threads=True, chain=False)
    except OSError:
        pass  # no dump is better than a failed start
