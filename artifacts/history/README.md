# Historical validation records

`device-validation-a48-reconnect-fixed.json` is an earlier failed validation attempt, preserved unchanged for debugging provenance. It records `status: error`, no completed checks, and an unexpected reply. It is not the current validation result and must not be counted as passing evidence. The later [`device-validation-expanded.json`](../device-validation-expanded.json) is the current recorded protocol validation artifact.

`legacy-model-results.json` and `legacy-model-results-baseline.json` are earlier 17,759-parameter model reports with 544 and 416 training examples. They are retained as historical experiments and are not the current 39,567-parameter model results. The corresponding baseline bundle remains under [`../baseline/`](../baseline/); its `results.json` is byte-identical to the earlier `legacy-model-results.json`.
