"""Auto, clock and schedule behaviour, tested against a simulated lamp."""

import asyncio
import types
from datetime import datetime

import pytest

import tests.test_transport  # noqa: F401 - provides the bleak stubs
from tests.fake_lamp import FakeLamp
from tests.helpers import load_package_module

PACKAGE = "custom_components.arcadia_lumenize"
const = load_package_module(f"{PACKAGE}.const")
device_module = load_package_module(f"{PACKAGE}.device")
errors = load_package_module(f"{PACKAGE}.errors")
light_module = load_package_module(f"{PACKAGE}.light")
protocol = load_package_module(f"{PACKAGE}.protocol")
select_module = load_package_module(f"{PACKAGE}.select")
services = load_package_module(f"{PACKAGE}.services")
switch_module = load_package_module(f"{PACKAGE}.switch")
transport_module = tests.test_transport.transport_module

Point = protocol.SchedulePoint
Status = protocol.LampStatus
NOW = datetime(2026, 12, 27, 13, 14, 15)  # a Sunday


class FakeHass:
    def async_create_background_task(self, coro, name=None):
        return asyncio.create_task(coro, name=name)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    for name, value in {
        "COMMAND_SETTLE_DELAY": 0,
        "SCHEDULE_SETTLE_DELAY": 0,
        "SCHEDULE_REPLY_TIMEOUT": 0.01,
        "SLOT_RELEASE_DELAY": 0,
        "RESTORE_DELAYS": (0, 0),
    }.items():
        monkeypatch.setattr(transport_module, name, value)


@pytest.fixture
def make(monkeypatch):
    """Create a device connected to a simulated lamp."""
    monkeypatch.setattr(
        device_module, "ArcadiaBleTransport", transport_module.ArcadiaBleTransport
    )

    async def _make(lamp=None, connect=True, **kwargs):
        lamp = lamp or FakeLamp()
        kwargs.setdefault("lamp_type", const.LAMP_TYPE_PRO_T5)
        device = device_module.ArcadiaBleDevice(FakeHass(), "AA:BB:CC:11:22:33", **kwargs)
        device._transport._clock = lambda: NOW

        async def establish(**_):
            lamp.is_connected = True
            return lamp

        monkeypatch.setattr(device._transport, "_establish_connection", establish)
        if connect:
            await device.async_request_status_update()
        return device, lamp

    return _make


def state(lamp):
    return lamp.auto, lamp.level, lamp.mode


# --- Packets ---------------------------------------------------------------


def test_packets():
    assert protocol.status_packet(Status(True, 72, 0)).hex() == "02f1014800" + "00" * 10 + "20"
    assert protocol.clock_packet(NOW).hex() == "010fea07000c1b0d0e0f" + "00" * 5 + "10"
    assert protocol.clock_packet(datetime(2026, 12, 28))[4] == 1
    assert protocol.schedule_read_packet(3).hex() == "030f03" + "00" * 12 + "30"
    packet = protocol.schedule_write_packet(6, [Point(20, 30, 0), Point(8, 0, 72)])
    assert len(packet) == 152
    assert packet[:10].hex() == "03f10602" + "880048" + "941e00"
    assert not any(packet[10:148]) and packet[148:].hex() == "0f000030"


def test_clear_packet():
    packet = protocol.schedule_write_packet(6, [])
    assert packet == bytes([3, 0xF1, 6, 0]) + bytes(144) + bytes([0x0F, 0, 0, 0x30])


def test_status_packet_needs_a_mode():
    with pytest.raises(ValueError):
        protocol.status_packet(Status(True, 50, None))


@pytest.mark.parametrize("mode", [0, 1, 7])
def test_only_custom_modes_have_schedules(mode):
    with pytest.raises(protocol.ScheduleError):
        protocol.schedule_read_packet(mode)
    with pytest.raises(protocol.ScheduleError):
        protocol.schedule_write_packet(mode, [Point(8, 0, 50)])


def test_percent_scale_matches_app():
    # The table from the app, as published in bini74/lumenize.
    app = [
        0, 45, 46, 46, 47, 47, 48, 48, 49, 49, 50, 51, 51, 52, 52, 53, 53, 54, 54, 55,
        56, 56, 57, 57, 58, 58, 59, 59, 60, 60, 61, 62, 62, 63, 63, 64, 64, 65, 65, 66,
        67, 67, 68, 68, 69, 69, 70, 70, 71, 71, 72, 73, 73, 74, 74, 75, 75, 76, 76, 77,
        78, 78, 79, 79, 80, 80, 81, 81, 82, 82, 83, 84, 84, 85, 85, 86, 86, 87, 87, 88,
        89, 89, 90, 90, 91, 91, 92, 92, 93, 93, 94, 95, 95, 96, 96, 97, 97, 98, 98, 99,
        100,
    ]
    lamp_type = const.LAMP_TYPE_PRO_T5
    assert [protocol.percent_to_level(pct, lamp_type) for pct in range(101)] == app
    for level in range(101):
        pct = protocol.level_to_percent(level, lamp_type)
        assert (pct is None) == (level not in app)
        assert pct is None or app[pct] == level
    for pct in range(0, 101, 10):
        assert protocol.level_to_percent(app[pct], lamp_type) == pct


