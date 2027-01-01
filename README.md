# Arcadia LumenIZE

[Deutsch](README.de.md) | English

Home Assistant custom component for Arcadia / LumenIZE BLE LED bars.

This integration adds local Bluetooth support for Arcadia / LumenIZE LED bar devices as a Home Assistant `light` entity.

## Features

- Connects to Arcadia / LumenIZE BLE LED bars using Home Assistant Bluetooth
- Adds the device as a `light` entity
- Supports brightness control
- `Auto` switch to let the lamp follow its own schedule
- `Schedule` picker for the seven modes in the LumenIZE app
- Reading, editing, copying and clearing the five custom schedules
- Keeps the lamp clock in step with Home Assistant
- `Password lock` switch and setting the lamp password, like the padlock in the app
- Auto-discovery via Bluetooth when the device is connectable
- Manual setup using the device Bluetooth MAC address

## Requirements

- Home Assistant 2025.7.0 or later
- Bluetooth support enabled
- The `bluetooth` integration installed and running

## Installation

### Installation via HACS

1. Ensure HACS is installed in your Home Assistant instance.
2. Add this repository to HACS as a custom repository if it is not already available.
3. Install the `Arcadia LumenIZE` integration from HACS under `Integrations`.
4. Restart Home Assistant after installation.
5. Add the integration from Settings > Devices & Services > Integrations.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=amykincaid&repository=ha-arcadia-lumenize&category=integration)

### Manual installation

1. Copy the `custom_components/arcadia_lumenize` folder into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.
3. Open Home Assistant and go to Settings > Devices & Services > Integrations.
4. Click `Add Integration` and search for `Arcadia LumenIZE`.
5. Follow the setup flow to add your BLE LED bar.

## Configuration

### Bluetooth Auto-discovery

If Home Assistant discovers your Arcadia / LumenIZE BLE LED bar, it can be added directly from the discovery flow. Discovery matches connectable devices advertising a name starting with `Arcadia` and manufacturer ID `20808`; it does not depend on advertised service UUIDs or a manufacturer data prefix.

### Manual setup

If the device is not discovered automatically, enter the Bluetooth MAC address manually during setup.

### Lamp type

Choose LumenIZE LED Bar or LumenIZE Pro T5 UVB during setup or later under Configure > Settings. For discovered lamps, the type is preselected from the Bluetooth name (`Arcadia1` for the LED Bar, `Arcadia2` for the Pro T5) and can be changed. The type also determines how schedule percentages are converted, so check that it matches your lamp before editing a schedule.

### Lamp password

The four-digit lamp password setting is available during setup and later under Settings > Devices & Services > Arcadia LumenIZE > Configure > Password, where the eye icon shows it. Not all lamps support custom passwords. Leave the default `1234` unchanged unless you have set a custom password for the lamp in the LumenIZE app. The current password must match the lamp's; editing it does not change the password on the lamp. To change that, see [Password lock](#password-lock). If a protected lamp refuses it, the `BLE status` sensor shows `password_rejected` and no commands are sent.

### Connection mode option

During setup, and later in the integration options, choose the BLE connection strategy per device. You can also configure status polling and its interval there. Status polling is useful when the lamp can be changed by another controller or by the official app.

#### Persistent connection

`Persistent (always connected)` keeps a long-lived BLE connection and reconnects automatically if needed.

Advantages:

- Commands can be sent without waiting for a new BLE connection.
- The integration can maintain a continuously available connection and monitor the device more directly.

Disadvantages:

- The connection remains active and can use more Bluetooth resources.
- A weak or unstable Bluetooth link can cause repeated disconnects and reconnect attempts.
- If the lamp's Bluetooth controller gets stuck, the lamp may stop being discoverable over Bluetooth until it is reset.

#### Temporary connection

`Temporary (connect on command)` connects when a command is sent and disconnects again after a short idle period.

Advantages:

- Bluetooth is occupied only while the lamp is being controlled.
- It avoids keeping a potentially unstable long-lived connection open.
- It can be a useful fallback when persistent mode repeatedly loses the connection.

Disadvantages:

- Commands can take slightly longer because a connection must be established first.
- The lamp is not continuously connected, so state updates depend on status polling and the configured polling interval.

### Bluetooth connection stability and recovery

The lamp's Bluetooth controller appears to require a very good and stable Bluetooth connection. With insufficient signal quality or interference, the connection can drop and the lamp may no longer be discoverable over Bluetooth. In that situation, briefly disconnect the lamp from power and reconnect it to reset the Bluetooth controller.

If this happens repeatedly while using `Persistent (always connected)`, switch the device to `Temporary (connect on command)` in the integration options. Also check the Bluetooth adapter's placement, range, and possible sources of interference.

### Link on the device page

The link to visit the device on its device page opens the Arcadia LumenIZE integration page. Select **Configure** there to change the settings, manage the schedules or set the lamp password.

