"""Train a compact GRU classifier for the thermometer's fixed Python diagnoses."""

import argparse
from collections import Counter
from pathlib import Path
import random
from time import perf_counter

import torch
from torch import nn
from torch.nn.utils.rnn import pack_padded_sequence, pad_sequence

from model_data import expanded_examples
from dataset import examples
from thermoreply import ALPHABET, MAX_QUESTION, BOUNDS, DIVISION, EMPTY_LIST, OK, UNSURE, prompt_ids

CLASSES = (DIVISION, EMPTY_LIST, BOUNDS, OK, UNSURE)
EMBEDDING = 16


def unsupported_examples(split="train"):
    """Generate valid but out-of-scope Python, including issue-shaped distractors."""
    if split == "train":
        numbers = range(101, 901, 3)
        list_lengths = range(3, 64, 4)
    elif split == "validation":
        numbers = range(5003, 5903, 31)
        list_lengths = range(2, 64, 7)
    else:
        raise ValueError("split must be train or validation")

    by_prompt = {}

    def add(source):
        key = tuple(prompt_ids(source))
        if 1 <= len(key) <= MAX_QUESTION and all(5 <= token < len(ALPHABET) for token in key):
            by_prompt.setdefault(key, (source, UNSURE))

    # A visible zero is not enough to diagnose an unknown call's behavior.
    for number in numbers:
        for operation in ("/", "//", "%"):
            for template in (
                "if ready:\n    result = abs({n} {op} 0)",
                "if enabled:\n    value = ({n} {op} ({n}-{n})) + 1",
                "try:\n    result = abs({n} {op} 0)\nexcept Exception:\n    result = 0",
            ):
                add(template.format(n=number, op=operation))
        for template in (
            "print(custom({n}, 0))",
            "result = transform(0, {n})",
            "answer = abs(inspect({n}, 1))",
            "value = analyze(data[{n}], {n})",
        ):
            add(template.format(n=number))

    # Flow-sensitive and dynamic indexing are deliberately outside the model's
    # supported subset, even where the text resembles a trained boundary case.
    for length in list_lengths:
        values = ",".join(str(3 + ((index * 7 + length) % 19)) for index in range(length))
        for index in sorted({-length - 2, -length, -1, 0, length - 1, length, length + 2}):
            for template in (
                "if ready:\n    print(items[{index}])",
                "if items:\n    result = abs(items[{index}] + 3)",
            ):
                add("items = [" + values + "]\n" + template.format(index=index))

    # Additional valid Python constructs not covered by the device's bounded
    # diagnosis grammar. They teach abstention rather than an invented answer.
    for number in numbers:
        for source in (
            f"mapping = {{'limit': {number}}}\nvalue = mapping.get('limit')",
            f"values = [x * 2 for x in range({number % 9 + 1})]",
            f"def compute(value):\n    return value + {number % 17 + 1}",
            f"while ready:\n    result = process({number})",
            f"try:\n    result = records.get({number})\nexcept KeyError:\n    result = None",
        ):
            add(source)

    return list(by_prompt.values())


def wide_arithmetic_examples(split="train"):
    """Cover long integer literals and equality-to-zero expressions."""
    if split == "train":
        numbers = range(1103, 101103, 113)
    elif split == "validation":
        numbers = range(200003, 220003, 199)
    else:
        raise ValueError("split must be train or validation")

    by_prompt = {}
    for number in numbers:
        for operation in ("/", "//", "%"):
            examples = (
                (f"result = ({number} * 3 + 7) {operation} ({number}-{number})", DIVISION),
                (f"answer = ({number} * 3 + 7) {operation} ({number}+{number % 997 + 1})", OK),
            )
            for source, expected in examples:
                key = tuple(prompt_ids(source))
                if 1 <= len(key) <= MAX_QUESTION:
                    previous = by_prompt.get(key)
                    if previous is not None and previous[1] != expected:
                        raise ValueError(f"Conflicting arithmetic label: {source!r}")
                    by_prompt.setdefault(key, (source, expected))
    return list(by_prompt.values())