def test_led_bar_percent_scale_is_direct():
    lamp_type = const.LAMP_TYPE_LED_BAR
    for level in range(101):
        assert protocol.percent_to_level(level, lamp_type) == level
        assert protocol.level_to_percent(level, lamp_type) == level


def test_schedule_reply():
    full = bytearray([3, 0xF0, 2, 48]) + b"".join(
        bytes([(i // 2) | 0x80, i % 2 * 30, 50]) for i in range(48)
    )
    assert len(protocol.parse_schedule_reply(full)) == 48
    assert protocol.parse_schedule_reply(bytes([3, 0xF0, 2, 0]) + bytes(12)) == []
    for bad in (
        full[:-1],  # last point incomplete
        full[:-3],  # last point missing
        bytes([3, 0xF0, 2, 49]) + bytes(147),
        bytes([3, 0xF0, 2, 1, 24 | 0x80, 0, 50]),
        bytes([3, 0xF0, 2, 1, 8 | 0x80, 60, 50]),
        bytes([3, 0xF0, 2, 1, 8 | 0x80, 0, 101]),
        b"",
    ):
        with pytest.raises(ValueError):
            protocol.parse_schedule_reply(bad)


# --- Input -----------------------------------------------------------------


@pytest.mark.parametrize(
    "items,key",
    [
        ([], "schedule_empty"),
        ([{"time": f"{i // 60:02d}:{i % 60:02d}", "percent": 1} for i in range(49)], "schedule_too_many"),
        ([{"time": "24:00", "percent": 5}], "schedule_bad_time"),
        ([{"time": "08:60", "percent": 5}], "schedule_bad_time"),
        ([{"time": "08:00:30", "percent": 5}], "schedule_bad_time"),
        ([{"time": "08:00", "percent": 5}, {"time": "8:00:00", "percent": 6}], "schedule_duplicate_time"),
        ([{"time": "08:00", "percent": 101}], "schedule_bad_percent"),
        ([{"time": "08:00", "percent": -1}], "schedule_bad_percent"),
        ("08:00=5", "schedule_bad_line"),
        ([{"time": "08:00"}], "schedule_bad_line"),
        ([{"time": "08:00", "percent": 5, "level": 5}], "schedule_bad_line"),
        # YAML reads an unquoted 10:30 as the number 630.
        ([{"time": 630, "percent": 5}], "schedule_bad_time"),
        ([{"time": "08:00", "percent": True}], "schedule_bad_percent"),
        ([{"time": "08:00", "percent": None}], "schedule_bad_percent"),
        ([{"time": "08:00", "percent": 50.5}], "schedule_bad_percent"),
        ([{"time": "08:00", "percent": float("nan")}], "schedule_bad_percent"),
    ],
)
def test_invalid_action_points(items, key):
    with pytest.raises(protocol.ScheduleError) as error:
        protocol.points_from_dicts(items, const.LAMP_TYPE_PRO_T5)
    assert error.value.key == key


def test_action_backup_restores_every_level():
    points = [Point(i // 60, i % 60, i) for i in range(48)]
    lamp_type = const.LAMP_TYPE_PRO_T5
    assert protocol.points_from_dicts(
        protocol.points_to_dicts(points, lamp_type), lamp_type
    ) == points
    with pytest.raises(protocol.ScheduleError):
        protocol.points_to_form([Point(8, 0, 30)], lamp_type)


def test_form_round_trip():
    points = [Point(8, 5, 72), Point(20, 0, 0)]
    lamp_type = const.LAMP_TYPE_PRO_T5
    form = protocol.points_to_form(points, lamp_type)
    assert form == [{"time": "08:05:00", "percent": 50}, {"time": "20:00:00", "percent": 0}]
    # Sliders can return 50.0, and new points are added at the end.
    form[0]["percent"] = 50.0
    assert protocol.points_from_dicts(form[::-1], lamp_type) == points


def test_led_bar_form_can_read_and_write_low_levels():
    lamp_type = const.LAMP_TYPE_LED_BAR
    points = [Point(0, 0, 8), Point(12, 0, 49), Point(20, 0, 0)]
    form = protocol.points_to_form(points, lamp_type)
    assert form == [
        {"time": "00:00:00", "percent": 8},
        {"time": "12:00:00", "percent": 49},
        {"time": "20:00:00", "percent": 0},
    ]
    assert protocol.points_from_dicts(form, lamp_type) == points


# --- Status, Auto and the picker ---------------------------------------------


@pytest.mark.asyncio
async def test_state_follows_the_lamp(make):
    device, lamp = await make(connect=False)
    assert device.auto is None and device.schedule_mode is None

    lamp.level = 60
    await device.async_request_status_update()
    assert (device.auto, device.schedule_mode, device.is_on) == (False, 2, True)

    # A level of 0 is off, but the last real level is kept.
    lamp.level = 0
    await device.async_request_status_update()
    assert device.is_on is False
    assert device.brightness_pct == 60


def test_schedule_level():
    points = [Point(20, 0, 0), Point(8, 0, 72), Point(18, 30, 100)]

    def level(hour, minute, second=0):
        return protocol.schedule_level(
            points, datetime(2026, 12, 27, hour, minute, second)
        )

    assert [level(7, 59, 59), level(8, 0), level(18, 30)] == [0, 72, 100]
    # The lamp fades between two points, up and down.
    assert [level(13, 15), level(19, 15), level(19, 15, 30)] == [86, 50, 49]
    assert [level(19, 59, 59), level(20, 0), level(23, 59), level(0, 0)] == [0, 0, 0, 0]
    # Before the first point, the level from the evening before still applies.
    assert protocol.schedule_level([Point(8, 0, 50), Point(20, 0, 60)], NOW.replace(hour=1)) == 60
    assert protocol.schedule_level([], NOW) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("connection", ["persistent", "temporary"])
async def test_auto_shows_the_schedule_and_not_the_reported_level(make, connection):
    lamp = FakeLamp()
    lamp.auto, lamp.level = True, 100
    device, _ = await make(lamp, connection_mode=connection)
    now = NOW
    device._transport._clock = lambda: now
    assert (device.is_on, device.brightness_pct) == (True, 40)
    assert device.last_successful_write_at is None  # not a user command

    seen = []
    device.register_callback(lambda: seen.append(device.is_on))
    device._follow_schedule()
    assert seen == []
    now = NOW.replace(hour=19, minute=30)
    device._follow_schedule()
    assert seen == [True] and device.brightness_pct == 2
    now = NOW.replace(hour=20, minute=0)
    device._follow_schedule()
    assert seen == [True, False]
    # The lamp still reports 100. The end of the fade is not kept for turning on.
    await device.async_request_status_update()
    assert (device.is_on, device.brightness_pct) == (False, 45)
    assert len(lamp.sent(3, 0x0F)) == 1

    # A change made in the app is picked up later.
    lamp.schedules[2] = [(8, 0, 90)]
    points, read_at = device._transport._schedules[2]
    device._transport._schedules[2] = points, read_at - 900
    await device.async_request_status_update()
    assert (device.is_on, device.brightness_pct) == (True, 90)
    await device._transport.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("problem", ["built-in", "empty", "unreadable"])
async def test_unknown_schedule_level(make, problem):
    lamp = FakeLamp()
    lamp.auto, lamp.level = True, 100
    if problem == "built-in":
        lamp.mode = 0
    elif problem == "empty":
        lamp.schedules[2] = []
    else:
        lamp.truncate_replies = True
    device, _ = await make(lamp)
    assert device.auto is True and device.is_on is None
    # Never raise the output to the level the lamp reports.
    await device.async_set_auto(False)
    assert state(lamp) == (False, 0, 2)
    assert device.is_on is False


@pytest.mark.asyncio
async def test_auto_off_at_night_stays_off(make):
    lamp = FakeLamp()
    lamp.auto, lamp.level = True, 100
    device, _ = await make(lamp)
    device._transport._clock = lambda: NOW.replace(hour=22)
    await device.async_set_auto(False)
    assert state(lamp) == (False, 0, 2)
    # Pressing it again keeps the manual level.
    await device.async_turn_on(40)
    await device.async_set_auto(False)
    assert state(lamp) == (False, 40, 2)


@pytest.mark.asyncio
async def test_edited_running_schedule_is_shown(make):
    lamp = FakeLamp()
    lamp.auto = True
    device, _ = await make(lamp)
    await device.async_set_schedule(2, NEW)
    assert device.brightness_pct == 100
    # A write that could not be read back leaves the level unknown.
    lamp.drop_link_after_schedule_write = True
    with pytest.raises(errors.ArcadiaError):
        await device.async_set_schedule(2, OLD)
    assert 2 not in device._transport._schedules
    assert device.is_on is None
    await device.async_request_status_update()
    assert (device.is_on, device.brightness_pct) == (True, 40)


@pytest.mark.asyncio
async def test_stored_state_does_not_replace_reported_state(make):
    device, lamp = await make(connect=False)
    device.restore_state(True, 255)
    assert device.is_on is True
    lamp.level = 20
    await device.async_request_status_update()
    device.restore_state(False, 255)
    assert (device.is_on, device.brightness_pct) == (True, 20)


@pytest.mark.asyncio
async def test_light_entity_prefers_reported_state(make, monkeypatch):
    device, lamp = await make()
    light = light_module.ArcadiaBLELight(device, "Lamp")
    stored = types.SimpleNamespace(state="off", attributes={"brightness": 255})
    written = []

    async def last_state():
        return stored

    monkeypatch.setattr(light, "async_get_last_state", last_state, raising=False)
    monkeypatch.setattr(
        light, "async_write_ha_state", lambda: written.append(light._attr_is_on), raising=False
    )
    await light.async_added_to_hass()
    assert written == [True]


@pytest.mark.asyncio
async def test_auto_on_and_off(make):
    device, lamp = await make()
    await device.async_set_auto(True)
    assert state(lamp) == (True, 80, 2)
    assert device.auto is True and device.brightness_pct == 40
    await device.async_set_auto(False)
    assert state(lamp) == (False, 40, 2)
    assert device.auto is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lamp_type,expected",
    [(const.LAMP_TYPE_LED_BAR, 1), (const.LAMP_TYPE_PRO_T5, 45)],
)
async def test_auto_off_level_uses_lamp_minimum(make, lamp_type, expected):
    lamp = FakeLamp()
    lamp.auto = True
    lamp.schedules[2] = [(0, 0, 0)]
    device, _ = await make(lamp, lamp_type=lamp_type)
    device._lamp_brightness = 1
    device._follow_schedule()
    assert device.is_on is False
    assert device.brightness_pct == expected


@pytest.mark.asyncio
async def test_auto_shows_what_the_lamp_reports(make):
    device, lamp = await make()
    lamp.ignore_status_writes = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_auto(True)
    assert error.value.translation_key == "change_not_confirmed"
    assert device.auto is False


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,manual", [(0, 2), (1, 2), (5, 5)])
async def test_manual_control_ends_auto_and_keeps_the_schedule(make, mode, manual):
    lamp = FakeLamp()
    lamp.auto, lamp.mode = True, mode
    device, _ = await make(lamp)
    seen = []
    device.register_callback(lambda: seen.append(device.auto))
    assert await device.async_turn_on(40)
    assert seen[0] is False  # before the lamp confirms it
    assert state(lamp) == (False, 40, manual)
    assert (device.auto, device.schedule_mode) == (False, mode)
    await device.async_set_auto(True)
    assert state(lamp) == (True, 40, mode)


@pytest.mark.asyncio
async def test_auto_off_leaves_built_in_cycle(make):
    lamp = FakeLamp()
    lamp.auto, lamp.mode, lamp.level = True, 1, 55
    device, _ = await make(lamp)
    await device.async_set_auto(False)
    assert state(lamp) == (False, 0, 2)
    assert device.schedule_mode == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [0, 6])
async def test_choice_with_auto_off_is_only_remembered(make, mode):
    device, lamp = await make()
    await device.async_choose_schedule(mode)
    assert lamp.sent(2, 0xF1) == []
    await device.async_request_status_update()
    assert device.schedule_mode == mode
    await device.async_set_auto(True)
    assert state(lamp) == (True, 80, mode)


@pytest.mark.asyncio
async def test_choice_with_auto_on_runs_now(make):
    lamp = FakeLamp()
    lamp.auto = True
    device, _ = await make(lamp)
    await device.async_choose_schedule(1)
    assert state(lamp) == (True, 80, 1)
    assert device.schedule_mode == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("auto", [True, False])
async def test_auto_waits_for_a_choice_in_progress(make, auto):
    lamp = FakeLamp()
    lamp.auto = auto
    device, _ = await make(lamp)
    await device.async_choose_schedule(3)
    await asyncio.gather(device.async_choose_schedule(5), device.async_set_auto(True))
    assert (lamp.auto, lamp.mode) == (True, 5)
    assert device.schedule_mode == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("auto", [False, True])
async def test_auto_uses_schedule_selected_by_queued_command(make, monkeypatch, auto):
    lamp = FakeLamp()
    lamp.auto = auto
    device, _ = await make(lamp)
    entered = asyncio.Event()
    release = asyncio.Event()
    query_status = device._transport._query_status

    async def blocked_query(client):
        if not entered.is_set():
            entered.set()
            await release.wait()
        return await query_status(client)

    monkeypatch.setattr(device._transport, "_query_status", blocked_query)
    select = asyncio.create_task(device.async_choose_schedule(5))
    await entered.wait()
    enable = asyncio.create_task(device.async_set_auto(True))
    await asyncio.sleep(0)
    release.set()
    await asyncio.gather(select, enable)
    assert (lamp.auto, lamp.mode, device.schedule_mode) == (True, 5, 5)


@pytest.mark.asyncio
async def test_failed_schedule_choice_is_not_remembered(make):
    lamp = FakeLamp()
    lamp.auto = True
    device, _ = await make(lamp)
    lamp.ignore_status_writes = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_choose_schedule(5)
    assert error.value.translation_key == "change_not_confirmed"
    assert (lamp.mode, device.schedule_mode) == (2, 2)


@pytest.mark.asyncio
async def test_stored_choice(make):
    device, lamp = await make()
    assert device.schedule_mode == 2  # a guess from manual control
    device.restore_schedule_mode(0)
    assert device.schedule_mode == 0

    lamp = FakeLamp()
    lamp.auto, lamp.mode = True, 4
    device, _ = await make(lamp)
    device.restore_schedule_mode(0)
    assert device.schedule_mode == 4


@pytest.mark.asyncio
async def test_entities(make):
    device, lamp = await make(connect=False)
    switch = switch_module.ArcadiaBLEAutoSwitch(device, "Lamp")
    select = select_module.ArcadiaBLEScheduleSelect(device, "Lamp")
    assert switch.is_on is None and select.current_option is None
    assert select._attr_options[0] == "Light Cycle 1" and len(select._attr_options) == 7
    await device.async_request_status_update()
    assert switch.is_on is False
    await select.async_select_option("Light Cycle 2")
    await switch.async_turn_on()
    assert switch.is_on is True and select.current_option == "Light Cycle 2"
    await switch.async_turn_off()
    assert switch.is_on is False and select.current_option == "Light Cycle 2"


@pytest.mark.asyncio
async def test_only_a_status_reply_completes_a_poll(make):
    device, lamp = await make()
    transport = device._transport
    transport._status_event.clear()
    for frame in (
        bytes([1, 0xF0]) + bytes(14),
        bytes([3, 0xF0, 2, 0]) + bytes(12),
        bytes([6, 0xF1]) + bytes(14),
        bytes([2, 0xF0, 0, 255]) + bytes(12),
    ):
        transport._handle_notification(None, bytearray(frame))
        assert not transport._status_event.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode,auto,polls", [("persistent", True, 1), ("persistent", False, 0), ("temporary", True, 0)]
)
async def test_regular_poll(make, mode, auto, polls):
    lamp = FakeLamp()
    lamp.auto = auto
    device, _ = await make(lamp, connect=False, connection_mode=mode)
    await device._refresh_connected_lamp()
    assert lamp.writes == []  # never connects by itself
    await device._transport.async_apply_status(lambda current: None)
    before = len(lamp.sent(2, 0x0F))
    await device._refresh_connected_lamp()
    assert len(lamp.sent(2, 0x0F)) - before == polls
    await device._transport.async_stop()


# --- Clock -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_clock_sync(make, monkeypatch):
    device, lamp = await make()
    assert lamp.clock == protocol.clock_packet(NOW)[2:10]
    assert len(lamp.sent(1, 0x0F)) == 1
    # Setting the clock is not a user command.
    assert device.last_successful_write_at is None

    lamp.reply([0x01, 0xF0])
    await asyncio.sleep(0.01)
    assert len(lamp.sent(1, 0x0F)) == 2

    await device._refresh_connected_lamp()
    assert len(lamp.sent(1, 0x0F)) == 2
    device._transport._last_clock_sync -= 3600
    await device._refresh_connected_lamp()
    assert len(lamp.sent(1, 0x0F)) == 3


# --- Schedules -----------------------------------------------------------------

NEW = [Point(7, 0, 0), Point(9, 30, 100)]
OLD = [Point(8, 0, 72), Point(20, 0, 0)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "before,after",
    [
        ((True, 60, 0), (True, 60, 0)),
        ((True, 0, 5), (True, 0, 5)),
        ((False, 40, 3), (False, 40, 3)),
        ((False, 0, 3), (False, 0, 3)),
        # Manual control does not use the built-in cycles.
        ((False, 40, 1), (False, 40, 2)),
    ],
)
async def test_write_schedule_restores_state(make, before, after):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = before
    device, _ = await make(lamp)
    seen = []
    device.register_callback(
        lambda: seen.append((device.auto, device.is_on, device.schedule_mode))
    )
    shown = (device.auto, device.is_on, device.schedule_mode)
    assert await device.async_set_schedule(5, NEW) == OLD
    assert lamp.schedules[5] == [tuple(point) for point in NEW]
    assert lamp.schedules[4] == [tuple(point) for point in OLD]
    assert state(lamp) == after
    # The temporary change to the edited mode never reaches the entities.
    assert set(seen) == {shown}


@pytest.mark.asyncio
async def test_full_schedule(make):
    device, lamp = await make()
    points = [Point(i // 2, i % 2 * 30, 45 + i) for i in range(48)]
    await device.async_set_schedule(6, points)
    assert await device.async_get_schedule(6) == points


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lamp_type,previous",
    [
        (const.LAMP_TYPE_LED_BAR, "08:00=72, 20:00=0"),
        (const.LAMP_TYPE_PRO_T5, "08:00=50, 20:00=0"),
    ],
)
async def test_failed_write_still_restores_state(make, lamp_type, previous):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = True, 60, 1
    lamp.ignore_schedule_writes = True
    device, _ = await make(lamp, lamp_type=lamp_type)
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_schedule(5, NEW)
    assert error.value.translation_key == "schedule_mismatch"
    assert error.value.translation_placeholders == {"previous": previous}
    assert state(lamp) == (True, 60, 1)


@pytest.mark.asyncio
async def test_link_lost_after_write(make):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = True, 60, 1
    lamp.drop_link_after_schedule_write = True
    device, _ = await make(lamp)
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_schedule(5, NEW)
    assert error.value.translation_key == "schedule_not_confirmed"
    assert state(lamp) == (True, 60, 1)


@pytest.mark.asyncio
async def test_reload_during_a_write_still_restores_state(make):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = False, 40, 3
    device, _ = await make(lamp)
    write = asyncio.create_task(device.async_set_schedule(5, NEW))
    while not lamp.sent(3, 0xF1):
        await asyncio.sleep(0)
    assert state(lamp) == (True, 33, 5)
    await device._transport.async_stop()
    assert await write == OLD
    assert state(lamp) == (False, 40, 3)
    assert not lamp.is_connected


@pytest.mark.asyncio
@pytest.mark.parametrize("connection", ["persistent", "temporary"])
async def test_reload_and_lost_link_during_a_write_still_restores_state(make, connection):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = False, 40, 3
    lamp.drop_link_after_schedule_write = True
    device, _ = await make(lamp, connection_mode=connection)
    write = asyncio.create_task(device.async_set_schedule(5, NEW))
    while not lamp.sent(3, 0xF1):
        await asyncio.sleep(0)
    assert state(lamp) == (True, 33, 5) and not lamp.is_connected
    # This one waits for the lock, and must not connect again after the stop.
    late = asyncio.create_task(device.async_set_auto(True))
    # Awaited directly, so the stop begins before the restore does.
    await device._transport.async_stop()
    with pytest.raises(errors.ArcadiaError) as error:
        await write
    assert error.value.translation_key == "schedule_not_confirmed"
    with pytest.raises(errors.ArcadiaError) as error:
        await late
    assert error.value.translation_key == "lamp_unreachable"
    assert state(lamp) == (False, 40, 3)
    assert not lamp.is_connected


@pytest.mark.asyncio
@pytest.mark.parametrize("connection_mode", ["persistent", "temporary"])
async def test_reload_and_link_loss_allow_only_restore(make, monkeypatch, connection_mode):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = False, 40, 3
    lamp.drop_link_after_schedule_write = True
    device, _ = await make(lamp, connection_mode=connection_mode)
    sent = asyncio.Event()
    release = asyncio.Event()
    write_packet = lamp.write_gatt_char

    async def pause_after_write(characteristic, packet, response=False):
        await write_packet(characteristic, packet, response=response)
        if packet[:2] == b"\x03\xf1":
            sent.set()
            await release.wait()

    monkeypatch.setattr(lamp, "write_gatt_char", pause_after_write)
    write = asyncio.create_task(device.async_set_schedule(5, NEW))
    await sent.wait()
    stop = asyncio.create_task(device._transport.async_stop())
    while not device._transport._stopping:
        await asyncio.sleep(0)
    new_command = asyncio.create_task(device.async_set_auto(True))
    release.set()
    with pytest.raises(errors.ArcadiaError) as error:
        await write
    assert error.value.translation_key == "schedule_not_confirmed"
    await stop
    with pytest.raises(errors.ArcadiaError) as error:
        await new_command
    assert error.value.translation_key == "lamp_unreachable"
    assert state(lamp) == (False, 40, 3)
    assert not lamp.is_connected
    assert device._transport._idle_task is None


@pytest.mark.asyncio
async def test_state_that_cannot_be_restored_is_reported(make):
    device, lamp = await make()
    lamp.ignore_status_writes = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_schedule(5, NEW)
    assert error.value.translation_key == "restore_failed"
    # Entities show the state the lamp is really in.
    assert (device.auto, device.schedule_mode) == (True, 5)


@pytest.mark.asyncio
@pytest.mark.parametrize("connection", ["persistent", "temporary"])
@pytest.mark.parametrize("status_after_write", [False, True])
async def test_failed_restore_after_disconnect_invalidates_state(
    make, monkeypatch, connection, status_after_write
):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = False, 40, 3
    lamp.drop_link_after_schedule_write = True
    device, _ = await make(lamp, connection_mode=connection)
    assert (device.auto, device.is_on) == (False, True)

    establish = device._transport._establish_connection

    async def fail_after_write(**kwargs):
        if lamp.sent(3, 0xF1):
            raise RuntimeError("lamp out of range")
        return await establish(**kwargs)

    monkeypatch.setattr(device._transport, "_establish_connection", fail_after_write)
    reply = lamp.reply
    if not status_after_write:
        def drop_post_write_status(data):
            if lamp.sent(3, 0xF1) and data[:2] == [2, 0xF0]:
                return
            reply(data)

        monkeypatch.setattr(lamp, "reply", drop_post_write_status)

    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_schedule(5, NEW)
    assert error.value.translation_key == "restore_failed"
    assert (device.auto, device.is_on) == (None, None)
    if connection == "temporary":
        assert device.available

    monkeypatch.setattr(device._transport, "_establish_connection", establish)
    monkeypatch.setattr(lamp, "reply", reply)
    await device.async_request_status_update()
    assert (device.auto, device.schedule_mode) == (True, 5)
    await device._transport.async_stop()


@pytest.mark.asyncio
async def test_failed_restore_without_new_status_invalidates_state(make, monkeypatch):
    device, lamp = await make(connection_mode="temporary")
    query = device._transport._query_status
    reply = lamp.reply

    async def fail_after_write(client):
        if lamp.sent(3, 0xF1):
            raise errors.ArcadiaError("no_status")
        return await query(client)

    def drop_post_write_status(data):
        if lamp.sent(3, 0xF1) and data[:2] == [2, 0xF0]:
            return
        reply(data)

    monkeypatch.setattr(device._transport, "_query_status", fail_after_write)
    monkeypatch.setattr(lamp, "reply", drop_post_write_status)
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_schedule(5, NEW)
    assert error.value.translation_key == "restore_failed"
    assert device.available and (device.auto, device.is_on) == (None, None)
    await device._transport.async_stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("eventually_restored", [False, True])
async def test_restore_checks_manual_level_when_auto_stays_on(make, monkeypatch, eventually_restored):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = True, 60, 5
    device, _ = await make(lamp)
    write = lamp.write_gatt_char
    attempts = 0

    async def ignore_restore(characteristic, packet, response=False):
        nonlocal attempts
        if packet[:2] == b"\x02\xf1":
            attempts += 1
            lamp.ignore_status_writes = not eventually_restored or attempts == 1
        await write(characteristic, packet, response=response)

    monkeypatch.setattr(lamp, "write_gatt_char", ignore_restore)
    if eventually_restored:
        assert await device.async_set_schedule(5, NEW) == OLD
        assert state(lamp) == (True, 60, 5)
        assert attempts > 1
    else:
        with pytest.raises(errors.ArcadiaError) as error:
            await device.async_set_schedule(5, NEW)
        assert error.value.translation_key == "restore_failed"
        assert state(lamp) == (True, 33, 5)


@pytest.mark.asyncio
async def test_incomplete_read_prevents_write(make):
    device, lamp = await make()
    lamp.truncate_replies = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_set_schedule(5, NEW)
    assert error.value.translation_key == "schedule_read_failed"
    assert lamp.sent(3, 0xF1) == [] and lamp.sent(2, 0xF1) == []


@pytest.mark.asyncio
async def test_no_command_runs_during_a_schedule_edit(make):
    device, lamp = await make()
    before = len(lamp.writes)
    results = await asyncio.gather(
        device.async_set_schedule(5, NEW), device.async_turn_on(33)
    )
    assert results == [OLD, True]
    kinds = [packet[:2] for packet in lamp.writes[before:]]
    # The restore comes first, the light command last.
    assert kinds.index(b"\x03\xf1") < kinds.index(b"\x02\xf1") < len(kinds) - 1
    assert kinds[-1] == b"\x02\xf1"
    assert state(lamp) == (False, 33, 2)


@pytest.mark.asyncio
async def test_rejected_password_blocks_new_commands(make):
    device, lamp = await make(FakeLamp("5829"))
    for command in (
        device.async_set_auto(True),
        device.async_choose_schedule(3),
        device.async_get_schedule(3),
        device.async_set_schedule(3, NEW),
    ):
        with pytest.raises(errors.ArcadiaError) as error:
            await command
        assert error.value.translation_key == "password_rejected"
    lamp.reply([0x01, 0xF0])
    await asyncio.sleep(0.01)
    # Only the login and status requests were sent.
    assert {packet[:2] for packet in lamp.writes} == {b"\x05\xf0", b"\x02\x0f"}


@pytest.mark.asyncio
@pytest.mark.parametrize("before", [(True, 60, 3), (False, 40, 3)])
async def test_clear_schedule(make, before):
    lamp = FakeLamp()
    lamp.auto, lamp.level, lamp.mode = before
    device, _ = await make(lamp)
    assert await device.async_clear_schedule(5) == OLD
    assert lamp.schedules == {
        mode: [] if mode == 5 else [tuple(point) for point in OLD] for mode in range(2, 7)
    }
    assert await device.async_get_schedule(5) == []
    assert state(lamp) == before


@pytest.mark.asyncio
async def test_schedule_used_by_auto_is_not_cleared(make):
    device, lamp = await make()
    await device.async_choose_schedule(5)  # Auto is off, so this is for later
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_clear_schedule(5)
    assert error.value.translation_key == "schedule_in_use"
    # The app has started another schedule that Home Assistant does not know of.
    lamp.auto, lamp.mode = True, 4
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_clear_schedule(4)
    assert error.value.translation_key == "schedule_in_use"
    assert lamp.sent(3, 0xF1) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("auto", [False, True])
async def test_clear_waits_for_schedule_choice(make, monkeypatch, auto):
    lamp = FakeLamp()
    lamp.auto = auto
    device, _ = await make(lamp)
    entered, release = asyncio.Event(), asyncio.Event()
    query = device._transport._query_status

    async def blocked_query(client):
        if not entered.is_set():
            entered.set()
            await release.wait()
        return await query(client)

    monkeypatch.setattr(device._transport, "_query_status", blocked_query)
    choice = asyncio.create_task(device.async_choose_schedule(5))
    await entered.wait()
    clear = asyncio.create_task(device.async_clear_schedule(5))
    await asyncio.sleep(0)
    release.set()
    await choice
    with pytest.raises(errors.ArcadiaError) as error:
        await clear
    assert error.value.translation_key == "schedule_in_use"
    assert lamp.schedules[5] == [tuple(point) for point in OLD]
    assert lamp.sent(3, 0xF1) == []


@pytest.mark.asyncio
async def test_lamp_that_refuses_to_clear(make):
    device, lamp = await make()
    lamp.ignore_schedule_writes = True
    with pytest.raises(errors.ArcadiaError) as error:
        await device.async_clear_schedule(5)
    assert error.value.translation_key == "schedule_mismatch"
    assert error.value.translation_placeholders == {"previous": "08:00=50, 20:00=0"}
    assert state(lamp) == (False, 80, 2)


@pytest.mark.asyncio
async def test_only_clear_removes_all_points(make):
    device, lamp = await make()
    with pytest.raises(protocol.ScheduleError):
        await device.async_set_schedule(5, [])
    assert lamp.sent(3, 0xF1) == []


def test_schedule_names():
    assert [protocol.mode_from_name(name) for name in protocol.MODE_NAMES] == list(range(7))
    # The names from the app, also used by earlier versions.
    assert protocol.mode_from_name("Custom Mode 5") == 6
    for bad in ("unavailable", "Custom Mode 6", None):
        with pytest.raises(protocol.ScheduleError):
            protocol.mode_from_name(bad)


# --- Actions -------------------------------------------------------------------


def call(device, **data):
    hass = types.SimpleNamespace(data={const.DOMAIN: {"entry": device}})
    return types.SimpleNamespace(
        hass=hass,
        context=types.SimpleNamespace(user_id=None),
        data={"config_entry_id": "entry", **data},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lamp_type,old_percent,new_level",
    [(const.LAMP_TYPE_LED_BAR, 72, 8), (const.LAMP_TYPE_PRO_T5, 50, 49)],
)
async def test_actions(make, lamp_type, old_percent, new_level):
    device, lamp = await make(lamp_type=lamp_type)
    old = [{"time": "08:00", "percent": old_percent}, {"time": "20:00", "percent": 0}]
    new = [{"time": "07:00", "percent": 8}]
    assert await services.async_get_schedule(call(device, mode="Custom Schedule 2")) == {
        "mode": "Custom Schedule 2",
        "points": old,
    }
    assert await services.async_set_schedule(
        call(device, mode="Custom Schedule 2", points=new)
    ) == {"mode": "Custom Schedule 2", "points": new, "previous_points": old}
    assert lamp.schedules[3] == [(7, 0, new_level)]
    assert await services.async_set_schedule(
        call(device, mode="Custom Schedule 2", points=old)
    ) == {"mode": "Custom Schedule 2", "points": old, "previous_points": new}
    assert lamp.schedules[3] == [(8, 0, 72), (20, 0, 0)]


@pytest.mark.asyncio
async def test_lamp_type_change_updates_schedule_scaling(make):
    device, lamp = await make(lamp_type=const.LAMP_TYPE_PRO_T5)
    request = call(device, mode="Custom Schedule 2")
    assert (await services.async_get_schedule(request))["points"][0]["percent"] == 50
    device.set_lamp_type(const.LAMP_TYPE_LED_BAR)
    assert (await services.async_get_schedule(request))["points"][0]["percent"] == 72
    await services.async_set_schedule(
        call(device, mode="Custom Schedule 2", points=[{"time": "08:00", "percent": 8}])
    )
    assert lamp.schedules[3] == [(8, 0, 8)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "data,key",
    [
        ({"mode": "Light Cycle 1"}, "mode_not_editable"),
        ({"mode": "Custom Schedule 6"}, "mode_unknown"),
        ({"mode": "Custom Schedule 1", "points": []}, "schedule_empty"),
        ({"mode": "Custom Schedule 1", "config_entry_id": "other"}, "lamp_not_loaded"),
    ],
)
async def test_actions_reject_bad_input(make, data, key):
    device, lamp = await make(connect=False)
    with pytest.raises(errors.ServiceValidationError) as error:
        await services.async_set_schedule(call(device, **{"points": [], **data}))
    assert error.value.translation_key == key
    assert lamp.writes == []
