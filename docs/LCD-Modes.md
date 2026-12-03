# LCD modes

**Auto** is the default. At rest the original LCD shows temperature and humidity. From accepted request BEGIN through input transfer, inference, answer delivery, and host confirmation, it shows `999 / 99`. After success, cancellation, timeout, or disconnect it returns to sensor readings.

| Panel selection | MCU behavior |
| --- | --- |
| Auto · thermometer / AI | Ordinary readings at rest; nines throughout an active AI request |
| Always thermometer | Auto off; ordinary readings remain visible during inference |
| Always nines | Auto off; fixed nines marker |

These are the only selectable display modes. The old Keep preference is not in the UI. The LCD's Bluetooth glyph is controlled independently. The display is a fixed-segment panel and cannot show arbitrary English answers; generated text appears on the host.

## Native automatic marker

The MCU transport owns a retained Auto flag and exposes setting/query opcode `0x07`; see the [BLE protocol](BLE-Protocol.md). The patched upstream `lcd()` reads the MCU job state. Phases 1 through 9 display nines, including partial input reception and waiting for delivery confirmation. The host validates RESULT offsets and DONE length, then sends delivery confirmation `0x08`; only then does the MCU return to idle and restore the usual readings.

Cancel, timeout, disconnect, and OTA also clear the active job and refresh the LCD. The normal sensor pipeline continues. Changing the visible digits does not demonstrate improved battery life, speed, or free memory.

## Fixed external marker

The upstream external-display command `0x22` remains available for Always nines:

| Packed little-endian field | Value |
| --- | --- |
| `int16 big_number`, tenths | 9990 |
| `int16 small_number` | 99 |
| `uint16 vtime_sec` | 65535 |
| flag byte | 0 |

Full command: `22 06 27 63 00 ff ff 00`. A zero validity value restores ordinary values. Query `0x22` reads settings; `0x60` reads the rendered LCD buffer. Auto mode lets the native LCD driver generate the same digit pattern based on inference state instead of a long-lived external value.

## Verification and limits

The current expanded firmware passed 25 local panel hardware scenarios, including all three display modes and real inference, plus 44 protocol/boundary/reconnect checks and 193 raw-token device requests. The deeper nine-step controller-buffer lifecycle check was run on the immediately preceding firmware image, before the model-capacity update; the same screen-state path remains in the current source, but that exact nine-step check has not been repeated on the expanded image. Controller-buffer evidence does not prove camera readability. A clear physical video remains to be recorded.

Relevant evidence: [panel hardware modes and real requests](../artifacts/panel-hardware-expanded.json) · [expanded device protocol audit](../artifacts/device-validation-expanded.json) · [compositional device inference audit](../artifacts/device-audit-compositional.json).

## Upstream sources

- [External display fields](https://github.com/pvvx/ATC_MiThermometer/blob/b02b5137c14461daa7db1615e4fd9739b7a20ddd/src/app.h)
- [Commands and validity](https://github.com/pvvx/ATC_MiThermometer/blob/b02b5137c14461daa7db1615e4fd9739b7a20ddd/src/cmd_parser.c)
- [LCD selection](https://github.com/pvvx/ATC_MiThermometer/blob/b02b5137c14461daa7db1615e4fd9739b7a20ddd/src/lcd.c)
- [B1.4 numeric segments](https://github.com/pvvx/ATC_MiThermometer/blob/b02b5137c14461daa7db1615e4fd9739b7a20ddd/src/lcd_lywsd03mmc.c)
- [Local firmware preparation](../firmware/prepare.py)