def randomized_long_list_examples(split="train"):
    """Teach safe and unsafe indexing in longer lists with varied 3-digit values."""
    if split == "train":
        lengths, seed = (16, 19, 22, 25, 28, 31, 34, 37), 78131
    elif split == "validation":
        lengths, seed = (17, 20, 23, 26, 29, 32, 35, 38), 91827
    else:
        raise ValueError("split must be train or validation")
    rng = random.Random(seed)
    templates = (
        "{name} = [{values}]\nselected = {name}[{index}]",
        "{name} = [{values}]\nprint(abs({name}[{index}]))",
        "{name} = [{values}]\nanswer = {name}[{index}] * 2",
    )
    names = ("items", "records", "samples", "entries")
    result = {}
    for length in lengths:
        values = ",".join(str(rng.randrange(100, 1000)) for _ in range(length))
        indexes = (-length - 1, -length, -8, -4, -1, 4, 8, length // 2,
                   length - 2, length - 1, length, length + 1)
        for name in names:
            for index in indexes:
                expected = OK if -length <= index < length else BOUNDS
                for template in templates:
                    source = template.format(name=name, values=values, index=index)
                    key = tuple(prompt_ids(source))
                    if 1 <= len(key) <= MAX_QUESTION:
                        previous = result.get(key)
                        if previous is not None and previous[1] != expected:
                            raise ValueError(f"Conflicting long-list index label: {source!r}")
                        result.setdefault(key, (source, expected))
    return list(result.values())


class CodeGRUClassifier(nn.Module):
    def __init__(self, hidden: int):
        super().__init__()
        self.embedding = nn.Embedding(len(ALPHABET), EMBEDDING, padding_idx=0)
        self.gru = nn.GRU(EMBEDDING, hidden, batch_first=True)
        self.output = nn.Linear(hidden, len(CLASSES))

    def forward(self, tokens, lengths):
        embedded = self.embedding(tokens)
        packed = pack_padded_sequence(embedded, lengths.cpu(), batch_first=True,
                                      enforce_sorted=False)
        _, state = self.gru(packed)
        return self.output(state[-1])


