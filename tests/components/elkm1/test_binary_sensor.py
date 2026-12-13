"""Tests for Elk-M1 trouble indicators."""

from unittest.mock import Mock

from elkm1_lib import Elk
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        pytest.param("", STATE_OFF, id="clear"),
        pytest.param("AC Fail", STATE_ON, id="ac"),
        pytest.param(
            "Low Battery Control",
            STATE_ON,
            id="panel-battery",
        ),
        pytest.param(
            "Transmitter Low Battery zone 107, Lost Transmitter zone 7",
            STATE_ON,
            id="wireless",
        ),
        pytest.param(
            "AC Fail, Low Battery Control, Transmitter Low Battery zone 7, "
            "Lost Transmitter zone 107",
            STATE_ON,
            id="simultaneous",
        ),
        pytest.param(
            "Box Tamper zone 7, Fire zone 107",
            STATE_ON,
            id="unrelated",
        ),
    ],
)
async def test_trouble_states(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    status: str,
    expected: str,
) -> None:
    """Retain library trouble descriptions and clear the indicator on an update."""
    elk.panel.system_trouble_status = status
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    entity_id = entity_registry.async_get_entity_id(
        "binary_sensor", "elkm1", "elkm1_panel_001_system_trouble"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    assert state.state == expected
    assert state.attributes["system_trouble_status"] == status

    elk.panel.setattr("system_trouble_status", "AC Fail")
    await hass.async_block_till_done()
    elk.panel.setattr("system_trouble_status", "")
    await hass.async_block_till_done()

    states = hass.states.async_all("binary_sensor")
    assert len(states) == 1
    assert {state.state for state in states} == {STATE_OFF}


async def test_trouble_unavailable(
    hass: HomeAssistant, elk: Elk, config_entry: MockConfigEntry
) -> None:
    """A disconnected panel does not report healthy trouble indicators."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert isinstance(elk.is_connected, Mock)
    elk.is_connected.return_value = False
    elk.panel.setattr("system_trouble_status", "AC Fail")
    await hass.async_block_till_done()

    states = hass.states.async_all("binary_sensor")
    assert len(states) == 1
    assert {state.state for state in states} == {STATE_UNAVAILABLE}
