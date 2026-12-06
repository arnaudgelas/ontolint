"""Make every Python process of the mutation job print its threads' stacks when it gets SIGUSR1 (issue #357).

``mutation_watchdog.py`` sends the signal when the job has printed nothing for a long time.  The dump goes to the
process's standard error, which the job's ``tee`` writes into ``mutation.log``.  Only the standard library is used,
so nothing is installed.  The directory is put on ``PYTHONPATH`` for the one pytest step, so each worker started by
pytest-gremlins imports this module at start-up too.
"""

import faulthandler
import signal

faulthandler.register(signal.SIGUSR1, all_threads=True, chain=False)
