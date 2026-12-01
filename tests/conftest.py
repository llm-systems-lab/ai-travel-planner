"""Shared pytest configuration.

Classifies every test run in LangSmith with ``run_type="pytest"`` so traces from
the test suite are distinguishable from production and smoke runs.
"""

import pytest

from travel_agent.tracing import RUN_TYPE_ENV


@pytest.fixture(autouse=True)
def _classify_langsmith_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RUN_TYPE_ENV, "pytest")


@pytest.fixture(autouse=True)
def _disable_selection_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests offline: the Selection Agent is unavailable unless overridden.

    Tests that exercise the Selection Agent replace ``create_selection_agent``
    with their own fake, which takes precedence over this default.
    """
    from travel_agent.graph import nodes

    async def _unavailable() -> None:
        raise RuntimeError("Selection Agent disabled in tests.")

    monkeypatch.setattr(nodes, "create_selection_agent", _unavailable)
