"""The password lock and setting a password, tested against a simulated lamp."""

import logging

import pytest

from tests.fake_lamp import FakeLamp
from tests.test_schedules import (  # noqa: F401 - fast and make are fixtures
    device_module,
    errors,
    fast,
    make,
    protocol,
    state,
    switch_module,
    transport_module,
)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(transport_module, "RELOGIN_DELAYS", (0, 0))
    monkeypatch.setattr(transport_module, "PASSWORD_SETTLE_DELAY", 0)
    monkeypatch.setattr(transport_module, "LOGIN_REPLY_TIMEOUT", 0.01)


def digits(password):
    return bytes(int(digit) for digit in password)


def test_packets():
    assert protocol.lock_packet(True).hex() == "06f20000000000010000000000000060"
    assert protocol.lock_packet(False).hex() == "06f20000000000000000000000000060"
    assert protocol.set_password_packet("0417").hex() == "050f0000040107000000000000000050"
    with pytest.raises(ValueError):
        protocol.set_password_packet("123")


@pytest.mark.asyncio
@pytest.mark.parametrize("connection", ["persistent", "temporary"])
async def test_lock_switch(make, connection):  # noqa: F811
    device, lamp = await make(connect=False, connection_mode=connection)
    lamp.auto, lamp.level, lamp.mode = True, 60, 4
    switch = switch_module.ArcadiaBLELockSwitch(device, "Lamp")
    assert switch.is_on is None
    await device.async_request_status_update()
    assert switch.is_on is True and switch.icon == "mdi:lock"
    await switch.async_turn_off()
    assert lamp.protected is False and switch.is_on is False
    assert switch.icon == "mdi:lock-open-variant"
    await switch.async_turn_on()
    assert lamp.protected is True and switch.is_on is True
    # The password, Auto, level and mode stay as they were.
    assert lamp.password == digits("1234")
    assert state(lamp) == (True, 60, 4) and lamp.sent(2, 0xF1) == []
    assert device.available
    await device._transport.async_stop()


@pytest.mark.asyncio
async def test_lock_changed_in_the_app_is_shown(make):  # noqa: F811
    device, lamp = await make(connection_mode="temporary")
    assert device.locked is True
    lamp.protected = False
    await device.async_request_status_update()
    assert device.locked is False


@pytest.mark.asyncio
async def test_ignored_lock_command(make):  # noqa: F811
    device, lamp = await make()
    lamp.ignore_lock_writes = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_lock(False)
    assert error.value.translation_key == "change_not_confirmed"
    assert device.locked is True


@pytest.mark.asyncio
async def test_lock_survives_a_lost_link(make):  # noqa: F811
    device, lamp = await make()
    lamp.drop_link_after_lock_write = True
    await device.async_set_lock(False)
    assert device.locked is False


@pytest.mark.asyncio
@pytest.mark.parametrize("protected", [True, False])
async def test_wrong_password_never_locks_the_lamp(make, protected):  # noqa: F811
    lamp = FakeLamp("5829")
    lamp.protected = protected
    device, _ = await make(lamp)
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_lock(True)
    assert error.value.translation_key == "password_rejected"
    assert lamp.sent(6, 0xF2) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("lost", [True, False])
async def test_set_password(make, lost):  # noqa: F811
    lamp = FakeLamp()
    lamp.drop_link_after_lock_write = lost
    device, _ = await make(lamp)
    await device.async_set_password("0417")
    assert lamp.password == digits("0417") and device.locked is True
    # Later commands log in with the new password.
    lamp.is_connected = False
    assert await device.async_turn_on(40)
    assert lamp.level == 40


@pytest.mark.asyncio
async def test_lamp_keeps_the_old_password(make):  # noqa: F811
    device, lamp = await make()
    lamp.ignore_lock_writes = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_password("0417")
    assert error.value.translation_key == "password_not_changed"
    # The old password works again straight away.
    assert await device.async_turn_on(40) and lamp.level == 40


@pytest.mark.asyncio
async def test_link_stays_open_while_the_lamp_saves_the_password(make, monkeypatch):  # noqa: F811
    device, lamp = await make()
    waits = []

    async def sleep(seconds):
        waits.append((seconds, lamp.is_connected, len(lamp.sent(5, 0x0F))))

    monkeypatch.setattr(transport_module, "PASSWORD_SETTLE_DELAY", 10)
    monkeypatch.setattr(transport_module.asyncio, "sleep", sleep)
    await device.async_set_password("0417")
    assert (10, True, 1) in waits


