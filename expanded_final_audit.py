"""Freeze a separate audit for expanded list-size/index features.

This audit is not used for training or checkpoint selection. Labels are
constructed from Python list/index and arithmetic semantics, not model output.
"""

import json
from pathlib import Path

from thermoreply import BOUNDS, DIVISION, OK, UNSURE, prompt_ids


def cases():
    rows = []
    templates = (
        "buffer = [{values}]\nanswer = (buffer[{index}] + 3) * 2",
        "buffer = [{values}]\nitem = buffer[{index}]\nprint(item - 7)",
        "buffer = [{values}]; print(abs(buffer[{index}] + 5))",
    )
    for length in range(65, 69):
        values = ",".join(str(1 + ((i * 5 + length) % 8)) for i in range(length))
        indices = sorted({-length - 1, -length, -length + 1, -1, 0, 1,
                          length // 2, length - 1, length, length + 1})
        for index in indices:
            expected = OK if -length <= index < length else BOUNDS
            for template in templates:
                rows.append({"source": template.format(values=values, index=index),
                             "expected": expected, "family": "unseen_long_lists"})

    for number in range(20003, 20032, 4):
        for op in ("/", "//", "%"):
            for denominator, expected in ((f"({number}-{number})", DIVISION),
                                          (f"({number}+17)", OK)):
                rows.append({"source": f"answer = abs({number} * 2) {op} ({denominator})",
                             "expected": expected, "family": "unseen_large_arithmetic"})

    for offset, expected in ((-12, OK), (-1, OK), (0, OK), (1, BOUNDS), (12, BOUNDS)):
        suffix = f" + {offset}" if offset > 0 else (f" - {-offset}" if offset < 0 else "")
        rows.append({"source": f"for cursor in range(len(rows){suffix}):\n    print(rows[cursor])",
                     "expected": expected, "family": "unseen_loop_offsets"})

    for source in (
        "result = rows[cursor]", "if active:\n    print(7 / 0)",
        "result = transform(19, 0)", "message = 'test'\nprint(message.capitalize())",
        "for row in rows:\n    print(row)",
    ):
        rows.append({"source": source, "expected": UNSURE,
                     "family": "unseen_unsupported"})

    unique = {}
    for row in rows:
        key = tuple(prompt_ids(row["source"]))
        if len(key) > 192:
            raise ValueError(f"Audit source exceeds on-device input capacity: {row['source']}")
        old = unique.get(key)
        if old and old["expected"] != row["expected"]:
            raise ValueError("Conflicting final audit labels")
        unique[key] = row
    return list(unique.values())


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts/candidates/final-audit-longer-input.json"
    data = cases()
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("frozen final cases", len(data),
          {family: sum(row["family"] == family for row in data)
           for family in sorted({row["family"] for row in data})})
