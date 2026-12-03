# ThermoReply model card

**Measured on 20 November 2026 using Xiaomi LYWSD03MMC B1.4.** This card distinguishes task accuracy, numerical parity, device performance, and memory. It does not present the thermometer as a general-purpose language model.

## Intended use

ThermoReply is a demonstration of real neural-network inference on the original microcontroller of a low-cost consumer thermometer. It classifies short, supported Python snippets into five English responses: `looks fine`, `division by zero`, `accessing an empty list`, `index out of range`, and `not sure`.

It is not a Python interpreter, linter, security scanner, code reviewer, chatbot, or production decision system. It does not execute the input. `looks fine` means only that the model did not choose a learned error class. Never use it to approve code, replace tests, or make safety decisions.

## Where inference runs

The Windows host normalizes a limited Python-like input and maps it to compact token IDs. It sends those IDs over BLE. The original Telink MCU performs the embedding lookups, every GRU recurrent step, output scoring, and greedy generation of answer-character IDs. The host decodes the returned IDs; it does not generate or replace the answer. No cloud, external processor, or external RAM participates in inference.

Each request begins with a fresh zero state. The model has no chat history or persistent conversational state. The input is capped at 192 IDs and output at 40 character IDs. Input vocabulary, output alphabet, and token IDs are implementation details in [`thermoreply.py`](../thermoreply.py); output character IDs are not large-model subword tokens.

## Architecture

The network is a single-layer character-generating GRU trained with PyTorch. It has a 360-ID input vocabulary, 127-ID output alphabet, 16-wide embeddings, and 80 hidden values. The packaged checkpoint records 54,851 training examples, seed 43, and epoch 1, but does not record whether an initializer checkpoint was supplied. No external pretrained LLM weights are documented.

| Component | Shape | Trainable parameters |
| --- | ---: | ---: |
| Input embedding | 360 × 16 | 5,760 |
| GRU input weights | (3 × 80) × 16 | 3,840 |
| GRU recurrent weights | (3 × 80) × 80 | 19,200 |
| GRU biases | 2 × 3 × 80 | 480 |
| Output weights | 127 × 80 | 10,160 |
| Output bias | 127 | 127 |
| **Total** | **One layer, 80 hidden values** | **39,567** |

The model is generative at the character level: after consuming the request and an answer-start token, it repeatedly predicts an answer character, feeds that character back into its recurrent state, and stops at its end token or the output limit. It is a small task-specific GRU, not a compact copy of ChatGPT.

## Data and training

Training examples are generated from bounded Python-like syntax and labeled by a separate constrained corpus oracle. The oracle checks the generated arithmetic/list patterns; it does not execute arbitrary user code. Data include safe/error pairs, constant arithmetic, list/index cases, and unsupported cases. The current tokenizer adds structural IDs for values such as container sizes, indexes, and loop deltas, allowing longer examples without character-by-character source encoding.

The released checkpoint is byte-identical to the `structured-compositional-80-s43` candidate preserved in the private research archive. Its metadata records 54,851 training examples, seed 43, epoch 1, and `expanded=false`; it does not record an initializer checkpoint or its hash, so the initialization lineage is unknown. No external pretrained LLM weights are documented. Candidate selection used a separate 2,018-example frozen validation set. The final device audit was a new compositional set with no exact training-prompt collision. It contains long list/index compositions, arithmetic, and unsupported examples. Repeated or template-related examples are not independent samples of real-world Python.

| Evaluation | Count | Result |
| --- | ---: | ---: |
| Frozen validation, Windows INT8 | 2,018 | 2,015 correct; 3 errors |
| Compositional holdout, Windows INT8 | 173 | 166 correct |
| Same holdout, physical MCU | 173 | 166 correct |
| Holdout issue cases on MCU | 60 | 0 false `looks fine` responses |
| Holdout safe cases on MCU | 108 | 6 false alarms |
| Holdout unsupported cases on MCU | 5 | 4 correctly answered `not sure`; 1 confident error |

The 2,018 validation score informed selection, so it is not a blind final estimate. The compositional audit is held out by exact input sequence, but remains small and synthetic. The strongest useful evidence is that the MCU's raw output token IDs matched the Windows INT8 reference on all tested requests; this proves execution parity, not semantic correctness.

## Physical device results

The test target identifies over BLE as Xiaomi LYWSD03MMC, hardware revision B1.4. The physical package marking was not read. Upstream board documentation identifies the TLSR8251F512ET24; Telink documentation also refers to TLSR8258-family silicon. The installed firmware executes on the device's original MCU at 48 MHz. Device B (B1.6) remains untouched and is not part of this result.