@pytest.mark.asyncio
@pytest.mark.parametrize("connection", ["persistent", "temporary"])
@pytest.mark.parametrize("lost", [True, False])
async def test_set_password_turns_the_lock_on(make, connection, lost):  # noqa: F811
    lamp = FakeLamp()
    lamp.protected = False
    lamp.drop_link_after_lock_write = lost
    lamp.auto, lamp.level, lamp.mode = True, 60, 4
    device, _ = await make(lamp, connection_mode=connection)
    assert device.locked is False
    await device.async_set_password("0417")
    assert lamp.protected is True and lamp.password == digits("0417")
    assert device.locked is True and state(lamp) == (True, 60, 4)
    # The lock comes first.
    order = [p[:2] for p in lamp.writes if p[:2] in (b"\x06\xf2", b"\x05\x0f")]
    assert order == [b"\x06\xf2", b"\x05\x0f"]
    await device._transport.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "password,ignored,key",
    [("5829", False, "password_rejected"), ("1234", True, "password_needs_lock")],
)
async def test_password_is_not_sent_without_the_lock(make, password, ignored, key):  # noqa: F811
    lamp = FakeLamp(password)
    lamp.protected = False
    lamp.ignore_lock_writes = ignored
    device, _ = await make(lamp)
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_password("0417")
    assert error.value.translation_key == key
    assert lamp.sent(5, 0x0F) == [] and lamp.password == digits(password)
    # With a wrong saved password, locking would shut Home Assistant out.
    assert lamp.protected is False and len(lamp.sent(6, 0xF2)) == ignored
    assert device._transport._password == "1234"


@pytest.mark.asyncio
async def test_lamp_without_a_login_reply_is_not_locked(make):  # noqa: F811
    device, lamp = await make()
    device._transport._login_accepted = None
    device._transport._login_protected = False
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_password("0417")
    assert error.value.translation_key == "password_needs_lock"
    assert lamp.sent(6, 0xF2) == [] and lamp.sent(5, 0x0F) == []


@pytest.mark.asyncio
async def test_lock_switch_requires_a_confirmed_login(make):  # noqa: F811
    lamp = FakeLamp("5829")
    lamp.protected = False
    device, _ = await make(lamp)
    device._transport._login_accepted = None
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_lock(True)
    assert error.value.translation_key == "login_not_confirmed"
    assert lamp.protected is False and lamp.sent(6, 0xF2) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("old_password_answers", [False, True])
async def test_old_password_is_tried_when_new_password_gets_no_reply(
    make, monkeypatch, old_password_answers
):  # noqa: F811
    device, lamp = await make()
    lamp.ignore_lock_writes = True
    reply = lamp.reply

    def silent_login(data):
        if data[:2] == [5, 0xF0] and (not data[2] or not old_password_answers):
            return
        reply(data)

    monkeypatch.setattr(lamp, "reply", silent_login)
    initial_logins = len(lamp.sent(5, 0xF0))
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_password("0417")
    assert error.value.translation_key == (
        "password_not_changed" if old_password_answers else "password_not_confirmed"
    )
    logins = lamp.sent(5, 0xF0)[initial_logins:]
    assert any(packet[3:7] == digits("0417") for packet in logins)
    assert any(packet[3:7] == digits("1234") for packet in logins)
    assert device._transport.password == "1234"


@pytest.mark.asyncio
@pytest.mark.parametrize("connection", ["persistent", "temporary"])
async def test_lamp_that_does_not_come_back(make, monkeypatch, connection):  # noqa: F811
    device, lamp = await make(connection_mode=connection)
    transport = device._transport
    reconnects = []
    monkeypatch.setattr(transport, "_schedule_reconnect", lambda: reconnects.append(1))

    # The command itself still reaches the lamp. Temporary mode connects for it.
    connections = [lamp] if connection == "temporary" else []

    async def fail(**_):
        if not connections:
            raise RuntimeError("out of range")
        lamp.is_connected = True
        return connections.pop()

    monkeypatch.setattr(transport, "_establish_connection", fail)
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_password("0417")
    assert error.value.translation_key == "password_not_confirmed"
    assert len(lamp.sent(5, 0x0F)) == 1
    assert transport._password == "1234" and device.locked is None
    assert bool(reconnects) == (connection == "persistent")
    await transport.async_stop()


@pytest.mark.asyncio
async def test_password_reply_is_not_a_login_reply(make):  # noqa: F811
    device, _ = await make()
    transport = device._transport
    assert transport._login_accepted is True and device.locked is True
    transport._handle_notification(None, bytearray([5, 0x0F, 0, 1, 2, 3, 4] + [0] * 9))
    assert transport._login_accepted is True and device.locked is True


@pytest.mark.asyncio
async def test_password_is_never_logged(make, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    device, lamp = await make()
    await device.async_set_password("0417")
    lamp.ignore_lock_writes = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_password("9638")
    assert "BLE WRITE" in caplog.text
    for secret in ("0417", "00040107", "9638", "09060308"):
        assert secret not in caplog.text and secret not in repr(error.value)
