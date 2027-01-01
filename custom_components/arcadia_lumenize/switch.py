"""Auto and password lock switches for Arcadia / LumenIZE BLE."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .device import ArcadiaBleDevice

# The link on the device page. It opens the integration page, which has Configure.
CONFIGURATION_URL = f"homeassistant://config/integrations/integration/{DOMAIN}"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device: ArcadiaBleDevice = hass.data[DOMAIN][entry.entry_id]
    name = entry.data.get("name", entry.data["address"])
    async_add_entities(
        [ArcadiaBLEAutoSwitch(device, name), ArcadiaBLELockSwitch(device, name)]
    )


class ArcadiaBLESwitch(SwitchEntity):
    """A switch that shows what the lamp reports."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _key: str

    def __init__(self, device: ArcadiaBleDevice, device_name: str) -> None:
        self._device = device
        self._device_name = device_name
        self._attr_unique_id = f"{device.address.replace(':', '_')}_{self._key}"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._device.address)},
            connections={(CONNECTION_BLUETOOTH, self._device.address)},
            name=self._device_name,
            manufacturer="Arcadia / LumenIZE",
            model=self._device.model,
            configuration_url=CONFIGURATION_URL,
        )

    @property
    def available(self) -> bool:
        return self._device.available

    async def async_added_to_hass(self) -> None:
        self._device.register_callback(self._device_update)

    async def async_will_remove_from_hass(self) -> None:
        self._device.unregister_callback(self._device_update)

    def _device_update(self) -> None:
        self.async_write_ha_state()


class ArcadiaBLEAutoSwitch(ArcadiaBLESwitch):
    """Let the lamp follow its own schedule."""

    _key = "auto"
    _attr_translation_key = "auto"
    _attr_icon = "mdi:calendar-clock"

    @property
    def is_on(self) -> bool | None:
        return self._device.auto

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._device.async_set_auto(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._device.async_set_auto(False)


class ArcadiaBLELockSwitch(ArcadiaBLESwitch):
    """Ask for the lamp password, like the padlock in the app."""

    _key = "password_lock"
    _attr_translation_key = "password_lock"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def icon(self) -> str:
        return "mdi:lock-open-variant" if self.is_on is False else "mdi:lock"

    @property
    def is_on(self) -> bool | None:
        return self._device.locked

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._device.async_set_lock(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._device.async_set_lock(False)
