"""Fine-tune a GRU with a straight-through fake-quantized recurrent matrix."""
import argparse
from collections import Counter
from pathlib import Path
from time import perf_counter

import torch
from torch import nn
from torch.nn.utils import parametrize

from train import CharacterGRU, length_bucket_batches, predict, training_batch
from train_classifier import training_records, validation_records
from thermoreply import PAD


class RowwiseFakeQuant(nn.Module):
    """Simulate the signed per-row INT4 weights used by the device exporter."""
    def forward(self, weight):
        maximum = 7
        scales = weight.detach().abs().amax(dim=1, keepdim=True).clamp_min(1e-9) / maximum
        quantized = (weight / scales).round().clamp(-maximum, maximum) * scales
        return weight + (quantized - weight).detach()


def finetune(checkpoint_path, output, epochs=36, seed=2718, learning_rate=0.00008,
             patience=12, threads=2):
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=True)
    hidden = checkpoint["state"]["gru.weight_hh_l0"].shape[1]
    model = CharacterGRU(hidden)
    model.load_state_dict(checkpoint["state"])
    parametrize.register_parametrization(model.gru, "weight_hh_l0", RowwiseFakeQuant())

    records = training_records()
    inputs, targets, first_targets, records = training_batch(records)
    lengths = inputs.ne(PAD).sum(dim=1)
    counts = Counter(answer for _, answer in records)
    weights = torch.tensor([
        counts[answer] ** -0.5 * (1.5 if answer in
        ("division by zero", "accessing an empty list", "index out of range") else 1.0)
        for _, answer in records
    ])
    validation = validation_records()
    questions, expected = zip(*validation)
    batches_rng = torch.Generator().manual_seed(seed)
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=0.0)
    loss_fn = nn.CrossEntropyLoss(ignore_index=PAD, reduction="none")
    destination = Path(output)
    destination.mkdir(parents=True, exist_ok=True)
    best, best_epoch, started = -1, 0, perf_counter()
    for epoch in range(1, epochs + 1):
        model.train()
        for indexes in length_bucket_batches(lengths, 128, batches_rng):
            width = int(lengths[indexes].max())
            batch_inputs, batch_targets = inputs[indexes, :width], targets[indexes, :width]
            optimizer.zero_grad(set_to_none=True)
            logits, _ = model(batch_inputs)
            losses = loss_fn(logits.flatten(0, 1), batch_targets.flatten()).reshape_as(batch_targets)
            mean_loss = losses.sum() / batch_targets.ne(PAD).sum()
            first_loss = losses.gather(1, first_targets[indexes, None]).flatten()
            batch_weights = weights[indexes]
            loss = 0.5 * (mean_loss + (first_loss * batch_weights).sum() / batch_weights.sum())
            loss.backward()
            optimizer.step()
        if epoch % 2 == 0 or epoch == 1:
            model.eval()
            guesses = predict(model, questions)
            correct = sum(a == b for a, b in zip(guesses, expected))
            print(f"epoch={epoch} val={correct}/{len(expected)} elapsed={perf_counter()-started:.1f}s", flush=True)
            if correct > best:
                best, best_epoch = correct, epoch
                parametrize.remove_parametrizations(model.gru, "weight_hh_l0", leave_parametrized=True)
                torch.save({"state": model.state_dict(), "epoch": epoch,
                            "validation_correct": correct, "validation_total": len(expected),
                            "training_examples": len(records), "seed": seed,
                            "fake_quant": "rowwise signed INT4 on GRU recurrent matrix"},
                           destination / "model_fp32.pt")
                parametrize.register_parametrization(model.gru, "weight_hh_l0", RowwiseFakeQuant())
            if epoch - best_epoch >= patience:
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=36)
    parser.add_argument("--seed", type=int, default=2718)
    parser.add_argument("--learning-rate", type=float, default=0.00008)
    parser.add_argument("--patience", type=int, default=12)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    finetune(args.checkpoint, args.output, args.epochs, args.seed,
             args.learning_rate, args.patience, args.threads)
