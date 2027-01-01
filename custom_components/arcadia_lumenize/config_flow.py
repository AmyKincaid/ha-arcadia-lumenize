"""Config flow for Arcadia / LumenIZE BLE LED Bar."""

from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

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

PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)

# Product names are the same in every language, so they are set here directly.
LAMP_TYPE_OPTIONS = [
    selector.SelectOptionDict(value=value, label=label)
    for value, label in LAMP_MODELS.items()
]


# A list of points. Each one opens in a dialog with a time picker and a slider.
SCHEDULE_POINTS_SELECTOR = selector.ObjectSelector(
    selector.ObjectSelectorConfig(
        fields={
            "time": {
                "required": True,
                "selector": selector.TimeSelector(),
            },
            "percent": {
                "required": True,
                "selector": selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=100,
                        step=1,
                        unit_of_measurement="%",
                        mode=selector.NumberSelectorMode.SLIDER,
                    )
                ),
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


def _sort_form_points(items: list[dict]) -> list[dict]:
    """Check the points and sort them by time, keeping the entered percentages."""
    points_from_dicts(items)
    return sorted(items, key=lambda item: points_from_dicts([item])[0])


class ArcadiaBLEOptionsFlow(config_entries.OptionsFlow):
    """Handle Arcadia integration options."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._config_entry = config_entry
        self._schedule_name = CUSTOM_MODE_NAMES[0]
        self._schedule_points: list[dict] = []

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

    async def async_step_edit_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Pick a custom mode and read its schedule from the lamp."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        if user_input is not None:
            self._schedule_name = user_input[CONF_MODE]
            try:
                self._schedule_points = points_to_form(
                    await self._device.async_get_schedule(
                        mode_from_name(self._schedule_name)
                    )
                )
            except (ArcadiaError, ScheduleError) as exc:
                errors["base"], placeholders = _error_details(exc)
            else:
                return await self.async_step_schedule_points()

        return self.async_show_form(
            step_id="edit_schedule",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_MODE,
                        default=self._schedule_name,
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=list(CUSTOM_MODE_NAMES))
                    ),
                }
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_schedule_points(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Edit the points. Nothing is written to the lamp in this step."""
        if user_input is None:
            return self._show_points("schedule_points", self._schedule_points)

        points = user_input.get(CONF_POINTS, [])
        try:
            self._schedule_points = _sort_form_points(points)
        except ScheduleError as exc:
            return self._show_points("schedule_points", points, exc)
        return await self.async_step_review_schedule()

    async def async_step_review_schedule(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Show the points in time order and write them once they are confirmed."""
        if user_input is None:
            return self._show_points("review_schedule", self._schedule_points)

        points = user_input.get(CONF_POINTS, [])
        try:
            points = _sort_form_points(points)
            if points != self._schedule_points:
                # Changed again, so show the new order before writing it.
                self._schedule_points = points
                return await self.async_step_review_schedule()
            await self._device.async_set_schedule(
                mode_from_name(self._schedule_name),
                points_from_dicts(points),
            )
        except (ArcadiaError, ScheduleError) as exc:
            return self._show_points("review_schedule", points, exc)

        # The schedule lives on the lamp, so the options stay the same.
        return self.async_create_entry(
            title="",
            data=dict(self._config_entry.options),
        )

    def _show_points(
        self,
        step_id: str,
        points: list[dict],
        error: ArcadiaError | ScheduleError | None = None,
    ) -> FlowResult:
        """Show the list of points, with an error if there is one."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}
        if error is not None:
            errors["base"], placeholders = _error_details(error)
        return self.async_show_form(
            step_id=step_id,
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

    async def async_step_set_password(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        """Set a new password on the lamp and save it once the lamp accepts it."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {}

        if user_input is not None:
            try:
                password = normalize_password(user_input[CONF_NEW_PASSWORD])
            except ValueError:
                errors[CONF_NEW_PASSWORD] = "invalid_password"
            else:
                if user_input[CONF_REPEAT_PASSWORD].strip() != password:
                    errors[CONF_REPEAT_PASSWORD] = "password_mismatch"

            if not errors:
                try:
                    await self._device.async_set_password(password)
                except (ArcadiaError, ScheduleError) as exc:
                    errors["base"], placeholders = _error_details(exc)
                else:
                    return self.async_create_entry(
                        title="",
                        data={**self._config_entry.options, CONF_PASSWORD: password},
                    )

        # The passwords are never filled in again after an error.
        return self.async_show_form(
            step_id="set_password",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_NEW_PASSWORD): PASSWORD_SELECTOR,
                    vol.Required(CONF_REPEAT_PASSWORD): PASSWORD_SELECTOR,
                }
            ),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_settings(
        self,
        user_input: dict | None = None,
    ) -> FlowResult:
        current_mode = normalize_connection_mode(
            self._config_entry.options.get(
                CONF_CONNECTION_MODE,
                DEFAULT_CONNECTION_MODE,
            )
        )
        current_password = self._config_entry.options.get(
            CONF_PASSWORD,
            DEFAULT_PASSWORD,
        )
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                password = normalize_password(
                    user_input.get(CONF_PASSWORD, current_password)
                )
            except ValueError:
                errors[CONF_PASSWORD] = "invalid_password"

        if user_input is not None and not errors:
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
                    CONF_PASSWORD: password,
                    CONF_CONNECTION_MODE: normalized_mode,
                    CONF_STATUS_POLLING: status_polling,
                    CONF_STATUS_POLL_INTERVAL: status_poll_interval,
                },
            )

        # Keep what was typed when the form is shown again after an error.
        shown = {**self._config_entry.options, **(user_input or {})}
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
                CONF_PASSWORD,
                default=shown.get(CONF_PASSWORD, DEFAULT_PASSWORD),
            ): selector.TextSelector(
                selector.TextSelectorConfig(
                    type=selector.TextSelectorType.PASSWORD,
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
            errors=errors,
            description_placeholders={
                "min_interval": str(MIN_STATUS_POLL_INTERVAL),
                "max_interval": str(MAX_STATUS_POLL_INTERVAL),
            },
        )
