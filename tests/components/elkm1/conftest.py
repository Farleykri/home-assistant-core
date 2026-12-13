"""Shared fixtures for Elk-M1 entity tests."""

from collections.abc import AsyncGenerator
from unittest.mock import Mock, patch

from elkm1_lib import Elk
from elkm1_lib.message import MsgHandler
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.elkm1.const import DOMAIN
from homeassistant.const import CONF_HOST, CONF_PREFIX
from homeassistant.core import HomeAssistant

from . import MOCK_MAC, _patch_discovery


@pytest.fixture
async def elk() -> AsyncGenerator[Elk]:
    """Provide an Elk with a named area and keypad and no network access."""
    elk = Elk({"url": "elk://127.0.0.1"})
    elk.panel.elkm1_version = "5.3.42"
    elk.panel.temperature_units = "F"
    elk.areas[0].name = "House"
    elk.areas[0]._configured = True
    elk.keypads[0].name = "Front keypad"
    elk.keypads[0].area = 0
    elk.keypads[0].temperature = 68
    elk.keypads[0]._configured = True
    original_add_handler = elk.add_handler

    def add_handler(message_type: str, handler: MsgHandler) -> None:
        original_add_handler(message_type, handler)
        if message_type == "login":
            handler(succeeded=True)
        elif message_type == "sync_complete":
            handler()

    with (
        patch.object(elk, "connect"),
        patch.object(elk, "disconnect"),
        patch.object(elk, "is_connected", Mock(return_value=True)),
        patch.object(elk, "is_paused", Mock(return_value=False)),
        patch.object(elk, "add_handler", side_effect=add_handler),
        patch.object(elk.connection, "send"),
        patch("homeassistant.components.elkm1.Elk", return_value=elk),
        _patch_discovery(),
    ):
        yield elk


@pytest.fixture
def config_entry(
    hass: HomeAssistant, request: pytest.FixtureRequest
) -> MockConfigEntry:
    """Provide an Elk config entry using named-element discovery."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "elk://127.0.0.1",
            CONF_PREFIX: getattr(request, "param", ""),
            "username": "",
            "password": "",
            "auto_configure": True,
        },
        unique_id=MOCK_MAC,
    )
    entry.add_to_hass(hass)
    return entry