| Measurement | Result |
| --- | ---: |
| Frozen compositional cases | 166 / 173 correct (95.95%) |
| Windows INT8 / MCU raw token parity | 193 / 193 requests |
| BLE delivery acknowledgement | 193 / 193 requests |
| Local panel hardware scenarios | 25 / 25 |
| MCU compute median / p95 | 3.12 s / 3.48 s |
| Median generated output rate | 31.4 character IDs/s |
| Minimum untouched stack-canary area observed | 32,587 B |
| Protocol, boundary, invalid-token, fuzz, cancel, timeout, and reconnect tests | 44 / 44 passed |

The 193 parity calls are the 173 unique audit cases and 20 repeated requests. The repeat calls check transport and deterministic output; they do not add semantic test cases. Raw data are in [`device-audit-compositional.json`](../artifacts/device-audit-compositional.json) and [`device-validation-expanded.json`](../artifacts/device-validation-expanded.json).

MCU time includes prefill and generation. BLE round-trip includes token transfer, host scheduling, response transfer, and delivery confirmation. The enlarged structural tokenizer makes prefill costly on this 48-MHz MCU. Character-ID throughput is not comparable to subword token/s reported for large language models.

## Quantization and memory

The exporter stores neural weights as signed INT8, uses integer accumulators and fixed-point recurrent state, and includes lookup tables for activation functions. The measured host DLL and the physical MCU produced identical raw answer token IDs in all 193 parity requests.

| Component | Bytes |
| --- | ---: |
| Fixed INT8 model data, including quantization scales and biases | 41,404 |
| Activation lookup tables | 514 |
| GRU recurrent workspace | 352 |
| Full OTA firmware image | 126,500 |
| Static SRAM from linker report | 31,845 |
| Retention/cache allocation, included in the linked total | 30,464 |
| Main-stack capacity in the firmware memory map | 33,691 |

The 352-byte GRU workspace is not total RAM usage. Linker static SRAM, retention/cache, stack and hardware memory descriptions have different accounting boundaries; do not add or compare them without consulting the build map. The lowest untouched painted stack-canary area observed during audited inference was 32,587 B; this is an observed bound, not a free-RAM reading or a proof covering every interrupt/boot path.

Board material reports 64 KiB SRAM, while Telink's generic TLSR8251 product table lists 32 KB. The package marking was not inspected, and a canary value alone does not resolve that discrepancy. Therefore no percentage of “free RAM” is claimed. The AI model uses a small part of flash and substantial device memory remains reserved for the original BLE/sensor/display firmware, stack, and runtime state.

## Comparison and interpretation

ThermoReply has 39,567 trainable parameters. GPT-3's published research model has 175 billion parameters, about 4.4 million times more by count. The initial ChatGPT announcement described a GPT-3.5-based model but did not disclose parameter count. These ratios say nothing by themselves about capability: ThermoReply learns five labels for a narrow synthetic task, while large language models learn broad language behaviors using different data, tokenization, and infrastructure.

For memory scale only, the board's nominal 64 KiB SRAM is about 0.00019% of a 32-GiB PC's system RAM. If the generic 32-KB SRAM figure applies, the fraction is about half. This is not an apples-to-apples model-capacity comparison; GPU memory, system services, architecture, and workload differ. No ChatGPT serving-RAM estimate is made.

## Known limitations and risks

- Synthetic grammar coverage is narrow; arbitrary Python semantics are out of scope.
- A short five-label answer hides uncertainty. `not sure` is trained only for selected unsupported patterns, not calibrated confidence.
- The model can confidently misclassify input. Do not treat `looks fine` as approval.
- Tokenization normalizes some names/comments and loses information.
- Longer inputs can take several seconds. No energy, current, battery-life, RF, long-duration, or production reliability study was performed.
- Results cover only one B1.4 device. Hardware and firmware behavior on B1.6 are unverified.
- The complete return-to-stock-and-reinstall cycle was demonstrated on an earlier build, not repeated after this larger model was installed. The archived stock OTA is an application image, not a full flash or pairing-key backup. See [Recovery](Recovery.md).
- Automated LCD checks read the controller buffer. A camera-readable demonstration is still needed.

## Reproduction and evidence

Training/evaluation code: [`train.py`](../train.py), [`model_data.py`](../model_data.py), [`export_model.py`](../export_model.py), [`runtime.c`](../runtime.c). The raw MCU audit and hardware protocol records are linked above. The firmware image and build manifest are in [`artifacts/firmware`](../artifacts/firmware). Project dependencies and upstream licenses are listed in [Third-Party Notices](Third-Party.md).

Sources: [PyTorch GRU](https://docs.pytorch.org/docs/2.11/generated/torch.nn.GRU.html), [GRU paper](https://arxiv.org/abs/1406.1078), [upstream board documentation](https://github.com/pvvx/ATC_MiThermometer#chipset-lywsd03mmc), [Telink TLSR825x product information](https://www.telink-semi.com/products/bluetooth-le/tlsr825x), [GPT-3 paper](https://arxiv.org/abs/2005.14165), [ChatGPT announcement](https://openai.com/index/chatgpt/).
