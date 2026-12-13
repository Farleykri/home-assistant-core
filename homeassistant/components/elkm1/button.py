"""Support for Elk-M1 keypad buttons."""

from dataclasses import dataclass
from functools import partial
from typing import Any, override

from elkm1_lib.const import FunctionKeys
from elkm1_lib.elk import Elk
from elkm1_lib.keypads import Keypad

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import ElkAttachedEntity, ElkEntity, create_elk_entities
from .models import ElkM1ConfigEntry, ELKM1Data


@dataclass(frozen=True, kw_only=True)
class ElkKeypadButtonDescription(ButtonEntityDescription):
    """Describe a keypad function button."""

    function_key: FunctionKeys


BUTTON_DESCRIPTIONS = (
    ElkKeypadButtonDescription(
        key="cycle_chime",
        translation_key="cycle_chime",
        function_key=FunctionKeys.CHIME,
    ),
    ElkKeypadButtonDescription(
        key="silence_trouble",
        translation_key="silence_trouble",
        function_key=FunctionKeys.STAR,
    ),
    *(
        ElkKeypadButtonDescription(
            key=key.name.lower(),
            translation_key=key.name.lower(),
            function_key=key,
            entity_registry_enabled_default=False,
        )
        for key in (
            FunctionKeys.F1,
            FunctionKeys.F2,
            FunctionKeys.F3,
            FunctionKeys.F4,
            FunctionKeys.F5,
            FunctionKeys.F6,
        )
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ElkM1ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the Elk-M1 keypad button platform."""
    elk_data = config_entry.runtime_data
    entities: list[ElkEntity] = []
    for description in BUTTON_DESCRIPTIONS:
        create_elk_entities(
            elk_data,
            elk_data.elk.keypads,
            "keypad",
            partial(ElkKeypadButton, description=description),
            entities,
        )
    async_add_entities(entities)


class ElkKeypadButton(ElkAttachedEntity, ButtonEntity):
    """A function button on an Elk-M1 keypad."""

    _element: Keypad
    entity_description: ElkKeypadButtonDescription

    def __init__(
        self,
        element: Keypad,
        elk: Elk,
        elk_data: ELKM1Data,
        *,
        description: ElkKeypadButtonDescription,
    ) -> None:
        """Initialize the keypad button."""
        super().__init__(element, elk, elk_data)
        self.entity_description = description
        self._unique_id += f"_{description.key}"
        del self._attr_name
        self._attr_translation_placeholders = {"keypad": element.name}

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return keypad and area indexes."""
        return {**self.initial_attrs(), "area": self._element.area + 1}

    @override
    async def async_press(self) -> None:
        """Send the function key to this keypad."""
        self._element.press_function_key(self.entity_description.function_key)
