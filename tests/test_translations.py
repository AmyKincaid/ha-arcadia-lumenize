import json
import re
from pathlib import Path

import pytest


INTEGRATION_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "arcadia_lumenize"


def test_entity_translations_exist() -> None:
    strings_path = INTEGRATION_PATH / "strings.json"
    data = json.loads(strings_path.read_text(encoding="utf-8"))

    sensor_names = {
        "ble_status",
        "ble_last_seen",
        "ble_last_connected",
        "ble_last_write",
        "ble_last_disconnect",
        "ble_last_error",
        "ble_rssi",
    }
    binary_sensor_names = {"ble_connected", "ble_advertising"}

    assert sensor_names.issubset(data["entity"]["sensor"].keys())
    assert binary_sensor_names.issubset(data["entity"]["binary_sensor"].keys())


@pytest.mark.parametrize("translation", ["strings.json", "translations/en.json", "translations/de.json"])
@pytest.mark.parametrize(
    "section,step", [("config", "user"), ("config", "bluetooth_confirm"), ("options", "set_password")]
)
def test_password_help_is_present_in_each_form(translation, section, step) -> None:
    data = json.loads((INTEGRATION_PATH / translation).read_text(encoding="utf-8"))
    form = data[section]["step"][step]

    assert form["data"]["password"]
    assert "1234" in form["data_description"]["password"]


def _flatten(data, prefix=""):
    if not isinstance(data, dict):
        return {prefix: set(re.findall(r"{(\w+)}", data))}
    result = {}
    for key, value in data.items():
        result.update(_flatten(value, f"{prefix}.{key}"))
    return result


def _load(name):
    return json.loads((INTEGRATION_PATH / name).read_text(encoding="utf-8"))


def test_translations_match_strings() -> None:
    strings = _load("strings.json")
    assert _load("translations/en.json") == strings
    assert _flatten(_load("translations/de.json")) == _flatten(strings)


@pytest.mark.parametrize("translation", ["strings.json", "translations/de.json"])
def test_menu_titles_have_no_placeholders(translation) -> None:
    # Home Assistant fills them in for the description of a menu, not for its title.
    steps = _load(translation)["options"]["step"]
    menus = {name for name, step in steps.items() if "menu_options" in step}
    assert menus == {
        "init", "schedule_action", "paste_schedule", "clear_schedule", "review_schedule",
    }
    assert not any("{" in steps[name]["title"] for name in menus)


def test_every_error_has_a_message() -> None:
    strings = _load("strings.json")
    source = "".join(path.read_text(encoding="utf-8") for path in INTEGRATION_PATH.glob("*.py"))
    keys = set(re.findall(r"(?:ArcadiaError|ScheduleError)\(\s*\"(\w+)\"", source))
    assert len(keys) > 10
    assert keys == set(strings["exceptions"])
    # The form offers only custom modes and never changes Auto by itself.
    assert keys - set(strings["options"]["error"]) == {
        "mode_unknown", "mode_not_editable", "change_not_confirmed",
    }
