"""Tests for Elk-M1 stored event log reads."""

from unittest.mock import AsyncMock, patch

from elkm1_lib import Elk
from elkm1_lib.event_log import EventLogBusyError
import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry, MockUser

from homeassistant.components.elkm1.const import CONF_AUTO_CONFIGURE, DOMAIN
from homeassistant.components.elkm1.services import ElkM1Service, ElkM1ServiceArgument
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PREFIX,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers import entity_registry as er

LOG_ENTRY = {
    "area": 1,
    "event": 1173,
    "number": 7,
    "timestamp": "2026-12-13T10:15:00+00:00",
}


@pytest.mark.parametrize(
    ("service_data", "start", "limit", "indexes", "next_index"),
    [
        pytest.param({}, 1, 20, (1, 2), 3, id="defaults"),
        pytest.param({"limit": 1}, 1, 1, (1,), 2, id="single-entry"),
        pytest.param({"start": 7, "limit": 2}, 7, 2, (7, 8), 9, id="later-page"),
        pytest.param({"start": 511}, 511, 20, (511,), None, id="oldest-entry"),
        pytest.param({}, 1, 20, (), None, id="empty-page"),
    ],
)
async def test_get_event_log_internal_context(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    service_data: dict[str, int],
    start: int,
    limit: int,
    indexes: tuple[int, ...],
    next_index: int | None,
) -> None:
    """An internal call returns a page without changing live alarm attribution."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    alarm_id = entity_registry.async_get_entity_id(
        Platform.ALARM_CONTROL_PANEL, DOMAIN, "elkm1_area_001"
    )
    original_alarm_state = hass.states.get(alarm_id)
    elk.connection.send.reset_mock()
    entries = [{**LOG_ENTRY, "index": index} for index in indexes]

    with patch.object(
        elk, "async_get_event_log", new_callable=AsyncMock, return_value=entries
    ) as read_log:
        response = await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            service_data,
            blocking=True,
            return_response=True,
        )

    read_log.assert_awaited_once_with(start=start, limit=limit)
    assert response == {
        "entries": entries,
        "start": start,
        "count": len(entries),
        "next_index": next_index,
    }
    assert hass.states.get(alarm_id) == original_alarm_state
    elk.connection.send.assert_not_called()


async def test_get_event_log_admin(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    hass_admin_user: MockUser,
) -> None:
    """An administrator can read panel security history."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    with patch.object(
        elk, "async_get_event_log", new_callable=AsyncMock, return_value=[]
    ) as read_log:
        response = await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            {},
            context=Context(user_id=hass_admin_user.id),
            blocking=True,
            return_response=True,
        )

    read_log.assert_awaited_once_with(start=1, limit=20)
    assert response is not None
    assert response["entries"] == []


async def test_get_event_log_nonadmin(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    hass_read_only_user: MockUser,
) -> None:
    """A nonadministrator cannot bypass access checks using a panel prefix."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    with (
        patch.object(elk, "async_get_event_log", new_callable=AsyncMock) as read_log,
        pytest.raises(Unauthorized),
    ):
        await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            {},
            context=Context(user_id=hass_read_only_user.id),
            blocking=True,
            return_response=True,
        )

    read_log.assert_not_awaited()


@pytest.mark.parametrize("config_entry", ["", "annex"], indirect=True)
async def test_get_event_log_prefix(
    hass: HomeAssistant, elk: Elk, config_entry: MockConfigEntry
) -> None:
    """Find the configured panel by its prefix."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    with patch.object(
        elk, "async_get_event_log", new_callable=AsyncMock, return_value=[]
    ) as read_log:
        await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            {ElkM1ServiceArgument.PREFIX: config_entry.data[CONF_PREFIX]},
            blocking=True,
            return_response=True,
        )

    read_log.assert_awaited_once_with(start=1, limit=20)


