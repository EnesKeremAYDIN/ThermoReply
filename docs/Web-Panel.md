# Local web panel

ThermoReply Device Studio is a browser interface for the already flashed
thermometer. Python owns the BLE link; the browser uses a loopback HTTP API.
All neural inference still runs on the original MCU. Neither the panel nor
its server uses the Windows model DLL to generate a reply.

## Run on Windows

From the repository folder:

```powershell
python -m venv .venv-ble
.\.venv-ble\Scripts\python.exe -m pip install -r requirements-ble.txt
.\Start-Panel.ps1
```

Or start directly, without the launcher:

```powershell
.\.venv-ble\Scripts\python.exe web_server.py
```

Open **http://127.0.0.1:8765** on that Windows PC. Enter the public Bluetooth
MAC of your flashed device and click **Connect device**. A scan is available,
but Windows can hide advertisements even when a known-address connection
works. The Windows known-address option is enabled by default.

Use the theme control at the top-right of the sidebar to switch between light
and dark appearance. The choice is stored in this browser only; it does not
change device settings or get shared with the local BLE service.

Optional command-line arguments:

```powershell
python web_server.py --address "AA:BB:CC:DD:EE:FF" --connect --open-browser
python web_server.py --port 8766
```

The launcher also accepts `-Address`, `-Port` and `-NoBrowser`. If this panel
already runs on that port, the launcher reuses it rather than starting a
second BLE owner. The launcher checks the repository `.venv-ble`, then the
workspace's `ThermoReply-Private/environment/.device-venv` when present, then
`python` on PATH.

When the full local workspace is present, the launcher stores saved devices and
panel settings in `ThermoReply-Private/devices/panel-state`. In a
standalone clone, it falls back to the repository's gitignored `.private`
folder. Direct `web_server.py` runs use that same `.private` default; pass
`--settings-file PATH` to choose another local-only settings file.

The server binds only `127.0.0.1`. A phone cannot access the PC's panel by
opening its own `127.0.0.1`. Responsive viewport support is not a remote-access
or Android Web Bluetooth implementation. No firewall, LAN exposure or cloud
deployment is configured.

## Review a Python snippet

1. Connect and check the model, hardware, firmware and connection badge.
2. Load **Zero division**, **Empty list**, **Loop bounds** or **Safe counterpart**,
   or type one to three lines of Python.
3. Click **Send to device** or press Ctrl/Command + Enter. Shift-free Enter
   inserts a newline; Tab inserts four spaces in the editor.
4. Read the English device response and measured MCU/transport times.
5. **Cancel request** clears an active model request. **Disconnect** also
   cancels active inference before closing the panel's BLE session.

The model has five trained replies and three error families. It is not a
general conversational assistant, a Python interpreter or a comprehensive
code analyzer. It can answer incorrectly. In particular, `looks fine` does
not establish that a program is correct. Input is limited to 1,024 characters,
three lines and 192 supported compact tokens; output is at most 40 character IDs.
The backend validates the limits independently of the form.

The chat shows raw device answers. The test-only Windows reference and AST
scope checks are not used to answer panel requests. Character counts should
not be compared directly with large-model subword token/s.

## Desktop layout and automatic readings

The desktop fills the viewport with no outer margins or page scrolling. The
left pane holds device controls, telemetry and activity; the right pane contains
only the conversation, examples and composer. Long content scrolls inside its
own pane. Controls, focus states and scrollbars share the light theme. Small
mobile screens can scroll vertically; this does not provide remote BLE access.

The server reads uncached sensors/battery every **60 seconds** and identity/model
metadata every **300 seconds**, independently of browser visibility. A busy BLE
operation defers the read until the link is available. Failed reads retain the
last successful timestamp and retry with a minimum ten-second interval. Data
older than five minutes is explicitly **Stale**; disconnected data is not fresh.
This is a freshness target, not a guarantee that an unreachable device can be
read. The badge, countdown, relative age and exact timestamp distinguish those
states. Refresh also performs a full manual read.

