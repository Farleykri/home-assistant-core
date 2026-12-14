"""Support for control of ElkM1 binary sensors."""

from dataclasses import dataclass
from functools import partial
from typing import Any, override

from elkm1_lib.const import SystemTrouble, ZoneLogicalStatus, ZoneType
from elkm1_lib.elements import Element
from elkm1_lib.elk import Elk
from elkm1_lib.panel import Panel
from elkm1_lib.zones import Zone

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ElkAttachedEntity, ElkEntity, create_elk_entities
from .models import ElkM1ConfigEntry, ELKM1Data


@dataclass(frozen=True, kw_only=True)
class ElkTroubleDescription(BinarySensorEntityDescription):
    """Describe an Elk system trouble indicator."""

    condition: SystemTrouble | None = None


TROUBLE_DESCRIPTIONS = (
    ElkTroubleDescription(
        key="system_trouble",
        translation_key="system_trouble",
        device_class=BinarySensorDeviceClass.PROBLEM,
    ),
    ElkTroubleDescription(
        key="ac_failure",
        translation_key="ac_failure",
        device_class=BinarySensorDeviceClass.PROBLEM,
        condition=SystemTrouble.AC_FAIL,
    ),
    ElkTroubleDescription(
        key="panel_battery_low",
        translation_key="panel_battery_low",
        device_class=BinarySensorDeviceClass.BATTERY,
        condition=SystemTrouble.LOW_BATTERY_CONTROL,
    ),
    ElkTroubleDescription(
        key="transmitter_battery_low",
        translation_key="transmitter_battery_low",
        device_class=BinarySensorDeviceClass.BATTERY,
        condition=SystemTrouble.TRANSMITTER_LOW_BATTERY,
    ),
    ElkTroubleDescription(
        key="lost_transmitter",
        translation_key="lost_transmitter",
        device_class=BinarySensorDeviceClass.PROBLEM,
        condition=SystemTrouble.LOST_TRANSMITTER,
    ),
)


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

    for description in TROUBLE_DESCRIPTIONS:
        create_elk_entities(
            elk_data,
            [elk.panel],
            "panel",
            partial(ElkTroubleBinarySensor, description=description),
            entities,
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
    _element: Panel
    entity_description: ElkTroubleDescription

    def __init__(
        self,
        element: Panel,
        elk: Elk,
        elk_data: ELKM1Data,
        *,
        description: ElkTroubleDescription,
    ) -> None:
        """Initialize the trouble indicator."""
        super().__init__(element, elk, elk_data)
        self.entity_description = description
        del self._attr_name
        self._unique_id += f"_{description.key}"

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the trouble details reported by the panel."""
        attrs = self.initial_attrs()
        condition = self.entity_description.condition
        if condition is None:
            attrs["system_trouble_status"] = self._element.system_trouble_status
        elif (zone := self._element.system_troubles.get(condition)) is not None:
            attrs["zone"] = zone
        return attrs

    @override
    def _element_changed(self, element: Element, changeset: dict[str, Any]) -> None:
        condition = self.entity_description.condition
        self._attr_is_on = (
            bool(self._element.system_trouble_status)
            if condition is None
            else condition in self._element.system_troubles
        )
