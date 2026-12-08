"""Tests for Infoplaza payload parsing helpers."""

from datetime import date

from travel_agent.integrations.infoplaza.parsing import (
    epoch_to_local_date,
    icon_code,
)


def test_epoch_to_local_date_uses_response_timezone() -> None:
    # 2026-09-01T22:00:00Z is local midnight on 2026-09-02 in Amsterdam.
    assert epoch_to_local_date(1788300000, "Europe/Amsterdam") == date(2026, 9, 2)


def test_epoch_to_local_date_rejects_invalid_inputs() -> None:
    assert epoch_to_local_date(None, "Europe/London") is None
    assert epoch_to_local_date(True, "Europe/London") is None
    assert epoch_to_local_date("1788300000", "Europe/London") is None
    assert epoch_to_local_date(1788300000, "Not/AZone") is None
    assert epoch_to_local_date(1788300000, "") is None


def test_icon_code_prefers_extended_icon() -> None:
    assert icon_code({"icon": "A", "iconExtended": "A004D"}) == "A004D"
    assert icon_code({"icon": "A"}) == "A"
    assert icon_code({"icon": "", "iconExtended": "A004D"}) == "A004D"
    assert icon_code({"icon": ""}) is None
    assert icon_code({}) is None
    assert icon_code("not a dict") is None
