# Training and evaluation

ThermoReply is a trained, single-layer character-generating GRU for a bounded Python-diagnostic task. It produces one of five English labels. It is not a Python interpreter or general assistant. This document distinguishes data used for selection from the held-out compositional device audit.

## What changed in the expanded model

The previous network used a 127-ID input vocabulary, 64 hidden values, and a 112-token input window. The expanded model uses a structural tokenizer with 360 input IDs, an 80-value hidden state, and a 192-token limit. The output alphabet remains 127 character IDs. This lets the tokenizer represent structural facts such as list size, literal index, and loop-bound delta directly, so long source snippets do not consume one token per source character.

That is a deliberate tradeoff: more learned parameters and structural coverage, at the cost of longer prefill on the device's 48-MHz MCU. The new model has 39,567 parameters, 41,404 bytes of fixed INT8 model data, 514 bytes of activation tables, and 352 bytes of recurrent workspace. The workspace is not total RAM usage.

## Data generation and labeling

Training and evaluation snippets are synthetic. A separate corpus oracle labels constrained arithmetic and list behavior; it does not execute arbitrary user input. The generated task includes safe/error contrasts, zero divisors, arithmetic values, empty and populated lists, indexes, negative indexes, and selected loop-bound cases. Unsupported snippets are labeled `not sure` only for a limited set of patterns.

The packaged FP32 checkpoint is byte-identical to the private `structured-compositional-80-s43` candidate. Its metadata records 54,851 training examples, seed 43, epoch 1, `expanded=false`, and PyTorch 2.11.0+cpu. The checkpoint does not record whether `--init` was used or the hash of any initializer, so its initialization lineage is unknown. No external pretrained LLM weights are documented. The source corpus and tokenizer are in [`model_data.py`](../model_data.py) and [`thermoreply.py`](../thermoreply.py); training and export code are [`train.py`](../train.py) and [`export_model.py`](../export_model.py).

The 2,018-example frozen validation set was used to select model behavior. It scored 2,015/2,018 exact outputs in the Windows INT8 runtime. Since it informed selection, it is not a blind final benchmark.

The earlier 17,759-parameter model and its 544/416-example reports are retained for comparison under [`artifacts/baseline/`](../artifacts/baseline/) and [`artifacts/history/`](../artifacts/history/). They are historical baselines, not measurements of the released model described above.

## Held-out compositional audit

The final test file contains 173 cases with no exact input-sequence collision against the training data. It was designed to test compositions and value ranges beyond memorized short prompts:

| Family | Cases | Physical MCU correct |
| --- | ---: | ---: |
| Long-list/index compositions | 120 | 114 |
| Arithmetic values | 48 | 48 |
| Unsupported patterns | 5 | 4 |
| **Total** | **173** | **166 (95.95%)** |

On 60 issue-labeled cases, the physical device did not incorrectly answer `looks fine`. It produced six false alarms across 108 safe cases. Four of five unsupported cases returned `not sure`; one got a confident wrong answer. These results indicate useful generalization within the designed grammar, not broad Python competence. Closely related generated templates are correlated, and this small audit does not estimate performance on arbitrary code.

The exact same 173 cases scored 166/173 in the Windows INT8 C runtime. The device and Windows runtime produced identical raw character-token sequences on all 173 unique cases. Twenty additional repeated requests also matched, bringing device/host raw token parity to 193/193. Repeats measure deterministic transport and inference, not new semantic accuracy cases.

## Physical MCU measurements

| Measure | Result |
| --- | ---: |
| MCU compute median / p95 | 3.12 s / 3.48 s |
| Full host-observed round trip median / p95 | 4.06 s / 5.06 s |
| Median output rate during decode | 31.4 character IDs/s |
| Minimum untouched stack-canary area observed | 32,587 B |
| Protocol and stress checks | 44 / 44 passed |
| Device/host raw output parity | 193 / 193 |

MCU compute includes prefill and generation. Full round trip includes BLE, host scheduling, response transport, and delivery acknowledgement. The 31.4 rate counts generated character IDs, not subword tokens from large language models. These measurements come from one B1.4 thermometer and a Windows BLE host. No power draw, current, battery-life, RF-range, or production reliability measurement is claimed.

The test report [`device-audit-compositional.json`](../artifacts/device-audit-compositional.json) contains each input, expected class, actual output, token parity, timing phases, BLE byte/packet counts, delivery confirmation, and stack-canary measurement. [`device-validation-expanded.json`](../artifacts/device-validation-expanded.json) records maximum input, invalid tokens, malformed packets, input overflow, cancellation, timeout, fuzz, idle, and reconnect cases.

## Quantization and numerical parity

PyTorch trains the FP32 network. [`export_model.py`](../export_model.py) converts the weights to signed INT8 matrices and fixed-point runtime constants. The C runtime performs integer inference on Windows for repeatable reference comparisons and is compiled into the firmware for the MCU. The host does not call a semantic Python analyzer or replace model output.

Raw-token parity is tested by comparing every returned output ID from Windows C inference with the device's output IDs. The 193/193 result means both implementations computed the same quantized model output for those requests. It does not mean that every answer was semantically correct; the separate correctness audit is 166/173.

## Reproduce on Windows

For a new candidate, install the development dependencies and train into a separate directory. This command starts without `--init`; it is a new scratch candidate and is **not claimed to reproduce the released checkpoint**, whose initializer lineage was not recorded. It does not overwrite the packaged model:

```powershell
python -m pip install -r requirements-dev.txt
python train.py --epochs 320 --threads 2 --hidden 80 --seed 43 --output artifacts/reproduced-candidate
python export_model.py --artifacts artifacts/reproduced-candidate --mode int8
python measure.py --help
```

The training script saves `init_checkpoint_sha256` in newly produced checkpoints (`null` when no initializer is passed). Training checkpoints, corpus-generation choices, and compiler output should be preserved with raw audit records. The Windows C build uses the repository's `build.ps1`. Device flashing is a separate step; use recovery and firmware instructions before writing to hardware.

## Evidence and interpretation

- [`artifacts/model-evaluation.json`](../artifacts/model-evaluation.json) is the compact report consumed by the local panel.
- [`artifacts/candidates/compositional-audit.json`](../artifacts/evaluation/compositional-audit.json) is the frozen input/label set.
- [`artifacts/candidates/structured-compositional-80-s43/compositional-audit-int8.json`](../artifacts/evaluation/compositional-audit-int8.json) contains the host INT8 evaluation.
- [`artifacts/device-audit-compositional.json`](../artifacts/device-audit-compositional.json) contains on-device outputs and measurements.
- [`artifacts/device-validation-expanded.json`](../artifacts/device-validation-expanded.json) contains the hardware/protocol suite.

All accuracy numbers are tied to specific synthetic test sets and must be reported with their sizes and limits. No user-submitted code is sent to a cloud service; no cloud inference occurs.
