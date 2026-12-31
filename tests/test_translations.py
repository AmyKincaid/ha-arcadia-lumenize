import json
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
    "section,step", [("config", "user"), ("config", "bluetooth_confirm"), ("options", "init")]
)
def test_password_help_is_present_in_each_form(translation, section, step) -> None:
    data = json.loads((INTEGRATION_PATH / translation).read_text(encoding="utf-8"))
    form = data[section]["step"][step]

    assert form["data"]["password"]
    assert "1234" in form["data_description"]["password"]
