"""Generate a held-out generalization audit for structured code inputs."""

import json
from pathlib import Path

from thermoreply import BOUNDS, DIVISION, OK, UNSURE, prompt_ids


def cases():
    rows = []
    list_templates = (
        "vector = [{values}]\nanswer = (vector[{index}] + 17) // 3",
        "vector = [{values}]\nprint((vector[{index}],))",
        "vector = [{values}]; answer = abs(vector[{index}] - 7)",
    )
    for length in range(17, 21):
        values = ",".join(str(4001 + 5 * i + length) for i in range(length))
        for index in sorted({-length - 1, -length, -1, 0, length - 1, length}):
            answer = OK if -length <= index < length else BOUNDS
            for template in list_templates:
                rows.append({"source": template.format(values=values, index=index),
                             "expected": answer, "family": "unseen_long_lists"})

    for number in range(5001, 5031, 3):
        for op in ("/", "//", "%"):
            for denominator, answer in ((f"({number}-{number})", DIVISION),
                                        (f"({number}+11)", OK)):
                rows.append({"source": f"answer = ({number} + 5) {op} ({denominator})",
                             "expected": answer, "family": "unseen_large_arithmetic"})

    for offset, answer in ((-2, OK), (-1, OK), (0, OK), (1, BOUNDS), (2, BOUNDS)):
        sign = f"+ {offset}" if offset > 0 else (f"- {-offset}" if offset < 0 else "")
        source = f"for position in range(len(records){sign}):\n    print(records[position])"
        rows.append({"source": source, "expected": answer, "family": "unseen_loop_offsets"})

    for source in (
        "answer = records[position]", "if ready:\n    print(8 / 0)",
        "answer = compute(9, 0)", "message = 'hello'\nprint(message.title())",
        "for value in records:\n    print(value)",
    ):
        rows.append({"source": source, "expected": UNSURE, "family": "unseen_unsupported"})

    unique = {}
    for row in rows:
        key = tuple(prompt_ids(row["source"]))
        if key in unique and unique[key]["expected"] != row["expected"]:
            raise ValueError("Conflicting audit labels")
        unique[key] = row
    return list(unique.values())


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts/candidates/capacity-audit.json"
    data = cases()
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("held-out cases", len(data),
          {family: sum(row["family"] == family for row in data)
           for family in sorted({row["family"] for row in data})})
