# Sources and third-party components

## Firmware foundation

ThermoReply extends [pvvx/ATC_MiThermometer](https://github.com/pvvx/ATC_MiThermometer),
commit `b02b5137c14461daa7db1615e4fd9739b7a20ddd`, originally based on
[atc1441's project](https://github.com/atc1441/ATC_MiThermometer).
The upstream project supplies the BLE stack integration, sensor/LCD drivers,
power management, OTA and configuration infrastructure. ThermoReply adds its
trained model, integer inference runtime, cooperative scheduler and BLE model
transport. The SDK is fetched from upstream by the build workflow; it is not
relabelled as original ThermoReply code.

The local native Mi registration/login flow was adapted from the `enc_10` and
`enc_19` handlers, `deriveTheKey`, `do_login_generate`, and the OTA packet flow
in [TelinkMiFlasher](https://github.com/pvvx/pvvx.github.io/blob/master/ATC_MiThermometer/TelinkMiFlasher.html).
It uses P-256 ECDH, HKDF-SHA256, HMAC-SHA256 and AES-CCM through Python's
`cryptography` library. It communicates only with the explicitly addressed BLE
peripheral and writes credentials to the local private state directory.

Upstream permission text:

> Permission is hereby granted, free of charge, to any person obtaining
> a copy of this software and associated documentation files (the "Software"),
> to deal in the Software without restriction, including without limitation the
> rights to use, copy, modify, merge, publish, distribute, sublicense,
> and/or sell copies of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED,
> INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL
> THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
> WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR
> IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

Source: [upstream LICENSE](https://github.com/pvvx/ATC_MiThermometer/blob/b02b5137c14461daa7db1615e4fd9739b7a20ddd/LICENSE).
Individual Telink SDK files retain their own copyright and license notices.
Their terms remain attached to those components. The repository's SDK license
file links to [Ai-Thinker-Open/Telink_825X_SDK](https://github.com/Ai-Thinker-Open/Telink_825X_SDK).

## Build and host software

| Component | Use |
| --- | --- |
| PyTorch | Training and FP32 reference; the device does not run PyTorch |
| Python `tokenize` | Host-side preprocessing |
| Python `ctypes` | Windows C reference tests |
| Python `asyncio` / `http.server` | Local panel's single BLE owner and loopback HTTP service |
| Bleak 3.1.0 / PyWinRT | Windows BLE access |
| cryptography 50.0.2 | Native Mi registration/login |
| Telink TC32 GCC 2.0 | Target compilation and libgcc arithmetic helpers |
| Docker / Ubuntu 22.04 | Isolated target build environment |
| Microsoft C++ Build Tools | Windows reference DLL |

The compiler archive URL comes from the pinned upstream makefile. Its SHA-256
is checked by `firmware/build.py`. The packaged model checkpoint was trained
with PyTorch on the project's generated Python examples. Its metadata does not
record whether an initializer checkpoint was supplied, so this project's
documentation does not assert how its initial weights were obtained. No
external pretrained LLM weights or TinyStories training data are documented.
Related AI projects are comparisons and inspiration.

## Panel icons and platform marks

The panel's functional SVG glyphs are local copies from Google's
[Material Design Icons](https://github.com/google/material-design-icons) at
commit `10ecc14790612ca8fd164e3f4ffe9c16fc50d5b7`; the included
[`web/icons/LICENSE.txt`](../web/icons/LICENSE.txt) contains the Apache License
2.0. Their names and upstream paths are listed in
[`web/icons/README.md`](../web/icons/README.md).

The footer uses the GitHub mark from [Primer Octicons](https://github.com/primer/octicons)
at commit `3373ca66d742139a82ba6cac8e25bde287b79c15`, and the Hugging Face mark
from [Hugging Face's official brand assets](https://huggingface.co/brand).
These marks identify links to the project's GitHub repository and Hugging Face
model page. GitHub's mark follows its [logo guidelines](https://github.com/logos);
the local asset inventory records the upstream source and relevant terms.