## Connection, display and telemetry

- **Refresh** reads uncached live identity, sensor, battery and model values.
  It does not retrain or run the neural model. Values carry a last-read time.
- **Auto · thermometer / AI** is the default; the complete request lifecycle
  requires native screen-state handling and delivery confirmation on the device.
  The MCU shows temperature/humidity at rest and `999` / `99` from accepted
  BEGIN, throughout input assembly, computation and result delivery. Host
  delivery confirmation, cancellation, timeout or disconnect restores
  ordinary readings. No host screen-write pair is needed for each request.
- **Always thermometer** disables the automatic marker and clears external
  display validity. **Always nines** disables auto and sets a fixed marker.
  Unit/percent glyphs are hidden in nines mode; the BLE glyph remains independent.
- These are the only three selectable display modes. Legacy Keep preferences
  migrate to Auto. Internal read-only settings queries remain available to the
  service without exposing a Keep option.
- MCU display configuration is volatile, retained during ordinary sleep and
  app disconnect. A battery reset defaults native auto to enabled. The panel
  reapplies its saved selection on connection. Old panel preferences migrate
  once to Auto; subsequent user choices are preserved.
- The on-screen thermometer is a preview based on device reads. It is not a
  camera feed or proof of physical LCD pixels. See [LCD modes](LCD-Modes.md).
- **Export** downloads the current device details, responses and events as
  local JSON. **Clear** removes the in-memory chat. Histories are limited to
  50 responses and 80 activity entries and are not saved automatically.

The reported battery percentage comes from the device. It is not an
independent remaining-capacity measurement, especially under BLE/model load.
No battery-life improvement is claimed from replacing the LCD values.

## Details, evaluation and diagnostics

The sidebar separates the readable device summary from expandable model,
memory, connection and session details. Footer links use icon-only GitHub and
Hugging Face marks with accessible names; functional interface icons are local
Material SVGs and inherit the active theme. Available data is labeled by origin:
GATT device reads, host timing, computed rates or matching build/test metadata.
No project release numbers are shown in the interface. The Bluetooth preview
uses a local upright SVG icon. Diagnostic exports carry content-derived model
identity, not a human-assigned project release label.

Each completed chat response includes input/output token counts, measured
prefill/decode/first-token times, packet/byte counters, delivery confirmation,
stop reason and an expandable raw token/stage trace. Output token IDs represent
characters, not large-model subwords. Decode rate uses MCU decode microseconds;
first received output is a host measurement and is not the same as first-token
computation because current firmware buffers the answer before transfer.

The session view includes accepted request outcomes and latency statistics.
A bounded telemetry history shows actual sensor reads; no estimated points
are inserted. Evaluation displays the selected model's recorded held-out
results, not correctness badges for arbitrary live user inputs. No invented CPU utilization, confidence, battery-life estimate,
free-memory percentage or live RSSI is displayed. See [measurement definitions](Telemetry.md).

## Local service structure

| File | Role |
| --- | --- |
| `web_server.py` | Explicit static routes, JSON API, loopback/Host/origin/session checks |
| `panel_service.py` | Single BLE event loop owner, operation lock, cancellation, history and connection state |
| `device_control.py` | Uncached telemetry and pvvx external-display protocol |
| `ble_client.py` | Existing model protocol, model-tag validation and raw device inference |
| `web/index.html`, `web/style.css`, `web/app.js` | Accessible form controls, responsive layout and client state |
| `Start-Panel.ps1` | Windows launch helper |
| `test_web_panel.py` | Service/concurrency and HTTP-boundary regression tests |
| `panel_hardware_test.py` | Real panel API lifecycle test on an explicitly addressed thermometer |

