"""Support for control of ElkM1 binary sensors."""

from typing import Any, override

from elkm1_lib.const import ZoneLogicalStatus, ZoneType
from elkm1_lib.elements import Element
from elkm1_lib.elk import Elk
from elkm1_lib.panel import Panel
from elkm1_lib.zones import Zone

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ElkAttachedEntity, ElkEntity, create_elk_entities
from .models import ElkM1ConfigEntry, ELKM1Data


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ElkM1ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the Elk-M1 sensor platform."""
    elk_data = config_entry.runtime_data
    elk = elk_data.elk
    auto_configure = elk_data.auto_configure

    entities: list[ElkEntity] = []
    for element in elk.zones:
        # Don't create binary sensors for zones that are analog
        if element.definition in {ZoneType.TEMPERATURE, ZoneType.ANALOG_ZONE}:  # type: ignore[attr-defined]
            continue

        if auto_configure:
            if not element.configured:
                continue
        elif not elk_data.config["zone"]["included"][element.index]:
            continue

        entities.append(ElkBinarySensor(element, elk, elk_data))

    create_elk_entities(
        elk_data, [elk.panel], "panel", ElkTroubleBinarySensor, entities
    )

    async_add_entities(entities)


class ElkBinarySensor(ElkAttachedEntity, BinarySensorEntity):
    """Representation of ElkM1 binary sensor."""

    _element: Zone
    _attr_entity_registry_enabled_default = False

    @override
    def _element_changed(self, element: Element, changeset: dict[str, Any]) -> None:
        # Zone in NORMAL state is OFF; any other state is ON
        self._attr_is_on = bool(
            self._element.logical_status is not ZoneLogicalStatus.NORMAL
        )


class ElkTroubleBinarySensor(ElkAttachedEntity, BinarySensorEntity):
    """Representation of a panel system trouble indicator."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "system_trouble"
    _element: Panel

    def __init__(
        self,
        element: Panel,
        elk: Elk,
        elk_data: ELKM1Data,
    ) -> None:
        """Initialize the trouble indicator."""
        super().__init__(element, elk, elk_data)
        del self._attr_name
        self._unique_id += "_system_trouble"

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the panel index and original trouble description."""
        return {
            **self.initial_attrs(),
            "system_trouble_status": self._element.system_trouble_status,
        }

    @override
    def _element_changed(self, element: Element, changeset: dict[str, Any]) -> None:
        self._attr_is_on = bool(self._element.system_trouble_status)
