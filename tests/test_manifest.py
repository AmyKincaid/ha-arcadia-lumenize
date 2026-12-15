import json
from pathlib import Path


def test_bluetooth_discovery_does_not_require_service_or_manufacturer_data_prefix() -> None:
    manifest_path = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "arcadia_lumenize"
        / "manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    assert {
        "local_name": "Arcadia*",
        "manufacturer_id": 20808,
        "connectable": True,
    } in manifest["bluetooth"]
