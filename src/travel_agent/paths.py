"""Locate the project root reliably across install layouts.

MCP servers are started as subprocesses with ``uv run --project <root>``, so the
root must be found the same way regardless of whether ``travel_agent`` is
installed in editable mode or copied into ``site-packages``.
"""

import os
from collections.abc import Iterator
from pathlib import Path

PROJECT_ROOT_ENV = "TRAVEL_AGENT_PROJECT_ROOT"
_MAX_ASCENT = 6


def _candidate_dirs() -> Iterator[Path]:
    """Yield this file's directory and its ancestors, nearest first."""
    current = Path(__file__).resolve().parent
    for _ in range(_MAX_ASCENT):
        yield current
        if current.parent == current:
            break
        current = current.parent


def project_root() -> Path:
    """Return the project root: the directory that contains ``pyproject.toml``.

    Resolution order:

    1. ``TRAVEL_AGENT_PROJECT_ROOT`` when set (explicit override, for example in
       a deployment where the source tree is not next to the installed package).
    2. The nearest ancestor of this module that contains ``pyproject.toml``
       (works for the ``src`` layout and for editable installs).
    3. The ``src`` layout assumption ``<root>/src/travel_agent`` as a fallback.
    """
    override = os.environ.get(PROJECT_ROOT_ENV)
    if override:
        return Path(override).expanduser().resolve()
    for candidate in _candidate_dirs():
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return Path(__file__).resolve().parents[2]
