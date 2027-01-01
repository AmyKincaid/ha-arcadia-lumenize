"""Config flow for Arcadia / LumenIZE BLE LED Bar."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.translation import async_get_translations

from .const import (
    CONF_CONNECTION_MODE,
    CONF_LAMP_TYPE,
    CONF_PASSWORD,
    CONF_STATUS_POLL_INTERVAL,
    CONF_STATUS_POLLING,
    CONNECTION_MODE_PERSISTENT,
    CONNECTION_MODE_TEMPORARY,
    DEFAULT_CONNECTION_MODE,
    DEFAULT_PASSWORD,
    LAMP_MODELS,
    MAX_STATUS_POLL_INTERVAL,
    MIN_STATUS_POLL_INTERVAL,
    DOMAIN,
    lamp_type_from_broadcast_name,
    normalize_connection_mode,
    normalize_lamp_type,
    normalize_status_poll_interval,
    normalize_status_polling,
)
from .device import ArcadiaBleDevice
from .errors import ArcadiaError
from .protocol import (
    CUSTOM_MODE_NAMES,
    ScheduleError,
    SchedulePoint,
    level_to_percent,
    mode_from_name,
    normalize_mac,
    normalize_password,
    points_from_dicts,
    points_to_form,
)

CONF_MODE = "mode"
CONF_POINTS = "points"
CONF_NEW_PASSWORD = "new_password"
CONF_REPEAT_PASSWORD = "repeat_password"

# Copied schedules per lamp, kept in hass.data until Home Assistant restarts.
COPIED_SCHEDULES = f"{DOMAIN}_copied_schedules"

# Three columns also fit on a phone.
STEP_COLUMNS = 3

PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)

# Product names are the same in every language, so they are set here directly.
LAMP_TYPE_OPTIONS = [
    selector.SelectOptionDict(value=value, label=label)
    for value, label in LAMP_MODELS.items()
]


# A list of points. Each one opens in a dialog with a time picker and a slider.
# Home Assistant 2025.7 only accepts plain dictionaries as nested selectors.
SCHEDULE_POINTS_SELECTOR = selector.ObjectSelector(
    selector.ObjectSelectorConfig(
        fields={
            "time": {
                "required": True,
                "selector": {"time": {}},
            },
            "percent": {
                "required": True,
                "selector": {
                    "number": {
                        "min": 0,
                        "max": 100,
                        "step": 1,
                        "unit_of_measurement": "%",
                        "mode": "slider",
                    }
                },
            },
        },
        multiple=True,
        label_field="time",
        description_field="percent",
        translation_key="schedule_points",
    )
)


class ArcadiaBLEConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Arcadia BLE."""

    VERSION = 1

    @staticmethod
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return ArcadiaBLEOptionsFlow(config_entry)

    def __init__(self) -> None:
        self._discovery_info: BluetoothServiceInfoBleak | None = None

    @staticmethod
    def _build_initial_options_schema(
        *,
        current_mode: str = DEFAULT_CONNECTION_MODE,
        current_status_polling: bool | None = None,
        current_status_poll_interval: int | None = None,
        current_password: str = DEFAULT_PASSWORD,
        current_lamp_type: str | None = None,
    ) -> vol.Schema:
        """Build schema for initial connection and polling options."""
        normalized_mode = normalize_connection_mode(current_mode)
        normalized_status_polling = normalize_status_polling(
            current_status_polling,
            normalized_mode,
        )
        normalized_status_poll_interval = normalize_status_poll_interval(
            current_status_poll_interval,
            CONNECTION_MODE_TEMPORARY,
            True,
        )

        return vol.Schema(
            {
                vol.Required(
                    CONF_LAMP_TYPE,
                    default=normalize_lamp_type(current_lamp_type),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=LAMP_TYPE_OPTIONS,
                    )
                ),
                vol.Required(
                    CONF_PASSWORD,
                    default=current_password,
                ): selector.TextSelector(
                    selector.TextSelectorConfig(
                        type=selector.TextSelectorType.PASSWORD,
                    )
                ),
                vol.Required(
                    CONF_CONNECTION_MODE,
                    default=normalized_mode,
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            CONNECTION_MODE_PERSISTENT,
                            CONNECTION_MODE_TEMPORARY,
                        ],
                        translation_key=CONF_CONNECTION_MODE,
                    )
                ),
                vol.Required(
                    CONF_STATUS_POLLING,
                    default=normalized_status_polling,
                ): bool,
                vol.Required(
                    CONF_STATUS_POLL_INTERVAL,
                    default=normalized_status_poll_interval,
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_STATUS_POLL_INTERVAL,
                        max=MAX_STATUS_POLL_INTERVAL,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
            }
        )

    @staticmethod
    def _normalize_initial_options(user_input: dict) -> dict:
        """Normalize and validate initial options entered by the user."""
        normalized_mode = normalize_connection_mode(
            user_input.get(CONF_CONNECTION_MODE)
        )
        status_polling = normalize_status_polling(
            user_input.get(CONF_STATUS_POLLING),
            normalized_mode,
        )
        status_poll_interval = normalize_status_poll_interval(
            user_input.get(CONF_STATUS_POLL_INTERVAL),
            CONNECTION_MODE_TEMPORARY,
            True,
        )

        return {
            CONF_LAMP_TYPE: normalize_lamp_type(user_input.get(CONF_LAMP_TYPE)),
            CONF_PASSWORD: normalize_password(
                user_input.get(CONF_PASSWORD, DEFAULT_PASSWORD)
            ),
            CONF_CONNECTION_MODE: normalized_mode,
            CONF_STATUS_POLLING: status_polling,
            CONF_STATUS_POLL_INTERVAL: status_poll_interval,
        }

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        """Handle a discovered BLE device."""
        if not discovery_info.connectable:
            return self.async_abort(reason="not_connectable")

        # The official Arcadia LumenIZE Android app only accepts scanned
        # devices whose BLE name contains "Arcadia".
        #
        # Keep this check in addition to the manifest matcher to reject
        # unrelated devices if discovery is initiated by another source.
        device_name = discovery_info.name or ""
        if "arcadia" not in device_name.lower():
            return self.async_abort(reason="not_arcadia_device")

        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()

        self._discovery_info = discovery_info
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict | None = None
    ) -> FlowResult:
        """Confirm a discovered Arcadia device."""
        assert self._discovery_info is not None
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                normalize_password(user_input.get(CONF_PASSWORD, DEFAULT_PASSWORD))
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"

        if user_input is not None and not errors:
            name = (
                user_input.get("name")
                or self._discovery_info.name
                or self._discovery_info.address
            )
            options = self._normalize_initial_options(user_input)
            return self.async_create_entry(
                title=name,
                data={
                    "address": self._discovery_info.address,
                    "name": name,
                },
                options=options,
            )

        previous = user_input or {}
        options_schema = self._build_initial_options_schema(
            current_mode=previous.get(CONF_CONNECTION_MODE, DEFAULT_CONNECTION_MODE),
            current_status_polling=previous.get(CONF_STATUS_POLLING),
            current_status_poll_interval=previous.get(CONF_STATUS_POLL_INTERVAL),
            current_password=previous.get(CONF_PASSWORD, DEFAULT_PASSWORD),
            current_lamp_type=previous.get(
                CONF_LAMP_TYPE,
                lamp_type_from_broadcast_name(self._discovery_info.name),
            ),
        )
        return self.async_show_form(
            step_id="bluetooth_confirm",
            data_schema=options_schema.extend(
                {
                    vol.Optional(
                        "name",
                        default=previous.get(
                            "name", self._discovery_info.name or ""
                        ),
                    ): str
                }
            ),
            errors=errors,
            description_placeholders={
                "address": self._discovery_info.address,
                "min_interval": str(MIN_STATUS_POLL_INTERVAL),
                "max_interval": str(MAX_STATUS_POLL_INTERVAL),
            },
        )

    async def async_step_user(
        self, user_input: dict | None = None
    ) -> FlowResult:
        """Handle manual setup."""
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                address = normalize_mac(user_input["address"])
            except ValueError:
                errors["address"] = "invalid_address"

            try:
                normalize_password(user_input.get(CONF_PASSWORD, DEFAULT_PASSWORD))
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"

            if not errors:
                await self.async_set_unique_id(address)
                self._abort_if_unique_id_configured()

                name = user_input.get("name") or address
                options = self._normalize_initial_options(user_input)
                return self.async_create_entry(
                    title=name,
                    data={
                        "address": address,
                        "name": name,
                    },
                    options=options,
                )

        options_schema = self._build_initial_options_schema(
            current_mode=(user_input or {}).get(
                CONF_CONNECTION_MODE,
                DEFAULT_CONNECTION_MODE,
            ),
            current_status_polling=(user_input or {}).get(CONF_STATUS_POLLING),
            current_status_poll_interval=(user_input or {}).get(
                CONF_STATUS_POLL_INTERVAL
            ),
            current_lamp_type=(user_input or {}).get(CONF_LAMP_TYPE),
            current_password=(user_input or {}).get(
                CONF_PASSWORD,
                DEFAULT_PASSWORD,
            ),
        )
        return self.async_show_form(
            step_id="user",
            data_schema=options_schema.extend(
                {
                    vol.Required(
                        "address",
                        default=(user_input or {}).get("address", ""),
                    ): str,
                    vol.Optional(
                        "name",
                        default=(user_input or {}).get(
                            "name",
                            "Arcadia LumenIZE",
                        ),
                    ): str,
                }
            ),
            errors=errors,
            description_placeholders={
                "min_interval": str(MIN_STATUS_POLL_INTERVAL),
                "max_interval": str(MAX_STATUS_POLL_INTERVAL),
            },
        )


