"""Tests for LangSmith run classification."""

from typing import TypedDict

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from travel_agent.tracing import (
    RUN_TYPE_ENV,
    TracingConfigurationError,
    resolve_run_type,
    run_config,
)


def test_run_config_explicit_types() -> None:
    for run_type in ("prod", "smoke", "pytest"):
        config = run_config(run_type)

        assert config["metadata"] == {"run_type": run_type}
        assert config["tags"] == [f"run_type:{run_type}"]
        # The environment variable name is never used as a metadata key.
        assert RUN_TYPE_ENV not in config["metadata"]


def test_run_type_env_var_is_not_sdk_captured() -> None:
    # The LangSmith SDK copies LANGSMITH_*/LANGCHAIN_* env vars into run
    # metadata; the classification variable must avoid that prefix.
    assert not RUN_TYPE_ENV.startswith(("LANGSMITH_", "LANGCHAIN_"))


def test_metadata_only_contains_run_type(monkeypatch: pytest.MonkeyPatch) -> None:
    for run_type in ("prod", "smoke", "pytest"):
        monkeypatch.setenv(RUN_TYPE_ENV, run_type)
        metadata = run_config()["metadata"]

        assert set(metadata) == {"run_type"}
        assert metadata["run_type"] == run_type


def test_run_config_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RUN_TYPE_ENV, "prod")

    assert run_config()["metadata"]["run_type"] == "prod"


def test_run_config_unset_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(RUN_TYPE_ENV, raising=False)

    assert run_config() == {}


def test_run_config_blank_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RUN_TYPE_ENV, "   ")

    assert run_config() == {}


def test_run_config_invalid_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(RUN_TYPE_ENV, "bogus")

    with pytest.raises(TracingConfigurationError):
        run_config()


def test_explicit_run_type_overrides_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(RUN_TYPE_ENV, "prod")

    assert resolve_run_type("pytest") == "pytest"


def test_invalid_explicit_run_type_raises() -> None:
    with pytest.raises(TracingConfigurationError):
        resolve_run_type("nope")


class _State(TypedDict):
    value: int


@pytest.mark.asyncio
async def test_run_type_metadata_is_inherited_by_child_runs() -> None:
    captured: dict[str, object] = {}

    def node(state: _State, config: RunnableConfig) -> dict[str, int]:
        captured.update(config.get("metadata", {}))
        return {"value": 1}

    builder = StateGraph(_State)
    builder.add_node("node", node)
    builder.add_edge(START, "node")
    builder.add_edge("node", END)
    compiled = builder.compile()

    await compiled.ainvoke({"value": 0}, run_config("pytest"))

    assert captured.get("run_type") == "pytest"