def training_records():
    """Add rule-labelled, varied contexts without deriving labels from the model."""
    by_prompt = {}
    for source, answer in expanded_examples("train"):
        by_prompt[tuple(prompt_ids(source))] = (source, answer)

    list_templates = (
        "items = [{values}]\nresult = items[{index}]",
        "items = [{values}]\nprint(items[{index}])",
        "items = [{values}]\nprint(abs(items[{index}]))",
        "items = [{values}]\nresult = (items[{index}],)",
        "items = [{values}]\nresult = items[{index}] + 5",
        "items = [{values}]\nprint(5 - items[{index}])",
        "items = [{values}]; result = items[{index}]",
        "items = [{values}]\nvalue = items[{index}]\nprint(value)",
        "items = [{values}]\nresult = 2 * (items[{index}] - 1)",
        "items = [{values}]\nresult = (items[{index}] == 3)",
        "data = [{values}]\nout = 6 - abs(data[{index}])",
        "data = [{values}]\nprint((data[{index}],))",
        "values = [{values}]\nanswer = abs(values[{index}] + 4)",
        "items = [{values}]\nresult = 8 - (items[{index}] * 2)",
    )
    for length in range(65):
        for pattern in range(4):
            if pattern == 0:
                raw_values = [2 + length + 2 * j for j in range(length)]
            elif pattern == 1:
                raw_values = [1 + ((j + length) % 8) for j in range(length)]
            elif pattern == 2:
                raw_values = [((j * 7 + length * 3) % 19) - 9 for j in range(length)]
            else:
                raw_values = [0 if j % 2 == 0 else length for j in range(length)]
            values = ",".join(map(str, raw_values))
            indexes = sorted({-length - 2, -length - 1, -length, -1, 0, 1, 2,
                              length // 2, length - 1, length, length + 1})
            for index in indexes:
                label = EMPTY_LIST if length == 0 else (OK if -length <= index < length else BOUNDS)
                for template in list_templates:
                    source = template.format(values=values, index=index)
                    by_prompt[tuple(prompt_ids(source))] = (source, label)

    # Train loop-bound reasoning over both positive and negative offsets.
    for delta in range(-16, 17):
        suffix = f" + {delta}" if delta > 0 else (f" - {-delta}" if delta < 0 else "")
        label = BOUNDS if delta > 0 else OK
        for container in ("entries", "records", "values"):
            for loop_name in ("cursor", "position"):
                source = (f"for {loop_name} in range(len({container}){suffix}):\n"
                          f"    print({container}[{loop_name}])")
                by_prompt[tuple(prompt_ids(source))] = (source, label)

    # Compose loop-bound offsets with multiple bodies. The validation suite
    # showed that learning the range delta alone was not enough to generalize
    # to assignment, arithmetic, and non-printing loop bodies.
    loop_bodies = (
        "print({container}[{index}] + 3)",
        "value = abs({container}[{index}] * 2)",
        "output = {container}[{index}] - 5",
    )
    for delta in range(-12, 13):
        suffix = f" + {delta}" if delta > 0 else (f" - {-delta}" if delta < 0 else "")
        label = BOUNDS if delta > 0 else OK
        for container in ("items", "numbers", "records", "values"):
            for loop_name in ("j", "pos"):
                for body in loop_bodies:
                    source = (f"for {loop_name} in range(len({container}){suffix}):\n"
                              f"    {body.format(container=container, index=loop_name)}")
                    by_prompt[tuple(prompt_ids(source))] = (source, label)

    arithmetic_templates = (
        "result = {left} {op} ({right})",
        "print(abs({left} {op} {right}))",
        "value = {left}\nresult = value {op} {right}",
        "result = ({left} + 3) {op} ({right})",
        "print(4 - ({left} {op} {right}))",
        "out = ({left} {op} {right},)",
        "answer = abs({left} {op} {right})",
    )
    for number in range(5, 1006, 7):
        for op in ("/", "//", "%"):
            for right, is_zero in (("0", True), (f"({number}-{number})", True),
                                   ("3", False), (f"({number}+2)", False)):
                label = DIVISION if is_zero else OK
                for template in arithmetic_templates:
                    source = template.format(left=number, op=op, right=right)
                    by_prompt[tuple(prompt_ids(source))] = (source, label)

    # Unknown inputs are deliberately kept distinct from definite defects.
    for source in (
        "result = value / divisor", "result = data[index]",
        "if enabled:\n    print(9 / 0)",
        "for item in values:\n    print(item)",
        "result = compute(4, 0)", "text = 'hello'\nprint(text.upper())",
        "if values:\n    print(values[0])",
    ):
        by_prompt.setdefault(tuple(prompt_ids(source)), (source, UNSURE))
    for source, answer in unsupported_examples("train"):
        key = tuple(prompt_ids(source))
        previous = by_prompt.get(key)
        if previous is not None and previous[1] != answer:
            raise ValueError(f"Conflicting label after tokenization: {source!r}")
        by_prompt.setdefault(key, (source, answer))
    for source, answer in wide_arithmetic_examples("train"):
        key = tuple(prompt_ids(source))
        previous = by_prompt.get(key)
        if previous is not None and previous[1] != answer:
            raise ValueError(f"Conflicting label after tokenization: {source!r}")
        by_prompt.setdefault(key, (source, answer))
    for source, answer in randomized_long_list_examples("train"):
        key = tuple(prompt_ids(source))
        previous = by_prompt.get(key)
        if previous is not None and previous[1] != answer:
            raise ValueError(f"Conflicting label after tokenization: {source!r}")
        by_prompt.setdefault(key, (source, answer))
    # Exclude exact token sequences used for model selection. Name compaction
    # can make distinct source strings identical to the device model.
    validation_keys = {tuple(prompt_ids(source)) for source, _ in validation_records()}
    return [row for key, row in by_prompt.items() if key not in validation_keys]


def validation_records():
    """Combine structural holdouts, including loop families, without label clashes."""
    by_prompt = {}
    for source, answer in expanded_examples("validation"):
        by_prompt[tuple(prompt_ids(source))] = (source, answer)
    conflicts = set()
    for source, answer in examples("validation"):
        key = tuple(prompt_ids(source))
        if key in by_prompt and by_prompt[key][1] != answer:
            conflicts.add(key)
        else:
            by_prompt.setdefault(key, (source, answer))
    for key in conflicts:
        by_prompt.pop(key, None)
    # Larger literal collections and differently composed expressions probe
    # counting/generalization beyond the training templates.
    heldout_lists = (
        "rows = [{values}]\nanswer = [rows[{index}]]",
        "rows = [{values}]\nselected = rows[{index}]\nprint(selected)",
        "rows = [{values}]\nanswer = abs(rows[{index}] + 9)",
    )
    for length in (13, 14, 15, 16):
        values = ",".join(str(2301 + 3 * i + length) for i in range(length))
        for index in sorted({-length - 1, -length, -1, 0, length - 1, length}):
            answer = EMPTY_LIST if length == 0 else (OK if -length <= index < length else BOUNDS)
            for template in heldout_lists:
                source = template.format(values=values, index=index)
                by_prompt.setdefault(tuple(prompt_ids(source)), (source, answer))
    for length in (61, 62, 63, 64):
        values = ",".join(str(12 + (i % 7)) for i in range(length))
        for index in sorted({-length - 1, -length, -1, 0, length - 1, length}):
            answer = OK if -length <= index < length else BOUNDS
            for template in heldout_lists:
                source = template.format(values=values, index=index)
                by_prompt.setdefault(tuple(prompt_ids(source)), (source, answer))
    for source, answer in unsupported_examples("validation"):
        key = tuple(prompt_ids(source))
        if key in by_prompt and by_prompt[key][1] != answer:
            continue
        by_prompt.setdefault(key, (source, answer))
    for source, answer in wide_arithmetic_examples("validation"):
        key = tuple(prompt_ids(source))
        if key in by_prompt and by_prompt[key][1] != answer:
            continue
        by_prompt.setdefault(key, (source, answer))
    for source, answer in randomized_long_list_examples("validation"):
        key = tuple(prompt_ids(source))
        previous = by_prompt.get(key)
        if previous is not None and previous[1] != answer:
            conflicts.add(key)
        else:
            by_prompt.setdefault(key, (source, answer))
    for number in range(2001, 2021, 3):
        for op in ("/", "//", "%"):
            for denominator, answer in ((f"({number}-{number})", DIVISION),
                                        (f"({number}+7)", OK)):
                source = f"answer = abs({number} * 2) {op} ({denominator})"
                by_prompt.setdefault(tuple(prompt_ids(source)), (source, answer))
    return [row for key, row in by_prompt.items()
            if 1 <= len(key) <= MAX_QUESTION and all(5 <= token < len(ALPHABET) for token in key)]


def prepare(records):
    x, y = [], []
    class_id = {label: index for index, label in enumerate(CLASSES)}
    for source, answer in records:
        ids = prompt_ids(source)
        if not ids or len(ids) > MAX_QUESTION or any(i < 5 or i >= len(ALPHABET) for i in ids):
            continue
        x.append(torch.tensor(ids, dtype=torch.long))
        y.append(class_id[answer])
    return x, torch.tensor(y, dtype=torch.long)


@torch.inference_mode()
def predict(model, records):
    model.eval()
    xs, _ = prepare(records)
    labels = []
    for offset in range(0, len(xs), 128):
        batch = xs[offset:offset + 128]
        lengths = torch.tensor([len(x) for x in batch], dtype=torch.long)
        padded = pad_sequence(batch, batch_first=True, padding_value=0)
        labels.extend(model(padded, lengths).argmax(1).tolist())
    return [CLASSES[i] for i in labels]


def metrics(records, predictions):
    labels = [row["expected"] if isinstance(row, dict) else row[1] for row in records]
    issues = {DIVISION, EMPTY_LIST, BOUNDS}
    false_clear = sum(y in issues and p == OK for y, p in zip(labels, predictions))
    issue_count = sum(y in issues for y in labels)
    class_scores = {}
    for label in CLASSES:
        tp = sum(y == label and p == label for y, p in zip(labels, predictions))
        actual = sum(y == label for y in labels)
        predicted = sum(p == label for p in predictions)
        precision = tp / predicted if predicted else 0.0
        recall = tp / actual if actual else 0.0
        class_scores[label] = {"correct": tp, "total": actual,
                               "precision": precision, "recall": recall,
                               "f1": 2 * precision * recall / (precision + recall)
                               if precision + recall else 0.0}
    return {
        "correct": sum(y == p for y, p in zip(labels, predictions)),
        "total": len(labels), "false_clear": false_clear,
        "issue_total": issue_count,
        "false_clear_rate": false_clear / issue_count if issue_count else 0.0,
        "false_alarm": sum(y == OK and p in issues for y, p in zip(labels, predictions)),
        "classes": class_scores,
    }


def _stratified_limit(records, limit, seed):
    """Deterministically cap CPU experiments while retaining every reply class."""
    if not limit or limit >= len(records):
        return records
    quotas = {
        DIVISION: int(limit * 0.20),
        EMPTY_LIST: int(limit * 0.02),
        BOUNDS: int(limit * 0.24),
        OK: int(limit * 0.32),
        UNSURE: int(limit * 0.22),
    }
    rng = random.Random(seed)
    by_class = {label: [] for label in CLASSES}
    for row in records:
        by_class[row[1]].append(row)
    selected = []
    selected_keys = set()
    for label in CLASSES:
        pool = by_class[label]
        rng.shuffle(pool)
        take = min(len(pool), quotas[label])
        selected.extend(pool[:take])
        selected_keys.update(tuple(prompt_ids(source)) for source, _ in pool[:take])
    remaining = [row for row in records if tuple(prompt_ids(row[0])) not in selected_keys]
    rng.shuffle(remaining)
    selected.extend(remaining[:max(0, limit - len(selected))])
    rng.shuffle(selected)
    return selected


def train(hidden, seed, epochs, output_dir, issue_weight, max_examples=0, threads=1):
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    records = _stratified_limit(training_records(), max_examples, seed)
    validation = validation_records()
    xs, ys = prepare(records)
    counts = Counter(ys.tolist())
    weights = torch.tensor([max(counts.values()) / max(counts[i], 1)
                            for i in range(len(CLASSES))], dtype=torch.float32).sqrt()
    for label in (DIVISION, EMPTY_LIST, BOUNDS):
        weights[CLASSES.index(label)] *= issue_weight
    model = CodeGRUClassifier(hidden)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.003, weight_decay=0.0001)
    loss_fn = nn.CrossEntropyLoss(weight=weights)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    best_score = (-1.0, -1.0)
    best_epoch = 0
    started = perf_counter()
    print(f"hidden={hidden} parameters={sum(p.numel() for p in model.parameters())} "
          f"train={len(xs)} validation={len(validation)} classes={dict(counts)}", flush=True)
    for epoch in range(1, epochs + 1):
        model.train()
        permutation = torch.randperm(len(xs))
        for indexes in permutation.split(96):
            batch_x = [xs[i] for i in indexes.tolist()]
            lengths = torch.tensor([len(x) for x in batch_x], dtype=torch.long)
            batch_x = pad_sequence(batch_x, batch_first=True, padding_value=0)
            batch_y = ys[indexes]
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model(batch_x, lengths), batch_y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
        if epoch % 4 == 0 or epoch == 1:
            result = metrics(validation, predict(model, validation))
            accuracy = result["correct"] / max(result["total"], 1)
            # Select balanced quality first; use false-clears and false-alarms
            # as tie-breakers so an always-abstain model cannot win.
            f1 = sum(row["f1"] for row in result["classes"].values()) / len(CLASSES)
            safe_count = sum(answer == OK for _, answer in validation)
            false_alarm_rate = result["false_alarm"] / max(safe_count, 1)
            score = (f1 + accuracy, -result["false_clear_rate"], -false_alarm_rate)
            print(f"epoch={epoch} accuracy={accuracy:.4f} "
                  f"false_clear={result['false_clear']}/{result['issue_total']} "
                  f"macro_f1={f1:.4f} elapsed={perf_counter()-started:.1f}s", flush=True)
            if score > best_score:
                best_score, best_epoch = score, epoch
                torch.save({"state": model.state_dict(), "hidden": hidden,
                            "embedding": EMBEDDING, "vocabulary": len(ALPHABET),
                            "classes": CLASSES, "seed": seed, "epoch": epoch,
                            "issue_weight": issue_weight,
                            "training_records": len(xs), "class_counts": dict(counts)},
                           output_dir / "classifier_fp32.pt")
            elif epoch - best_epoch >= 48:
                break
    return best_epoch


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hidden", type=int, choices=(80, 96, 104, 112), default=96)
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--epochs", type=int, default=240)
    parser.add_argument("--issue-weight", type=float, choices=(1.0, 1.5, 2.0, 3.0), default=2.0)
    parser.add_argument("--max-examples", type=int, default=0,
                        help="Optional deterministic stratified cap for CPU experiments")
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    train(args.hidden, args.seed, args.epochs, args.output, args.issue_weight,
          args.max_examples, args.threads)
