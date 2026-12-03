"""Train a character GRU on CPU and save the best validation checkpoint."""

import argparse
import hashlib
from collections import Counter, defaultdict
from time import perf_counter
from pathlib import Path

import torch
from torch import nn
from torch.nn.utils.rnn import pad_sequence

from thermoreply import (
    ALPHABET, OUTPUT_ALPHABET, ANSWER, ARTIFACTS, BEGIN, END, MAX_ANSWER, MAX_QUESTION, PAD, decode, encode, prompt_ids,
)
from dataset import examples

EMBEDDING = 16
HIDDEN = 48
SEED = 7


class CharacterGRU(nn.Module):
    def __init__(self, hidden=HIDDEN):
        super().__init__()
        self.embedding = nn.Embedding(len(ALPHABET), EMBEDDING, padding_idx=PAD)
        self.gru = nn.GRU(EMBEDDING, hidden, batch_first=True)
        self.output = nn.Linear(hidden, len(OUTPUT_ALPHABET))

    def forward(self, tokens, state=None):
        hidden, state = self.gru(self.embedding(tokens), state)
        return self.output(hidden), state


def training_batch(records):
    inputs, targets = [], []
    first_targets = []
    usable_records = []
    for question, answer in records:
        question_tokens = prompt_ids(question)
        if (not 1 <= len(question_tokens) <= MAX_QUESTION or
                any(token < 5 or token >= len(ALPHABET) for token in question_tokens)):
            continue
        prefix = [BEGIN, *question_tokens, ANSWER]
        response = [*encode(answer), END]
        inputs.append(torch.tensor(prefix + response[:-1]))
        targets.append(torch.tensor([PAD] * (len(prefix) - 1) + response))
        first_targets.append(len(prefix) - 1)
        usable_records.append((question, answer))
    return (pad_sequence(inputs, batch_first=True), pad_sequence(targets, batch_first=True),
            torch.tensor(first_targets), usable_records)


def length_bucket_batches(lengths, batch_size, generator, bucket_multiplier=16):
    """Shuffle examples, then group similar lengths to avoid padded GRU work."""
    order = torch.randperm(len(lengths), generator=generator)
    batches = []
    for bucket in order.split(batch_size * bucket_multiplier):
        sorted_bucket = bucket[torch.argsort(lengths[bucket])]
        batches.extend(sorted_bucket.split(batch_size))
    if not batches:
        return []
    batch_order = torch.randperm(len(batches), generator=generator).tolist()
    return [batches[index] for index in batch_order]


@torch.inference_mode()
def predict(model, questions):
    groups = defaultdict(list)
    result = [None] * len(questions)
    for index, question in enumerate(questions):
        prefix = [BEGIN, *prompt_ids(question), ANSWER]
        groups[len(prefix)].append((index, prefix))
    for group in groups.values():
        indices, prefixes = zip(*group)
        logits, state = model(torch.tensor(prefixes))
        generated = []
        finished = torch.zeros(len(group), dtype=torch.bool)
        for _ in range(MAX_ANSWER):
            token = logits[:, -1].argmax(dim=-1)
            generated.append(token)
            finished |= token == END
            if finished.all():
                break
            logits, state = model(token[:, None], state)
        for index, tokens in zip(indices, torch.stack(generated, dim=1).tolist()):
            if END in tokens:
                tokens = tokens[:tokens.index(END)]
            result[index] = decode(tokens)
    return result


