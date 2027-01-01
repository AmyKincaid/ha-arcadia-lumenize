from types import SimpleNamespace

import pytest

from tests.helpers import load_package_module


init_module = load_package_module("custom_components.arcadia_lumenize.__init__")
const_module = load_package_module("custom_components.arcadia_lumenize.const")


class FakeDevice:
    def __init__(
        self,
        hass,
        address,
        connection_mode,
        status_polling,
        status_poll_interval,
        password,
        lamp_type,
    ):
        self.hass = hass
        self.address = address
        self.connection_mode = connection_mode
        self.status_polling = status_polling
        self.status_poll_interval = status_poll_interval
        self.password = password
        self.lamp_type = lamp_type
        self.started = False
        self.stopped = False

    async def async_start(self):
        self.started = True

    async def async_stop(self):
        self.stopped = True

    @property
    def model(self):
        return const_module.LAMP_MODELS[self.lamp_type]

    def set_lamp_type(self, lamp_type):
        self.lamp_type = lamp_type

    async def async_set_status_polling(self, enabled, interval):
        self.status_polling = enabled
        self.status_poll_interval = interval


class FakeRegistry:
    def __init__(self):
        self.models = []

    def async_update_device(self, device_id, model):
        self.models.append(model)


class FakeConfigEntries:
    def __init__(self):
        self.forwarded = []
        self.unloaded = []
        self.reloaded = []

    async def async_forward_entry_setups(self, entry, platforms):
        self.forwarded.append((entry.entry_id, tuple(platforms)))

    async def async_unload_platforms(self, entry, platforms):
        self.unloaded.append((entry.entry_id, tuple(platforms)))
        return True

    async def async_reload(self, entry_id):
        self.reloaded.append(entry_id)


class FakeHass:
    def __init__(self):
        self.data = {}
        self.config_entries = FakeConfigEntries()


class FakeEntry:
    def __init__(
        self,
        entry_id="entry-1",
        mode=const_module.DEFAULT_CONNECTION_MODE,
    ):
        self.entry_id = entry_id
        self.data = {"address": "AA:BB:CC:11:22:33"}
        self.options = {const_module.CONF_CONNECTION_MODE: mode}
        self.update_listener = None
        self.unload_callbacks = []

    def add_update_listener(self, listener):
        self.update_listener = listener

        def remove_listener():
            return None

        return remove_listener

    def async_on_unload(self, callback):
        self.unload_callbacks.append(callback)


@pytest.mark.asyncio
async def test_setup_registers_options_listener_and_uses_connection_mode(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)

    hass = FakeHass()
    entry = FakeEntry(mode=const_module.CONNECTION_MODE_TEMPORARY)

    result = await init_module.async_setup_entry(hass, entry)

    assert result is True
    assert entry.update_listener is init_module._async_update_listener
    assert len(entry.unload_callbacks) == 1

    device = hass.data[const_module.DOMAIN][entry.entry_id]
    assert isinstance(device, FakeDevice)
    assert device.connection_mode == const_module.CONNECTION_MODE_TEMPORARY
    assert device.status_polling is True
    assert device.status_poll_interval == const_module.DEFAULT_STATUS_POLL_INTERVAL
    assert device.started is True

    assert hass.config_entries.forwarded == [
        (entry.entry_id, tuple(init_module.PLATFORMS))
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "in_use,changes,reloads",
    [
        ("0417", {"password": "0417"}, 0),  # set on the lamp, so already in use
        ("1234", {"password": "0417"}, 1),  # only corrected in Home Assistant
        ("1234", {"connection_mode": "persistent"}, 1),
        ("1234", {"status_polling": False}, 0),
        ("1234", {"status_poll_interval": 45}, 0),
        ("1234", {"lamp_type": "pro_t5"}, 0),
        ("1234", {"lamp_type": "pro_t5", "connection_mode": "persistent"}, 1),
        ("1234", {}, 0),
    ],
)
async def test_only_a_new_connection_needs_a_reload(
    monkeypatch, in_use, changes, reloads
):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)
    registry = FakeRegistry()
    monkeypatch.setattr(
        init_module.dr, "async_get", lambda hass: registry, raising=False
    )
    monkeypatch.setattr(
        init_module.dr,
        "async_entries_for_config_entry",
        lambda registry, entry_id: [SimpleNamespace(id="device-1")],
        raising=False,
    )
    hass = FakeHass()
    entry = FakeEntry(mode=const_module.CONNECTION_MODE_TEMPORARY)
    await init_module.async_setup_entry(hass, entry)
    device = hass.data[const_module.DOMAIN][entry.entry_id]
    device.password = in_use
    entry.options = {**entry.options, **changes}
    await entry.update_listener(hass, entry)
    assert hass.config_entries.reloaded == [entry.entry_id] * reloads
    if not reloads:
        assert device.lamp_type == changes.get("lamp_type", "led_bar")
        assert registry.models == [device.model]
        assert device.status_polling is changes.get("status_polling", True)
        assert device.status_poll_interval == changes.get(
            "status_poll_interval", const_module.DEFAULT_STATUS_POLL_INTERVAL
        )


