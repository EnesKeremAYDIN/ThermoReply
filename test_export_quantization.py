"""Exporter checks for signed packed-weight formats."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import torch

from export_model import export, fixed_weights
from thermoreply import ARTIFACTS


def values_from_array(source):
    body = source[source.index("{") + 1:source.rindex("}")]
    return [int(value) for value in re.findall(r"-?\d+", body)]


class PackedWeightExportTest(unittest.TestCase):
    def test_int4_packs_signed_values_low_nibble_first_with_row_scales(self):
        source, scales = fixed_weights("weights", torch.tensor([
            [-1.0, -0.5, 0.0, 0.5, 1.0],
            [2.0, 1.0, 0.0, -1.0, -2.0],
        ]), bits=4)
        packed = values_from_array(source)
        row_scales = values_from_array(scales)
        decoded = []
        for byte in packed:
            for nibble in (byte & 0x0F, (byte >> 4) & 0x0F):
                decoded.append(nibble - 16 if nibble & 0x08 else nibble)
        self.assertEqual(len(packed), 5)
        self.assertEqual(len(row_scales), 2)
        self.assertEqual(decoded[:10], [-7, -3, 0, 3, 7, 7, 4, 0, -4, -7])

    def test_int8_export_remains_flat_with_scalar_scale(self):
        source, scale = fixed_weights("weights", torch.tensor([[0.0, 1.0], [-1.0, 0.5]]), bits=8)
        self.assertIn("int8_t weights[4]", source)
        self.assertIn("static const int32_t weights_scale =", scale)

    def test_int8_export_reproduces_device_tested_model_header(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            shutil.copy2(ARTIFACTS / "model_fp32.pt", directory / "model_fp32.pt")
            export(directory, "int8")
            self.assertEqual(
                (directory / "model_int8.h").read_bytes(),
                (ARTIFACTS / "model_int8.h").read_bytes(),
            )


if __name__ == "__main__":
    unittest.main()
