"""No test module reaches a POSIX-only import on Windows in a form the check reads, and the check sees those forms.

pytest imports every test module on the Windows smoke jobs, smoke tests or not, so a module-level ``import fcntl``, or
a script loaded at module scope that imports one, fails both jobs before a test runs (#360, #378).  The local gate runs
on macOS or Linux, where such an import works; ``windows_imports.py`` reads the code instead, as Windows would run it.
It does not read every form (its docstring lists what it misses); the Windows smoke job remains the authority.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from windows_imports import WindowsImports

TESTS = Path(__file__).parent
REPO = TESTS.parent
GUARDED = 'watchdog = None if sys.platform == "win32" else _load()'
"""How ``test_mutation_watchdog.py`` loads its supervisor, which imports ``fcntl``, since #360."""

LOAD = """\
import importlib.util
from pathlib import Path

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "watchdog.py"

def _load():
    spec = importlib.util.spec_from_file_location("watchdog", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

"""
"""A test module's preamble: ``_load()`` loads a script that imports ``fcntl`` (the #360 form)."""

SUPPORT = {
    ".github/scripts/watchdog.py": "import os\nimport fcntl\n",
    "scripts/plain.py": "import json\nfrom importlib import resources\n",
    "scripts/hidden.py": "try:\n    import pwd\nexcept KeyError:\n    pwd = None\n",
    "scripts/loads_watchdog.py": "import runpy\nfrom pathlib import Path\n"
    "runpy.run_path(str(Path(__file__).parent.parent / '.github' / 'scripts' / 'watchdog.py'))\n",
    "tests/helper.py": "import termios\n\ndef ready():\n    return True\n",
    "tests/lazy_helper.py": "def cases():\n    import grp\n    return [1]\n",
    "src/pkg/__init__.py": "from . import posix_part\n",
    "src/pkg/posix_part.py": "if True:\n    import resource\n",
    "src/plainpkg/__init__.py": "",
    "src/plainpkg/posix_part.py": "import syslog\n",
    "src/cases/__init__.py": "import importlib\nimport pkgutil\n\ndef load():\n"
    "    return [importlib.import_module(f'{__name__}.{info.name}') for info in pkgutil.iter_modules(__path__)]\n",
    "src/cases/plain_case.py": "import json\n",
    "src/cases/nested/__init__.py": "import pty\n",
    "src/plaincases/__init__.py": "import importlib\nimport pkgutil\n\n"
    "MODULES = [importlib.import_module(f'{__name__}.{info.name}') for info in pkgutil.iter_modules(__path__)]\n",
    "src/plaincases/plain_case.py": "import json\n",
}


def _problems(tmp_path: Path, source: str) -> list[str]:
    for name, text in SUPPORT.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    module = tmp_path / "tests" / "test_case.py"
    module.write_text(source, encoding="utf-8")
    return WindowsImports(tmp_path, (tmp_path / "tests", tmp_path / "src")).problems(module)


def test_no_test_module_imports_a_posix_only_module_on_windows() -> None:
    checker = WindowsImports(REPO, (TESTS, REPO / "src"))
    modules = sorted({*TESTS.rglob("test_*.py"), *TESTS.rglob("conftest.py")})
    problems = [problem for module in modules for problem in checker.problems(module)]
    assert problems == []


def test_the_check_refuses_the_form_of_360_on_the_real_supervisor() -> None:
    module = TESTS / "test_mutation_watchdog.py"
    text = module.read_text(encoding="utf-8")
    assert text.count(GUARDED) == 1, "the guarded load this test unguards has changed"
    checker = WindowsImports(REPO, (TESTS, REPO / "src"))
    assert checker.problems(module, text) == []
    assert checker.problems(module, text.replace(GUARDED, "watchdog = _load()")) == [
        "tests/test_mutation_watchdog.py:34 calls _load()"
        " -> tests/test_mutation_watchdog.py:27 loads .github/scripts/mutation_watchdog.py"
        " -> .github/scripts/mutation_watchdog.py:48 imports fcntl, which Windows does not have"
    ]