def _error_details(error: ArcadiaError | ScheduleError) -> tuple[str, dict[str, str]]:
    """Return the translation key and placeholders for a form error."""
    if isinstance(error, ScheduleError):
        return error.key, error.placeholders
    return error.translation_key, dict(error.translation_placeholders or {})


def _steps_table(steps: list[tuple[str, str]]) -> str:
    """Return times and levels in columns, read from left to right.

    A schedule can hold 48 points, which is too long for a list. Markdown tables
    need a header, so this uses HTML. That role gives a table without borders.
    """
    cells = [f"<td>{time} <b>{level}</b></td>" for time, level in steps]
    cells += ["<td></td>"] * (-len(cells) % STEP_COLUMNS)
    rows = (
        "".join(cells[start : start + STEP_COLUMNS])
        for start in range(0, len(cells), STEP_COLUMNS)
    )
    return (
        '<table role="presentation" width="100%">'
        + "".join(f"<tr>{row}</tr>" for row in rows)
        + "</table>"
    )


def _points_table(points: list[SchedulePoint], empty: str, lamp_type: str) -> str:
    """Return the points in time order, for a form description."""
    if not points:
        return empty
    steps = []
    for point in sorted(points):
        percent = level_to_percent(point.level, lamp_type)
        steps.append(
            (point.time, f"level {point.level}" if percent is None else f"{percent}%")
        )
    return _steps_table(steps)


