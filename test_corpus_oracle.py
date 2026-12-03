"""Independent bounded AST oracle for the expanded arithmetic/index corpus.

This test interprets a small, explicit AST subset. It never compiles or executes
source and never calls the trained model. Corpus construction labels and neural
predictions are not used to compute the oracle's expected result.
"""
import ast
import math
import operator
import unittest

from model_data import corpus
from thermoreply import DIVISION, EMPTY_LIST, BOUNDS, OK


class UnsupportedExpression(ValueError):
    pass


class EmptyListAccess(IndexError):
    pass


class BoundedOracle:
    BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
              ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
              ast.Mod: operator.mod}

    def __init__(self):
        self.variables = {}
        self.steps = 0

    def bounded(self, value):
        if isinstance(value, (int, float)):
            if not math.isfinite(value) or abs(value) > 10**9:
                raise UnsupportedExpression('Numeric resource bound')
        elif isinstance(value, (list, tuple)):
            if len(value) > 32:
                raise UnsupportedExpression('Container resource bound')
        elif value is not None:
            raise UnsupportedExpression('Unsupported value type')
        return value

    def expression(self, node):
        self.steps += 1
        if self.steps > 256:
            raise UnsupportedExpression('Evaluation step bound')
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return self.bounded(node.value)
        if isinstance(node, ast.Name) and node.id in self.variables:
            return self.variables[node.id]
        if isinstance(node, (ast.List, ast.Tuple)):
            if len(node.elts) > 32:
                raise UnsupportedExpression('Container resource bound')
            values = [self.expression(item) for item in node.elts]
            return tuple(values) if isinstance(node, ast.Tuple) else values
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            value = self.expression(node.operand)
            return self.bounded(-value if isinstance(node.op, ast.USub) else +value)
        if isinstance(node, ast.BinOp) and type(node.op) in self.BINARY:
            left, right = self.expression(node.left), self.expression(node.right)
            if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
                raise UnsupportedExpression('Only numeric arithmetic is allowed')
            return self.bounded(self.BINARY[type(node.op)](left, right))
        if isinstance(node, ast.Subscript):
            value, index = self.expression(node.value), self.expression(node.slice)
            if not isinstance(value, (list, tuple)) or not isinstance(index, int):
                raise UnsupportedExpression('Only constant container indexing is allowed')
            if not value:
                raise EmptyListAccess('Empty container')
            return value[index]
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq):
            return self.expression(node.left) == self.expression(node.comparators[0])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if node.func.id == 'abs' and len(node.args) == 1:
                return self.bounded(abs(self.expression(node.args[0])))
            if node.func.id == 'print':
                for argument in node.args:
                    self.expression(argument)
                return None
        raise UnsupportedExpression(type(node).__name__)

    def classify(self, source):
        if len(source) > 2048:
            raise UnsupportedExpression('Source size bound')
        tree = ast.parse(source)
        if sum(1 for _ in ast.walk(tree)) > 256:
            raise UnsupportedExpression('AST node bound')
        try:
            for statement in tree.body:
                if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                    self.variables[statement.targets[0].id] = self.expression(statement.value)
                elif isinstance(statement, ast.Expr):
                    self.expression(statement.value)
                else:
                    raise UnsupportedExpression(type(statement).__name__)
        except ZeroDivisionError:
            return DIVISION
        except EmptyListAccess:
            return EMPTY_LIST
        except IndexError:
            return BOUNDS
        return OK


class IndependentCorpusOracle(unittest.TestCase):
    def test_all_arithmetic_and_indexing_labels_match_independent_semantics(self):
        counts = {}
        mismatches = []
        for split, records in corpus().items():
            counts[split] = 0
            for row in records:
                if row['family'] not in ('arithmetic', 'indexing'):
                    continue
                observed = BoundedOracle().classify(row['source'])
                counts[split] += 1
                if observed != row['expected']:
                    mismatches.append((split, row['source'], row['expected'], observed))
        self.assertGreater(sum(counts.values()), 7000, counts)
        self.assertEqual(mismatches, [], f'{len(mismatches)} label mismatches: {mismatches[:10]}')

    def test_oracle_handles_negative_index_and_empty_vs_bounds(self):
        cases = [('a = [2]\nprint(a[-1])', OK),
                 ('a = [2]\nprint(a[-2])', BOUNDS),
                 ('a = []\nprint(a[-1])', EMPTY_LIST),
                 ('print(7 / (1 - 1))', DIVISION)]
        for source, expected in cases:
            with self.subTest(source=source):
                self.assertEqual(BoundedOracle().classify(source), expected)

    def test_oracle_rejects_calls_attributes_and_unbounded_programs(self):
        for source in ["__import__('os').system('echo forbidden')", 'while True: pass',
                       'print((1).__class__)', 'a = [1] * 999999999', 'a = 10 ** 100000']:
            with self.subTest(source=source), self.assertRaises(UnsupportedExpression):
                BoundedOracle().classify(source)


if __name__ == '__main__':
    unittest.main()
