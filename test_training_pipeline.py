"""Training-only checks; run with the CPU-PyTorch development environment."""
import unittest

import torch

from corpus_oracle import label
from thermoreply import prompt_ids
from train import length_bucket_batches, training_batch
from train_classifier import (training_records, validation_records, unsupported_examples,
                              wide_arithmetic_examples, randomized_long_list_examples,
                              _stratified_limit, CLASSES)


class TrainingPipelineTest(unittest.TestCase):
    def test_classifier_splits_are_token_disjoint(self):
        train = training_records()
        validation = validation_records()
        train_keys = {tuple(prompt_ids(source)) for source, _ in train}
        validation_keys = {tuple(prompt_ids(source)) for source, _ in validation}
        self.assertFalse(train_keys.intersection(validation_keys))

    def test_unknown_training_examples_match_independent_oracle(self):
        unsupported = unsupported_examples("train") + unsupported_examples("validation")
        self.assertGreaterEqual(len(unsupported), 4000)
        for source, expected in unsupported:
            with self.subTest(source=source):
                self.assertEqual(label(source), expected)

    def test_wide_integer_arithmetic_examples_match_oracle(self):
        examples = wide_arithmetic_examples("train") + wide_arithmetic_examples("validation")
        self.assertGreaterEqual(len(examples), 3000)
        for source, expected in examples:
            with self.subTest(source=source):
                self.assertEqual(label(source), expected)

    def test_randomized_long_list_examples_match_oracle_and_stay_disjoint(self):
        train = randomized_long_list_examples("train")
        validation = randomized_long_list_examples("validation")
        self.assertGreaterEqual(len(train), 90)
        self.assertGreaterEqual(len(validation), 90)
        train_keys = {tuple(prompt_ids(source)) for source, _ in train}
        validation_keys = {tuple(prompt_ids(source)) for source, _ in validation}
        self.assertFalse(train_keys.intersection(validation_keys))
        for source, expected in train + validation:
            with self.subTest(source=source):
                self.assertEqual(label(source), expected)

    def test_training_inputs_obey_device_limit(self):
        too_long = "result = " + " + ".join("1" for _ in range(240))
        inputs, targets, first, rows = training_batch([
            ("result = 3 / 0", "division by zero"), (too_long, "not sure")
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(inputs.shape[0], 1)
        self.assertEqual(targets.shape[0], 1)
        self.assertEqual(first.numel(), 1)

    def test_length_buckets_cover_each_training_row_once(self):
        lengths = torch.tensor([4, 90, 7, 20, 5, 100, 22, 8, 93])
        batches = length_bucket_batches(lengths, 3, torch.Generator().manual_seed(3))
        indexes = [int(index) for batch in batches for index in batch]
        self.assertEqual(sorted(indexes), list(range(len(lengths))))
        for batch in batches:
            self.assertEqual(list(lengths[batch].tolist()), sorted(lengths[batch].tolist()))

    def test_classifier_cpu_subset_is_deterministic_and_retains_each_class(self):
        rows = [(f"sample_{label}_{index}", label)
                for label in CLASSES for index in range(100)]
        first = _stratified_limit(rows, 100, seed=17)
        second = _stratified_limit(rows, 100, seed=17)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 100)
        self.assertEqual({label for _, label in first}, set(CLASSES))


if __name__ == "__main__":
    unittest.main()
