"""Arcadia / LumenIZE BLE LED Bar integration."""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONNECTION_MODE_TEMPORARY,
    CONF_CONNECTION_MODE,
    CONF_LAMP_TYPE,
    CONF_PASSWORD,
    CONF_STATUS_POLL_INTERVAL,
    CONF_STATUS_POLLING,
    DEFAULT_CONNECTION_MODE,
    DEFAULT_PASSWORD,
    DOMAIN,
    normalize_connection_mode,
    normalize_lamp_type,
    normalize_status_poll_interval,
    normalize_status_polling,
)
from .device import ArcadiaBleDevice
from .services import async_setup_services

PLATFORMS = ["light", "sensor", "binary_sensor", "select", "switch"]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the schedule actions."""
    async_setup_services(hass)
    return True


def _device_settings(entry: ConfigEntry) -> dict[str, Any]:
    """Return the saved options as the device uses them."""
    connection_mode = normalize_connection_mode(
        entry.options.get(CONF_CONNECTION_MODE, DEFAULT_CONNECTION_MODE)
    )
    status_polling = (
        connection_mode == CONNECTION_MODE_TEMPORARY
        and normalize_status_polling(
            entry.options.get(CONF_STATUS_POLLING), connection_mode
        )
    )
    return {
        "connection_mode": connection_mode,
        "status_polling": status_polling,
        "status_poll_interval": normalize_status_poll_interval(
            entry.options.get(CONF_STATUS_POLL_INTERVAL),
            connection_mode,
            status_polling,
        ),
        "password": entry.options.get(CONF_PASSWORD, DEFAULT_PASSWORD),
        "lamp_type": normalize_lamp_type(entry.options.get(CONF_LAMP_TYPE)),
    }


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply changed options, and reload only when a new connection is needed.

    A password that was just set on the lamp is already in use.
    """
    device = hass.data[DOMAIN].get(entry.entry_id)
    settings = _device_settings(entry)
    if (
        device is None
        or settings["connection_mode"] != device.connection_mode
        or settings["password"] != device.password
    ):
        await hass.config_entries.async_reload(entry.entry_id)
        return

    device.set_lamp_type(settings["lamp_type"])
    registry = dr.async_get(hass)
    for registered in dr.async_entries_for_config_entry(registry, entry.entry_id):
        registry.async_update_device(registered.id, model=device.model)
    await device.async_set_status_polling(
        settings["status_polling"], settings["status_poll_interval"]
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Arcadia BLE from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    device = ArcadiaBleDevice(hass, entry.data["address"], **_device_settings(entry))
    hass.data[DOMAIN][entry.entry_id] = device
    await device.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    device = hass.data[DOMAIN].pop(entry.entry_id, None)
    if device is not None:
        await device.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