Only one device operation owns the GATT link at a time. Another operation
receives HTTP 409 instead of interleaving packets. Cancellation has an
explicit path around that lock. A monitor checks the actual BLE connection;
last-read details remain visibly stale after disconnect. Request timeouts are
bounded. The browser renews its local session token after a server restart.

The server exposes no arbitrary files, firmware upload, shell execution,
Mi keys or camera endpoint. Private connection preferences are stored under
`.private/panel-settings.json`, excluded from Git. Camera inspection was a
separate local diagnostic, not a web feature. Static resources and fonts are
local; the panel needs no CDN or account.

The standard-library HTTP server is for this local tool. It is not designed
as a public production hosting service. Host/origin checks, a per-server
mutation token, content-type/body limits and a content security policy protect
the local API; no network-security settings are changed.
[Python HTTP server documentation](https://docs.python.org/3.11/library/http.server.html) ·
[Async tasks/cancellation](https://docs.python.org/3.11/library/asyncio-task.html) ·
[Bleak client](https://bleak.readthedocs.io/en/latest/api/client.html).

## Current device and model verification

The connected B1.4 reports the same model identity as the local INT8 runtime.
The GRU has 80 hidden values and 39,567 parameters; fixed model data is
41,404 B, activation tables 514 B and recurrent workspace 352 B. The complete
48 MHz OTA image is 126,500 B; linked static SRAM is 31,845 B, including
30,464 B retention/cache. These build measurements are not live free RAM and
do not resolve the physical SRAM documentation discrepancy. See the [model
card](Model-Card.md) and [build manifest](../artifacts/firmware/thermoreply_48mhz.manifest.json).

The model scored 166/173 on the physical compositional audit. Device/Windows
INT8 output IDs matched on 193/193 requests. MCU compute median/p95 was
3.12/3.48 seconds. [Expanded protocol and stress checks](../artifacts/device-validation-expanded.json)
passed 44/44, including input limits, invalid tokens, fuzz, cancellation,
timeout, and reconnect. The [panel hardware suite](../artifacts/panel-hardware-expanded.json)
also passed 25/25 scenarios on the expanded model image, including thermometer,
nines and Auto modes plus real inference. The [device audit](../artifacts/device-audit-compositional.json)
records raw answers and per-request timings. The previous deeper nine-step LCD
buffer lifecycle check predates this larger model image and has not been
repeated after the model update.

## Verification and troubleshooting

```powershell
python -m unittest discover -p "test_*.py" -v
python panel_hardware_test.py --address "AA:BB:CC:DD:EE:FF" --output panel-results.json
```

The `panel_hardware_test.py` suite deliberately changes screen mode, disconnects/reconnects,
cancels requests and clears the test chat. It requires the running local
server and ThermoReply firmware. Do not run other BLE tools against the same
device simultaneously. Save fresh hardware-panel results separately after
running the suite. The suite leaves its target connected in Auto mode. The
final state should be connected and showing ordinary readings.
[Export verification](../artifacts/web-panel-export-check.json) ·
[Launcher verification](../artifacts/web-panel-launcher-check.json).

![ThermoReply panel with Auto enabled and real MCU replies](assets/web-panel.jpg)

| Symptom | Action |
| --- | --- |
| Scan finds nothing | Enter the verified public MAC and keep the Windows known-address option enabled. |
| Model service/tag mismatch | Confirm the exact device and firmware; this panel cannot flash stock firmware. |
| Another operation is busy | Wait or cancel an active model request. |
| Connection lost | Bring the powered device nearby, close another BLE client if one is active, then reconnect. |
| Server offline | Restart the local Python server; the page polls for recovery. |
| Source rejected | Check the line/token limits, unsupported characters, quotes and brackets. |
| Restoring stock firmware | Disconnect in the panel, stop its server, then use the documented recovery tools. |

Closing the browser does not stop the local server or automatically disconnect
the device. Use **Disconnect** before leaving if you want to release the link;
the sensor/LCD continue independently. Ctrl+C stops a foreground server.
