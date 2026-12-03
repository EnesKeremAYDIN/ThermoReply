import unittest

from thermoreply import GUIDANCE, UNSURE, WindowsModel, prompt_ids


class WindowsDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = WindowsModel()

    def test_loop_bound_changes_the_answer(self):
        normal = "for index in range(len(scores)):\n    print(scores[index])"
        faulty = normal.replace("len(scores)", "len(scores) + 1")
        # Loop analysis is outside the model's narrow trained task; abstention
        # is acceptable for the safe example, but it must not label it faulty.
        self.assertIn(self.model.infer(normal), ("looks fine", UNSURE))
        self.assertEqual(self.model.infer(faulty), "index out of range")

    def test_literal_changes_the_answer(self):
        for code, expected in (
            ("result = total / 0", "division by zero"),
            ("result = total / 2", "looks fine"),
            ("items = []\nprint(items[0])", "accessing an empty list"),
            ("items = [4]\nprint(items[0])", "looks fine"),
        ):
            with self.subTest(code=code):
                self.assertEqual(self.model.ask(code), expected)

    def test_ignores_identifier_spelling(self):
        self.assertEqual(prompt_ids("result = total / 0"), prompt_ids("answer=amount/0"))

    def test_list_literal_changes_review_inside_expression(self):
        for expression in ("10-items[0]", "(items[-1])+8"):
            with self.subTest(expression=expression):
                empty = f"items = []\nprint({expression})"
                filled = f"items = [4,8]\nprint({expression})"
                self.assertEqual(self.model.infer(empty), "accessing an empty list")
                self.assertEqual(self.model.infer(filled), "looks fine")

    def test_noncoding_and_unknown_inputs(self):
        for text in ("america", "34", "hello", "for k in"):
            with self.subTest(text=text):
                self.assertEqual(self.model.ask(text), GUIDANCE)
        for source in ("print(message)", "print(numbers[0] + 2)",
                       "print(total // divisor)", "items = []\nif items:\n    first = items[0]"):
            with self.subTest(source=source):
                self.assertEqual(self.model.ask(source), self.model.infer(source))

    def test_semantic_ast_guards_do_not_repair_neural_answers(self):
        # A deterministic stub demonstrates that AST shape cannot override a
        # valid neural response, including arithmetic and conditional syntax.
        model = WindowsModel()
        model.infer = lambda source: "learned diagnostic"
        for source in ("print(7 / (1-1))", "if enabled: print(7/0)"):
            self.assertEqual(model.ask(source), "learned diagnostic")


if __name__ == "__main__":
    unittest.main()
