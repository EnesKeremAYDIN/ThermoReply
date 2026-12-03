"""Evaluate a trained classifier on supplied held-out diagnostic examples."""

import argparse
import json
from pathlib import Path

import torch

from model_data import corpus
from train_classifier import CodeGRUClassifier, metrics, predict


def run(checkpoint_path, datasets):
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    model = CodeGRUClassifier(checkpoint["hidden"])
    model.load_state_dict(checkpoint["state"])
    result = {"checkpoint": str(checkpoint_path), "hidden": checkpoint["hidden"],
              "parameters": sum(p.numel() for p in model.parameters()),
              "training_records": checkpoint["training_records"], "sets": {}}
    for name, records in datasets.items():
        guesses = predict(model, [(row["source"], row["expected"]) for row in records])
        result["sets"][name] = metrics(records, guesses)
        result["sets"][name]["families"] = {}
        for family in sorted({row.get("family", "unknown") for row in records}):
            subset = [row for row in records if row.get("family", "unknown") == family]
            subset_guess = predict(model, [(row["source"], row["expected"]) for row in subset])
            result["sets"][name]["families"][family] = metrics(subset, subset_guess)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    audit = json.loads((Path(__file__).parent / "artifacts/candidates/frozen-test.json").read_text())
    legacy = json.loads((Path(__file__).parent / "artifacts/candidates/final-audit.json").read_text())
    datasets = {"previously_inspected_expanded_set": corpus()["test"],
                "previous_development_set": audit,
                "previous_final_audit": legacy}
    result = run(args.checkpoint, datasets)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name, scores in result["sets"].items():
        print(name, scores["correct"], "/", scores["total"],
              "false-clear", scores["false_clear"], "/", scores["issue_total"],
              "false-alarm", scores["false_alarm"])
