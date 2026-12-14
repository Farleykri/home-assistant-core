"""Tests for Elk-M1 chime mode and keypad LED sensors."""

from unittest.mock import Mock

from elkm1_lib.const import KeypadLedState
from elkm1_lib.elk import Elk
from elkm1_lib.message import kf_decode
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.elkm1.const import (
    CONF_AUTO_CONFIGURE,
    DOMAIN,
    ELK_ELEMENTS,
    EVENT_ELKM1_KEYPAD_KEY_PRESSED,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        pytest.param("0", "off", id="off"),
        pytest.param("1", "chime", id="chime"),
        pytest.param("2", "voice", id="voice"),
        pytest.param("3", "chime_and_voice", id="chime-and-voice"),
    ],
)
async def test_chime_mode_update(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    elk: Elk,
    entity_registry: er.EntityRegistry,
    mode: str,
    expected: str,
) -> None:
    """A real KF decoder and library callback update the mode sensor."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_id = entity_registry.async_get_entity_id(
        "sensor", "elkm1", "elkm1_area_001_chime_mode"
    )
    assert hass.states.get(entity_id).state == "unknown"

    elk.areas._kf_handler(**kf_decode(f"00KF010{mode}000000000"))
    await hass.async_block_till_done()

    state = hass.states.get(entity_id)
    assert state.state == expected
    assert state.attributes["index"] == 1
    assert state.attributes["options"] == [
        "off",
        "chime",
        "voice",
        "chime_and_voice",
    ]
    assert "House" in state.attributes["friendly_name"]


async def test_chime_modes_are_per_area(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    elk: Elk,
    entity_registry: er.EntityRegistry,
) -> None:
    """A chime report updates different areas independently."""
    elk.areas[1].name = "Garage"
    elk.areas[1]._configured = True
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    elk.areas._kf_handler(**kf_decode("00KF0101300000000"))
    await hass.async_block_till_done()

    first = entity_registry.async_get_entity_id(
        "sensor", "elkm1", "elkm1_area_001_chime_mode"
    )
    second = entity_registry.async_get_entity_id(
        "sensor", "elkm1", "elkm1_area_002_chime_mode"
    )
    assert hass.states.get(first).state == "chime"
    assert hass.states.get(second).state == "chime_and_voice"


@pytest.mark.usefixtures("elk")
@pytest.mark.parametrize(
    ("auto_configure", "enabled", "include", "exclude", "expected_indexes"),
    [
        pytest.param(True, True, [], [], [1], id="auto-configured"),
        pytest.param(False, True, [[2, 2]], [], [2], id="included-second"),
        pytest.param(False, True, [[1, 2]], [[1, 1]], [2], id="excluded-first"),
        pytest.param(False, False, [[1, 2]], [], [], id="disabled-areas"),
    ],
)
async def test_setup_chime_sensors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    auto_configure: bool,
    enabled: bool,
    include: list[list[int]],
    exclude: list[list[int]],
    expected_indexes: list[int],
) -> None:
    """Area configuration applies to the new sensor."""
    hass.config_entries.async_update_entry(
        config_entry,
        data={
            **config_entry.data,
            CONF_AUTO_CONFIGURE: auto_configure,
            **{
                element: {"enabled": False, "include": [], "exclude": []}
                for element in ELK_ELEMENTS
            },
            "area": {"enabled": enabled, "include": include, "exclude": exclude},
        },
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert {
        entry.unique_id
        for entry in er.async_entries_for_config_entry(
            entity_registry, config_entry.entry_id
        )
        if entry.domain == Platform.SENSOR and entry.unique_id.endswith("_chime_mode")
    } == {f"elkm1_area_{index:03}_chime_mode" for index in expected_indexes}


@pytest.mark.parametrize(
    ("config_entry", "uid_prefix"),
    [
        pytest.param("", "elkm1", id="default-panel"),
        pytest.param("annex", "elkm1m_annex", id="prefixed-panel"),
    ],
    indirect=["config_entry"],
)
async def test_function_key_led_updates(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    elk: Elk,
    entity_registry: er.EntityRegistry,
    uid_prefix: str,
) -> None:
    """Each enabled LED follows its reported state without generating keypresses."""
    entries = [
        entity_registry.async_get_or_create(
            Platform.SENSOR,
            DOMAIN,
            f"{uid_prefix}_keypad_001_f{key}_led",
            config_entry=config_entry,
            suggested_object_id=f"function_key_{key}_led",
            disabled_by=None,
        )
        for key in range(1, 7)
    ]
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert {hass.states.get(entry.entity_id).state for entry in entries} == {
        STATE_UNKNOWN
    }
    events: list[Event] = []

    @callback
    def record_keypress(event: Event) -> None:
        events.append(event)

    unsubscribe = hass.bus.async_listen(EVENT_ELKM1_KEYPAD_KEY_PRESSED, record_keypress)
    elk.keypads[0].setattr(
        "function_key_leds",
        (
            KeypadLedState.OFF,
            KeypadLedState.ON,
            KeypadLedState.BLINKING,
            KeypadLedState.OFF,
            KeypadLedState.ON,
            KeypadLedState.BLINKING,
        ),
    )
    await hass.async_block_till_done()

    assert [hass.states.get(entry.entity_id).state for entry in entries] == [
        "off",
        "on",
        "blinking",
        "off",
        "on",
        "blinking",
    ]
    state = hass.states.get(entries[0].entity_id)
    assert state.attributes["function_key"] == 1
    assert state.attributes["area"] == 1
    assert state.attributes["options"] == ["off", "on", "blinking"]
    assert "Front keypad" in state.attributes["friendly_name"]

    elk.keypads[0].setattr(
        "function_key_leds",
        (
            KeypadLedState.BLINKING,
            KeypadLedState.OFF,
            KeypadLedState.ON,
            KeypadLedState.BLINKING,
            KeypadLedState.OFF,
            KeypadLedState.ON,
        ),
    )
    await hass.async_block_till_done()

    assert [hass.states.get(entry.entity_id).state for entry in entries] == [
        "blinking",
        "off",
        "on",
        "blinking",
        "off",
        "on",
    ]
    assert events == []
    unsubscribe()


@pytest.mark.usefixtures("elk")
async def test_function_key_led_defaults(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Function-key LED diagnostics require explicit enabling."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    for key in range(1, 7):
        entity_id = entity_registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, f"elkm1_keypad_001_f{key}_led"
        )
        entry = entity_registry.async_get(entity_id)
        assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        assert hass.states.get(entity_id) is None


async def test_function_key_led_unavailable(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    elk: Elk,
    entity_registry: er.EntityRegistry,
) -> None:
    """A stale LED state does not appear current after panel disconnection."""
    entry = entity_registry.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        "elkm1_keypad_001_f1_led",
        config_entry=config_entry,
        suggested_object_id="function_key_led",
        disabled_by=None,
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert isinstance(elk.is_connected, Mock)
    elk.is_connected.return_value = False
    elk.keypads[0].setattr("function_key_leds", (KeypadLedState.ON,) * 6)
    await hass.async_block_till_done()

    assert hass.states.get(entry.entity_id).state == STATE_UNAVAILABLE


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
async def test_setup_function_key_led_sensors(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    auto_configure: bool,
    enabled: bool,
    include: list[list[int]],
    exclude: list[list[int]],
    expected_indexes: list[int],
) -> None:
    """Keypad inclusion and disabled sections apply to all six LED entities."""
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
        if entry.domain == Platform.SENSOR and entry.unique_id.endswith("_led")
    } == {
        f"elkm1_keypad_{index:03}_f{key}_led"
        for index in expected_indexes
        for key in range(1, 7)
    }
