"""Auto switch for Arcadia / LumenIZE BLE."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .device import ArcadiaBleDevice


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device: ArcadiaBleDevice = hass.data[DOMAIN][entry.entry_id]
    name = entry.data.get("name", entry.data["address"])
    async_add_entities([ArcadiaBLEAutoSwitch(device, name)])


class ArcadiaBLEAutoSwitch(SwitchEntity):
    """Let the lamp follow its own schedule. Shows what the lamp reports."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "auto"
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, device: ArcadiaBleDevice, device_name: str) -> None:
        self._device = device
        self._device_name = device_name
        self._attr_unique_id = f"{device.address.replace(':', '_')}_auto"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._device.address)},
            connections={(CONNECTION_BLUETOOTH, self._device.address)},
            name=self._device_name,
            manufacturer="Arcadia / LumenIZE",
            model=self._device.model,
        )

    @property
    def available(self) -> bool:
        return self._device.available

    @property
    def is_on(self) -> bool | None:
        return self._device.auto

    async def async_added_to_hass(self) -> None:
        self._device.register_callback(self._device_update)

    async def async_will_remove_from_hass(self) -> None:
        self._device.unregister_callback(self._device_update)

    def _device_update(self) -> None:
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._device.async_set_auto(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._device.async_set_auto(False)
