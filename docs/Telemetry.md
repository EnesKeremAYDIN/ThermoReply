# Telemetry and measurement boundaries

The panel separates device reads, build evidence and derived host measurements.
Missing measurements are shown as Unavailable. Software release numbers stay in
records and exports, not in the visible interface. Hardware revision identifies
the physical device and remains visible.

## Request lifecycle

The automatic marker begins when the MCU accepts BEGIN, including input reception.
It stays active through prefill, generation and RESULT/DONE delivery until the
host validates the complete response and sends delivery acknowledgement. Cancel,
disconnect and the bounded request timeout return to ordinary sensor display.
The browser awaiting-acceptance state is distinguished from device acceptance.
This is buffered generation, not live streaming of each generated character.

## Time and rate definitions

- MCU compute: accumulated recurrent/output work; excludes stack-probe setup.
- Prefill: MCU work consuming BEGIN, source and ANSWER separator.
- Decode: MCU work predicting/consuming answer characters, including stopping.
- Decode tokens/s: returned character-token count divided by MCU decode seconds.
- MCU first token: elapsed device time from RUN to first generated character.
- Host first reply: host elapsed time until first RESULT notification; because
  output is buffered, this is not equivalent to first generated character time.
- Host input transfer: BEGIN exchange and DATA exchanges until input is accepted.
- Host reply transfer: first RESULT to validated DONE.
- Confirmation: host interval from DONE validation through acknowledgement reply.
- Host total: BEGIN through delivery confirmation. The legacy BLE-total field
  ends at DONE; both intervals are labeled separately in request details.

Host and MCU clocks are independent. Their durations are not subtracted to
invent a precise radio-only time, nor presented as an additive stacked timeline.
Output character IDs are not comparable to LLM subword tokens/s. Progress uses
named stages, never an invented generation percentage.

## Resource and session data

Model parameter/data sizes describe the exported architecture. The GRU workspace
is only recurrent state and embedding scratch, not total firmware RAM. Static
SRAM includes resident code/cache and device services. Stack-canary values are
observed conservative inference bounds, not exact lifetime peak or free RAM.
Build manifest values are compiled evidence, not live memory-allocation reads.
The manufacturer/board SRAM discrepancy is documented in the Model Card.

Transport byte/packet counts cover application GATT values, not radio headers,
retransmissions or total on-air traffic. ATT MTU is backend-reported. Live RSSI,
power draw, remaining battery lifetime, CPU load and calibrated confidence are
not inferred from unrelated fields. Battery percentage is device-reported.

Session counts, bounded telemetry history and latency summaries are host-local.
They reset with the server and are not claims of durable device storage.
Evaluation results belong to recorded labeled datasets and model identities;
random chat messages are never marked correct without an independent label.

See [panel usage](Web-Panel.md), [protocol](BLE-Protocol.md) and
[model/hardware evidence](Model-Card.md).