def _sort_form_points(items: list[dict], lamp_type: str) -> list[dict]:
    """Check the points and sort them by time, keeping the entered percentages."""
    points_from_dicts(items, lamp_type)
    return sorted(items, key=lambda item: points_from_dicts([item], lamp_type)[0])


class ArcadiaBLEOptionsFlow(config_entries.OptionsFlow):
    """Handle Arcadia integration options."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry
        self._schedule_name = CUSTOM_MODE_NAMES[0]
        self._schedule_points: list[dict] = []
        self._paste_points: list[SchedulePoint] | None = None
        # What the lamp returned for each custom mode while this form is open.
        self._stored: dict[str, list[SchedulePoint]] = {}

    async def async_step_init(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Choose between the settings, the schedules and the lamp password."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["settings", "edit_schedule", "set_password"],
        )

    @property
    def _device(self) -> ArcadiaBleDevice:
        device = self.hass.data.get(DOMAIN, {}).get(self._config_entry.entry_id)
        if device is None:
            raise ScheduleError("lamp_not_loaded")
        return device

    @property
    def _copied(self) -> tuple[str, list[SchedulePoint]] | None:
        """Return the name and points of the copied schedule of this lamp."""
        return self.hass.data.get(COPIED_SCHEDULES, {}).get(self._config_entry.entry_id)

    async def _read_all_schedules(self) -> None:
        """Read which schedules hold points. One bad reply does not stop the rest."""
        for name in CUSTOM_MODE_NAMES:
            try:
                self._stored[name] = await self._device.async_get_schedule(
                    mode_from_name(name)
                )
            except ArcadiaError as exc:
                if exc.translation_key != "schedule_read_failed":
                    raise

    async def async_step_edit_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """List the custom modes, and read the chosen one from the lamp."""
        try:
            if user_input is None:
                if not self._stored:
                    await self._read_all_schedules()
            else:
                self._schedule_name = name = user_input[CONF_MODE]
                self._stored[name] = await self._device.async_get_schedule(
                    mode_from_name(name)
                )
                return await self.async_step_schedule_action()
        except (ArcadiaError, ScheduleError) as exc:
            return await self._show_schedule_list(exc)
        return await self._show_schedule_list()

    async def _contents_words(self) -> dict[str, str]:
        """Return the words for what a schedule holds.

        They are combined with numbers or lists, so they are translated here.
        """
        words = await async_get_translations(
            self.hass, self.hass.config.language, "selector", [DOMAIN]
        )
        prefix = f"component.{DOMAIN}.selector.schedule_contents.options."
        return {
            key: words.get(f"{prefix}{key}", key) for key in ("empty", "point", "points")
        }

    async def _show_schedule_list(
        self, error: ArcadiaError | ScheduleError | None = None
    ) -> FlowResult:
        """Show the custom modes with the number of points they hold."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if error is not None:
            errors["base"], placeholders = _error_details(error)

        words = await self._contents_words()

        def label(name: str) -> str:
            points = self._stored.get(name)
            if points is None:
                return name
            key = "empty" if not points else "point" if len(points) == 1 else "points"
            word = words[key]
            return f"{name} ({f'{len(points)} {word}' if points else word})"

        copied = self._copied
        return self.async_show_form(
            step_id="edit_schedule",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_MODE,
                        default=self._schedule_name,
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(value=name, label=label(name))
                                for name in CUSTOM_MODE_NAMES
                            ]
                        )
                    ),
                }
            ),
            errors=errors,
            description_placeholders={
                "copied": copied[0] if copied else "-",
                **placeholders,
            },
        )

    async def async_step_schedule_action(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Choose what to do with the schedule. Only useful choices are shown."""
        options = ["schedule_points"]
        points = self._stored[self._schedule_name]
        if points:
            options.append("copy_schedule")
        if self._copied is not None:
            options.append("paste_schedule")
        if points:
            options.append("clear_schedule")
        options.append("cancel_schedule")
        return self.async_show_menu(
            step_id="schedule_action",
            menu_options=options,
            description_placeholders={
                "mode": self._schedule_name,
                "points": _points_table(
                    points,
                    (await self._contents_words())["empty"],
                    self._device.lamp_type,
                ),
            },
        )

    async def async_step_copy_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Remember the schedule until Home Assistant restarts."""
        self.hass.data.setdefault(COPIED_SCHEDULES, {})[self._config_entry.entry_id] = (
            self._schedule_name,
            list(self._stored[self._schedule_name]),
        )
        return await self._show_schedule_list()

    async def async_step_cancel_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Go back to the list without sending anything to the lamp."""
        return await self._show_schedule_list()

    async def async_step_paste_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Ask before replacing the schedule with the copied one."""
        copied = self._copied
        assert copied is not None
        copied_name, points = copied
        self._paste_points = list(points)
        return await self._ask(
            "paste_schedule",
            ["write_copy"],
            {
                "copied": copied_name,
                "new_points": _points_table(
                    self._paste_points, "", self._device.lamp_type
                ),
            },
        )

    async def async_step_write_copy(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Replace the schedule with the copied one."""
        points = self._paste_points
        assert points is not None
        return await self._write_and_list(
            lambda mode: self._device.async_set_schedule(mode, points), points
        )

    async def async_step_clear_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Ask before removing all points from the schedule."""
        return await self._ask("clear_schedule", ["clear_confirmed"], {})

    async def async_step_clear_confirmed(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Remove all points from the schedule."""
        return await self._write_and_list(
            lambda mode: self._device.async_clear_schedule(mode), []
        )

    async def _ask(
        self, step_id: str, options: list[str], placeholders: dict[str, str]
    ) -> FlowResult:
        """Show the current schedule and the choices, with Cancel as the last one.

        This is a menu because a form can only have one button.
        """
        return self.async_show_menu(
            step_id=step_id,
            menu_options=[*options, "cancel_schedule"],
            description_placeholders={
                "mode": self._schedule_name,
                "points": _points_table(
                    self._stored[self._schedule_name],
                    (await self._contents_words())["empty"],
                    self._device.lamp_type,
                ),
                **placeholders,
            },
        )

    async def _write_and_list(
        self,
        command: Callable[[int], Awaitable[Any]],
        result: list[SchedulePoint],
    ) -> FlowResult:
        """Run a command and show the list again, with the result or the error."""
        # Until the lamp has confirmed it, the contents are not known.
        before = self._stored.pop(self._schedule_name)
        try:
            await command(mode_from_name(self._schedule_name))
        except (ArcadiaError, ScheduleError) as exc:
            if _error_details(exc)[0] == "schedule_in_use":
                self._stored[self._schedule_name] = before
            return await self._show_schedule_list(exc)
        self._stored[self._schedule_name] = list(result)
        return await self._show_schedule_list()

    async def async_step_schedule_points(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Edit the points. Nothing is written to the lamp in this step."""
        if user_input is None:
            try:
                self._schedule_points = points_to_form(
                    self._stored[self._schedule_name], self._device.lamp_type
                )
            except ScheduleError as exc:
                return await self._show_schedule_list(exc)
            return self._show_points(self._schedule_points)

        points = user_input.get(CONF_POINTS, [])
        try:
            self._schedule_points = _sort_form_points(points, self._device.lamp_type)
        except ScheduleError as exc:
            return self._show_points(points, exc)
        return await self.async_step_review_schedule()

    async def async_step_review_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Show the points in time order and ask before writing them."""
        # The percentages as entered: some share a level, so reading them back
        # from the level could show a slightly different one.
        points = _steps_table(
            [
                (
                    points_from_dicts([item], self._device.lamp_type)[0].time,
                    f"{int(item['percent'])}%",
                )
                for item in self._schedule_points
            ]
        )
        return await self._ask(
            "review_schedule", ["write_schedule", "change_points"], {"new_points": points}
        )

    async def async_step_change_points(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Go back to the entered points."""
        return self._show_points(self._schedule_points)

    async def async_step_write_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Write the reviewed points. They stay in the form if that fails."""
        try:
            await self._device.async_set_schedule(
                mode_from_name(self._schedule_name),
                points_from_dicts(self._schedule_points, self._device.lamp_type),
            )
        except (ArcadiaError, ScheduleError) as exc:
            return self._show_points(self._schedule_points, exc)

        # The schedule lives on the lamp, so the options stay the same.
        return self.async_create_entry(
            title="",
            data=dict(self._config_entry.options),
        )

    def _show_points(
        self,
        points: list[dict],
        error: ArcadiaError | ScheduleError | None = None,
    ) -> FlowResult:
        """Show the list of points, with an error if there is one."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if error is not None:
            errors["base"], placeholders = _error_details(error)
        return self.async_show_form(
            step_id="schedule_points",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_POINTS,
                        description={"suggested_value": points},
                    ): SCHEDULE_POINTS_SELECTOR,
                }
            ),
            errors=errors,
            description_placeholders={"mode": self._schedule_name, **placeholders},
        )

    async def _async_change_password(
        self, password: str
    ) -> ArcadiaError | ScheduleError | None:
        """Change and save the password even if the options flow is cancelled."""
        try:
            await self._device.async_set_password(password)
        except (ArcadiaError, ScheduleError) as exc:
            return exc
        options = {**self._config_entry.options, CONF_PASSWORD: password}
        self.hass.config_entries.async_update_entry(self._config_entry, options=options)
        return None

    async def async_step_set_password(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Show the saved password, correct it, or set a new one on the lamp."""
        saved = self._config_entry.options.get(CONF_PASSWORD, DEFAULT_PASSWORD)
        shown = saved
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        if user_input is not None:
            shown = user_input.get(CONF_PASSWORD, saved)
            new = user_input.get(CONF_NEW_PASSWORD, "")
            repeat = user_input.get(CONF_REPEAT_PASSWORD, "")
            password = saved
            try:
                password = normalize_password(shown)
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"
            if not errors and (new or repeat):
                if password != saved:
                    # The lamp connection still uses the saved password.
                    errors[CONF_PASSWORD] = "password_save_first"
                else:
                    try:
                        password = normalize_password(new)
                    except ValueError:
                        errors[CONF_NEW_PASSWORD] = "invalid_password"
                    else:
                        if repeat.strip() != password:
                            errors[CONF_REPEAT_PASSWORD] = "password_mismatch"
                if not errors:
                    task = self.hass.async_create_task(
                        self._async_change_password(password),
                        "arcadia_lumenize change password",
                    )
                    if exc := await asyncio.shield(task):
                        errors["base"], placeholders = _error_details(exc)
            if not errors:
                options = {**self._config_entry.options, CONF_PASSWORD: password}
                if not (new or repeat):
                    self.hass.config_entries.async_update_entry(
                        self._config_entry, options=options
                    )
                return self.async_create_entry(title="", data=options)

        # A new password is never filled in again after an error.
        return self.async_show_form(
            step_id="set_password",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PASSWORD, default=shown): PASSWORD_SELECTOR,
                    vol.Optional(CONF_NEW_PASSWORD): PASSWORD_SELECTOR,
                    vol.Optional(CONF_REPEAT_PASSWORD): PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_settings(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        if user_input is not None:
            normalized_mode = normalize_connection_mode(
                user_input.get(CONF_CONNECTION_MODE)
            )

            if CONF_STATUS_POLLING in user_input:
                status_polling_input = user_input.get(CONF_STATUS_POLLING)
            else:
                status_polling_input = self._config_entry.options.get(
                    CONF_STATUS_POLLING
                )

            status_polling = normalize_status_polling(
                status_polling_input,
                normalized_mode,
            )

            if CONF_STATUS_POLL_INTERVAL in user_input:
                interval_input = user_input.get(CONF_STATUS_POLL_INTERVAL)
            else:
                interval_input = self._config_entry.options.get(
                    CONF_STATUS_POLL_INTERVAL
                )

            status_poll_interval = normalize_status_poll_interval(
                interval_input,
                CONNECTION_MODE_TEMPORARY,
                True,
            )

            return self.async_create_entry(
                title="",
                data={
                    CONF_LAMP_TYPE: normalize_lamp_type(
                        user_input.get(
                            CONF_LAMP_TYPE,
                            self._config_entry.options.get(CONF_LAMP_TYPE),
                        )
                    ),
                    # Managed in its own form.
                    CONF_PASSWORD: self._config_entry.options.get(
                        CONF_PASSWORD, DEFAULT_PASSWORD
                    ),
                    CONF_CONNECTION_MODE: normalized_mode,
                    CONF_STATUS_POLLING: status_polling,
                    CONF_STATUS_POLL_INTERVAL: status_poll_interval,
                },
            )

        shown = self._config_entry.options
        current_mode = normalize_connection_mode(shown.get(CONF_CONNECTION_MODE))
        current_status_polling = normalize_status_polling(
            shown.get(CONF_STATUS_POLLING),
            current_mode,
        )
        current_status_poll_interval = normalize_status_poll_interval(
            shown.get(CONF_STATUS_POLL_INTERVAL),
            CONNECTION_MODE_TEMPORARY,
            True,
        )

        schema_fields: dict = {
            vol.Required(
                CONF_LAMP_TYPE,
                default=normalize_lamp_type(shown.get(CONF_LAMP_TYPE)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=LAMP_TYPE_OPTIONS,
                )
            ),
            vol.Required(
                CONF_CONNECTION_MODE,
                default=current_mode,
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        CONNECTION_MODE_PERSISTENT,
                        CONNECTION_MODE_TEMPORARY,
                    ],
                    translation_key=CONF_CONNECTION_MODE,
                )
            ),
            vol.Required(
                CONF_STATUS_POLLING,
                default=current_status_polling,
            ): bool,
            vol.Required(
                CONF_STATUS_POLL_INTERVAL,
                default=current_status_poll_interval,
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_STATUS_POLL_INTERVAL,
                    max=MAX_STATUS_POLL_INTERVAL,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }

        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(schema_fields),
            description_placeholders={
                "min_interval": str(MIN_STATUS_POLL_INTERVAL),
                "max_interval": str(MAX_STATUS_POLL_INTERVAL),
            },
        )
