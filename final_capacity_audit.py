"""Freeze an unseen numeric/structural audit for the selected candidate."""

import json
from pathlib import Path

from thermoreply import BOUNDS, DIVISION, OK, UNSURE, prompt_ids


def cases():
    rows = []
    templates = (
        "series = [{values}]\nanswer = (2 + series[{index}]) * 4",
        "series = [{values}]\nselected = series[{index}]\nprint(selected - 11)",
        "series = [{values}]; answer = abs(series[{index}] + 19)",
    )
    for length in range(29, 33):
        values = ",".join(str(1 + ((i + length) % 8)) for i in range(length))
        for index in sorted({-length - 1, -length, -1, 0, 1, length - 1, length}):
            expected = OK if -length <= index < length else BOUNDS
            for template in templates:
                rows.append({"source": template.format(values=values, index=index),
                             "expected": expected, "family": "unseen_long_lists"})

    for number in range(10001, 10031, 3):
        for op in ("/", "//", "%"):
            for denominator, expected in ((f"({number}-{number})", DIVISION),
                                          (f"({number}+13)", OK)):
                rows.append({"source": f"result = abs({number} * 3) {op} ({denominator})",
                             "expected": expected, "family": "unseen_large_arithmetic"})

    for offset, expected in ((-4, OK), (-3, OK), (0, OK), (4, BOUNDS), (5, BOUNDS)):
        sign = f"+ {offset}" if offset > 0 else (f"- {-offset}" if offset < 0 else "")
        rows.append({"source": f"for cursor in range(len(entries){sign}):\n    print(entries[cursor])",
                     "expected": expected, "family": "unseen_loop_offsets"})

    for source in (
        "result = entries[cursor]", "if enabled:\n    print(9 / 0)",
        "result = transform(12, 0)", "message = 'test'\nprint(message.capitalize())",
        "for entry in entries:\n    print(entry)",
    ):
        rows.append({"source": source, "expected": UNSURE, "family": "unseen_unsupported"})

    unique = {}
    for row in rows:
        key = tuple(prompt_ids(row["source"]))
        if key in unique and unique[key]["expected"] != row["expected"]:
            raise ValueError("Conflicting final audit labels")
        unique[key] = row
    return list(unique.values())


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts/candidates/final-capacity-audit.json"
    data = cases()
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("frozen cases", len(data),
          {family: sum(row["family"] == family for row in data)
           for family in sorted({row["family"] for row in data})})
