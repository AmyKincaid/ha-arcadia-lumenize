"""Actions to read and replace the schedules stored on a lamp."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import Unauthorized

from .const import DOMAIN
from .device import ArcadiaBleDevice
from .errors import validation_error
from .protocol import (
    ScheduleError,
    check_custom_mode,
    mode_from_name,
    points_from_dicts,
    points_to_dicts,
)

SERVICE_GET_SCHEDULE = "get_schedule"
SERVICE_SET_SCHEDULE = "set_schedule"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_MODE = "mode"
ATTR_POINTS = "points"

_GET_FIELDS = {
    vol.Required(ATTR_CONFIG_ENTRY_ID): str,
    vol.Required(ATTR_MODE): str,
}
GET_SCHEDULE_SCHEMA = vol.Schema(_GET_FIELDS)
# The points are checked in protocol.py, which gives clearer messages.
SET_SCHEDULE_SCHEMA = vol.Schema({**_GET_FIELDS, vol.Required(ATTR_POINTS): object})


def _get_device(hass: HomeAssistant, call: ServiceCall) -> ArcadiaBleDevice:
    device = hass.data.get(DOMAIN, {}).get(call.data[ATTR_CONFIG_ENTRY_ID])
    if device is None:
        raise ScheduleError("lamp_not_loaded")
    return device


def _get_mode(call: ServiceCall) -> int:
    mode = mode_from_name(call.data[ATTR_MODE])
    check_custom_mode(mode)
    return mode


async def _check_admin(call: ServiceCall) -> None:
    """Allow only admins, as for the schedule editor. Automations have no user."""
    user_id = call.context.user_id
    if user_id is None:
        return
    user = await call.hass.auth.async_get_user(user_id)
    if user is None or not user.is_admin:
        raise Unauthorized(context=call.context)


async def async_get_schedule(call: ServiceCall) -> ServiceResponse:
    """Return the points of a custom mode."""
    try:
        device = _get_device(call.hass, call)
        mode = _get_mode(call)
    except ScheduleError as exc:
        raise validation_error(exc) from exc
    points = await device.async_get_schedule(mode)
    return {
        "mode": call.data[ATTR_MODE],
        "points": points_to_dicts(points, device.lamp_type),
    }


async def async_set_schedule(call: ServiceCall) -> ServiceResponse:
    """Replace the points of a custom mode and return the previous ones."""
    await _check_admin(call)
    try:
        device = _get_device(call.hass, call)
        mode = _get_mode(call)
        points = points_from_dicts(call.data[ATTR_POINTS], device.lamp_type)
    except ScheduleError as exc:
        raise validation_error(exc) from exc
    previous = await device.async_set_schedule(mode, points)
    return {
        "mode": call.data[ATTR_MODE],
        "points": points_to_dicts(points, device.lamp_type),
        "previous_points": points_to_dicts(previous, device.lamp_type),
    }


def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_SCHEDULE,
        async_get_schedule,
        schema=GET_SCHEDULE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_SCHEDULE,
        async_set_schedule,
        schema=SET_SCHEDULE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
