"""Tests for Elk-M1 entity identity compatibility."""

from unittest.mock import AsyncMock, Mock, patch

from elkm1_lib import Elk
from elkm1_lib.const import ChimeMode, KeypadLedState, SystemTrouble
from elkm1_lib.message import MessageEncode, MsgHandler
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.elkm1.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PREFIX,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er


@pytest.mark.usefixtures("elk")
@pytest.mark.parametrize(
    ("config_entry", "uid_prefix"),
    [
        pytest.param("", "elkm1", id="default-panel"),
        pytest.param("annex", "elkm1m_annex", id="prefixed-panel"),
    ],
    indirect=["config_entry"],
)
async def test_entity_identity_compatibility(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    uid_prefix: str,
) -> None:
    """New entities coexist with existing identifiers for every panel prefix."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    for domain, suffix in (
        ("sensor", "panel_001"),
        ("sensor", "keypad_001"),
        ("alarm_control_panel", "area_001"),
        ("binary_sensor", "panel_001_system_trouble"),
        ("binary_sensor", "panel_001_ac_failure"),
        ("binary_sensor", "panel_001_panel_battery_low"),
        ("binary_sensor", "panel_001_transmitter_battery_low"),
        ("binary_sensor", "panel_001_lost_transmitter"),
        ("sensor", "area_001_chime_mode"),
        ("sensor", "keypad_001_f1_led"),
        ("button", "keypad_001_cycle_chime"),
        ("button", "keypad_001_f1"),
    ):
        assert (
            entity_registry.async_get_entity_id(
                domain, "elkm1", f"{uid_prefix}_{suffix}"
            )
            is not None
        )


async def test_panel_state_and_control_isolation(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Panel prefixes isolate state callbacks and control commands."""
    second = Elk({"url": "elk://127.0.0.2"})
    second.panel.elkm1_version = "5.3.42"
    second.panel.temperature_units = "F"
    second.areas[0].name = "Annex"
    second.areas[0]._configured = True
    second.keypads[0].name = "Annex keypad"
    second.keypads[0].area = 0
    second.keypads[0].temperature = 68
    second.keypads[0]._configured = True
    original_add_handler = second.add_handler

    def add_handler(message_type: str, handler: MsgHandler) -> None:
        original_add_handler(message_type, handler)
        if message_type == "login":
            handler(succeeded=True)
        elif message_type == "sync_complete":
            handler()

    second_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **config_entry.data,
            CONF_HOST: "elk://127.0.0.2",
            CONF_PREFIX: "annex",
        },
        unique_id="aa:bb:cc:dd:ee:02",
    )
    second_entry.add_to_hass(hass)

    with (
        patch.object(second, "connect"),
        patch.object(second, "disconnect"),
        patch.object(second, "is_connected", Mock(return_value=True)),
        patch.object(second, "is_paused", Mock(return_value=False)),
        patch.object(second, "add_handler", side_effect=add_handler),
        patch.object(second.connection, "send"),
        patch("homeassistant.components.elkm1.Elk", side_effect=[elk, second]),
    ):
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        assert config_entry.state is ConfigEntryState.LOADED
        assert second_entry.state is ConfigEntryState.LOADED

        first_chime = entity_registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, "elkm1_area_001_chime_mode"
        )
        second_chime = entity_registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, "elkm1m_annex_area_001_chime_mode"
        )
        first_trouble = entity_registry.async_get_entity_id(
            Platform.BINARY_SENSOR, DOMAIN, "elkm1_panel_001_system_trouble"
        )
        second_trouble = entity_registry.async_get_entity_id(
            Platform.BINARY_SENSOR, DOMAIN, "elkm1m_annex_panel_001_system_trouble"
        )
        second_button = entity_registry.async_get_entity_id(
            Platform.BUTTON, DOMAIN, "elkm1m_annex_keypad_001_cycle_chime"
        )

        elk.areas[0].setattr("chime_mode", ("CHIME", ChimeMode.CHIME))
        second.areas[0].setattr("chime_mode", ("VOICE", ChimeMode.VOICE))
        elk.panel.setattr("system_trouble_status", "AC Fail")
        await hass.async_block_till_done()

        assert hass.states.get(first_chime).state == "chime"
        assert hass.states.get(second_chime).state == "voice"
        assert hass.states.get(first_trouble).state == STATE_ON
        assert hass.states.get(second_trouble).state == STATE_OFF

        second.panel.setattr("system_trouble_status", "Low Battery Control")
        elk.panel.setattr("system_trouble_status", "")
        await hass.async_block_till_done()

        assert hass.states.get(first_trouble).state == STATE_OFF
        assert hass.states.get(second_trouble).state == STATE_ON
        elk.connection.send.reset_mock()
        second.connection.send.reset_mock()

        await hass.services.async_call(
            BUTTON_DOMAIN,
            "press",
            {"entity_id": second_button},
            blocking=True,
        )

        second.connection.send.assert_called_once_with(MessageEncode("09kf01C00", "KF"))
        elk.connection.send.assert_not_called()

        history = [
            {
                "index": 1,
                "event": 1173,
                "number": 8,
                "area": 1,
                "timestamp": "2026-01-02T03:04:00+00:00",
            }
        ]
        with (
            patch.object(
                elk, "async_get_event_log", new_callable=AsyncMock
            ) as first_read,
            patch.object(
                second, "async_get_event_log", new_callable=AsyncMock
            ) as second_read,
        ):
            second_read.return_value = history
            response = await hass.services.async_call(
                DOMAIN,
                "get_event_log",
                {"prefix": "annex", "limit": 1},
                blocking=True,
                return_response=True,
            )
            assert response["entries"] == history
            second_read.assert_awaited_once_with(start=1, limit=1)
            first_read.assert_not_called()
            assert elk.areas[0].last_log is None
            assert second.areas[0].last_log is None

        assert await hass.config_entries.async_unload(second_entry.entry_id)
        assert await hass.config_entries.async_unload(config_entry.entry_id)


