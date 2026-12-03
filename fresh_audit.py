"""Create a deterministic held-out check with unseen values and code contexts."""

import json
from pathlib import Path

from thermoreply import BOUNDS, DIVISION, EMPTY_LIST, OK, UNSURE, prompt_ids


def cases():
    rows = []
    list_templates = (
        "pool = [{values}]\nanswer = [pool[{index}]]",
        "pool = [{values}]\nselected = pool[{index}]\nprint(selected)",
        "pool = [{values}]\nanswer = (pool[{index}] > 0)",
        "pool = [{values}]\nanswer = abs(pool[{index}] - 13)",
        "pool = [{values}]\nanswer = (pool[{index}], pool[{index}])",
    )
    for length in range(13):
        values = ",".join(str(201 + length + 2 * i) for i in range(length))
        probes = sorted({-length - 1, -length, -1, 0, length - 1, length})
        for index in probes:
            label = EMPTY_LIST if length == 0 else (OK if -length <= index < length else BOUNDS)
            for template in list_templates:
                source = template.format(values=values, index=index)
                rows.append({"source": source, "expected": label, "family": "fresh_indexing"})

    arithmetic_templates = (
        "answer = ({left} * 2) {op} ({right})",
        "print([{left} {op} ({right})])",
        "answer = abs({left} {op} ({right}))",
    )
    for number in range(101, 141):
        for op in ("/", "//", "%"):
            for right, zero in ((f"({number}-{number})", True), (f"({number}+1)", False)):
                label = DIVISION if zero else OK
                for template in arithmetic_templates:
                    source = template.format(left=number, op=op, right=right)
                    rows.append({"source": source, "expected": label, "family": "fresh_arithmetic"})

    for source in (
        "answer = value / divisor", "if ready:\n    print(8 / 0)",
        "answer = compute(9, 0)", "for item in records:\n    print(item)",
        "message = 'hello'\nprint(message.title())",
    ):
        rows.append({"source": source, "expected": UNSURE, "family": "fresh_unsupported"})

    unique = {}
    for row in rows:
        key = tuple(prompt_ids(row["source"]))
        if key in unique and unique[key]["expected"] != row["expected"]:
            raise ValueError("Conflicting held-out labels")
        unique[key] = row
    return list(unique.values())


if __name__ == "__main__":
    output = Path(__file__).parent / "artifacts/candidates/fresh-audit.json"
    data = cases()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("held-out examples", len(data), "families",
          {family: sum(x["family"] == family for x in data)
           for family in sorted({x["family"] for x in data})})
