"""Deterministic MCP subprocess cleanup for the research agents (no real MCP)."""

import asyncio
from datetime import date
from typing import Any

import pytest

from travel_agent.graph import nodes
from travel_agent.schemas import TravelRequest


class _RecordingClient:
    def __init__(self) -> None:
        self.close_calls = 0

    async def close(self) -> None:
        self.close_calls += 1


class _RecordingAdapter:
    """Stands in for an MCPAdapter: exposes a FastMCP-client-like ``close``."""

    def __init__(self) -> None:
        self.client = _RecordingClient()


class _FailingClient:
    async def close(self) -> None:
        raise RuntimeError("close failed")


class _FailingAdapter:
    def __init__(self) -> None:
        self.client = _FailingClient()


class _FakeAgent:
    def __init__(self, exc: BaseException | None = None) -> None:
        self._exc = exc

    async def ainvoke(self, _input: Any) -> dict[str, Any]:
        if self._exc is not None:
            raise self._exc
        return {"messages": []}


def _state() -> dict[str, Any]:
    return {
        "request": TravelRequest(
            origin="Warsaw, Poland",
            destination="Lisbon, Portugal",
            departure_date=date(2026, 6, 1),
            return_date=date(2026, 6, 5),
            adults=2,
        )
    }


def _install_transport(monkeypatch: pytest.MonkeyPatch, result: Any) -> None:
    async def fake_create(currency: str | None = None) -> Any:
        return result

    monkeypatch.setattr(nodes, "create_transport_agent", fake_create)


def _install_destination(monkeypatch: pytest.MonkeyPatch, result: Any) -> None:
    async def fake_create() -> Any:
        return result

    monkeypatch.setattr(nodes, "create_destination_agent", fake_create)


@pytest.mark.asyncio
async def test_transport_agent_closes_adapter_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = _RecordingAdapter()
    _install_transport(monkeypatch, (_FakeAgent(), [adapter]))

    await nodes.transport_agent(_state())

    assert adapter.client.close_calls == 1


@pytest.mark.asyncio
async def test_transport_agent_closes_adapter_on_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = _RecordingAdapter()
    _install_transport(monkeypatch, (_FakeAgent(RuntimeError("boom")), [adapter]))

    out = await nodes.transport_agent(_state())

    assert adapter.client.close_calls == 1
    assert any("failed" in error for error in out["errors"])


@pytest.mark.asyncio
async def test_transport_agent_closes_adapter_on_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = _RecordingAdapter()
    _install_transport(monkeypatch, (_FakeAgent(asyncio.CancelledError()), [adapter]))

    with pytest.raises(asyncio.CancelledError):
        await nodes.transport_agent(_state())

    assert adapter.client.close_calls == 1


@pytest.mark.asyncio
async def test_transport_agent_tolerates_bare_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A factory/test double that returns a bare agent must not crash cleanup.
    _install_transport(monkeypatch, _FakeAgent())

    await nodes.transport_agent(_state())


@pytest.mark.asyncio
async def test_destination_agent_closes_both_adapters_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    discovery = _RecordingAdapter()
    conditions = _RecordingAdapter()
    _install_destination(monkeypatch, (_FakeAgent(), [discovery, conditions]))

    await nodes.destination_agent(_state())

    assert discovery.client.close_calls == 1
    assert conditions.client.close_calls == 1


@pytest.mark.asyncio
async def test_destination_agent_closes_both_adapters_on_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    discovery = _RecordingAdapter()
    conditions = _RecordingAdapter()
    _install_destination(
        monkeypatch, (_FakeAgent(RuntimeError("boom")), [discovery, conditions])
    )

    out = await nodes.destination_agent(_state())

    assert discovery.client.close_calls == 1
    assert conditions.client.close_calls == 1
    assert any("failed" in error for error in out["errors"])


@pytest.mark.asyncio
async def test_destination_agent_closes_both_adapters_on_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    discovery = _RecordingAdapter()
    conditions = _RecordingAdapter()
    _install_destination(
        monkeypatch,
        (_FakeAgent(asyncio.CancelledError()), [discovery, conditions]),
    )

    with pytest.raises(asyncio.CancelledError):
        await nodes.destination_agent(_state())

    assert discovery.client.close_calls == 1
    assert conditions.client.close_calls == 1


@pytest.mark.asyncio
async def test_destination_cleanup_isolates_a_failing_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    failing = _FailingAdapter()
    healthy = _RecordingAdapter()
    _install_destination(monkeypatch, (_FakeAgent(), [failing, healthy]))

    await nodes.destination_agent(_state())

    # A failure closing the first adapter must not skip the second.
    assert healthy.client.close_calls == 1


@pytest.mark.asyncio
async def test_cleanup_failure_does_not_mask_the_node_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(
        monkeypatch, (_FakeAgent(RuntimeError("boom")), [_FailingAdapter()])
    )

    out = await nodes.transport_agent(_state())

    # The graceful degraded result survives a raising close.
    assert any("failed" in error for error in out["errors"])


@pytest.mark.asyncio
async def test_cleanup_failure_does_not_mask_cancellation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_transport(
        monkeypatch, (_FakeAgent(asyncio.CancelledError()), [_FailingAdapter()])
    )

    with pytest.raises(asyncio.CancelledError):
        await nodes.transport_agent(_state())
