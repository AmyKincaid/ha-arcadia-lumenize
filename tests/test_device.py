import asyncio
import pytest
from tests.helpers import load_package_module


device_module = load_package_module("custom_components.arcadia_lumenize.device")
const_module = load_package_module("custom_components.arcadia_lumenize.const")


class FakeHass:
    def async_create_background_task(self, coro, name=None):
        return asyncio.create_task(coro, name=name)


class FakeTransport:
    def __init__(
        self,
        hass,
        address,
        notification_cb,
        disconnect_cb,
        connected_cb=None,
        health_cb=None,
        connection_mode=const_module.DEFAULT_CONNECTION_MODE,
        password=const_module.DEFAULT_PASSWORD,
        clock=None,
    ):
        self.hass = hass
        self.address = address
        self._notification_cb = notification_cb
        self._disconnect_cb = disconnect_cb
        self._connected_cb = connected_cb
        self._health_cb = health_cb
        self.connection_mode = connection_mode
        self.writes = []
        self.next_write_result = True

    async def async_start(self):
        # simulate connection established
        if self._connected_cb:
            self._connected_cb()

    async def async_stop(self):
        # simulate disconnect
        self._disconnect_cb()

    async def async_write(self, pkt: bytes) -> bool:
        self.writes.append(bytes(pkt))
        return self.next_write_result

    async def async_poll_status(self) -> bool:
        return True

    # helper to simulate incoming notification
    def scheduled_level(self, mode):
        return None

    def simulate_notification(self, data: bytearray):
        self._notification_cb(data)


@pytest.mark.asyncio
async def test_turn_on_off_and_notifications(monkeypatch):
    # Patch transport creation to use our fake transport
    monkeypatch.setattr(device_module, "ArcadiaBleTransport", FakeTransport)

    hass = FakeHass()
    addr = "AA:BB:CC:11:22:33"
    dev = device_module.ArcadiaBleDevice(hass, addr)

    # No callbacks registered yet
    assert dev.available is False

    called = []

    def cb():
        called.append(True)

    dev.register_callback(cb)

    # start transport (calls connected callback)
    await dev.async_start()
    assert dev.available is True
    assert called

    # async_turn_on should write packet and update state when transport returns True
    fake_tr = dev._transport
    fake_tr.next_write_result = True
    ok = await dev.async_turn_on(42)
    assert ok is True
    assert dev.is_on is True
    assert dev.brightness_pct == 42
    assert len(fake_tr.writes) >= 1

    # simulate notification: brightness 80
    fake_tr.simulate_notification(bytearray([0x02, 0xF0, 0x00, 80] + [0x00] * 12))
    assert dev.brightness_pct == 80

    # turn off
    fake_tr.next_write_result = True
    ok = await dev.async_turn_off()
    assert ok is True
    assert dev.is_on is False

    # when write fails, state shouldn't change and returns False
    fake_tr.next_write_result = False
    prev_brightness = dev.brightness_pct
    ok = await dev.async_turn_on(10)
    assert ok is False
    assert dev.brightness_pct == prev_brightness

    # test disconnect handling
    dev._handle_disconnect()
    assert dev.available is False

    dev.unregister_callback(cb)


@pytest.mark.asyncio
async def test_disconnect_keeps_temporary_mode_available(monkeypatch):
    monkeypatch.setattr(device_module, "ArcadiaBleTransport", FakeTransport)

    hass = FakeHass()
    addr = "AA:BB:CC:44:55:66"
    dev = device_module.ArcadiaBleDevice(
        hass,
        addr,
        connection_mode=const_module.CONNECTION_MODE_TEMPORARY,
    )

    assert dev.available is True

    await dev.async_start()
    assert dev.available is True

    dev._handle_disconnect()
    assert dev.available is True


@pytest.mark.asyncio
async def test_brightness_uses_safe_mode(monkeypatch):
    monkeypatch.setattr(device_module, "ArcadiaBleTransport", FakeTransport)
    dev = device_module.ArcadiaBleDevice(FakeHass(), "AA:BB:CC:11:22:33")
    tr = dev._transport
    for reported, expected in [(0, 2), (4, 4), (1, 4)]:
        tr.simulate_notification(
            bytearray([0x02, 0xF0, 0x01, 80, reported] + [0x00] * 11)
        )
        await dev.async_turn_on(60)
        assert tr.writes[-1][:5] == bytes([0x02, 0xF1, 0x00, 60, expected])
