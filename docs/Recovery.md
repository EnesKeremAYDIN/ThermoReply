# Firmware installation and recovery

Tested hardware: Xiaomi LYWSD03MMC B1.4. The current source build targets this revision. Hardware behavior on other board revisions is not established. The expanded model image was installed over BLE OTA and verified with fresh device INFO and real inference.

## Current device image

Device A identifies as LYWSD03MMC B1.4 and reports the application name `ThermoReply`. It is running the expanded 80-hidden-unit model at 48 MHz. The OTA image is 126,500 bytes. SHA-256:

```text
003fd03a1c4bbbb62790d76f5b304b6b296d468c078cd83dda6ce2da99d75cf0
```

The image is [`thermoreply_48mhz.bin`](../artifacts/firmware/thermoreply_48mhz.bin); build facts are in the [manifest](../artifacts/firmware/thermoreply_48mhz.manifest.json). The current model tag is derived from the model-header digest and is checked by the BLE client; it is a content identity, not a product release label.

A previous full custom → stock → custom round trip and battery-removal boot test succeeded on this physical device. That exact lifecycle has not yet been repeated after installing the expanded model. The currently archived OEM application image is available as a recovery path, but it is not a complete dump of this individual thermometer.

## What the stock recovery image contains

The upstream community archive provides `Original_OTA_Xiaomi_LYWSD03MMC_v1.0.0_0130.bin`, documented for LYWSD03MMC board revisions B1.4 through B2.0. The pinned image used in the earlier recovery test is 92,868 bytes with SHA-256:

```text
d8ca0eb3d660a76d02e33fefa5d8b5186e1f2ccaa91ffb3584486822d18e4340
```

[Pinned OEM application image](https://github.com/pvvx/ATC_MiThermometer/blob/b02b5137c14461daa7db1615e4fd9739b7a20ddd/bin/Original/Original_OTA_Xiaomi_LYWSD03MMC_v1.0.0_0130.bin) · [Upstream compatibility list](https://github.com/pvvx/ATC_MiThermometer/blob/b02b5137c14461daa7db1615e4fd9739b7a20ddd/bin/Original/README.md).

This is an application OTA image from the upstream archive, not a full flash dump. It does not back up personal pairing keys, calibration data, or measurement history. A full-stock-flash dump over BLE is not provided. Returning to Xiaomi firmware may require re-pairing in Xiaomi Home. Keep `.private/` and key backups out of repositories and screenshots.

## Host setup and image checks

```powershell
python -m venv .venv-ble
.\.venv-ble\Scripts\python.exe -m pip install -r requirements-flash.txt
```

Specify the exact device MAC. `--known-address` is a Windows fallback for a public MAC already discovered by Windows; it skips fresh advertisement discovery but reads GATT services and values uncached. OTA tools check Telink image marker, declared size and CRC32 before transmission. An image must fit the standard 128 KiB OTA limit and match the exact hardware. CRC does not prove that firmware is hardware-compatible.

## Install custom firmware from stock

Use the [upstream browser flasher](https://pvvx.github.io/ATC_MiThermometer/TelinkMiFlasher.html) or the native Python implementation in this repository. A native installation example:

```powershell
python tools/mijia_session.py --address "YOUR_MAC" --register --known-address `
  --label first-install --flash artifacts/firmware/thermoreply_48mhz.bin
```

Registration changes Xiaomi binding and saves credentials. If this device has already been registered and its private state directory is present, omit `--register`. Store private state under `.private/` and do not publish it.

A completed byte transfer is not proof that the new firmware booted. Reconnect, read INFO and standard Device Information, check the model tag, then run a real inference request and confirm delivery.

## Update or restore the thermometer

For a device already running custom firmware, first save accessible device configuration and Xiaomi records:

```powershell
python tools/pvvx_session.py --address "YOUR_MAC" --known-address `
  --label custom-diagnostics --backup
```

To return to stock firmware:

```powershell
python tools/pvvx_session.py --address "YOUR_MAC" --known-address `
  --label return-to-stock --flash "C:\recovery\Original_OTA_Xiaomi_LYWSD03MMC_v1.0.0_0130.bin"
```

After reboot, verify the device name, hardware revision, OEM firmware identity, live sensor readings, and physical LCD. Re-pair Xiaomi Home if needed. To reinstall ThermoReply from stock, use the Xiaomi registration/session tool above; the pvvx-only custom update tool does not perform first-stock activation.

The transaction saves the image hash and upload progress. A private device record is not a full flash backup. Keep a stable battery installed during OTA; an interrupted upload does not guarantee automatic rollback.

## Normal device behavior

- Auto display is the default: temperature and humidity at rest, `999 / 99` while an accepted AI request is being processed through confirmed delivery.
- The LCD returns to sensor readings after a completed, cancelled, timed-out, or disconnected request.
- AI inference begins only after an explicit BLE request. It does not require the PC panel to sit idle or run cloud services.
- The generated English response appears on the host. The segmented LCD cannot render arbitrary text.
- OTA takes priority over inference. New requests are rejected while updating.
- Each BLE client cancels unfinished work when it disconnects. Do not run the web panel and direct BLE client at the same time.

## Interrupted update and physical recovery

If transfer fails, reconnect and determine which firmware is running before retrying. Do not assume that every failure triggers rollback. The custom image uses the upstream OTA mechanism and does not add an independent rescue bank.

If BLE and OTA are unavailable, a compatible Telink SWS/one-wire programmer and physical PCB access may be needed. A generic ARM SWD probe is not the same interface. Confirm adapter voltage and the exact B1.4 pin mapping before connecting anything. This recovery step requires hands-on device work.

## Sources and tools

[Native Xiaomi session tool](../tools/mijia_session.py) · [Custom-firmware tool](../tools/pvvx_session.py) · [Upstream OTA guide](https://github.com/pvvx/ATC_MiThermometer#flashing-or-updating-the-firmware-ota) · [Upstream board/programming notes](https://github.com/pvvx/ATC_MiThermometer#technical-specifications) · [Third-party notices](Third-Party.md).