async def test_entity_updates_stop_after_unload(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Unloaded entities stop receiving panel and keypad state updates."""
    entity_registry.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        "elkm1_keypad_001_f1_led",
        config_entry=config_entry,
        disabled_by=None,
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    entity_ids = [
        entry.entity_id
        for entry in er.async_entries_for_config_entry(
            entity_registry, config_entry.entry_id
        )
    ]
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    unloaded_states = {
        entity_id: hass.states.get(entity_id) for entity_id in entity_ids
    }
    assert all(
        state is None or state.state == STATE_UNAVAILABLE
        for state in unloaded_states.values()
    )

    elk.panel.setattr("system_troubles", {SystemTrouble.AC_FAIL: None})
    elk.panel.setattr("system_trouble_status", "AC Fail")
    elk.keypads[0].setattr("function_key_leds", (KeypadLedState.ON,) * 6)
    await hass.async_block_till_done()

    assert {
        entity_id: hass.states.get(entity_id) for entity_id in entity_ids
    } == unloaded_states


async def test_diagnostics_unavailable_on_disconnect(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Transport loss marks diagnostics unavailable without another data update."""
    led_entry = entity_registry.async_get_or_create(
        Platform.SENSOR,
        DOMAIN,
        "elkm1_keypad_001_f1_led",
        config_entry=config_entry,
        disabled_by=None,
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert isinstance(elk.is_connected, Mock)
    elk.is_connected.return_value = False
    elk.connection.disconnect()
    await hass.async_block_till_done()

    assert {state.state for state in hass.states.async_all(Platform.BINARY_SENSOR)} == {
        STATE_UNAVAILABLE
    }
    assert hass.states.get(led_entry.entity_id).state == STATE_UNAVAILABLE

    elk.is_connected.return_value = True
    elk._notifier.notify("connected", {})
    await hass.async_block_till_done()

    assert {state.state for state in hass.states.async_all(Platform.BINARY_SENSOR)} == {
        STATE_OFF
    }
    assert hass.states.get(led_entry.entity_id).state == "unknown"
