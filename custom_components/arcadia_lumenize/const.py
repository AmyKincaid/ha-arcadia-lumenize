"""Constants for the Arcadia LumenIZE integration."""
from typing import Any

DOMAIN = "arcadia_lumenize"

CONF_CONNECTION_MODE = "connection_mode"
CONF_STATUS_POLLING = "status_polling"
CONF_STATUS_POLL_INTERVAL = "status_poll_interval"
CONF_PASSWORD = "password"
CONF_LAMP_TYPE = "lamp_type"
LAMP_TYPE_LED_BAR = "led_bar"
LAMP_TYPE_PRO_T5 = "pro_t5"
LAMP_MODELS = {
    LAMP_TYPE_PRO_T5: "LumenIZE Pro T5 UVB",
    LAMP_TYPE_LED_BAR: "LumenIZE LED Bar",
}
DEFAULT_LAMP_TYPE = LAMP_TYPE_LED_BAR
# Bluetooth names broadcast by each lamp type.
LAMP_TYPE_BY_BROADCAST_NAME = {
    "arcadia1": LAMP_TYPE_LED_BAR,
    "arcadia2": LAMP_TYPE_PRO_T5,
}
CONNECTION_MODE_PERSISTENT = "persistent"
CONNECTION_MODE_TEMPORARY = "temporary"
DEFAULT_PASSWORD = "1234"
DEFAULT_CONNECTION_MODE = CONNECTION_MODE_PERSISTENT
DEFAULT_STATUS_POLLING_TEMPORARY = True
DEFAULT_STATUS_POLLING_PERSISTENT = False
DEFAULT_STATUS_POLL_INTERVAL = 30
MIN_STATUS_POLL_INTERVAL = 10
MAX_STATUS_POLL_INTERVAL = 300


def normalize_lamp_type(value: Any) -> str:
    """Return a known lamp type. It is only used to label the device."""
    return value if value in LAMP_MODELS else DEFAULT_LAMP_TYPE


def lamp_type_from_broadcast_name(name: str | None) -> str:
    """Suggest a lamp type from the Bluetooth name, or the default if unknown."""
    return LAMP_TYPE_BY_BROADCAST_NAME.get(
        (name or "").strip().lower(), DEFAULT_LAMP_TYPE
    )


def normalize_connection_mode(value: Any) -> str:
    """Normalize configured connection mode to canonical internal values."""
    if value == CONNECTION_MODE_TEMPORARY:
        return CONNECTION_MODE_TEMPORARY
    if value == CONNECTION_MODE_PERSISTENT:
        return CONNECTION_MODE_PERSISTENT
    return DEFAULT_CONNECTION_MODE


def normalize_status_polling(value: Any, connection_mode: str) -> bool:
    """Normalize status polling option with mode-specific defaults."""
    if isinstance(value, bool):
        return value
    if connection_mode == CONNECTION_MODE_TEMPORARY:
        return DEFAULT_STATUS_POLLING_TEMPORARY
    return DEFAULT_STATUS_POLLING_PERSISTENT


def normalize_status_poll_interval(
    value: Any,
    connection_mode: str,
    status_polling: bool,
) -> int:
    """Normalize status polling interval and clamp to safe limits."""
    if connection_mode != CONNECTION_MODE_TEMPORARY or not status_polling:
        return DEFAULT_STATUS_POLL_INTERVAL

    try:
        raw_interval = int(float(value))
    except (TypeError, ValueError):
        raw_interval = DEFAULT_STATUS_POLL_INTERVAL

    return max(MIN_STATUS_POLL_INTERVAL, min(MAX_STATUS_POLL_INTERVAL, raw_interval))
