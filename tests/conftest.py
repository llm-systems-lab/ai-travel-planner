"""Shared pytest configuration.

Classifies every test run in LangSmith with ``run_type="pytest"`` so traces from
the test suite are distinguishable from production and smoke runs.
"""

import pytest

from travel_agent.tracing import RUN_TYPE_ENV


@pytest.fixture(autouse=True)
def _classify_langsmith_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RUN_TYPE_ENV, "pytest")
