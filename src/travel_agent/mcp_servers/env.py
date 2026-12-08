"""Restricted environment for MCP server subprocesses.

MCP servers are launched as child processes. Inheriting the parent environment
would hand every server unrelated secrets (for example the database DSN or the
API access-token secret). :func:`server_env` builds a minimal environment: the
runtime variables a ``uv``/Python subprocess needs to start, plus only the
variables the specific server requires.
"""

import os
from collections.abc import Mapping

# Runtime variables every ``uv``/Python subprocess needs to start correctly.
_RUNTIME_ENV_KEYS = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "SHELL",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMPDIR",
    "TMP",
    "TEMP",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
)
# Non-secret directory variables a ``uv``-driven subprocess may rely on. The
# generic ``UV_*`` family is intentionally excluded: it can include a tokenized
# index URL.
_RUNTIME_ENV_PREFIXES = ("XDG_",)


def server_env(extra: Mapping[str, str | None] | None = None) -> dict[str, str]:
    """Return a minimal subprocess environment plus the non-empty ``extra``.

    Only the base runtime variables listed above (and any ``XDG_`` variable) are
    inherited from the parent process; everything else is dropped. ``extra``
    carries the per-server variables, each included only when set.
    """
    env: dict[str, str] = {
        key: os.environ[key] for key in _RUNTIME_ENV_KEYS if key in os.environ
    }
    env.update(
        (key, value)
        for key, value in os.environ.items()
        if key.startswith(_RUNTIME_ENV_PREFIXES)
    )
    for key, value in (extra or {}).items():
        if value:
            env[key] = value
    return env
