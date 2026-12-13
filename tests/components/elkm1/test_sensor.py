"""Tests for Elk-M1 chime mode sensors."""

from elkm1_lib.elk import Elk
from elkm1_lib.message import kf_decode
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.elkm1.const import CONF_AUTO_CONFIGURE, ELK_ELEMENTS
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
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