def train(epochs, threads, hidden=HIDDEN, seed=SEED, output=None, expanded=False,
          issue_weight=1.0, init_checkpoint=None, learning_rate=0.004, broad=False, patience=24):
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    model = CharacterGRU(hidden)
    init_checkpoint_sha256 = None
    if init_checkpoint:
        digest = hashlib.sha256()
        with Path(init_checkpoint).open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        init_checkpoint_sha256 = digest.hexdigest()
        initial = torch.load(init_checkpoint, map_location="cpu", weights_only=True)
        model.load_state_dict(initial["state"])
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate)
    loss_fn = nn.CrossEntropyLoss(ignore_index=PAD, reduction="none")
    records = examples("train")
    if broad:
        from train_classifier import training_records
        records = training_records()
    elif expanded:
        from model_data import expanded_examples
        records = expanded_examples("train")
    inputs, targets, first_targets, records = training_batch(records)
    if not records:
        raise ValueError("Training corpus has no inputs within the device token limit")
    input_lengths = inputs.ne(PAD).sum(dim=1)
    answer_counts = Counter(answer for _, answer in records)
    example_weights = torch.tensor([
        answer_counts[answer] ** -0.5 * (issue_weight if answer in
        ("division by zero", "accessing an empty list", "index out of range") else 1.0)
        for _, answer in records
    ])
    if expanded or broad:
        from train_classifier import validation_records
        validation_data = validation_records()
    else:
        validation_data = examples("validation")
    validation_questions, validation_answers = zip(*validation_data)
    order_rng = torch.Generator().manual_seed(seed)
    target = Path(output) if output else ARTIFACTS
    target.mkdir(parents=True,exist_ok=True)
    checkpoint = target / "model_fp32.pt"
    ARTIFACTS.mkdir(exist_ok=True)
    best = -1
    best_epoch = 0
    started = perf_counter()
    print(f"train={len(records)} validation={len(validation_answers)} vocab={len(ALPHABET)} "
          f"parameters={sum(p.numel() for p in model.parameters()):,}", flush=True)
    for epoch in range(1, epochs + 1):
        model.train()
        for indices in length_bucket_batches(input_lengths, 128, order_rng):
            optimizer.zero_grad(set_to_none=True)
            batch_length = int(input_lengths[indices].max())
            batch_inputs = inputs[indices, :batch_length]
            batch_targets = targets[indices, :batch_length]
            logits, _ = model(batch_inputs)
            token_losses = loss_fn(logits.flatten(0, 1), batch_targets.flatten())
            token_losses = token_losses.reshape_as(batch_targets)
            mean_loss = token_losses.sum() / batch_targets.ne(PAD).sum()
            # The five expected answers start with distinct characters.
            first_losses = token_losses.gather(1, first_targets[indices, None]).flatten()
            weights = example_weights[indices]
            loss = 0.5 * (mean_loss + (first_losses * weights).sum() / weights.sum())
            loss.backward()
            optimizer.step()
        if epoch % 4 == 0 or epoch in (1, epochs):
            model.eval()
            predictions = predict(model, validation_questions)
            correct = sum(a == b for a, b in zip(predictions, validation_answers))
            print(f"epoch={epoch} loss={loss.item():.4f} "
                  f"validation={correct}/{len(validation_answers)} "
                  f"elapsed={perf_counter() - started:.1f}s", flush=True)
            if correct > best:
                best = correct
                best_epoch = epoch
                torch.save({
                    "state": model.state_dict(),
                    "epoch": epoch,
                    "validation_correct": correct,
                    "validation_total": len(validation_answers),
                    "training_seconds": round(perf_counter() - started, 2),
                    "torch_version": str(torch.__version__),
                    "seed": seed,
                    "expanded": expanded,
                    "training_examples": len(records),
                    "init_checkpoint_sha256": init_checkpoint_sha256,
                }, checkpoint)
            if correct == len(validation_answers):
                break
            if epoch - best_epoch >= patience:
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=320)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--hidden", type=int, choices=(32, 48, 64, 80, 88, 96, 104, 112), default=HIDDEN)
    parser.add_argument("--seed",type=int,default=7)
    parser.add_argument("--output",default=None)
    parser.add_argument("--expanded",action="store_true")
    parser.add_argument("--issue-weight",type=float,choices=(1.0,1.5,2.0),default=1.0)
    parser.add_argument("--init",type=Path,default=None)
    parser.add_argument("--learning-rate",type=float,default=0.001)
    parser.add_argument("--broad",action="store_true")
    parser.add_argument("--patience",type=int,default=24)
    args = parser.parse_args()
    train(args.epochs, args.threads, args.hidden,args.seed,args.output,args.expanded,
          args.issue_weight,args.init,args.learning_rate,args.broad,args.patience)
