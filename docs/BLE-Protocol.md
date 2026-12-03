# ThermoReply BLE protocol

The host tokenizes supported Python-like source with `prompt_ids()` and sends 16-bit input IDs. The thermometer stores the trained weights and performs all GRU inference. It returns generated character IDs; the host decodes those IDs into English. The protocol never executes Python source.

Service UUID: `c7b1d100-3e04-4c5c-9d40-8048f62c26b0`.

Bidirectional characteristic UUID: `c7b1d101-3e04-4c5c-9d40-8048f62c26b0`. It supports read, write-with-response, and notify. Subscribe before issuing requests. Multibyte input token IDs and timing values are little endian. Request IDs are one byte and normally cycle through 1..255. The standard MTU is 23 bytes; this implementation limits each application value to 20 bytes.

## Request packets

| Opcode | Name | Bytes after opcode |
| --- | --- | --- |
| `01` | INFO | request ID |
| `02` | BEGIN | request ID, total input length (1..192 token IDs) |
| `03` | DATA | request ID, zero-based input offset, up to 8 little-endian 16-bit token IDs |
| `04` | RUN | request ID |
| `05` | CANCEL | request ID |
| `06` | STATUS | request ID |
| `07` | AUTO_SCREEN | request ID; optional enable byte `0` or `1` |
| `08` | CONFIRM_DELIVERY | original inference request ID |

AUTO_SCREEN with two total bytes reads the retained setting. Three bytes set it while idle; otherwise ERROR 2 is returned. The flag defaults to enabled. Reading the setting does not change the display. In Auto mode the display shows ordinary sensor readings while idle and nines while a request is active.

BEGIN declares the complete token count before DATA. DATA offsets must be sequential and each token ID is 16 bits, little endian. IDs below 5 are reserved and IDs 360 or above are invalid for the current model. RUN is accepted only after all input tokens have arrived. Only one request can be active. Wait for the acknowledgement after each BEGIN and DATA packet. The host sends RUN as an ATT Write Command (without ATT response) and waits for the protocol-level `84` notification ACK.

## Notifications and response data

Most control acknowledgements are four bytes: `opcode, request ID, value, phase`.

| Opcode | Reply | Meaning |
| --- | --- | --- |
| `81` | INFO, 20 bytes | Device/model runtime facts |
| `82` | BEGIN acknowledgement | accepted input length |
| `83` | DATA acknowledgement | accumulated input length |
| `84` | RUN acknowledgement | accepted for inference |
| `85` | CANCEL acknowledgement | request cleared |
| `86` | STATUS | current phase |
| `87` | AUTO_SCREEN acknowledgement | enabled flag; fourth byte is phase |
| `88` | CONFIRM_DELIVERY acknowledgement | request is idle again |
| `90` | RESULT | output offset, count, then up to 16 generated character IDs |
| `91` | DONE, 20 bytes | output length, timings, step count, and stack canary |
| `92` | TIMINGS, 16 bytes | prefill, decode, and first-token microseconds |
| `93` | STAGE | device processing stage |
| `e0` | ERROR | error code |

INFO fields:

| Bytes | Meaning |
| --- | --- |
| 0..3 | `81`, request ID, protocol compatibility code, current phase |
| 4..7 | maximum input IDs, maximum output IDs, hidden values, embedding size |
| 8..15 | first eight bytes of SHA-256 of `artifacts/model_int8.h` (model identity) |
| 16 | MCU clock in MHz |
| 17 | capability bits: Auto screen, delivery confirmation, timing notifications |
| 18..19 | recurrent workspace size in bytes |

The current capability byte is `0x07`. The model identity is content-derived, not a human-assigned model release number.

DONE fields:

| Bytes | Meaning |
| --- | --- |
| 0..3 | `91`, request ID, generated length, output-capped flag |
| 4..7 | accumulated MCU model-compute microseconds |
| 8..11 | device wall time from RUN to finished inference, microseconds |
| 12..13 | recurrent step count |
| 14..15 | untouched stack-canary bytes |
| 16..17 | painted canary bytes |
| 18..19 | canary start offset in the firmware's SRAM map |

The canary is an observed inference-time stack estimate. It does not measure every boot/interrupt path or total free RAM. The probe leaves 1,024 bytes below its current frame unpainted. Canaries and model compute are reported separately from host BLE timings.

## Delivery, timing, and display lifecycle

After the host validates RESULT offsets and DONE length, it sends `[08, original_request_id]` and waits for `[88, id, 0, 0]`. The MCU then returns to idle and restores ordinary readings. Without confirmation, the request remains active until cancellation, disconnection, or its 30-second timeout. Older clients that omit confirmation cannot immediately start a new request.

TIMINGS is a 16-byte notification. Prefill includes BEGIN, input tokens, and the answer-start recurrent step. Decode includes output prediction and generated-character consumption. Their sum matches model compute time within timer rounding. First-token time is measured on the MCU from RUN; it is not the host's first-byte latency. STAGE notifications reflect MCU state changes; no estimated progress percentage is invented.

In Auto display mode, the MCU shows `999 / 99` from accepted BEGIN through input transfer, prefill, generation, reply transfer, and delivery confirmation. Completion, cancellation, timeout, and disconnect restore sensor readings. Always-thermometer and Always-nines modes can be selected separately by the local panel.

Transport counters count GATT application-value packets and bytes, not radio retransmissions or link-layer overhead. Host timing uses a single monotonic clock. Decode throughput counts generated character IDs and is not comparable to large-model subword tokens/s.

## Errors and phases

| Error code | Meaning |
| --- | --- |
| 1 | malformed packet length |
| 2 | another request is active |
| 3 | input length is zero or exceeds 192 |
| 4 | request ID, offset, or buffer bounds mismatch |
| 5 | reserved or unknown source token ID |
| 6 | incomplete input or RUN before all tokens arrive |
| 7 | unknown opcode |
| 8 | OTA is in progress |
| 9 | 30-second request timeout |

Phases: 0 idle, 1 receiving, 2 initialization, 3 prefill/input consumption, 4 answer separator, 5 prediction, 6 generated-token consumption, 7 response transfer, 8 final metrics, 9 waiting for delivery confirmation. Disconnect and OTA cancel active model work. Recurrent state is reset between requests. The cooperative event loop performs at most one recurrent/output step per pass; deep-retention sleep is suppressed while a request or notification is pending.

The client must preserve RESULT offsets and wait for DONE. It must not map a protocol error to the model answer `not sure`. It checks the content-derived model tag before sending input and confirms delivery only after validating the response.

## Implementation

- [Windows BLE client](../ble_client.py)
- [MCU transport](../firmware/thermoreply_device.c)
- [Incremental model API](../runtime.h)