@pytest.mark.parametrize(
    ("source", "reached"),
    [
        ("import fcntl\n", "test_case.py:1 imports fcntl"),
        ("import os, resource\n", "test_case.py:1 imports resource"),
        ("from termios import tcgetattr\n", "test_case.py:1 imports termios"),
        ("import curses.ascii\n", "test_case.py:1 imports curses"),
        (LOAD + "watchdog = _load()\n", "watchdog.py:2 imports fcntl"),
        (LOAD + "class T:\n    watchdog = _load()\n", "watchdog.py:2 imports fcntl"),
        (LOAD + "WATCHDOG = [_load() for _ in range(1)]\n", "watchdog.py:2 imports fcntl"),
        (
            "import sys\nimport pytest\n"
            "pytestmark = pytest.mark.skipif(sys.platform == 'win32', reason='a marker is read after the import')\n"
            + LOAD
            + "watchdog = _load()\n",
            "watchdog.py:2 imports fcntl",
        ),
        (LOAD + "import sys\nwatchdog = _load() if sys.platform == 'win32' else None\n", "watchdog.py:2 imports fcntl"),
        (LOAD + "import os\nif os.environ.get('X') or os.name == 'nt':\n    _load()\n", "watchdog.py:2 imports fcntl"),
        (LOAD + "import os\nif os.environ.get('X'):\n    _load()\n", "watchdog.py:2 imports fcntl"),
        (LOAD + "import sys\nREADY = sys.platform != 'win32' or _load()\n", "watchdog.py:2 imports fcntl"),
        (LOAD + "import sys\nREADY = sys.platform == 'win32' and _load()\n", "watchdog.py:2 imports fcntl"),
        (
            "import importlib.util\nfrom pathlib import Path\nSCRIPT = Path(__file__).resolve().parents[1] / 'scripts'"
            " / 'hidden.py'\nspec = importlib.util.spec_from_file_location('hidden', SCRIPT)\n"
            "spec.loader.exec_module(importlib.util.module_from_spec(spec))\n",
            "hidden.py:2 imports pwd",
        ),
        (
            "import importlib.util\nfrom pathlib import Path\n"
            "spec = importlib.util.spec_from_file_location('l', Path(__file__).with_name('x.py').parent.parent"
            " / 'scripts' / 'loads_watchdog.py')\n",
            "watchdog.py:2 imports fcntl",
        ),
        ("import importlib\nfcntl = importlib.import_module('fcntl')\n", "test_case.py:2 imports fcntl"),
        ("import importlib\nNAME = 'fc' + 'ntl'\nimportlib.import_module(NAME)\n", "test_case.py:3 imports a module"),
        ("import importlib\nX = 'a'\nimportlib.import_module(f'{__name__}.{X}')\n", "test_case.py:3 imports a module"),
        ("import importlib\nimportlib.import_module(f'')\n", "test_case.py:2 imports a module"),
        ("__import__('fcntl')\n", "test_case.py:1 imports fcntl"),
        ("NAME = 'fcntl'\n__import__(NAME)\n", "test_case.py:2 imports a module whose name this check cannot read"),
        ("exec('import fcntl')\n", "test_case.py:1 runs code through exec(), which this check cannot read"),
        ("VALUE = eval('1')\n", "test_case.py:1 runs code through eval(), which this check cannot read"),
        ("from cases import load\nCASES = load()\n", "nested/__init__.py:1 imports pty"),
        ("def _posix():\n    import pty\n    return pty\n\nPTY = _posix()\n", "test_case.py:2 imports pty"),
        (
            "import pytest\nfrom lazy_helper import cases\n\n"
            "@pytest.mark.parametrize('case', cases())\ndef test_a(case): ...\n",
            "lazy_helper.py:2 imports grp",
        ),
        ("from helper import ready\n", "helper.py:1 imports termios"),
        ("import pkg\n", "posix_part.py:2 imports resource"),
        ("from plainpkg import posix_part\n", "posix_part.py:1 imports syslog"),
        ("try:\n    import fcntl\nexcept OSError:\n    fcntl = None\n", "test_case.py:2 imports fcntl"),
        ("import sys\nif sys.platform == 'win32':\n    import fcntl\n", "test_case.py:3 imports fcntl"),
        (
            "import importlib.util\n\ndef _load(name):\n"
            "    return importlib.util.spec_from_file_location(name, name)\n\nMODULE = _load('scripts/plain.py')\n",
            "test_case.py:4 loads a file whose path this check cannot read",
        ),
    ],
)
def test_the_check_refuses_a_posix_only_import_that_runs_on_windows(tmp_path: Path, source: str, reached: str) -> None:
    (problem,) = _problems(tmp_path, source)
    assert reached in problem.split(" -> ")[-1]


@pytest.mark.parametrize(
    "source",
    [
        LOAD + "import sys\n" + GUARDED + "\n",
        LOAD + "import sys\nwatchdog = _load() if sys.platform != 'win32' else None\n",
        LOAD + "def test_a():\n    assert _load()\n",
        LOAD + "import sys\nif sys.platform != 'win32':\n    watchdog = _load()\n",
        LOAD + "import os\nif os.name == 'posix':\n    _load()\n",
        LOAD + "import sys\nif sys.platform.startswith(('linux', 'darwin')):\n    _load()\n",
        LOAD + "import sys\nif sys.platform in ('linux', 'darwin'):\n    _load()\n",
        LOAD + "import platform\nif platform.system() != 'Windows':\n    _load()\n",
        LOAD + "import sys\nif not sys.platform == 'win32' and _load():\n    pass\n",
        LOAD + "LATER = lambda: _load()\n",
        LOAD + "import sys\nREADY = sys.platform != 'win32' and _load()\n",
        LOAD + "import sys\nREADY = sys.platform == 'win32' or _load()\n",
        "import sys\nif sys.platform == 'win32':\n    import msvcrt\nelse:\n    import fcntl\n",
        "def test_a():\n    import fcntl\n    assert fcntl\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import resource\n",
        "try:\n    import fcntl\nexcept ImportError:\n    fcntl = None\n",
        "try:\n    import pwd, grp\nexcept (ModuleNotFoundError, KeyError):\n    pwd = grp = None\n",
        "import pytest\nfcntl = pytest.importorskip('fcntl')\nimport termios\n",
        "from importlib import resources\nimport json\nimport lazy_helper\n",
        "import plaincases\n",
        "import importlib\n\ndef later(name):\n    return importlib.import_module(name)\n",
        "def main():\n    import resource\n\nif __name__ == '__main__':\n    main()\n",
        "import importlib.util\nfrom pathlib import Path\nROOT = Path(__file__).parent.parent\n"
        "spec = importlib.util.spec_from_file_location('plain', ROOT / 'scripts' / 'plain.py')\n",
    ],
)
def test_the_check_accepts_what_windows_does_not_run(tmp_path: Path, source: str) -> None:
    assert _problems(tmp_path, source) == []
