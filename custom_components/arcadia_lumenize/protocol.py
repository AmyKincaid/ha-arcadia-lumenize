"""Arcadia / LumenIZE BLE LED Bar – BLE protocol."""
from __future__ import annotations

import re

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
