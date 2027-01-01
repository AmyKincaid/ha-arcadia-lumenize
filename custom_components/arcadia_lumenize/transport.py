"""Arcadia / LumenIZE BLE transport management.

Connection strategy can be selected per config entry:
- persistent: keep a long-lived BLE connection once initialized.
- temporary: reconnect on demand and disconnect after 60 seconds idle.

Diagnostics are passive: health state is updated from connection/write events only.
No extra BLE health-check connections are created.

A schedule edit holds the lock from its first read until the previous Auto,
level and mode are back, so no other command can run in between.

The lock and password commands are checked by logging in again on a new
connection, because the login reply is the only place the lamp reports them.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from time import monotonic
from typing import Any, Callable

from bleak import BleakClient, BleakError
from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_scanner_count,
)
from homeassistant.core import HomeAssistant

from .const import (
    CONNECTION_MODE_TEMPORARY,
    DEFAULT_CONNECTION_MODE,
    DEFAULT_PASSWORD,
    normalize_connection_mode,
)
from .errors import ArcadiaError
from .protocol import (
    CHAR_UUID,
    DEFAULT_MANUAL_MODE,
    NOTIFY_CHAR_UUID,
    STATUS_QUERY_PACKET,
    LampStatus,
    SchedulePoint,
    build_init_packet,
    clock_packet,
    is_clock_request,
    lock_packet,
    parse_login_response,
    parse_schedule_reply,
    parse_status,
    schedule_level,
    schedule_read_packet,
    schedule_reply_mode,
    schedule_write_packet,
    set_password_packet,
    status_packet,
)

_LOGGER = logging.getLogger(__name__)

WRITE_TIMEOUT = 10
LOGIN_REPLY_TIMEOUT = 1.0
MAX_WRITE_RETRIES = 3
IDLE_DISCONNECT_DELAY = 60
SLOT_RELEASE_DELAY = 3
GATT_RECOVERY_DELAY = 2
SCANNER_WAIT_ATTEMPTS = 30
SCANNER_WAIT_DELAY = 2
RECONNECT_DELAYS = (0, 15, 30, 60)
CLOCK_SYNC_INTERVAL = 3600
# The app can change a schedule as well, so the running one is read again.
SCHEDULE_REFRESH_INTERVAL = 900
COMMAND_SETTLE_DELAY = 0.3
CONFIRM_ATTEMPTS = 3
SCHEDULE_REPLY_TIMEOUT = 2.0
SCHEDULE_READ_ATTEMPTS = 3
SCHEDULE_SETTLE_DELAY = 0.5
# Waits before each try to put back the state from before a schedule write.
RESTORE_DELAYS = (0, 2, 5, 10)
# Waits before each try to log in again after a lock or password command.
RELOGIN_DELAYS = (0, 2, 5)
# The connection stays open this long, so the lamp can save a new password.
PASSWORD_SETTLE_DELAY = 2


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ArcadiaBleTransport:
    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        notification_callback: Callable[[bytearray | None], None],
        disconnect_callback: Callable[[], None],
        connected_callback: Callable[[], None] | None = None,
        health_callback: Callable[[], None] | None = None,
        connection_mode: str = DEFAULT_CONNECTION_MODE,
        password: str = DEFAULT_PASSWORD,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.hass = hass
        self.address = address
        self._notification_callback = notification_callback
        self._disconnect_callback = disconnect_callback
        self._connected_callback = connected_callback
        self._health_callback = health_callback
        self._connection_mode = normalize_connection_mode(connection_mode)
        self._temporary_mode = self._connection_mode == CONNECTION_MODE_TEMPORARY

        self._client: BleakClientWithServiceCache | None = None
        self._lock = asyncio.Lock()
        self._status_event = asyncio.Event()
        self._password = password
        self._init_packet = build_init_packet(password)
        self._login_event = asyncio.Event()
        self._login_accepted: bool | None = None
        self._login_protected = False
        # Kept between connections. None until the lamp has reported it.
        self._protected: bool | None = None
        self._clock = clock
        self._clock_task: asyncio.Task | None = None
        self._last_clock_sync: float | None = None
        self._last_status: LampStatus | None = None
        self._last_status_frame: bytearray | None = None
        self._hold_status = False
        self._schedule_event = asyncio.Event()
        self._schedule_mode: int | None = None
        self._schedule_frame: bytes | None = None
        # Schedules read from the lamp, with the time they were read.
        self._schedules: dict[int, tuple[list[SchedulePoint], float]] = {}
        self._startup_task: asyncio.Task | None = None
        self._idle_task: asyncio.Task | None = None
        self._reconnect_task: asyncio.Task | None = None
        self._last_command_at: float | None = None
        self._intentional_disconnect_client_ids: set[int] = set()
        self._stopping = False

        # Passive diagnostics. These values never trigger extra BLE I/O.
        self._health_state = "idle"
        self._last_connected_at: datetime | None = None
        self._last_successful_write_at: datetime | None = None
        self._last_disconnect_at: datetime | None = None
        self._last_disconnect_reason: str | None = None
        self._last_error_code: str | None = None
        self._last_error_details: str | None = None
        self._last_error_at: datetime | None = None

    @property
    def connected(self) -> bool:
        client = self._client
        return bool(client is not None and client.is_connected)

    @property
    def protected(self) -> bool | None:
        """Return whether the lamp asks for its password, or None if unknown."""
        return self._protected

    @property
    def health_state(self) -> str:
        return self._health_state

    @property
    def last_connected_at(self) -> datetime | None:
        return self._last_connected_at

    @property
    def last_successful_write_at(self) -> datetime | None:
        return self._last_successful_write_at

    @property
    def last_disconnect_at(self) -> datetime | None:
        return self._last_disconnect_at

    @property
    def last_disconnect_reason(self) -> str | None:
        return self._last_disconnect_reason

    @property
    def last_error_code(self) -> str | None:
        return self._last_error_code

    @property
    def last_error_details(self) -> str | None:
        return self._last_error_details

    @property
    def last_error_at(self) -> datetime | None:
        return self._last_error_at

    async def async_start(self) -> None:
        self._stopping = False
        if self._startup_task is None or self._startup_task.done():
            self._startup_task = self.hass.async_create_background_task(
                self._initial_connect(),
                name=f"arcadia_lumenize_initial_connect_{self.address}",
            )

    async def async_stop(self) -> None:
        self._stopping = True
        if self._startup_task and not self._startup_task.done():
            self._startup_task.cancel()
            try:
                await self._startup_task
            except asyncio.CancelledError:
                pass

        self._cancel_idle_task()
        self._cancel_reconnect_task()
        if self._clock_task is not None and not self._clock_task.done():
            self._clock_task.cancel()
        self._clock_task = None
        async with self._lock:
            await self._disconnect_intentionally("integration stop")

    @property
    def clock_sync_due(self) -> bool:
        """Return True when the lamp clock was not set during the last hour."""
        return (
            self._last_clock_sync is None
            or monotonic() - self._last_clock_sync >= CLOCK_SYNC_INTERVAL
        )

    def scheduled_level(self, mode: int | None) -> int | None:
        """Return the level a schedule has now, or None when it is not known."""
        if self._clock is None or mode not in self._schedules:
            return None
        return schedule_level(self._schedules[mode][0], self._clock())

    async def async_sync_clock(self) -> None:
        """Set the lamp clock. This never opens a connection."""
        async with self._lock:
            client = self._client
            if not self._stopping and client is not None and client.is_connected:
                await self._sync_clock(client)

    async def async_apply_status(
        self,
        build: Callable[[LampStatus], LampStatus | None],
        *,
        on_applied: Callable[[], None] | None = None,
    ) -> None:
        """Change Auto, level or mode, starting from a fresh status.

        The build function gets the current status and returns the wanted one,
        or None to send nothing. The lamp must report the change to succeed.
        """
        async with self._lock:
            client = await self._prepare_command()
            try:
                current = await self._query_status(client)
                await self._refresh_running_schedule(client)
                target = build(current)
                if target is not None:
                    if not await self._apply_status(client, target):
                        raise ArcadiaError("change_not_confirmed")
                    await self._refresh_running_schedule(client)
                if on_applied is not None:
                    on_applied()
            finally:
                self._mark_activity()

    async def async_read_schedule(self, mode: int) -> list[SchedulePoint]:
        """Read the schedule of a custom mode."""
        async with self._lock:
            client = await self._prepare_command()
            try:
                return await self._read_schedule(client, mode)
            finally:
                self._mark_activity()

    async def async_write_schedule(
        self,
        mode: int,
        points: list[SchedulePoint],
        describe: Callable[[list[SchedulePoint]], str],
        *,
        can_clear: Callable[[], bool] | None = None,
    ) -> list[SchedulePoint]:
        """Replace a custom schedule and return the previous one.

        An empty list clears it, unless the lamp is running that schedule.
        Writing activates the edited mode, so the earlier Auto, level and mode
        are put back afterwards, even when the write could not be confirmed.
        """
        packet = schedule_write_packet(mode, points)
        async with self._lock:
            client = await self._prepare_command()
            try:
                before = await self._query_status(client)
                if before.mode is None:
                    raise ArcadiaError("no_status")
                if not points and (
                    (before.auto and before.mode == mode)
                    or (can_clear is not None and not can_clear())
                ):
                    raise ArcadiaError("schedule_in_use")
                previous = await self._read_schedule(client, mode)
                # Unknown until the lamp has returned the new schedule.
                del self._schedules[mode]
                # The built-in cycles are not used for manual control.
                target = before
                if not before.auto and before.mode < DEFAULT_MANUAL_MODE:
                    target = before._replace(mode=DEFAULT_MANUAL_MODE)

                error: ArcadiaError | None = None
                restored = False
                # Hide the temporary mode change from the entities.
                self._hold_status = True
                self._last_status_frame = None
                try:
                    await self._send(client, packet)
                    await asyncio.sleep(SCHEDULE_SETTLE_DELAY)
                    if sorted(await self._read_schedule(client, mode)) != sorted(points):
                        error = ArcadiaError(
                            "schedule_mismatch", previous=describe(previous)
                        )
                except ArcadiaError as exc:
                    _LOGGER.debug("Schedule write not confirmed: %r", exc)
                    error = ArcadiaError(
                        "schedule_not_confirmed", previous=describe(previous)
                    )
                finally:
                    try:
                        restored = await self._restore_status(target)
                    finally:
                        self._hold_status = False
                        if self._last_status_frame is not None and self.connected:
                            self._notification_callback(self._last_status_frame)
                        elif not restored:
                            self._notification_callback(None)
                if not restored:
                    raise ArcadiaError("restore_failed", previous=describe(previous))
                if error is not None:
                    raise error
                return previous
            finally:
                self._mark_activity()

    async def async_set_lock(self, enabled: bool) -> None:
        """Turn password protection on or off. The password stays the same."""
        async with self._lock:
            client = await self._prepare_command()
            try:
                await self._switch_lock(client, enabled)
            finally:
                self._mark_activity()

    async def _switch_lock(
        self, client: BleakClientWithServiceCache, enabled: bool
    ) -> None:
        """Switch the lock and check it on a new connection."""
        # An unlocked lamp can still refuse a wrong password. Locking it would
        # then shut Home Assistant out.
        if enabled:
            if self._login_accepted is False:
                raise ArcadiaError("password_rejected")
            if self._login_accepted is not True:
                raise ArcadiaError("login_not_confirmed")
        self._protected = None
        await self._send(client, lock_packet(enabled))
        await asyncio.sleep(COMMAND_SETTLE_DELAY)
        await self._login_again()
        if self._login_blocked:
            raise ArcadiaError("password_rejected")
        if self._protected is not enabled:
            raise ArcadiaError("change_not_confirmed")

    async def async_set_password(self, password: str) -> None:
        """Set a new password, and turn the lock on first when it is off.

        The official app only offers this while the lamp is locked. The lock
        stays on afterwards, also when the password could not be changed.
        Without a clear answer the lamp can hold either password, so the new one
        is tried first and then the old one.
        """
        packet = set_password_packet(password)
        async with self._lock:
            client = await self._prepare_command()
            previous = self._password
            confirmed = False
            try:
                if self._login_accepted is False:
                    raise ArcadiaError("password_rejected")
                # Without an answer to the login, it is not known whether the
                # lamp accepts the saved password, so do not lock it.
                if self._login_accepted and not self._login_protected:
                    try:
                        await self._switch_lock(client, True)
                    except ArcadiaError as exc:
                        if exc.translation_key != "change_not_confirmed":
                            raise
                    client = self._client
                # An unlocked lamp might accept any password, so the change
                # could not be checked.
                if client is None or not (
                    self._login_accepted and self._login_protected
                ):
                    raise ArcadiaError("password_needs_lock")
                self._protected = None
                try:
                    await self._send(client, packet)
                except ArcadiaError:
                    # It may have arrived all the same, so still check.
                    _LOGGER.debug("The password command may not have been sent")
                await asyncio.sleep(PASSWORD_SETTLE_DELAY)

                self._use_password(password)
                answered = await self._login_again()
                # An unprotected lamp might accept any password.
                confirmed = (
                    answered and self._login_accepted is True and self._login_protected
                )
                if confirmed:
                    return
                self._use_password(previous)
                if (
                    password != previous
                    and await self._login_again()
                    and self._login_accepted
                    and self._login_protected
                ):
                    raise ArcadiaError("password_not_changed")
                raise ArcadiaError("password_not_confirmed")
            finally:
                if not confirmed:
                    self._use_password(previous)
                self._mark_activity()

    @property
    def password(self) -> str:
        """Return the password used to log in. Never log it."""
        return self._password

    def _use_password(self, password: str) -> None:
        self._password = password
        self._init_packet = build_init_packet(password)

    async def _login_again(self) -> bool:
        """Log in on a new connection and return True when the lamp answered.

        This also runs while the integration stops, because a password change
        must not be left unchecked. The stop waits for the lock.
        """
        for delay in RELOGIN_DELAYS:
            if delay:
                await asyncio.sleep(delay)
            await self._disconnect_intentionally("login check")
            try:
                await self._connect_and_init()
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("Could not log in again yet: %r", exc)
                continue
            if self._login_accepted is not None:
                return True
        if not self.connected:
            await self._disconnect_after_error(preserve_health_state=True)
            if not self._temporary_mode and not self._stopping:
                self._set_health_state("reconnecting", force_notify=True)
                self._schedule_reconnect()
        return False

    async def _prepare_command(
        self, *, restoring: bool = False
    ) -> BleakClientWithServiceCache:
        """Return a client that may be sent commands. The lock must be held.

        While the integration stops, only restoring the lamp may still connect.
        """
        if self._stopping and not restoring:
            raise ArcadiaError("lamp_unreachable")
        try:
            await self._ensure_connected()
        except Exception as exc:  # noqa: BLE001
            if self._health_state not in ("unavailable", "error"):
                self._set_error("connection_failed", str(exc), "error")
            raise ArcadiaError("lamp_unreachable") from exc
        client = self._client
        if client is None or not client.is_connected:
            raise ArcadiaError("lamp_unreachable")
        if self._login_blocked:
            self._record_password_rejected()
            if self._temporary_mode:
                await self._disconnect_after_error(preserve_health_state=True)
            raise ArcadiaError("password_rejected")
        return client

    async def _send(self, client: BleakClientWithServiceCache, packet: bytes) -> None:
        if not await self._write_packet(client, packet):
            raise ArcadiaError("lamp_unreachable")

    async def _query_status(self, client: BleakClientWithServiceCache) -> LampStatus:
        try:
            answered = client.is_connected and await self._poll_status(client)
        except (BleakError, asyncio.TimeoutError) as exc:
            raise ArcadiaError("lamp_unreachable") from exc
        if not answered or self._last_status is None:
            raise ArcadiaError("no_status")
        return self._last_status

    async def _apply_status(
        self,
        client: BleakClientWithServiceCache,
        target: LampStatus,
        *,
        check_level: bool = False,
    ) -> bool:
        """Send Auto, level and mode, and return True once the lamp reports them."""
        await self._send(client, status_packet(target))
        for _ in range(CONFIRM_ATTEMPTS):
            await asyncio.sleep(COMMAND_SETTLE_DELAY)
            status = await self._query_status(client)
            # With Auto on, only restoration checks the saved manual level.
            if (status.auto, status.mode) == (target.auto, target.mode) and (
                (target.auto and not check_level) or status.level == target.level
            ):
                return True
        return False

    async def _restore_status(self, target: LampStatus) -> bool:
        """Put back Auto, level and mode, reconnecting when the link was lost."""
        for delay in RESTORE_DELAYS:
            if delay:
                await asyncio.sleep(delay)
            try:
                # A stop waits for the lock, so this can still finish and reconnect.
                client = self._client
                if client is None or not client.is_connected:
                    client = await self._prepare_command(restoring=True)
                if await self._apply_status(client, target, check_level=True):
                    return True
            except ArcadiaError as exc:
                _LOGGER.debug("Could not restore the lamp state yet: %r", exc)
        _LOGGER.error("The lamp state from before the schedule write was not restored")
        return False

    async def _read_schedule(
        self,
        client: BleakClientWithServiceCache,
        mode: int,
        *,
        background: bool = False,
    ) -> list[SchedulePoint]:
        """Read a schedule. Background reads do not count as a user command."""
        packet = schedule_read_packet(mode)
        self._schedule_mode = mode
        try:
            for _ in range(SCHEDULE_READ_ATTEMPTS):
                self._schedule_event.clear()
                self._schedule_frame = None
                if background:
                    await asyncio.wait_for(
                        client.write_gatt_char(CHAR_UUID, packet, response=False),
                        timeout=WRITE_TIMEOUT,
                    )
                else:
                    await self._send(client, packet)
                try:
                    await asyncio.wait_for(
                        self._schedule_event.wait(),
                        timeout=SCHEDULE_REPLY_TIMEOUT,
                    )
                    points = parse_schedule_reply(self._schedule_frame or b"")
                    self._schedules[mode] = (points, monotonic())
                    return points
                except asyncio.TimeoutError:
                    _LOGGER.debug("No schedule reply for mode %d", mode)
                except ValueError as exc:
                    _LOGGER.debug("Unusable schedule reply for mode %d: %s", mode, exc)
        finally:
            self._schedule_mode = None
        raise ArcadiaError("schedule_read_failed")

    async def _refresh_running_schedule(
        self, client: BleakClientWithServiceCache
    ) -> None:
        """Read the running schedule when it is missing or old.

        With Auto on, the lamp keeps reporting the last manual level, so the
        schedule is the only source for the real one.
        """
        status = self._last_status
        if (
            status is None
            or not status.auto
            or status.mode is None
            or status.mode < DEFAULT_MANUAL_MODE
            or self._login_blocked
        ):
            return
        known = self._schedules.get(status.mode)
        if known is not None and monotonic() - known[1] < SCHEDULE_REFRESH_INTERVAL:
            return
        try:
            await self._read_schedule(client, status.mode, background=True)
        except (ArcadiaError, BleakError, asyncio.TimeoutError) as exc:
            _LOGGER.debug("Could not read the running schedule: %r", exc)
            self._schedules.pop(status.mode, None)
            if self._last_status_frame is not None and not self._hold_status:
                self._notification_callback(self._last_status_frame)
            return
        if self._last_status_frame is not None:
            self._notification_callback(self._last_status_frame)

    async def _sync_clock(self, client: BleakClientWithServiceCache) -> None:
        """Set the lamp clock. A failure must not break the connection setup."""
        if self._clock is None or self._login_blocked:
            return
        try:
            await asyncio.wait_for(
                client.write_gatt_char(
                    CHAR_UUID,
                    clock_packet(self._clock()),
                    response=False,
                ),
                timeout=WRITE_TIMEOUT,
            )
            self._last_clock_sync = monotonic()
        except (BleakError, asyncio.TimeoutError) as exc:
            _LOGGER.debug("Could not set the lamp clock: %s", exc)

    def _answer_clock_request(self) -> None:
        if self._clock is None or self._stopping:
            return
        if self._clock_task is not None and not self._clock_task.done():
            return
        self._clock_task = self.hass.async_create_background_task(
            self.async_sync_clock(),
            name="arcadia_lumenize_clock_sync",
        )

    async def async_write(self, *packets: bytes) -> bool:
        async with self._lock:
            if self._stopping:
                _LOGGER.warning("[%s] Transport is stopping – skipping write", self.address)
                return False

            try:
                await self._ensure_connected()
            except Exception as exc:  # noqa: BLE001
                if self._health_state not in ("unavailable", "error"):
                    self._set_error("connection_failed", str(exc), "error")
                _LOGGER.warning(
                    "[%s] Could not establish BLE connection for command: %s",
                    self.address,
                    exc,
                )
                return False

            client = self._client
            if client is None or not client.is_connected:
                self._set_error(
                    "connection_lost",
                    "BLE client not connected after preparation",
                    "error",
                )
                _LOGGER.warning("[%s] BLE client not connected after preparation", self.address)
                return False

            if self._login_blocked:
                self._record_password_rejected()
                if self._temporary_mode:
                    await self._disconnect_after_error(preserve_health_state=True)
                return False

            for pkt in packets:
                success = await self._write_packet(client, pkt)
                if not success:
                    if self._temporary_mode:
                        await self._disconnect_after_error()
                    return False

            self._mark_activity()
            return True

    async def async_poll_status(self) -> bool:
        """Actively query the lamp status and wait for a response notification."""
        async with self._lock:
            if self._stopping:
                _LOGGER.warning("[%s] Transport is stopping – skipping status poll", self.address)
                return False

            was_connected = self.connected
            try:
                await self._ensure_connected()
            except Exception as exc:  # noqa: BLE001
                if self._health_state not in ("unavailable", "error"):
                    self._set_error("connection_failed", str(exc), "error")
                _LOGGER.warning(
                    "[%s] Could not establish BLE connection for status poll: %s",
                    self.address,
                    exc,
                )
                return False

            client = self._client
            if client is None or not client.is_connected:
                self._set_error(
                    "connection_lost",
                    "BLE client not connected before status poll",
                    "error",
                )
                _LOGGER.warning("[%s] BLE client not connected before status poll", self.address)
                return False

            try:
                success = await self._poll_status(client)
                if success:
                    await self._refresh_running_schedule(client)
                return success
            finally:
                if self._temporary_mode and not was_connected:
                    await self._disconnect_intentionally("status poll complete")

    async def _initial_connect(self) -> None:
        try:
            await self._wait_for_ble_scanner()

            async with self._lock:
                if self._stopping:
                    return
                await self._run_initial_state_sync()

        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            if self._health_state not in ("unavailable", "error"):
                self._set_error("initial_sync_failed", str(exc), "error")
            if self._stopping:
                _LOGGER.warning(
                    "[%s] Initial BLE state synchronization failed: %s. "
                    "Stopping — no retry will be scheduled.",
                    self.address,
                    exc,
                )
            else:
                _LOGGER.warning(
                    "[%s] Initial BLE state synchronization failed: %s. "
                    "Will retry automatically%s.",
                    self.address,
                    exc,
                    " on the next command" if self._temporary_mode else " in the background",
                )
            async with self._lock:
                await self._disconnect_after_error(preserve_health_state=True)
            # Unlike an unexpected mid-session disconnect, a failed initial
            # connect never fires the BLE disconnected_callback, so nothing
            # else schedules the persistent-mode reconnect worker here.
            if not self._temporary_mode and not self._stopping:
                self._set_health_state("reconnecting", force_notify=True)
                self._schedule_reconnect()

    async def _wait_for_ble_scanner(self) -> None:
        for _ in range(SCANNER_WAIT_ATTEMPTS):
            if async_scanner_count(self.hass, connectable=True) > 0:
                break
            _LOGGER.debug("[%s] Waiting for BLE scanner...", self.address)
            await asyncio.sleep(SCANNER_WAIT_DELAY)

    async def _run_initial_state_sync(self) -> None:
        _LOGGER.info("[%s] Initial BLE state synchronization", self.address)
        await self._connect_and_init()
        if self._client is not None:
            await self._refresh_running_schedule(self._client)
        self._mark_activity()

    async def _ensure_connected(self) -> None:
        client = self._client
        if client is not None and client.is_connected:
            return
        await self._connect_and_init()

    async def _connect_and_init(self) -> None:
        if self._client is not None and self._client.is_connected:
            return

        self._set_health_state("connecting")
        _LOGGER.info(
            "[%s] Connecting (%s mode)",
            self.address,
            self._connection_mode,
        )
        client = await self._establish_connection(use_services_cache=True)
        self._client = client

        try:
            await self._initialize_connection(client)
        except BleakError as exc:
            if not self._looks_like_missing_characteristic(exc):
                self._set_error("initialization_failed", str(exc), "error")
                await self._disconnect_after_error(preserve_health_state=True)
                raise

            _LOGGER.warning(
                "[%s] Required GATT characteristic missing after cached connect; "
                "clearing cache and retrying uncached: %s",
                self.address,
                exc,
            )
            await self._clear_cache_and_disconnect(client)
            await asyncio.sleep(GATT_RECOVERY_DELAY)

            _LOGGER.info("[%s] Reconnecting with fresh GATT service discovery", self.address)
            client = await self._establish_connection(use_services_cache=False)
            self._client = client
            await self._initialize_connection(client)
            _LOGGER.info("[%s] Fresh GATT service discovery succeeded", self.address)

        self._last_connected_at = _utcnow()
        self._clear_error()
        self._set_health_state("connected", force_notify=True)
        if self._login_blocked:
            self._record_password_rejected()
        _LOGGER.info(
            "[%s] BLE connection initialized and ready (%s mode)",
            self.address,
            self._connection_mode,
        )

    async def _establish_connection(
        self,
        *,
        use_services_cache: bool,
    ) -> BleakClientWithServiceCache:
        ble_device = async_ble_device_from_address(
            self.hass,
            self.address,
            connectable=True,
        )

        if ble_device is None:
            message = (
                f"Device {self.address} not found in BLE scanner – "
                "device is not currently advertising/in range"
            )
            self._set_error("not_advertising", message, "unavailable")
            raise RuntimeError(message)

        try:
            return await establish_connection(
                client_class=BleakClientWithServiceCache,
                device=ble_device,
                name=self.address,
                disconnected_callback=self._on_disconnect,
                max_attempts=3,
                use_services_cache=use_services_cache,
            )
        except Exception as exc:  # noqa: BLE001
            self._set_error("connection_failed", str(exc), "error")
            raise

    async def _initialize_connection(
        self,
        client: BleakClientWithServiceCache,
    ) -> None:
        try:
            await client.start_notify(
                NOTIFY_CHAR_UUID,
                self._handle_notification,
            )
            _LOGGER.debug(
                "[%s] Subscribed to notifications on %s",
                self.address,
                NOTIFY_CHAR_UUID,
            )
        except BleakError as exc:
            _LOGGER.debug(
                "[%s] Could not subscribe to notifications: %s",
                self.address,
                exc,
            )
            raise

        self._login_event.clear()
        self._login_accepted = None
        self._login_protected = False
        await client.write_gatt_char(
            CHAR_UUID,
            self._init_packet,
            response=False,
        )
        try:
            await asyncio.wait_for(
                self._login_event.wait(),
                timeout=LOGIN_REPLY_TIMEOUT,
            )
        except asyncio.TimeoutError:
            # Some lamps do not answer the login when protection is off.
            _LOGGER.debug("[%s] No login reply from lamp", self.address)
        await self._sync_clock(client)
        await self._poll_status(client)

        if self._connected_callback is not None:
            self._connected_callback()

    async def _poll_status(
        self,
        client: BleakClientWithServiceCache,
    ) -> bool:
        self._status_event.clear()

        for attempt in range(3):
            await client.write_gatt_char(
                CHAR_UUID,
                STATUS_QUERY_PACKET,
                response=False,
            )
            _LOGGER.debug(
                "[%s] Sent status query attempt %d",
                self.address,
                attempt + 1,
            )

            try:
                await asyncio.wait_for(
                    self._status_event.wait(),
                    timeout=1.0,
                )
                return True
            except asyncio.TimeoutError:
                continue

        _LOGGER.debug(
            "[%s] No state notification after status query attempts; "
            "preserving current state",
            self.address,
        )
        return False

    async def _write_packet(
        self,
        client: BleakClientWithServiceCache,
        pkt: bytes,
    ) -> bool:
        for attempt in range(MAX_WRITE_RETRIES):
            if not client.is_connected:
                self._set_error(
                    "disconnected_before_write",
                    f"Disconnected before BLE write attempt {attempt + 1}",
                    "error",
                )
                _LOGGER.warning(
                    "[%s] Disconnected before BLE write attempt %d",
                    self.address,
                    attempt + 1,
                )
                return False

            try:
                _LOGGER.debug(
                    "[%s] BLE WRITE attempt=%d packet=%s",
                    self.address,
                    attempt + 1,
                    # These can hold a password, so never log them.
                    "hidden" if pkt[0] in (0x05, 0x06) else pkt.hex(),
                )
                await asyncio.wait_for(
                    client.write_gatt_char(
                        CHAR_UUID,
                        pkt,
                        response=False,
                    ),
                    timeout=WRITE_TIMEOUT,
                )
                self._last_successful_write_at = _utcnow()
                self._clear_error()
                self._notify_health_changed()
                return True

            except (BleakError, asyncio.TimeoutError) as exc:
                self._set_error("write_failed", str(exc), "error")
                _LOGGER.warning(
                    "[%s] BLE write attempt %d failed: %s",
                    self.address,
                    attempt + 1,
                    exc,
                )
                if attempt < MAX_WRITE_RETRIES - 1:
                    await asyncio.sleep(0.5)

        _LOGGER.error("[%s] All BLE write attempts failed", self.address)
        return False

    def _schedule_idle_disconnect(self) -> None:
        if not self._temporary_mode:
            return
        self._cancel_idle_task()
        self._idle_task = self.hass.async_create_background_task(
            self._idle_disconnect_worker(),
            name=f"arcadia_lumenize_idle_disconnect_{self.address}",
        )

    def _cancel_idle_task(self) -> None:
        task = self._idle_task
        self._idle_task = None
        if task is not None and not task.done():
            task.cancel()

    def _schedule_reconnect(self) -> None:
        if self._temporary_mode or self._stopping:
            return
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return
        self._reconnect_task = self.hass.async_create_background_task(
            self._reconnect_worker(),
            name=f"arcadia_lumenize_reconnect_{self.address}",
        )

    def _cancel_reconnect_task(self) -> None:
        task = self._reconnect_task
        self._reconnect_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _reconnect_worker(self) -> None:
        try:
            attempt_count = len(RECONNECT_DELAYS)
            for attempt, delay in enumerate(RECONNECT_DELAYS, start=1):
                if self._stopping:
                    return

                if delay > 0:
                    await asyncio.sleep(delay)

                if self._stopping:
                    return

                reconnect_successful = await self._try_reconnect_attempt(
                    attempt,
                    attempt_count,
                )
                if reconnect_successful:
                    return

            self._set_error(
                "reconnect_exhausted",
                "Exceeded reconnect attempts after unexpected disconnect",
                "error",
            )
            _LOGGER.error("[%s] Reconnect attempts exhausted", self.address)

        except asyncio.CancelledError:
            return
        finally:
            if self._reconnect_task is asyncio.current_task():
                self._reconnect_task = None

    async def _try_reconnect_attempt(self, attempt: int, total: int) -> bool:
        async with self._lock:
            if self._stopping:
                return True

            client = self._client
            if client is not None and client.is_connected:
                return True

            _LOGGER.info(
                "[%s] Reconnect attempt %d/%d",
                self.address,
                attempt,
                total,
            )
            try:
                await self._connect_and_init()
                _LOGGER.info("[%s] Reconnect successful", self.address)
                return True
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self._set_error_details("reconnect_attempt_failed", str(exc))
                self._set_health_state("reconnecting", force_notify=True)
                _LOGGER.warning(
                    "[%s] Reconnect attempt %d/%d failed: %s",
                    self.address,
                    attempt,
                    total,
                    exc,
                )
                return False

    async def _idle_disconnect_worker(self) -> None:
        try:
            await asyncio.sleep(IDLE_DISCONNECT_DELAY)

            async with self._lock:
                if self._stopping:
                    return

                client = self._client
                if client is None or not client.is_connected:
                    return

                if self._last_command_at is None:
                    return

                idle_for = monotonic() - self._last_command_at
                if idle_for < IDLE_DISCONNECT_DELAY:
                    self._schedule_idle_disconnect()
                    return

                _LOGGER.info(
                    "[%s] No command for %.0fs – disconnecting BLE cleanly",
                    self.address,
                    idle_for,
                )
                await self._disconnect_intentionally(
                    f"{IDLE_DISCONNECT_DELAY}-second idle timeout"
                )

        except asyncio.CancelledError:
            return
        finally:
            if self._idle_task is asyncio.current_task():
                self._idle_task = None

    async def _disconnect_intentionally(self, reason: str) -> None:
        client = self._client
        self._client = None

        if client is None:
            if not self._stopping:
                self._set_health_state("idle")
            return

        _LOGGER.info(
            "[%s] Intentional BLE disconnect: %s",
            self.address,
            reason,
        )
        disconnect_error = await self._disconnect_client(client, stop_notify=True)
        if disconnect_error is not None:
            self._set_error("disconnect_failed", disconnect_error, "error")
            _LOGGER.debug(
                "[%s] Error during intentional disconnect: %s",
                self.address,
                disconnect_error,
            )

        self._last_disconnect_at = _utcnow()
        self._last_disconnect_reason = reason
        if self._health_state != "error":
            self._set_health_state("idle", force_notify=True)
        else:
            self._notify_health_changed()

    async def _disconnect_after_error(self, preserve_health_state: bool = False) -> None:
        client = self._client
        self._client = None
        self._cancel_idle_task()

        await self._disconnect_client(client)

        self._last_disconnect_at = _utcnow()
        self._last_disconnect_reason = "error cleanup"
        if not preserve_health_state and self._health_state not in ("unavailable", "error"):
            self._set_health_state("error", force_notify=True)
        else:
            self._notify_health_changed()

        if self._disconnect_callback is not None:
            self._disconnect_callback()

    async def _clear_cache_and_disconnect(
        self,
        client: BleakClientWithServiceCache,
    ) -> None:
        try:
            cleared = await client.clear_cache()
            _LOGGER.info(
                "[%s] BLE GATT service cache clear result: %s",
                self.address,
                cleared,
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning(
                "[%s] Could not clear BLE GATT service cache: %s",
                self.address,
                exc,
            )

        self._client = None
        await self._disconnect_client(client)

    def _handle_notification(
        self,
        sender: Any,
        data: bytearray,
    ) -> None:
        if data and data[0] == 0x05:
            # Login replies echo the password, so never log or forward them.
            login = parse_login_response(data)
            if login is not None:
                self._login_accepted, self._login_protected = login
                self._protected = self._login_protected
                _LOGGER.debug(
                    "[%s] Login reply: accepted=%s, protection=%s",
                    self.address,
                    *login,
                )
                self._login_event.set()

        if data and data[0] in (0x05, 0x06):
            # These may echo the password, so only log the command and the result.
            _LOGGER.debug(
                "[%s] Reply to %s: %s",
                self.address,
                data[:2].hex(),
                "accepted" if data[2:3] == b"\x01" else "not accepted",
            )
            return

        if is_clock_request(data):
            self._answer_clock_request()
            return

        if (reply_mode := schedule_reply_mode(data)) is not None:
            if reply_mode == self._schedule_mode:
                self._schedule_frame = bytes(data)
                self._schedule_event.set()
            return

        # Only a status reply may complete a status poll.
        status = parse_status(data)
        if status is None:
            _LOGGER.debug("Ignoring unexpected notification: %s", data.hex())
            return
        self._last_status = status
        self._last_status_frame = data
        self._status_event.set()
        if not self._hold_status:
            self._notification_callback(data)

    def _on_disconnect(
        self,
        client: BleakClient,
    ) -> None:
        client_id = id(client)

        if self._is_intentional_disconnect_callback(client_id):
            _LOGGER.info(
                "[%s] BLE disconnect callback after intentional disconnect",
                self.address,
            )
            return

        if self._is_stale_disconnect_callback(client):
            _LOGGER.debug(
                "[%s] Ignoring disconnect callback from stale BLE client",
                self.address,
            )
            return

        _LOGGER.warning(
            "[%s] Unexpected BLE disconnect callback fired",
            self.address,
        )

        self._record_unexpected_disconnect()

        if self._temporary_mode:
            self._handle_unexpected_disconnect_temporary()
        else:
            self._handle_unexpected_disconnect_persistent()

        if self._disconnect_callback is not None:
            self._disconnect_callback()

    def _is_intentional_disconnect_callback(self, client_id: int) -> bool:
        return client_id in self._intentional_disconnect_client_ids

    def _is_stale_disconnect_callback(self, client: BleakClient) -> bool:
        return self._client is not None and client is not self._client

    def _record_unexpected_disconnect(self) -> None:
        self._client = None
        self._cancel_idle_task()
        self._last_disconnect_at = _utcnow()
        self._last_disconnect_reason = "unexpected disconnect"
        self._set_error_details(
            "unexpected_disconnect",
            "Unexpected BLE disconnect callback fired",
        )

    def _mark_activity(self) -> None:
        self._last_command_at = monotonic()
        if self._temporary_mode and not self._stopping:
            self._schedule_idle_disconnect()

    def _handle_unexpected_disconnect_temporary(self) -> None:
        self._set_health_state("error", force_notify=True)

    def _handle_unexpected_disconnect_persistent(self) -> None:
        self._set_health_state("reconnecting", force_notify=True)
        self._schedule_reconnect()

    async def _disconnect_client(
        self,
        client: BleakClientWithServiceCache | None,
        *,
        stop_notify: bool = False,
    ) -> str | None:
        if client is None:
            return None

        client_id = id(client)
        self._intentional_disconnect_client_ids.add(client_id)
        try:
            if client.is_connected:
                if stop_notify:
                    try:
                        await client.stop_notify(NOTIFY_CHAR_UUID)
                    except (BleakError, asyncio.TimeoutError) as exc:
                        _LOGGER.debug(
                            "[%s] stop_notify before disconnect failed: %s",
                            self.address,
                            exc,
                        )
                await client.disconnect()
                await asyncio.sleep(SLOT_RELEASE_DELAY)
            return None
        except (BleakError, asyncio.TimeoutError) as exc:
            return str(exc)
        finally:
            asyncio.get_running_loop().call_later(
                SLOT_RELEASE_DELAY,
                self._intentional_disconnect_client_ids.discard,
                client_id,
            )

    @property
    def _login_blocked(self) -> bool:
        """Return True when a protected lamp refused the password."""
        return self._login_accepted is False and self._login_protected

    def _record_password_rejected(self) -> None:
        self._set_error_details(
            "password_rejected",
            "The lamp rejected the password. Check it in the integration options",
        )
        _LOGGER.error(
            "[%s] The lamp rejected the password. Check it in the integration options",
            self.address,
        )
        if self._login_blocked:
            self._health_state = "password_rejected"
        self._notify_health_changed()

    def _clear_error(self) -> None:
        self._last_error_code = None
        self._last_error_details = None
        self._last_error_at = None

    def _set_error_details(self, code: str, details: str) -> None:
        self._last_error_code = code
        self._last_error_details = details
        self._last_error_at = _utcnow()

    def _set_health_state(self, state: str, force_notify: bool = False) -> None:
        changed = self._health_state != state
        self._health_state = state
        if changed or force_notify:
            self._notify_health_changed()

    def _set_error(self, code: str, details: str, state: str) -> None:
        self._set_error_details(code, details)
        self._health_state = state
        self._notify_health_changed()

    def _notify_health_changed(self) -> None:
        if self._health_callback is None:
            return
        try:
            self._health_callback()
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("[%s] Error in health callback: %s", self.address, exc)

    @staticmethod
    def _looks_like_missing_characteristic(exc: BleakError) -> bool:
        message = str(exc).lower()
        return "characteristic" in message and "was not found" in message
