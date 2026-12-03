"""Train a character GRU on CPU and save the best validation checkpoint."""

import argparse
from collections import Counter, defaultdict
from time import perf_counter

import torch
from torch import nn
from torch.nn.utils.rnn import pad_sequence

from thermoreply import (
    ALPHABET, ANSWER, ARTIFACTS, BEGIN, END, MAX_ANSWER, PAD, decode, encode, prompt_ids,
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
        self.output = nn.Linear(hidden, len(ALPHABET))

    def forward(self, tokens, state=None):
        hidden, state = self.gru(self.embedding(tokens), state)
        return self.output(hidden), state


def training_batch(records):
    inputs, targets = [], []
    first_targets = []
    for question, answer in records:
        prefix = [BEGIN, *prompt_ids(question), ANSWER]
        response = [*encode(answer), END]
        inputs.append(torch.tensor(prefix + response[:-1]))
        targets.append(torch.tensor([PAD] * (len(prefix) - 1) + response))
        first_targets.append(len(prefix) - 1)
    return (pad_sequence(inputs, batch_first=True), pad_sequence(targets, batch_first=True),
            torch.tensor(first_targets))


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


def train(epochs, threads, hidden=HIDDEN):
    torch.set_num_threads(threads)
    torch.manual_seed(SEED)
    model = CharacterGRU(hidden)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.004)
    loss_fn = nn.CrossEntropyLoss(ignore_index=PAD, reduction="none")
    records = examples("train")
    inputs, targets, first_targets = training_batch(records)
    answer_counts = Counter(answer for _, answer in records)
    example_weights = torch.tensor([answer_counts[answer] ** -0.5 for _, answer in records])
    validation_questions, validation_answers = zip(*examples("validation"))
    order_rng = torch.Generator().manual_seed(SEED)
    checkpoint = ARTIFACTS / "model_fp32.pt"
    ARTIFACTS.mkdir(exist_ok=True)
    best = -1
    started = perf_counter()
    print(f"train={len(records)} validation={len(validation_answers)} vocab={len(ALPHABET)} "
          f"parameters={sum(p.numel() for p in model.parameters()):,}", flush=True)
    for epoch in range(1, epochs + 1):
        model.train()
        for indices in torch.randperm(len(inputs), generator=order_rng).split(128):
            optimizer.zero_grad(set_to_none=True)
            logits, _ = model(inputs[indices])
            batch_targets = targets[indices]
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
                torch.save({
                    "state": model.state_dict(),
                    "epoch": epoch,
                    "validation_correct": correct,
                    "validation_total": len(validation_answers),
                    "training_seconds": round(perf_counter() - started, 2),
                    "torch_version": str(torch.__version__),
                    "seed": SEED,
                }, checkpoint)
            if correct == len(validation_answers):
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--epochs", type=int, default=320)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--hidden", type=int, choices=(32, 48), default=HIDDEN)
    args = parser.parse_args()
    train(args.epochs, args.threads, args.hidden)