@pytest.mark.asyncio
async def test_unload_stops_device_and_unloads_platforms(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)

    hass = FakeHass()
    entry = FakeEntry()

    await init_module.async_setup_entry(hass, entry)
    device = hass.data[const_module.DOMAIN][entry.entry_id]

    unloaded = await init_module.async_unload_entry(hass, entry)

    assert unloaded is True
    assert device.stopped is True
    assert entry.entry_id not in hass.data[const_module.DOMAIN]
    assert hass.config_entries.unloaded == [
        (entry.entry_id, tuple(init_module.PLATFORMS))
    ]


@pytest.mark.asyncio
async def test_setup_disables_status_polling_when_option_is_false(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)

    hass = FakeHass()
    entry = FakeEntry(mode=const_module.CONNECTION_MODE_TEMPORARY)
    entry.options[const_module.CONF_STATUS_POLLING] = False

    result = await init_module.async_setup_entry(hass, entry)

    assert result is True
    device = hass.data[const_module.DOMAIN][entry.entry_id]
    assert device.status_polling is False
    assert device.status_poll_interval == const_module.DEFAULT_STATUS_POLL_INTERVAL


@pytest.mark.asyncio
async def test_setup_uses_configured_status_poll_interval(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)

    hass = FakeHass()
    entry = FakeEntry(mode=const_module.CONNECTION_MODE_TEMPORARY)
    entry.options[const_module.CONF_STATUS_POLLING] = True
    entry.options[const_module.CONF_STATUS_POLL_INTERVAL] = 45

    result = await init_module.async_setup_entry(hass, entry)

    assert result is True
    device = hass.data[const_module.DOMAIN][entry.entry_id]
    assert device.status_polling is True
    assert device.status_poll_interval == 45


@pytest.mark.asyncio
async def test_setup_uses_float_status_poll_interval(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)

    hass = FakeHass()
    entry = FakeEntry(mode=const_module.CONNECTION_MODE_TEMPORARY)
    entry.options[const_module.CONF_STATUS_POLLING] = True
    entry.options[const_module.CONF_STATUS_POLL_INTERVAL] = 45.0

    result = await init_module.async_setup_entry(hass, entry)

    assert result is True
    device = hass.data[const_module.DOMAIN][entry.entry_id]
    assert device.status_poll_interval == 45


@pytest.mark.asyncio
async def test_setup_clamps_invalid_status_poll_interval(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)

    hass = FakeHass()
    entry = FakeEntry(mode=const_module.CONNECTION_MODE_TEMPORARY)
    entry.options[const_module.CONF_STATUS_POLLING] = True
    entry.options[const_module.CONF_STATUS_POLL_INTERVAL] = "999"

    result = await init_module.async_setup_entry(hass, entry)

    assert result is True
    device = hass.data[const_module.DOMAIN][entry.entry_id]
    assert device.status_poll_interval == const_module.MAX_STATUS_POLL_INTERVAL


@pytest.mark.asyncio
async def test_setup_ignores_polling_options_in_persistent_mode(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)

    hass = FakeHass()
    entry = FakeEntry(mode=const_module.CONNECTION_MODE_PERSISTENT)
    entry.options[const_module.CONF_STATUS_POLLING] = True
    entry.options[const_module.CONF_STATUS_POLL_INTERVAL] = 99

    result = await init_module.async_setup_entry(hass, entry)

    assert result is True
    device = hass.data[const_module.DOMAIN][entry.entry_id]
    assert device.status_polling is False
    assert device.status_poll_interval == const_module.DEFAULT_STATUS_POLL_INTERVAL


@pytest.mark.asyncio
async def test_setup_passes_password(monkeypatch):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)
    hass = FakeHass()
    entry = FakeEntry()
    await init_module.async_setup_entry(hass, entry)
    assert hass.data[const_module.DOMAIN][entry.entry_id].password == "1234"
    entry.options[const_module.CONF_PASSWORD] = "5829"
    await init_module.async_setup_entry(hass, entry)
    assert hass.data[const_module.DOMAIN][entry.entry_id].password == "5829"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "stored,expected", [(None, "led_bar"), ("pro_t5", "pro_t5"), ("other", "led_bar")]
)
async def test_setup_passes_lamp_type(monkeypatch, stored, expected):
    monkeypatch.setattr(init_module, "ArcadiaBleDevice", FakeDevice)
    hass = FakeHass()
    entry = FakeEntry()
    entry.options[const_module.CONF_LAMP_TYPE] = stored
    await init_module.async_setup_entry(hass, entry)
    assert hass.data[const_module.DOMAIN][entry.entry_id].lamp_type == expected


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Arcadia1", "led_bar"),
        ("Arcadia2", "pro_t5"),
        ("arcadia2 ", "pro_t5"),
        ("Arcadia3", "led_bar"),
        (None, "led_bar"),
    ],
)
def test_lamp_type_from_broadcast_name(name, expected):
    assert const_module.lamp_type_from_broadcast_name(name) == expected
