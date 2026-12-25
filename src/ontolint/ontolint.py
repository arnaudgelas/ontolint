"""Deprecated: the historical ``ontolint.ontolint`` module (#499).

Import ``Linter``, ``Finding`` and ``main`` from :mod:`ontolint`, and run ``ontolint`` or ``python -m ontolint``.
Importing this module, or running ``python -m ontolint.ontolint``, raises a ``DeprecationWarning``; every name
below still works until the module is removed.  The implementation lives in :mod:`ontolint.engine`,
:mod:`ontolint.rules`, :mod:`ontolint.adapters`, :mod:`ontolint.reporting` and :mod:`ontolint.cli`.
"""

from __future__ import annotations

import importlib
import os

# Kept while the module is deprecated: code that patches ``ontolint.ontolint.subprocess.run`` reaches the
# ``subprocess`` module the ROBOT adapter calls, as before.
import subprocess  # noqa: F401
import sys
import warnings

from .adapters.robot import robot_profile_issues as _robot_profile_issues
from .adapters.shacl import shacl_issues as _shacl_issues
from .cli import main
from .linter import Linter
from .models import Finding
from .reporting import fingerprint
from .reporting import to_sarif as _sarif
from .rules.specs import FIXES, SEVERITY

__all__ = [
    "FIXES",
    "SEVERITY",
    "Finding",
    "Linter",
    "_robot_profile_issues",
    "_sarif",
    "_shacl_issues",
    "fingerprint",
    "main",
]

# The policy (docs/report-compatibility.md, #498): the warning names the replacement, and says so where there is none.
_MESSAGE = (
    "ontolint.ontolint is deprecated and will be removed in a later minor release; import Linter, Finding and main "
    "from ontolint, and run `ontolint` or `python -m ontolint` instead of `python -m ontolint.ontolint`. "
    "Its other names (fingerprint, SEVERITY, FIXES, _sarif, _shacl_issues, _robot_profile_issues) have no public "
    "replacement: copy what you need, or import it from the internal module that defines it (ontolint.reporting, "
    "ontolint.rules.specs, ontolint.adapters), which a release may change without notice; patch `subprocess.run` "
    "itself instead of `ontolint.ontolint.subprocess.run`"
)
if __name__ == "__main__":
    # Run as a script, the module is __main__, where Python shows a DeprecationWarning by default.
    warnings.warn(_MESSAGE, DeprecationWarning, stacklevel=1)
else:
    # Imported, the warning points at the line that imports it, past the frames of importlib: those of
    # importlib.import_module, and the frozen bootstrap ones, which warnings skips itself.
    warnings.warn(_MESSAGE, DeprecationWarning, skip_file_prefixes=(os.path.dirname(importlib.__file__),))

if __name__ == "__main__":
    sys.exit(main())
