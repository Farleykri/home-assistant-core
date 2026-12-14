"""Tests for Elk-M1 trouble indicators."""

from unittest.mock import Mock

from elkm1_lib import Elk
from elkm1_lib.const import SystemTrouble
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
    assert len(states) == 5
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
    assert len(states) == 5
    assert {state.state for state in states} == {STATE_UNAVAILABLE}


@pytest.mark.parametrize(
    ("conditions", "active", "zones"),
    [
        pytest.param({}, set(), {}, id="clear"),
        pytest.param(
            {SystemTrouble.AC_FAIL: None},
            {"ac_failure"},
            {},
            id="ac-failure",
        ),
        pytest.param(
            {SystemTrouble.LOW_BATTERY_CONTROL: None},
            {"panel_battery_low"},
            {},
            id="panel-battery",
        ),
        pytest.param(
            {
                SystemTrouble.TRANSMITTER_LOW_BATTERY: 107,
                SystemTrouble.LOST_TRANSMITTER: 7,
            },
            {"transmitter_battery_low", "lost_transmitter"},
            {"transmitter_battery_low": 107, "lost_transmitter": 7},
            id="wireless",
        ),
        pytest.param(
            {
                SystemTrouble.AC_FAIL: None,
                SystemTrouble.LOW_BATTERY_CONTROL: None,
                SystemTrouble.TRANSMITTER_LOW_BATTERY: 7,
                SystemTrouble.LOST_TRANSMITTER: 107,
            },
            {
                "ac_failure",
                "panel_battery_low",
                "transmitter_battery_low",
                "lost_transmitter",
            },
            {"transmitter_battery_low": 7, "lost_transmitter": 107},
            id="simultaneous",
        ),
        pytest.param(
            {SystemTrouble.BOX_TAMPER: 7, SystemTrouble.FIRE: 107},
            set(),
            {},
            id="unrelated",
        ),
    ],
)
async def test_dedicated_trouble_states(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    conditions: dict[SystemTrouble, int | None],
    active: set[str],
    zones: dict[str, int],
) -> None:
    """Structured conditions determine state independently of the display text."""
    elk.panel.system_trouble_status = "AC Fail"
    elk.panel.system_troubles = conditions
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    for key in (
        "ac_failure",
        "panel_battery_low",
        "transmitter_battery_low",
        "lost_transmitter",
    ):
        entity_id = entity_registry.async_get_entity_id(
            "binary_sensor", "elkm1", f"elkm1_panel_001_{key}"
        )
        state = hass.states.get(entity_id)
        assert state is not None
        assert state.state == (STATE_ON if key in active else STATE_OFF)
        assert state.attributes.get("zone") == zones.get(key)

    elk.panel.setattr("system_troubles", {})
    elk.panel.setattr("system_trouble_status", "")
    await hass.async_block_till_done()

    states = hass.states.async_all("binary_sensor")
    assert {state.state for state in states} == {STATE_OFF}
    assert all("zone" not in state.attributes for state in states)


async def test_wireless_trouble_zone_update(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """An active wireless condition follows the zone supplied by the panel."""
    elk.panel.system_troubles = {SystemTrouble.TRANSMITTER_LOW_BATTERY: 7}
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = entity_registry.async_get_entity_id(
        "binary_sensor", "elkm1", "elkm1_panel_001_transmitter_battery_low"
    )
    assert hass.states.get(entity_id).attributes["zone"] == 7

    elk.panel.setattr("system_troubles", {SystemTrouble.TRANSMITTER_LOW_BATTERY: 107})
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state.state == STATE_ON
    assert state.attributes["zone"] == 107
