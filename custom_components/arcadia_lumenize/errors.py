"""Translated errors raised by Arcadia / LumenIZE commands."""
from __future__ import annotations

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import DOMAIN
from .protocol import ScheduleError


class ArcadiaError(HomeAssistantError):
    """A lamp command failed. The key names a translated message."""

    def __init__(self, key: str, **placeholders: str) -> None:
        super().__init__(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders=placeholders or None,
        )


def validation_error(error: ScheduleError) -> ServiceValidationError:
    """Turn invalid input into the error Home Assistant expects for it."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=error.key,
        translation_placeholders=error.placeholders or None,
    )