@pytest.mark.parametrize(
    "service_data",
    [
        pytest.param({"start": 0}, id="start-too-low"),
        pytest.param({"start": 512}, id="start-too-high"),
        pytest.param({"limit": 0}, id="limit-too-low"),
        pytest.param({"limit": 512}, id="limit-too-high"),
        pytest.param({"start": "invalid"}, id="invalid-index"),
        pytest.param({"prefix": []}, id="invalid-prefix"),
    ],
)
async def test_get_event_log_invalid_data(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    service_data: dict[str, object],
) -> None:
    """Reject invalid requests before sending them to the library."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    with (
        patch.object(elk, "async_get_event_log", new_callable=AsyncMock) as read_log,
        pytest.raises(probatio.Invalid),
    ):
        await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            service_data,
            blocking=True,
            return_response=True,
        )

    read_log.assert_not_awaited()


async def test_get_event_log_unknown_panel(
    hass: HomeAssistant, elk: Elk, config_entry: MockConfigEntry
) -> None:
    """A missing prefix produces a translated validation error."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    with (
        patch.object(elk, "async_get_event_log", new_callable=AsyncMock) as read_log,
        pytest.raises(ServiceValidationError) as exc_info,
    ):
        await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            {ElkM1ServiceArgument.PREFIX: "missing"},
            blocking=True,
            return_response=True,
        )

    assert exc_info.value.translation_key == "event_log_panel_not_found"
    assert exc_info.value.translation_placeholders == {"prefix": "missing"}
    read_log.assert_not_awaited()


async def test_get_event_log_ignores_unloaded_entries(
    hass: HomeAssistant, elk: Elk
) -> None:
    """Skip inactive entries before and after unloading a matching panel."""
    data = {
        CONF_HOST: "elk://127.0.0.1",
        CONF_PREFIX: "annex",
        CONF_USERNAME: "",
        CONF_PASSWORD: "",
        CONF_AUTO_CONFIGURE: True,
    }
    disabled_entry = MockConfigEntry(
        domain=DOMAIN,
        data=data,
        unique_id="aa:bb:cc:dd:ee:01",
        disabled_by=ConfigEntryDisabler.USER,
    )
    disabled_entry.add_to_hass(hass)
    loaded_entry = MockConfigEntry(
        domain=DOMAIN, data=data, unique_id="aa:bb:cc:dd:ee:02"
    )
    loaded_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(loaded_entry.entry_id)
    await hass.async_block_till_done()
    assert disabled_entry.state is ConfigEntryState.NOT_LOADED
    assert loaded_entry.state is ConfigEntryState.LOADED

    with patch.object(
        elk, "async_get_event_log", new_callable=AsyncMock, return_value=[]
    ) as read_log:
        response = await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            {ElkM1ServiceArgument.PREFIX: "annex"},
            blocking=True,
            return_response=True,
        )
        assert response is not None
        assert response["count"] == 0

        assert await hass.config_entries.async_unload(loaded_entry.entry_id)
        with pytest.raises(ServiceValidationError) as exc_info:
            await hass.services.async_call(
                DOMAIN,
                ElkM1Service.GET_EVENT_LOG,
                {ElkM1ServiceArgument.PREFIX: "annex"},
                blocking=True,
                return_response=True,
            )

    assert exc_info.value.translation_key == "event_log_panel_not_found"
    read_log.assert_awaited_once_with(start=1, limit=20)


@pytest.mark.parametrize(
    ("error", "error_key"),
    [
        pytest.param(ConnectionError(), "event_log_unavailable", id="unavailable"),
        pytest.param(TimeoutError(), "event_log_timeout", id="timeout"),
        pytest.param(EventLogBusyError(), "event_log_busy", id="busy"),
    ],
)
async def test_get_event_log_errors(
    hass: HomeAssistant,
    elk: Elk,
    config_entry: MockConfigEntry,
    error: Exception,
    error_key: str,
) -> None:
    """Translate known failures without returning incomplete history."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    with (
        patch.object(
            elk, "async_get_event_log", new_callable=AsyncMock, side_effect=error
        ),
        pytest.raises(HomeAssistantError) as exc_info,
    ):
        await hass.services.async_call(
            DOMAIN,
            ElkM1Service.GET_EVENT_LOG,
            {},
            blocking=True,
            return_response=True,
        )

    assert exc_info.value.translation_key == error_key


async def test_get_event_log_requires_response(
    hass: HomeAssistant, elk: Elk, config_entry: MockConfigEntry
) -> None:
    """A history request always requires a response consumer."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    with (
        patch.object(elk, "async_get_event_log", new_callable=AsyncMock) as read_log,
        pytest.raises(ServiceValidationError) as exc_info,
    ):
        await hass.services.async_call(
            DOMAIN, ElkM1Service.GET_EVENT_LOG, {}, blocking=True
        )

    assert exc_info.value.translation_key == "service_lacks_response_request"
    read_log.assert_not_awaited()
