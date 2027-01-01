"""Arcadia / LumenIZE BLE LED Bar device management."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Callable

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    CONNECTION_MODE_TEMPORARY,
    DEFAULT_CONNECTION_MODE,
    DEFAULT_LAMP_TYPE,
    DEFAULT_PASSWORD,
    DEFAULT_STATUS_POLL_INTERVAL,
    LAMP_MODELS,
    normalize_connection_mode,
)
from .errors import ArcadiaError
from .protocol import (
    DEFAULT_MANUAL_MODE,
    LampStatus,
    SchedulePoint,
    brightness_packet,
    check_custom_mode,
    level_to_percent,
    parse_status,
    percent_to_level,
    validate_points,
)
from .transport import ArcadiaBleTransport

_LOGGER = logging.getLogger(__name__)
PRESENCE_REFRESH_INTERVAL = 30


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _describe_points(points: list[SchedulePoint], lamp_type: str) -> str:
    """Return a schedule as one line, for error messages."""
    values = []
    for point in points:
        percent = level_to_percent(point.level, lamp_type)
        values.append(
            f"{point.time}=level {point.level}"
            if percent is None
            else f"{point.time}={percent}"
        )
    return ", ".join(values) or "-"


class ArcadiaBleDevice:
    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        *,
        connection_mode: str = DEFAULT_CONNECTION_MODE,
        status_polling: bool = True,
        status_poll_interval: int = DEFAULT_STATUS_POLL_INTERVAL,
        password: str = DEFAULT_PASSWORD,
        lamp_type: str = DEFAULT_LAMP_TYPE,
    ) -> None:
        self.hass = hass
        self.address = address
        self.set_lamp_type(lamp_type)
        self._connection_mode = normalize_connection_mode(connection_mode)
        self._temporary_mode = self._connection_mode == CONNECTION_MODE_TEMPORARY
        self._status_polling = status_polling
        self._status_poll_interval = status_poll_interval

        self._callbacks: list[Callable[[], None]] = []
        self._diagnostic_callbacks: list[Callable[[], None]] = []
        self._status_poll_unsub: Callable[[], None] | None = None
        self._presence_task: asyncio.Task | None = None
        self._stopping = False

        # In temporary mode, availability should not mirror current GATT link state.
        self._available = self._temporary_mode

        # None while Auto runs a schedule that cannot be read.
        self._is_on: bool | None = False
        self._lamp_brightness = 100
        self._reported_level = 0
        self._reported_mode: int | None = None
        self._manual_mode = DEFAULT_MANUAL_MODE

        # Auto and the schedule stay unknown until the lamp reports them. The
        # chosen schedule is kept during manual control, which may need to use
        # another mode, so that turning Auto on goes back to it.
        self._status_received = False
        self._auto: bool | None = None
        self._schedule_mode: int | None = None
        self._schedule_mode_chosen = False

        # Passive Bluetooth-manager diagnostics. The presence worker only reads
        # Home Assistant's existing Bluetooth cache every 30 seconds. It does
        # not trigger scans, GATT connects, status queries, or lamp commands.
        self._advertising: bool | None = None
        self._last_seen_at: datetime | None = None
        self._last_rssi: int | None = None

        self._transport = ArcadiaBleTransport(
            hass,
            address,
            self._handle_notification,
            self._handle_disconnect,
            self._handle_connected,
            self._notify_diagnostics_changed,
            connection_mode=self._connection_mode,
            password=password,
            clock=dt_util.now,
        )

        self._status_poll_coordinator: DataUpdateCoordinator[bool] | None = None
        self._create_status_poll_coordinator()

    def _create_status_poll_coordinator(self) -> None:
        if self._temporary_mode and self._status_polling:
            self._status_poll_coordinator = DataUpdateCoordinator(
                self.hass,
                _LOGGER,
                name=f"arcadia_lumenize_status_poll_{self.address}",
                update_method=self.async_request_status_update,
                update_interval=timedelta(seconds=self._status_poll_interval),
            )

    def set_lamp_type(self, lamp_type: str) -> None:
        """Set the lamp type used for the model name and schedule scaling."""
        self.lamp_type = lamp_type
        self.model = LAMP_MODELS[lamp_type]

    @property
    def connection_mode(self) -> str:
        return self._connection_mode

    @property
    def available(self) -> bool:
        return self._available

    @property
    def is_on(self) -> bool | None:
        return self._is_on

    @property
    def brightness(self) -> int:
        return round(self._lamp_brightness / 100 * 255)

    @property
    def brightness_pct(self) -> int:
        return self._lamp_brightness

    @property
    def status_received(self) -> bool:
        """Return True once the lamp itself has reported its state."""
        return self._status_received

    @property
    def auto(self) -> bool | None:
        return self._auto

    @property
    def schedule_mode(self) -> int | None:
        """Return the mode that runs, or will run, when Auto is on."""
        return self._schedule_mode

    @property
    def password(self) -> str:
        """Return the password the lamp connection uses. Never log it."""
        return self._transport.password

    @property
    def locked(self) -> bool | None:
        """Return whether the lamp asks for its password, or None if unknown."""
        return self._transport.protected

    @property
    def ble_connected(self) -> bool:
        return self._transport.connected

    @property
    def ble_status(self) -> str:
        return self._transport.health_state

    @property
    def advertising(self) -> bool | None:
        return self._advertising

    @property
    def last_seen_at(self) -> datetime | None:
        return self._last_seen_at

    @property
    def last_rssi(self) -> int | None:
        return self._last_rssi

    @property
    def last_connected_at(self) -> datetime | None:
        return self._transport.last_connected_at

    @property
    def last_successful_write_at(self) -> datetime | None:
        return self._transport.last_successful_write_at

    @property
    def last_disconnect_at(self) -> datetime | None:
        return self._transport.last_disconnect_at

    @property
    def last_disconnect_reason(self) -> str | None:
        return self._transport.last_disconnect_reason

    @property
    def last_error_code(self) -> str | None:
        return self._transport.last_error_code

    @property
    def last_error_details(self) -> str | None:
        return self._transport.last_error_details

    @property
    def last_error_at(self) -> datetime | None:
        return self._transport.last_error_at

    def register_callback(self, callback_fn: Callable[[], None]) -> None:
        if callback_fn not in self._callbacks:
            self._callbacks.append(callback_fn)

    def unregister_callback(self, callback_fn: Callable[[], None]) -> None:
        if callback_fn in self._callbacks:
            self._callbacks.remove(callback_fn)

    def register_diagnostic_callback(self, callback_fn: Callable[[], None]) -> None:
        if callback_fn not in self._diagnostic_callbacks:
            self._diagnostic_callbacks.append(callback_fn)

    def unregister_diagnostic_callback(self, callback_fn: Callable[[], None]) -> None:
        if callback_fn in self._diagnostic_callbacks:
            self._diagnostic_callbacks.remove(callback_fn)

    def restore_state(self, is_on: bool, brightness: int | None) -> None:
        if self._status_received:
            return
        self._is_on = is_on
        if brightness is not None:
            self._lamp_brightness = max(1, round(brightness / 255 * 100))

    def restore_schedule_mode(self, mode: int) -> None:
        """Restore the chosen schedule unless a better source is known."""
        if not self._schedule_mode_chosen:
            self._schedule_mode = mode
            self._schedule_mode_chosen = True

    async def async_start(self) -> None:
        self._stopping = False
        _LOGGER.info(
            "[%s] Starting device manager (connection_mode=%s, status_polling=%s, status_poll_interval=%ss)",
            self.address,
            self._connection_mode,
            self._status_polling if self._temporary_mode else False,
            self._status_poll_interval if self._temporary_mode and self._status_polling else 0,
        )
        self._refresh_passive_presence()
        await self._start_status_polling()
        if self._presence_task is None or self._presence_task.done():
            self._presence_task = self.hass.async_create_background_task(
                self._presence_worker(),
                name=f"arcadia_lumenize_presence_{self.address}",
            )
        await self._transport.async_start()

    async def async_stop(self) -> None:
        self._stopping = True
        await self._stop_status_polling()
        if self._presence_task is not None and not self._presence_task.done():
            self._presence_task.cancel()
            try:
                await self._presence_task
            except asyncio.CancelledError:
                pass
        self._presence_task = None
        await self._transport.async_stop()

    async def _start_status_polling(self) -> None:
        if self._status_poll_coordinator is not None:
            if self._status_poll_unsub is None:
                self._status_poll_unsub = self._status_poll_coordinator.async_add_listener(
                    lambda: None
                )
            await self._status_poll_coordinator.async_refresh()

    async def _stop_status_polling(self) -> None:
        if self._status_poll_unsub is not None:
            self._status_poll_unsub()
            self._status_poll_unsub = None
        if self._status_poll_coordinator is not None:
            await self._status_poll_coordinator.async_shutdown()

    async def async_set_status_polling(self, enabled: bool, interval: int) -> None:
        """Change status polling without a new connection."""
        if (enabled, interval) == (self._status_polling, self._status_poll_interval):
            return
        self._status_polling = enabled
        self._status_poll_interval = interval
        await self._stop_status_polling()
        self._status_poll_coordinator = None
        if self._stopping:
            return
        self._create_status_poll_coordinator()
        await self._start_status_polling()

    async def async_request_status_update(self) -> bool:
        """Actively query current lamp status via BLE and notify listeners on success."""
        success = await self._transport.async_poll_status()
        if success and not self._available:
            self._available = True
            self._notify_state_changed()
        return success

    async def async_set_auto(self, enabled: bool) -> None:
        """Turn Auto on with the chosen schedule, or off at the current level.

        The level in the status is no help here: with Auto on it is the last
        manual level, often 100%. Without a known level the lamp is turned off
        rather than possibly up.
        """

        def build(current: LampStatus) -> LampStatus:
            if not enabled:
                level = current.level
                if current.auto:
                    level = self._transport.scheduled_level(current.mode) or 0
                return current._replace(
                    auto=False, level=level, mode=self._manual_mode
                )
            # Read this only now: an earlier command may just have changed it.
            mode = self._schedule_mode if self._schedule_mode_chosen else current.mode
            if mode is None:
                raise ArcadiaError("no_status")
            return current._replace(auto=True, mode=mode)

        await self._transport.async_apply_status(build)

    async def async_choose_schedule(self, mode: int) -> None:
        """Run a schedule now when Auto is on, otherwise remember it for later."""

        def build(current: LampStatus) -> LampStatus | None:
            return current._replace(mode=mode) if current.auto else None

        def remember_choice() -> None:
            self._schedule_mode = mode
            self._schedule_mode_chosen = True
            self._notify_state_changed()

        await self._transport.async_apply_status(build, on_applied=remember_choice)

    async def async_get_schedule(self, mode: int) -> list[SchedulePoint]:
        """Read the schedule of a custom mode from the lamp."""
        check_custom_mode(mode)
        return await self._transport.async_read_schedule(mode)

    async def async_set_schedule(
        self, mode: int, points: list[SchedulePoint]
    ) -> list[SchedulePoint]:
        """Replace the schedule of a custom mode and return the previous one."""
        check_custom_mode(mode)
        return await self._transport.async_write_schedule(
            mode,
            validate_points(points),
            lambda previous: _describe_points(previous, self.lamp_type),
        )

    async def async_clear_schedule(self, mode: int) -> list[SchedulePoint]:
        """Remove all points of a custom mode and return the previous ones.

        The schedule Auto uses, now or once it is turned on, is never cleared.
        The transport checks the running one again with a fresh status.
        """
        check_custom_mode(mode)
        return await self._transport.async_write_schedule(
            mode,
            [],
            lambda previous: _describe_points(previous, self.lamp_type),
            can_clear=lambda: mode != self._schedule_mode,
        )

    async def async_set_lock(self, enabled: bool) -> None:
        """Turn the lamp's password protection on or off."""
        try:
            await self._transport.async_set_lock(enabled)
        finally:
            self._notify_state_changed()

    async def async_set_password(self, password: str) -> None:
        """Set a new lamp password. The caller must save it once this succeeds."""
        try:
            await self._transport.async_set_password(password)
        finally:
            self._notify_state_changed()

    async def async_turn_on(self, brightness_pct: int) -> bool:
        success = await self._transport.async_write(
            brightness_packet(brightness_pct, self._manual_mode)
        )

        if success:
            self._is_on = True
            self._lamp_brightness = brightness_pct
            await self._manual_control_sent()
        else:
            _LOGGER.error("Turn-on command failed for %s", self.address)

        return success

    async def async_turn_off(self) -> bool:
        success = await self._transport.async_write(
            brightness_packet(0, self._manual_mode)
        )

        if success:
            self._is_on = False
            await self._manual_control_sent()
        else:
            _LOGGER.error("Turn-off command failed for %s", self.address)

        return success

    async def _manual_control_sent(self) -> None:
        """Brightness commands also end Auto. Ask the lamp to confirm that."""
        was_auto = self._auto
        self._auto = False if was_auto is not None else None
        self._available = True
        self._notify_state_changed()
        if was_auto:
            await self._transport.async_poll_status()

    async def _presence_worker(self) -> None:
        try:
            while not self._stopping:
                await asyncio.sleep(PRESENCE_REFRESH_INTERVAL)
                self._refresh_passive_presence()
                self._follow_schedule()
                try:
                    await self._refresh_connected_lamp()
                except Exception as exc:  # noqa: BLE001
                    _LOGGER.debug("Regular lamp update failed: %s", exc)
        except asyncio.CancelledError:
            return

    def _update_level(self) -> None:
        """Set on/off and level from the schedule with Auto on, or the status."""
        level: int | None = self._reported_level
        if self._auto:
            level = self._transport.scheduled_level(self._reported_mode)
        self._is_on = None if level is None else level > 0
        # Keep the last level that was not 0, so turning on does not jump to 100%.
        if level:
            self._lamp_brightness = level
        elif self._auto and level == 0:
            # A fade ends near 0. Do not turn on below the app's lowest level.
            self._lamp_brightness = max(
                self._lamp_brightness, percent_to_level(1, self.lamp_type)
            )

    def _follow_schedule(self) -> None:
        """Show the level as the schedule fades, also without a connection."""
        if not self._auto:
            return
        before = self._is_on, self._lamp_brightness
        self._update_level()
        if (self._is_on, self._lamp_brightness) != before:
            self._notify_state_changed()

    async def _refresh_connected_lamp(self) -> None:
        """Follow the schedule and keep the clock right while connected."""
        if self._transport.connected and self._transport.clock_sync_due:
            await self._transport.async_sync_clock()
        # Temporary mode has its own polling option.
        if self._transport.connected and self._auto and not self._temporary_mode:
            await self._transport.async_poll_status()

    def _refresh_passive_presence(self) -> None:
        """Read presence/RSSI from HA's Bluetooth cache without extra scanning."""
        present = bluetooth.async_address_present(
            self.hass,
            self.address,
            connectable=False,
        )
        service_info = bluetooth.async_last_service_info(
            self.hass,
            self.address,
            connectable=False,
        )

        changed = self._advertising != present
        self._advertising = present

        if present:
            self._last_seen_at = _utcnow()
            if service_info is not None:
                if self._last_rssi != service_info.rssi:
                    changed = True
                self._last_rssi = service_info.rssi

        if changed or present:
            self._notify_diagnostics_changed()

    def _handle_notification(self, data: bytearray | None) -> None:
        if data is None:
            self._auto = None
            self._is_on = None
            self._reported_mode = None
            self._notify_state_changed()
            return

        _LOGGER.debug(
            "Notification from %s: %s",
            self.address,
            data.hex(),
        )

        status = parse_status(data)
        if status is None:
            _LOGGER.debug(
                "Ignoring unexpected notification from %s: %s",
                self.address,
                data.hex(),
            )
            return

        # Keep the lamp's own custom mode when it reports one. The built-in
        # cycles (0 and 1) are not reused for manual control.
        mode = status.mode
        if mode is not None and mode >= DEFAULT_MANUAL_MODE:
            self._manual_mode = mode

        self._status_received = True
        self._auto = status.auto
        if mode is not None:
            if status.auto:
                self._schedule_mode = mode
                self._schedule_mode_chosen = True
            elif self._schedule_mode is None:
                self._schedule_mode = mode

        self._reported_level = status.level
        self._reported_mode = mode
        self._update_level()
        self._available = True
        self._notify_state_changed()

        _LOGGER.debug(
            "Parsed status from notification: %s",
            status,
        )

    def _handle_disconnect(self) -> None:
        if self._temporary_mode:
            # A closed GATT connection is normal in temporary mode.
            _LOGGER.debug(
                "Device %s BLE connection closed; keeping HA entity available for on-demand reconnect",
                self.address,
            )
        else:
            _LOGGER.debug(
                "Device %s BLE connection closed; marking entity unavailable until reconnect",
                self.address,
            )
            self._available = False

        self._refresh_passive_presence()
        self._notify_state_changed()

    def _handle_connected(self) -> None:
        self._available = True
        self._refresh_passive_presence()
        self._notify_state_changed()

    def _notify_state_changed(self) -> None:
        """Notify control and diagnostic entities about a real state change."""
        self._run_callbacks(self._callbacks)
        self._run_callbacks(self._diagnostic_callbacks)

    def _notify_diagnostics_changed(self) -> None:
        """Notify only diagnostic entities about a change in passive Bluetooth state (advertising, RSSI, etc.)."""
        self._run_callbacks(self._diagnostic_callbacks)

    def _run_callbacks(self, callbacks: list[Callable[[], None]]) -> None:
        for callback_fn in callbacks:
            try:
                callback_fn()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug(
                    "Error in update callback: %s",
                    exc,
                )
