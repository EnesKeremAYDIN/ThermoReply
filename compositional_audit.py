"""Construct a held-out test with trained structural-token ranges.

The test cases vary source contexts and list values from the training set.
It is only used after model selection and is never imported by training code.
"""

import json
from pathlib import Path

from thermoreply import BOUNDS, DIVISION, OK, UNSURE, prompt_ids


def cases():
    rows = []
    templates = (
        "vector = [{values}]\nprobe = vector[{index}]\nprint(probe - 13)",
        "vector = [{values}]\nanswer = abs(vector[{index}] * 2)",
        "vector = [{values}]; print((vector[{index}],))",
    )
    for length in range(45, 49):
        values = ",".join(str(2 + ((i * 11 + length * 7) % 13)) for i in range(length))
        indices = sorted({-length - 1, -length, -length + 1, -1, 0, 1,
                          length // 2, length - 1, length, length + 1})
        for index in indices:
            expected = OK if -length <= index < length else BOUNDS
            for template in templates:
                rows.append({"source": template.format(values=values, index=index),
                             "expected": expected, "family": "heldout_list_composition"})

    for number in range(3011, 3042, 4):
        for op in ("/", "//", "%"):
            for denominator, expected in ((f"({number}-{number})", DIVISION),
                                          (f"({number}+23)", OK)):
                rows.append({"source": f"print(abs({number} * 3) {op} ({denominator}))",
                             "expected": expected, "family": "heldout_arithmetic_values"})

    for source in (
        "result = total + adjustment", "count = len(entries)\nprint(count)",
        "for item in values:\n    print(item.upper())", "answer = left * right",
        "result = dict(value=2)",
    ):
        rows.append({"source": source, "expected": UNSURE,
                     "family": "heldout_unsupported"})

    unique = {}
    for row in rows:
        key = tuple(prompt_ids(row["source"]))
        if len(key) > 192:
            raise ValueError("Audit source exceeds the device input limit")
        previous = unique.get(key)
        if previous and previous["expected"] != row["expected"]:
            raise ValueError("Conflicting audit labels")
        unique[key] = row
    return list(unique.values())


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts/candidates/compositional-audit.json"
    data = cases()
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("held-out cases", len(data),
          {family: sum(row["family"] == family for row in data)
           for family in sorted({row["family"] for row in data})})
