# Local SVG icon inventory

The panel serves icons locally and applies monochrome interface glyphs as CSS
masks. They inherit the active theme color and require no external icon font or
network request at runtime. The functional interface glyphs are copied from
Google's Material Design Icons repository at commit
`10ecc14790612ca8fd164e3f4ffe9c16fc50d5b7`, from
`src/<category>/<name>/materialicons/24px.svg`.

| Local file | Upstream Material icon |
| --- | --- |
| `ai.svg` | `hardware/smart_toy` |
| `arrow-back.svg` | `navigation/arrow_back` |
| `arrow-forward.svg` | `navigation/arrow_forward` |
| `battery-full.svg` | `device/battery_full` |
| `battery.svg` | `device/battery_alert` |
| `bluetooth-disabled.svg` | `device/bluetooth_disabled` |
| `bluetooth-searching.svg` | `device/bluetooth_searching` |
| `bluetooth.svg` | `device/bluetooth` |
| `cancel.svg` | `navigation/cancel` |
| `check.svg` | `navigation/check` |
| `chevron.svg` | `navigation/chevron_right` |
| `close.svg` | `navigation/close` |
| `code.svg` | `action/code` |
| `dark-mode.svg` | `device/dark_mode` |
| `delete.svg` | `action/delete` |
| `done.svg` | `action/done` |
| `download.svg` | `file/file_download` |
| `error.svg` | `alert/error` |
| `expand-less.svg` | `navigation/expand_less` |
| `expand-more.svg` | `navigation/expand_more` |
| `happy.svg` | `social/sentiment_satisfied` |
| `history.svg` | `action/history` |
| `info.svg` | `action/info` |
| `light-mode.svg` | `device/light_mode` |
| `memory.svg` | `hardware/memory` |
| `refresh.svg` | `action/update` |
| `sad.svg` | `social/sentiment_dissatisfied` |
| `save.svg` | `content/save` |
| `search.svg` | `action/search` |
| `send.svg` | `content/send` |
| `speed.svg` | `av/speed` |
| `thermostat.svg` | `device/thermostat` |
| `warning.svg` | `alert/warning` |

## Platform marks

Material's icon repository does not include third-party brand logos. The
footer therefore uses the platform marks from their respective sources rather
than substituting generic Material symbols:

| Local file | Source | Use |
| --- | --- | --- |
| `github-mark.svg` | [Primer Octicons](https://github.com/primer/octicons), `mark-github-24.svg`, commit `3373ca66d742139a82ba6cac8e25bde287b79c15` | Monochrome GitHub repository link; recolored by the panel theme. |
| `huggingface-logo.svg` | [Hugging Face official brand asset](https://huggingface.co/front/assets/huggingface_logo-noborder.svg), also listed on the [brand assets page](https://huggingface.co/brand) | Official colored mark for the model link. |

Google Material icon assets are distributed under the Apache License 2.0;
see [`LICENSE.txt`](LICENSE.txt). Primer Octicons source code is MIT licensed;
GitHub marks must follow [GitHub's logo guidelines](https://github.com/logos).
The Hugging Face mark is used only to identify a link to the project's model
page; follow the current [Hugging Face brand guidance](https://huggingface.co/brand).
