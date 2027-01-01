"""Arcadia / LumenIZE BLE LED Bar – BLE protocol."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
import re
from typing import Any, NamedTuple

from .const import LAMP_TYPE_LED_BAR, LAMP_TYPE_PRO_T5

SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb"
CHAR_UUID = "0000fff2-0000-1000-8000-00805f9b34fb"
NOTIFY_CHAR_UUID = "0000fff1-0000-1000-8000-00805f9b34fb"

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:\-]){5}[0-9A-Fa-f]{2}$")

PASSWORD_RE = re.compile(r"^[0-9]{4}$")
DEFAULT_PASSWORD = "1234"

# Modes 0 and 1 are the built-in light cycles, 2-6 are the custom modes.
# Brightness commands carry a mode; 2 is the value known to work on the ProT5.
DEFAULT_MANUAL_MODE = 2
MAX_MODE = 6

STATUS_QUERY_PACKET = bytes([
    0x02, 0x0F, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x20,
])

def normalize_mac(address: str) -> str:
    """Normalise a MAC address to colon-separated uppercase form."""
    normalized = address.strip().upper().replace("-", ":")
    if not MAC_RE.match(normalized):
        raise ValueError("Invalid MAC address")
    return normalized

def normalize_password(password: str) -> str:
    """Validate a lamp password, which is always exactly four digits."""
    normalized = str(password).strip()
    if not PASSWORD_RE.match(normalized):
        raise ValueError("Password must be exactly four digits")
    return normalized

def build_init_packet(password: str = DEFAULT_PASSWORD) -> bytes:
    """Return the 16-byte login packet, sent once after connecting."""
    digits = [int(digit) for digit in normalize_password(password)]
    return bytes([0x05, 0xF0, 0x00, *digits, *([0x00] * 8), 0x50])

def parse_login_response(data: bytes) -> tuple[bool, bool] | None:
    """Parse a login reply and return (accepted, password protection enabled)."""
    if len(data) < 8 or data[0] != 0x05 or data[1] != 0xF0:
        return None
    return data[2] == 1, data[7] == 1

def lock_packet(enabled: bool) -> bytes:
    """Return the packet that turns password protection on or off."""
    return bytes([0x06, 0xF2, *([0x00] * 5), int(enabled), *([0x00] * 7), 0x60])

def set_password_packet(password: str) -> bytes:
    """Return the packet that sets a new password on a locked lamp.

    05 F1 and 06 F1 look similar, but only check the current password.
    """
    digits = [int(digit) for digit in normalize_password(password)]
    return bytes([0x05, 0x0F, 0x00, *digits, *([0x00] * 8), 0x50])

def brightness_packet(brightness_pct: int, mode: int = DEFAULT_MANUAL_MODE) -> bytes:
    """Return the 16-byte packet that sets manual brightness (0-100)."""
    b = max(0, min(100, brightness_pct))
    return bytes([
        0x02, 0xF1, 0x00, b,
        mode, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x00,
        0x00, 0x00, 0x00, 0x20,
    ])

def parse_status_notification(data: bytearray) -> int | None:
    """Parse a lamp status notification and return brightness percent."""
    if len(data) != 16 or data[0] != 0x02 or data[1] != 0xF0:
        return None
    raw_brightness = data[3]
    return raw_brightness if raw_brightness <= 100 else None

def parse_status_mode(data: bytearray) -> int | None:
    """Return the mode reported in a lamp status notification."""
    if len(data) != 16 or data[0] != 0x02 or data[1] != 0xF0:
        return None
    return data[4] if data[4] <= MAX_MODE else None

# --- Auto, clock and schedules ---------------------------------------------
# Packet layout: https://github.com/bini74/lumenize

# The app calls the custom schedules "Custom Mode 1" to "Custom Mode 5".
MODE_NAMES = (
    "Light Cycle 1",
    "Light Cycle 2",
    "Custom Schedule 1",
    "Custom Schedule 2",
    "Custom Schedule 3",
    "Custom Schedule 4",
    "Custom Schedule 5",
)
# Only the custom modes hold a schedule that can be read or written.
CUSTOM_MODE_NAMES = MODE_NAMES[DEFAULT_MANUAL_MODE:]
MAX_SCHEDULE_POINTS = 48
SCHEDULE_PACKET_LENGTH = 152
_SLOT_USED = 0x80

_TIME_RE = re.compile(r"^([0-9]{1,2}):([0-9]{2})(?::00)?$")
_PERCENT_RE = re.compile(r"^([0-9]{1,3})\s*%?$")


class ScheduleError(ValueError):
    """An invalid schedule. The key names a translated message."""

    def __init__(self, key: str, **placeholders: str) -> None:
        super().__init__(f"{key} {placeholders}" if placeholders else key)
        self.key = key
        self.placeholders = placeholders


class LampStatus(NamedTuple):
    """The part of a status reply that is understood."""

    auto: bool
    level: int
    mode: int | None


class SchedulePoint(NamedTuple):
    """One schedule point. The level is the raw value sent to the lamp."""

    hour: int
    minute: int
    level: int

    @property
    def time(self) -> str:
        return f"{self.hour:02d}:{self.minute:02d}"


def percent_to_level(percent: int, lamp_type: str) -> int:
    """Convert a percentage as shown in the app to the level sent to the lamp."""
    if lamp_type == LAMP_TYPE_LED_BAR:
        return percent
    if lamp_type == LAMP_TYPE_PRO_T5:
        return 0 if percent == 0 else (4500 + 55 * percent) // 100
    raise ValueError(f"Unknown lamp type: {lamp_type}")


def level_to_percent(level: int, lamp_type: str) -> int | None:
    """Return a percentage that gives exactly this level, or None.

    Two percentages can share a level. Round numbers win, so 50% stays 50%.
    """
    if lamp_type == LAMP_TYPE_LED_BAR:
        return level
    if lamp_type != LAMP_TYPE_PRO_T5:
        raise ValueError(f"Unknown lamp type: {lamp_type}")
    matches = [
        pct for pct in range(101) if percent_to_level(pct, lamp_type) == level
    ]
    if not matches:
        return None
    return min(matches, key=lambda pct: (pct % 10 != 0, pct % 5 != 0, pct))


def mode_from_name(name: str) -> int:
    """Return the mode number for a schedule name, or for its name in the app."""
    try:
        return MODE_NAMES.index(str(name).replace("Custom Mode ", "Custom Schedule "))
    except ValueError:
        raise ScheduleError("mode_unknown", mode=str(name)) from None


def check_custom_mode(mode: int) -> None:
    """Reject the built-in cycles, which cannot be read or edited."""
    if not DEFAULT_MANUAL_MODE <= mode <= MAX_MODE:
        raise ScheduleError("mode_not_editable")


def parse_status(data: bytes | bytearray) -> LampStatus | None:
    """Parse a status reply, or return None for any other frame."""
    level = parse_status_notification(data)
    if level is None:
        return None
    return LampStatus(data[2] != 0, level, parse_status_mode(data))


def status_packet(status: LampStatus) -> bytes:
    """Return the packet that sets Auto, level and mode together."""
    if status.mode is None or not 0 <= status.mode <= MAX_MODE:
        raise ValueError("A mode is required, or the lamp jumps to mode 0")
    level = max(0, min(100, status.level))
    return bytes([0x02, 0xF1, int(status.auto), level, status.mode, *([0] * 10), 0x20])


def clock_packet(now: datetime) -> bytes:
    """Return the packet that sets the lamp clock. Weekday 0 is Sunday."""
    return bytes([
        0x01, 0x0F, now.year & 0xFF, now.year >> 8,
        now.isoweekday() % 7, now.month, now.day,
        now.hour, now.minute, now.second,
        *([0] * 5), 0x10,
    ])


def is_clock_request(data: bytes | bytearray) -> bool:
    """Return True when the lamp asks for the time."""
    return len(data) >= 2 and data[0] == 0x01 and data[1] == 0xF0


def schedule_read_packet(mode: int) -> bytes:
    """Return the packet that asks for the schedule of a custom mode."""
    check_custom_mode(mode)
    return bytes([0x03, 0x0F, mode, *([0] * 12), 0x30])


def schedule_reply_mode(data: bytes | bytearray) -> int | None:
    """Return the mode a schedule reply belongs to, or None for other frames."""
    if len(data) < 4 or data[0] != 0x03 or data[1] != 0xF0:
        return None
    return data[2]


def parse_schedule_reply(data: bytes | bytearray) -> list[SchedulePoint]:
    """Parse a schedule reply. An incomplete or invalid reply is an error."""
    if schedule_reply_mode(data) is None:
        raise ValueError("Not a schedule reply")
    count = data[3]
    if count > MAX_SCHEDULE_POINTS:
        raise ValueError(f"Schedule reply announces {count} points")
    points: list[SchedulePoint] = []
    for offset in range(4, len(data) - 2, 3):
        if len(points) == count:
            break
        hour, minute, level = data[offset:offset + 3]
        if not hour & _SLOT_USED:
            continue
        hour &= ~_SLOT_USED
        if hour > 23 or minute > 59 or level > 100:
            raise ValueError("Schedule reply holds an invalid point")
        points.append(SchedulePoint(hour, minute, level))
    if len(points) != count:
        raise ValueError(f"Schedule reply holds {len(points)} of {count} points")
    return points


def schedule_write_packet(mode: int, points: Sequence[SchedulePoint]) -> bytes:
    """Return the 152-byte packet that replaces a custom schedule.

    Without points, it asks the lamp to clear the schedule.
    """
    check_custom_mode(mode)
    points = validate_points(points) if points else []
    packet = bytearray(SCHEDULE_PACKET_LENGTH)
    packet[0:4] = bytes([0x03, 0xF1, mode, len(points)])
    for index, point in enumerate(points):
        offset = 4 + index * 3
        packet[offset:offset + 3] = bytes(
            [point.hour | _SLOT_USED, point.minute, point.level]
        )
    packet[148:152] = bytes([0x0F, 0x00, 0x00, 0x30])
    return bytes(packet)


def validate_points(points: Iterable[SchedulePoint]) -> list[SchedulePoint]:
    """Check the number of points and their times, and sort them."""
    result = sorted(points)
    if not result:
        raise ScheduleError("schedule_empty")
    if len(result) > MAX_SCHEDULE_POINTS:
        raise ScheduleError("schedule_too_many", max=str(MAX_SCHEDULE_POINTS))
    for point in result:
        if not (0 <= point.hour <= 23 and 0 <= point.minute <= 59):
            raise ScheduleError("schedule_bad_time", value=point.time)
        if not 0 <= point.level <= 100:
            raise ScheduleError("schedule_bad_percent", value=str(point.level))
    for first, second in zip(result, result[1:]):
        if first[:2] == second[:2]:
            raise ScheduleError("schedule_duplicate_time", value=first.time)
    return result


def schedule_level(points: Iterable[SchedulePoint], now: datetime) -> int | None:
    """Return the level a schedule has now, or None without points.

    The lamp fades between two points, so the level is interpolated and rounded
    down. From the last point of the day until the first one, the last applies.
    """
    points = sorted(points)
    if not points:
        return None
    seconds = now.hour * 3600 + now.minute * 60 + now.second
    for first, second in zip(points, points[1:]):
        start = first.hour * 3600 + first.minute * 60
        end = second.hour * 3600 + second.minute * 60
        if start <= seconds < end:
            change = second.level - first.level
            return first.level + change * (seconds - start) // (end - start)
    return points[-1].level


def _parse_time(value: Any) -> tuple[int, int]:
    match = _TIME_RE.match(value.strip()) if isinstance(value, str) else None
    if match is None or int(match[1]) > 23 or int(match[2]) > 59:
        raise ScheduleError("schedule_bad_time", value=str(value))
    return int(match[1]), int(match[2])


def _parse_whole_number(value: Any) -> int:
    """Accept 0-100 as a number or text, but not 50.5 or True."""
    if isinstance(value, str) and (match := _PERCENT_RE.match(value.strip())):
        value = int(match[1])
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value != value // 1
        or not 0 <= value <= 100
    ):
        raise ScheduleError("schedule_bad_percent", value=str(value))
    return int(value)


def points_from_dicts(items: Any, lamp_type: str) -> list[SchedulePoint]:
    """Parse points given to an action, as returned by points_to_dicts."""
    if not isinstance(items, list):
        raise ScheduleError("schedule_bad_line", value=str(items))
    points = []
    for item in items:
        if not isinstance(item, dict) or set(item) not in (
            {"time", "percent"},
            {"time", "level"},
        ):
            raise ScheduleError("schedule_bad_line", value=str(item))
        level = (
            percent_to_level(_parse_whole_number(item["percent"]), lamp_type)
            if "percent" in item
            else _parse_whole_number(item["level"])
        )
        points.append(SchedulePoint(*_parse_time(item["time"]), level))
    return validate_points(points)


def points_to_dicts(
    points: Iterable[SchedulePoint], lamp_type: str
) -> list[dict[str, Any]]:
    """Return points so that sending them back restores the same levels.

    A level the app's percentages cannot express is returned as the raw level.
    """
    result: list[dict[str, Any]] = []
    for point in points:
        percent = level_to_percent(point.level, lamp_type)
        value = {"level": point.level} if percent is None else {"percent": percent}
        result.append({"time": point.time, **value})
    return result

def points_to_form(
    points: Iterable[SchedulePoint], lamp_type: str
) -> list[dict[str, Any]]:
    """Return points for the form, which can only show whole percentages."""
    result = []
    for point in points:
        percent = level_to_percent(point.level, lamp_type)
        if percent is None:
            raise ScheduleError("schedule_unknown_level", value=point.time)
        # The time selector works with seconds.
        result.append({"time": f"{point.time}:00", "percent": percent})
    return result