## Auto and schedules

> The Auto, clock and schedule commands come from [bini74/lumenize](https://github.com/bini74/lumenize). Switching Auto on and off, changing between custom schedules, and reading and writing a custom schedule are confirmed on a Pro T5 and a Jungle Dawn LED Bar. Light Cycle 1 and 2 and recovery from failed writes are **only tested with a simulated lamp**. Check the lamp after using these features, especially above an animal.

The lamp stores its schedules itself and keeps following them without Home Assistant. It allows only one Bluetooth connection, so close the LumenIZE app first.

### Auto switch and schedule picker

- **Auto** on lets the lamp follow the chosen schedule. Auto off keeps the level of the running custom schedule. If that level is not known, for example in a Light Cycle, the lamp is turned off. The switch shows what the lamp reports, and is unknown until the first status.
- **Schedule** chooses between `Light Cycle 1`, `Light Cycle 2` and `Custom Schedule 1` to `Custom Schedule 5`, which the app calls Custom Mode 1 to 5. With Auto on, the lamp changes schedule immediately. With Auto off, the choice is only remembered until you turn Auto on.
- Using the light entity turns Auto off, as in the app. Turning Auto on again goes back to the chosen schedule.
- If Auto is turned off while the schedule is at 0%, the lamp stays off.

With Auto on, the lamp does not report its real level, only the last one set by hand. The lamp fades gradually from one schedule step to the next. The light entity therefore shows a level calculated from the schedule and Home Assistant's clock, updated about every 30 seconds. It assumes an even fade, so it can differ slightly from the real output. After the last step of the day, it shows that step's level until the first step of the next day; a fade across midnight has not been checked on a lamp. For Light Cycle 1 and 2 the light is `unknown`, because those schedules cannot be read. The running schedule is read again about every 15 minutes, so changes made in the app show up with a delay.

While Auto is on, the status is refreshed about every 30 seconds in persistent mode. Temporary mode uses its own polling option; without polling, changes made outside Home Assistant are not noticed.

### Editing a schedule

Go to Settings > Devices & Services > Arcadia LumenIZE > Configure > Schedules. All custom schedules are read from the lamp first, which takes a moment, and the list shows how many steps each one holds or that it is empty. Pick one and choose **Edit** to see its steps. Select a step to change it with a time picker and a 0-100% slider, or add and delete steps in any order. **Review** then shows the current schedule and the new steps sorted by time. **Write to lamp** saves them, **Change steps** goes back to the form, and **Cancel** returns to the list of schedules. Nothing changes on the lamp before you select **Write to lamp**.

Each step is a time and a brightness. A schedule has 1 to 48 steps with different times and repeats every day. The lamp has no separate schedules for weekdays. Light Cycle 1 and 2 are built in and cannot be read or edited.

Saving replaces the schedule on the lamp. The integration then reads it back to check it, and puts back the earlier Auto, level and mode, because writing a schedule makes the lamp switch to it. If the lamp was under manual control in a built-in cycle, it is left in `Custom Schedule 1` at the same level.
Restoration checks the saved manual level even when Auto is on. If the lamp does not confirm the restored state, an error is shown; check the lamp. If the current state cannot be determined, Auto and the light show as unknown until the next status update.

### Copying and clearing schedules

Picking a custom schedule under Configure > Schedules also offers:

- **Copy** remembers the schedule and returns to the list. Nothing is sent to the lamp. Each lamp has its own copy, which is kept until Home Assistant restarts.
- **Paste the copied schedule** shows the current and the new steps, and replaces the schedule once you confirm.
- **Clear** removes all steps once you confirm. Home Assistant keeps no backup. The schedule that is running or chosen in the `Schedule` picker cannot be cleared; choose another one first.

**Cancel** returns to the list without changing anything. After Paste and Clear, the list of schedules opens again with the result. Copy and Clear are not offered for an empty schedule. Pasting and clearing are confirmed on a Pro T5 and a Jungle Dawn LED Bar.

### Actions

`arcadia_lumenize.get_schedule` returns the steps of a custom schedule as `points`. `arcadia_lumenize.set_schedule` replaces them and returns the previous steps as a backup. Only administrators can use `set_schedule` directly; automations can always use it:

```yaml
action: arcadia_lumenize.set_schedule
data:
  config_entry_id: YOUR_ENTRY_ID
  mode: Custom Schedule 1
  points:
    - time: "08:00"
      percent: 50
    - time: "20:00"
      percent: 0
response_variable: result
```

Keep the quotes around the times. Choosing the lamp in the visual editor fills in the entry ID. `mode` also accepts the names from the app, such as `Custom Mode 1`. `result.previous_points` can be sent back as `points` to undo the change. A step whose level does not match any percentage in the app is returned with a raw `level` instead of `percent`, so that a backup stays exact.

### Percentages in schedules and on the light

Schedule percentages use the scale for the selected lamp type in the LumenIZE 1.1.4 app. For the LED Bar, percentages are sent unchanged, like the light entity. For the Pro T5, 0% is off and 1-100% is sent as 45-100. The light entity still sends its percentage unchanged for both models:

| Shown | LED Bar schedule sends | Pro T5 schedule sends | Light entity sends |
| --- | --- | --- | --- |
| 1% | 1 | 45 | 1 |
| 8% | 8 | 49 | 8 |
| 50% | 50 | 72 | 50 |
| 100% | 100 | 100 | 100 |

For a Pro T5, when Auto reaches a point set to 50%, the light entity therefore shows about 72%. Its manual scale is unchanged so existing automations do not change the UVB output. Some neighbouring Pro T5 percentages give the same level, so a schedule can read back as 1% different. The configured type changes how existing points are interpreted, but does not rewrite a stored schedule.

### Lamp clock

The lamp clock is set to Home Assistant's local time after each login, when the lamp asks for it, and every hour while connected.

## Password lock

> The lock command comes from [bini74/lumenize](https://github.com/bini74/lumenize). The command for setting a password comes from the LumenIZE Android app 1.1.4. Locking, unlocking and setting a password are confirmed on a Pro T5 and a Jungle Dawn LED Bar.

- The **Password lock** switch does the same as a quick tap on the padlock in the app. On means the lamp asks for its password. The password itself does not change.
- **New password** under **Configure > Password** does the same as holding the padlock: it sets a new four-digit password on the lamp. If the lock is off, it is turned on first and stays on, because the lamp only changes its password while locked. Home Assistant saves the password once the lamp has accepted it.

The lock only affects other phones and apps. Home Assistant logs in with the saved password, so everyone who can use the lamp there can still control it. The switch shows what the lamp reported at the last login. It is unknown for lamps that do not answer a login, and a change made in the app shows up after the next connection.

After each command, Home Assistant disconnects and logs in again to check the result, so it takes a few seconds or longer. The lamp will not be locked unless it confirms the saved password, because otherwise that could shut Home Assistant out. If a new password cannot be confirmed, the lamp may hold either the old or the new one, and Home Assistant keeps the old one. If it can no longer log in, enter the new password as the current one under **Configure > Password**.

## Supported Devices

- Arcadia LumenIZE Jungle Dawn LED Bar
- Arcadia LumenIZE Pro T5

## Notes

- The integration is implemented as a custom component and is not part of the official Home Assistant core.
- The device must be within Bluetooth range and connectable to Home Assistant.

## Development

The integration is implemented as a Home Assistant custom component in `custom_components/arcadia_lumenize`.

### Component structure

- `manifest.json` defines the integration metadata, Bluetooth discovery matchers, dependency, and version.
- `__init__.py` creates and unloads config entries, applies connection and polling options, and forwards setup to the platforms.
- `config_flow.py` implements Bluetooth discovery, manual setup, and the integration options flow.
- `const.py` contains shared constants and normalization for connection and status-polling options.
- `protocol.py` encodes commands and parses the BLE status packets used by the device.
- `transport.py` manages BLE connections, notifications, retries, reconnects, temporary idle disconnects, and transport health.
- `errors.py` contains the translated errors.
- `device.py` contains the device model, command semantics, state, diagnostics, and status polling.
- `light.py` exposes the controllable Home Assistant `light` entity.
- `switch.py` exposes the `Auto` and `Password lock` switches.
- `select.py` exposes the schedule picker.
- `services.py` and `services.yaml` provide the schedule actions.
- `sensor.py` exposes diagnostic sensors such as status, timestamps, RSSI, and the last error.
- `binary_sensor.py` exposes diagnostic connection and advertising state.
- `strings.json` and `translations/` contain the config-flow and entity translations.
- `brand/` contains the integration branding assets.

### Tests

The `tests/` directory contains focused tests for setup and unloading, device behavior, the BLE protocol and transport, the light platform, and translations. Run the complete test suite from the repository root with:

```text
python -m pytest -q
```

When changing a specific area, run its test module first, for example:

```text
python -m pytest tests/test_transport.py -q
```

The tests provide lightweight Home Assistant and Bluetooth test doubles, so a full Home Assistant installation is not required for the unit-test suite. `tests/fake_lamp.py` is a simulated lamp for Auto, modes, clock and schedules.

`ha_tests/test_real.py` runs the integration in real Home Assistant with the same simulated lamp. Use a separate Linux environment for it, because its test plugin clashes with the test doubles:

1. Copy the contents of `ha_tests`, `tests/fake_lamp.py` and `custom_components` into an empty folder, and add an empty `custom_components/__init__.py`.
2. Install `pytest-homeassistant-custom-component`, `aiousbwatcher` and the `requirements` listed in the manifests of Home Assistant's own `bluetooth` and `usb` integrations.
3. Run `python -m pytest -q` in that folder.

## License

Use this repository under the license specified by the project owner.
