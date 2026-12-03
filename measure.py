"""Evaluate the FP32 checkpoint and the Windows INT8 build on held-out snippets."""

import argparse
import ctypes
import json
import platform
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import torch

from thermoreply import ARTIFACTS, BOUNDS, DIVISION, EMPTY_LIST, OK, WindowsModel, prompt_ids
from dataset import examples, fresh_list_pairs, pairs, robust_list_pairs
from train import CharacterGRU, predict


def score(expected, actual):
    return {"correct": sum(a == b for a, b in zip(expected, actual)), "total": len(expected)}


def missed_issues(expected, actual):
    issue_outputs = [output for label, output in zip(expected, actual)
                     if label in (BOUNDS, DIVISION, EMPTY_LIST)]
    return {"looks_fine": issue_outputs.count(OK), "total_issues": len(issue_outputs)}


def latency(model, questions):
    for code in questions:
        model.ask(code)
    times = []
    for _ in range(10):
        for code in questions:
            start = perf_counter_ns()
            model.ask(code)
            times.append((perf_counter_ns() - start) / 1000)
    times.sort()
    return {
        "calls": len(times),
        "median_us": round(median(times), 2),
        "p95_us": round(times[(95 * len(times) + 99) // 100 - 1], 2),
    }


def main(output_path=None):
    torch.set_num_threads(2)
    training, validation, test = (examples(split) for split in ("train", "validation", "test"))
    fresh = [example for pair in fresh_list_pairs() for example in pair]
    robust = [example for pair in robust_list_pairs() for example in pair]
    seen = set()
    for split in (training, validation, test, fresh, robust):
        prompts = {tuple(prompt_ids(code)) for code, _ in split}
        assert len(prompts) == len(split) and seen.isdisjoint(prompts)
        seen.update(prompts)
    questions, expected = zip(*test)
    checkpoint = torch.load(ARTIFACTS / "model_fp32.pt", weights_only=True, map_location="cpu")
    hidden = checkpoint["state"]["gru.weight_hh_l0"].shape[1]
    reference = CharacterGRU(hidden).eval()
    reference.load_state_dict(checkpoint["state"])
    windows = WindowsModel()
    fp32 = predict(reference, questions)
    int8 = [windows.infer(code) for code in questions]
    client = [windows.ask(code) for code in questions]
    predictions = {tuple(prompt_ids(code)): answer for code, answer in zip(questions, int8)}
    comparisons = list(pairs("test"))
    pairs_correct = sum(all(predictions[tuple(prompt_ids(code))] == answer for code, answer in pair)
                        for pair in comparisons)
    fresh_answers = [windows.infer(code) for code, _ in fresh]
    fresh_expected = [answer for _, answer in fresh]
    robust_answers = [windows.infer(code) for code, _ in robust]
    robust_expected = [answer for _, answer in robust]
    by_answer = {}
    for label in dict.fromkeys(expected):
        predictions_for_label = [pred for answer, pred in zip(expected, int8) if answer == label]
        by_answer[label] = score([label] * len(predictions_for_label), predictions_for_label)
    sizes = {}
    for section in ("parameter", "tables", "workspace"):
        byte_count = getattr(windows.library, f"thermoreply_{section}_bytes")
        byte_count.restype = ctypes.c_size_t
        byte_count.argtypes = ()
        sizes[section] = byte_count()
    report = {
        "platform": platform.platform(),
        "pytorch": checkpoint["torch_version"],
        "checkpoint_epoch": checkpoint["epoch"],
        "time_to_checkpoint_seconds": checkpoint["training_seconds"],
        "training_examples": len(training),
        "hidden_units": hidden,
        "trainable_parameters": sum(parameter.numel() for parameter in reference.parameters()),
        "validation": {"correct": checkpoint["validation_correct"],
                       "total": checkpoint["validation_total"]},
        "fp32_held_out": score(expected, fp32),
        "int8_held_out": score(expected, int8),
        "windows_client_held_out": score(expected, client),
        "int8_fresh_list_examples": score(fresh_expected, fresh_answers),
        "int8_robust_list_examples": score(robust_expected, robust_answers),
        "int8_false_clear": {
            "held_out": missed_issues(expected, int8),
            "fresh_lists": missed_issues(fresh_expected, fresh_answers),
            "robust_lists": missed_issues(robust_expected, robust_answers),
        },
        "int8_matched_pairs": {"correct": pairs_correct, "total": len(comparisons)},
        "int8_matches_fp32": score(fp32, int8),
        "int8_by_expected_answer": by_answer,
        "bytes": sizes,
        "windows_latency": latency(windows, questions),
        "sample_answers": {
            code: windows.ask(code) for code in (
                "for i in range(len(items) + 1):\n    print(items[i])",
                "for i in range(len(items)):\n    print(items[i])",
                "result = total / 0",
                "result = total / 2",
                "items = []\nprint(items[0])",
                "items = [42]\nprint(items[0])",
                "print(min(points))",
                "hello",
            )
        },
        "errors": [
            {"code": code, "expected": answer, "actual": actual}
            for code, answer, actual in zip(questions, expected, client)
            if answer != actual
        ],
        "int8_fresh_list_errors": [
            {"code": code, "expected": answer, "actual": actual}
            for (code, answer), actual in zip(fresh, fresh_answers)
            if answer != actual
        ],
        "int8_robust_list_errors": [
            {"code": code, "expected": answer, "actual": actual}
            for (code, answer), actual in zip(robust, robust_answers)
            if answer != actual
        ],
    }
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if output_path is not None:
        output_path.write_text(output + "\n", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save a copy of the printed JSON report")
    main(parser.parse_args().output)
