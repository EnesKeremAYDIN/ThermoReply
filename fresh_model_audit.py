"""Freeze a new bounded audit before scoring the model candidates."""
import json
import argparse
import random
from collections import Counter
from pathlib import Path

from corpus_oracle import label
from thermoreply import BOUNDS, DIVISION, EMPTY_LIST, MAX_QUESTION, OK, UNSURE, prompt_ids
from train_classifier import training_records, validation_records


def generate(seed=731821):
    rng = random.Random(seed)
    rows = {}

    def add(source, family):
        tokens = tuple(prompt_ids(source))
        if not 1 <= len(tokens) <= MAX_QUESTION:
            return
        expected = label(source)
        row = {"source": source, "expected": expected, "family": family}
        if tokens in rows and rows[tokens]["expected"] != expected:
            raise ValueError("Conflicting final labels after device tokenization")
        rows.setdefault(tokens, row)

    # Literal-list access with fresh values, widths, names, and expressions.
    templates = (
        "samples = [{values}]\nchosen = samples[{index}]",
        "entries = [{values}]; print(abs(entries[{index}]))",
        "records = [{values}]\nanswer = records[{index}] * 3",
        "data = [{values}]\nprint(data[{index}] - 7)",
    )
    for case in range(150):
        length = rng.randint(1, 44)
        values = ",".join(str(rng.randint(-90, 999)) for _ in range(length))
        indexes = (rng.randint(-length, length - 1), rng.choice((-length - 1, length)))
        for index in indexes:
            template = templates[(case + index) % len(templates)]
            add(template.format(values=values, index=index), "fresh_indexing")

    for case in range(40):
        template = templates[case % len(templates)]
        add(template.format(values="", index=rng.randint(-2, 2)), "fresh_empty_list")

    # Constant arithmetic, independently labeled without executing Python.
    for case in range(180):
        number = rng.randint(1001, 90001)
        operation = ("/", "//", "%")[case % 3]
        if case % 2:
            denominator = f"({number}-{number})"
        else:
            denominator = f"({rng.randint(2, 999)}+{rng.randint(2, 999)})"
        source = f"result = abs(({number} * 3) + 7) {operation} {denominator}"
        add(source, "fresh_arithmetic")

    # Valid but unsupported syntax is expected to trigger abstention.
    for case in range(120):
        number = rng.randint(10001, 99001)
        source = f"if gate:\n    result = abs({number} / ({number}-{number}))"
        add(source, "fresh_conditional")
    for case in range(120):
        number = rng.randint(100001, 990001)
        source = f"print(custom_check({number}, 0))"
        add(source, "fresh_unknown_call")
    for case in range(120):
        number = rng.randint(10, 90)
        sources = (
            f"items = [x * 3 for x in range({number})]",
            f"config = {{'limit': {number}}}\nvalue = config.get('limit')",
            f"try:\n    value = data.get({number})\nexcept KeyError:\n    value = None",
            f"for item in collection:\n    print(item + {number})",
        )
        add(sources[case % len(sources)], "fresh_unsupported_structure")

    training = {tuple(prompt_ids(source)) for source, _ in training_records()}
    validation = {tuple(prompt_ids(source)) for source, _ in validation_records()}
    colliding_keys = [key for key in rows if key in training or key in validation]
    for key in colliding_keys:
        del rows[key]
    return (list(rows.values()), Counter(row["family"] for row in rows.values()),
            len(colliding_keys))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=731821)
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).parent / "artifacts/candidates/model-improvement-audit.json")
    args = parser.parse_args()
    data, families, excluded = generate(args.seed)
    destination = args.output
    if not destination.is_absolute():
        destination = Path(__file__).parent / destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"cases": len(data), "families": families,
                      "excluded_train_validation_collisions": excluded, "path": str(destination)},
                     default=dict, indent=2))
