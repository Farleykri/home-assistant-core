"""Tests for Elk-M1 keypad buttons."""

from unittest.mock import Mock

from elkm1_lib.elk import Elk
from elkm1_lib.message import MessageEncode
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.elkm1.const import (
    CONF_AUTO_CONFIGURE,
    DOMAIN,
    ELK_ELEMENTS,
)
from homeassistant.const import STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


@pytest.mark.parametrize(
    ("key", "command"),
    [
        pytest.param("cycle_chime", "C", id="cycle-chime"),
        pytest.param("silence_trouble", "*", id="silence-trouble"),
        pytest.param("f1", "1", id="f1"),
        pytest.param("f2", "2", id="f2"),
        pytest.param("f3", "3", id="f3"),
        pytest.param("f4", "4", id="f4"),
        pytest.param("f5", "5", id="f5"),
        pytest.param("f6", "6", id="f6"),
    ],
)
async def test_press_keypad_button(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    elk: Elk,
    entity_registry: er.EntityRegistry,
    key: str,
    command: str,
) -> None:
    """Buttons address the selected keypad and send only their function key."""
    elk.keypads[1].name = "Back keypad"
    elk.keypads[1].area = 2
    elk.keypads[1]._configured = True
    registry_entry = entity_registry.async_get_or_create(
        "button",
        "elkm1",
        f"elkm1_keypad_002_{key}",
        config_entry=config_entry,
        suggested_object_id="keypad_button",
        disabled_by=None,
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    elk.connection.send.reset_mock()

    await hass.services.async_call(
        "button", "press", {"entity_id": registry_entry.entity_id}, blocking=True
    )

    elk.connection.send.assert_called_once_with(
        MessageEncode(f"09kf02{command}00", "KF")
    )
    state = hass.states.get(registry_entry.entity_id)
    assert state is not None
    assert state.attributes["index"] == 2
    assert state.attributes["area"] == 3


@pytest.mark.usefixtures("elk")
async def test_button_defaults(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Programmed function keys require explicit enabling."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    for key in ("cycle_chime", "silence_trouble"):
        entity_id = entity_registry.async_get_entity_id(
            "button", "elkm1", f"elkm1_keypad_001_{key}"
        )
        state = hass.states.get(entity_id)
        assert state is not None
        assert "Front keypad" in state.attributes["friendly_name"]

    for key in ("f1", "f2", "f3", "f4", "f5", "f6"):
        entity_id = entity_registry.async_get_entity_id(
            "button", "elkm1", f"elkm1_keypad_001_{key}"
        )
        assert entity_registry.async_get(entity_id).disabled_by is (
            er.RegistryEntryDisabler.INTEGRATION
        )
        assert hass.states.get(entity_id) is None


@pytest.mark.usefixtures("elk")
@pytest.mark.parametrize(
    ("auto_configure", "enabled", "include", "exclude", "expected_indexes"),
    [
        pytest.param(True, True, [], [], [1], id="auto-configured"),
        pytest.param(False, True, [[2, 2]], [], [2], id="included-second"),
        pytest.param(False, True, [[1, 2]], [[1, 1]], [2], id="excluded-first"),
        pytest.param(False, False, [[1, 2]], [], [], id="disabled-keypads"),
    ],
)
async def test_setup_keypad_buttons(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    auto_configure: bool,
    enabled: bool,
    include: list[list[int]],
    exclude: list[list[int]],
    expected_indexes: list[int],
) -> None:
    """Keypad configuration applies to every new button."""
    hass.config_entries.async_update_entry(
        config_entry,
        data={
            **config_entry.data,
            CONF_AUTO_CONFIGURE: auto_configure,
            **{
                element: {"enabled": False, "include": [], "exclude": []}
                for element in ELK_ELEMENTS
            },
            "keypad": {"enabled": enabled, "include": include, "exclude": exclude},
        },
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert {
        entry.unique_id
        for entry in er.async_entries_for_config_entry(
            entity_registry, config_entry.entry_id
        )
        if entry.domain == Platform.BUTTON
    } == {
        f"elkm1_keypad_{index:03}_{key}"
        for index in expected_indexes
        for key in (
            "cycle_chime",
            "silence_trouble",
            "f1",
            "f2",
            "f3",
            "f4",
            "f5",
            "f6",
        )
    }


async def test_button_availability(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """A disconnected panel makes its control unavailable."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = entity_registry.async_get_entity_id(
        Platform.BUTTON, DOMAIN, "elkm1_keypad_001_cycle_chime"
    )
    assert hass.states.get(entity_id).state != STATE_UNAVAILABLE

    assert isinstance(elk.is_connected, Mock)
    elk.is_connected.return_value = False
    elk.keypads[0].setattr("temperature", 70)
    await hass.async_block_till_done()

    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
