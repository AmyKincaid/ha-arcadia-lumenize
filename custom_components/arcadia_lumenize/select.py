"""Schedule picker for Arcadia / LumenIZE BLE."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN
from .device import ArcadiaBleDevice
from .protocol import MODE_NAMES, ScheduleError, mode_from_name


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    device: ArcadiaBleDevice = hass.data[DOMAIN][entry.entry_id]
    name = entry.data.get("name", entry.data["address"])
    async_add_entities([ArcadiaBLEScheduleSelect(device, name)])


class ArcadiaBLEScheduleSelect(RestoreEntity, SelectEntity):
    """Choose the schedule that Auto runs."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_translation_key = "schedule"
    _attr_icon = "mdi:chart-bell-curve"
    # These names are the same in every language.
    _attr_options = list(MODE_NAMES)

    def __init__(self, device: ArcadiaBleDevice, device_name: str) -> None:
        self._device = device
        self._device_name = device_name
        self._attr_unique_id = f"{device.address.replace(':', '_')}_schedule"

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
    def current_option(self) -> str | None:
        mode = self._device.schedule_mode
        return None if mode is None else MODE_NAMES[mode]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None:
            try:
                self._device.restore_schedule_mode(mode_from_name(last_state.state))
            except ScheduleError:
                pass  # unknown or unavailable
        self._device.register_callback(self._device_update)

    async def async_will_remove_from_hass(self) -> None:
        self._device.unregister_callback(self._device_update)

    def _device_update(self) -> None:
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        await self._device.async_choose_schedule(MODE_NAMES.index(option))
