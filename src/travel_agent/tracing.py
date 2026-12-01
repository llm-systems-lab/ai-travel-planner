"""LangSmith run classification.

Attaches a ``run_type`` (``prod``, ``smoke`` or ``pytest``) to the root run of a
LangGraph/LangChain execution. Metadata set on the root run's config is inherited
by child runs, so agents, tools and LLM calls are classified together.

The classification is configured explicitly through the ``LANGSMITH_RUN_TYPE``
environment variable (set to ``prod`` on Render, ``smoke`` by the smoke scripts,
``pytest`` by the test suite). There is no implicit default: when it is unset no
``run_type`` metadata is attached, and an unsupported value raises explicitly.
"""

import os
from typing import Any

RUN_TYPES = ("prod", "smoke", "pytest")
RUN_TYPE_ENV = "LANGSMITH_RUN_TYPE"
RUN_TYPE_METADATA_KEY = "run_type"


class TracingConfigurationError(ValueError):
    """Raised when ``LANGSMITH_RUN_TYPE`` is set to an unsupported value."""


def resolve_run_type(value: str | None = None) -> str | None:
    """Resolve the run type from an explicit value or the environment.

    Returns ``None`` when nothing is configured. Raises
    :class:`TracingConfigurationError` for a non-empty but unsupported value.
    """
    raw = value if value is not None else os.environ.get(RUN_TYPE_ENV)
    if raw is None or not raw.strip():
        return None
    normalized = raw.strip().lower()
    if normalized not in RUN_TYPES:
        raise TracingConfigurationError(
            f"Invalid {RUN_TYPE_ENV}={raw!r}; expected one of {', '.join(RUN_TYPES)}."
        )
    return normalized


def run_config(run_type: str | None = None) -> dict[str, Any]:
    """Return a LangChain config classifying the run, or ``{}`` when unset.

    An explicit ``run_type`` takes precedence over ``LANGSMITH_RUN_TYPE``. The
    returned ``metadata``/``tags`` are inherited by child runs.
    """
    resolved = resolve_run_type(run_type)
    if resolved is None:
        return {}
    return {
        "metadata": {RUN_TYPE_METADATA_KEY: resolved},
        "tags": [f"{RUN_TYPE_METADATA_KEY}:{resolved}"],
    }
