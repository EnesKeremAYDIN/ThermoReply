"""Tokenizer and Windows client for the ThermoReply Python review model."""

import argparse
import ast
import ctypes
from io import StringIO
import keyword
from pathlib import Path
from textwrap import dedent
import tokenize

ROOT = Path(__file__).resolve().parent
ARTIFACTS = ROOT / "artifacts"
PAD, BEGIN, ANSWER, END, UNKNOWN = range(5)
TEXT_ALPHABET = ("<pad>", "<begin>", "<answer>", "<end>", "<unknown>") + tuple(
    "abcdefghijklmnopqrstuvwxyzNTF0123456789 \n\t"
    "()[]{}:+-*/%=!<>,.;'&|^~@\\"
)
BUILTINS = {"len", "range", "print", "sum", "min", "max", "abs", "list", "append", "pop"}
CODE_NAMES = sorted(BUILTINS | set(keyword.kwlist))
IDENTIFIER_TOKENS = tuple(f"<name_{index}>" for index in range(8)) + ("<other_name>",)
BASE_ALPHABET = TEXT_ALPHABET + tuple(f"<{name}>" for name in CODE_NAMES) + IDENTIFIER_TOKENS

def _features():
    tokens = ["<structure>"]
    tokens.extend(f"<container_size_{n}>" for n in range(65))
    tokens.append("<container_size_many>")
    tokens.extend(f"<access_index_{n}>" for n in range(-64, 65))
    tokens.extend(f"<loop_delta_{n}>" for n in range(-16, 17))
    tokens.extend(("<access_index_low>", "<access_index_high>",
                   "<loop_delta_low>", "<loop_delta_high>"))
    return tuple(tokens)

OUTPUT_ALPHABET = BASE_ALPHABET
FEATURE_TOKENS = _features()
ALPHABET = BASE_ALPHABET + FEATURE_TOKENS
CHARACTER_IDS = {character: index for index, character in enumerate(ALPHABET)}
MAX_QUESTION = 192
MAX_ANSWER = 40
MAX_SOURCE = 1024
MAX_LINES = 3
GUIDANCE = "Enter one to three lines of Python code."
UNSURE = "not sure"
OK = "looks fine"
BOUNDS = "index out of range"
DIVISION = "division by zero"
EMPTY_LIST = "accessing an empty list"
REVIEW_OUTPUTS = {UNSURE, OK, BOUNDS, DIVISION, EMPTY_LIST}
UNSUPPORTED_FLOW = (ast.If, ast.IfExp, ast.While, ast.Try, ast.FunctionDef, ast.AsyncFunctionDef)
DIVISION_OPERATORS = (ast.Div, ast.FloorDiv, ast.Mod)


def encode(text):
    return [CHARACTER_IDS.get(character, UNKNOWN) for character in text]


def prompt_ids(source):
    """Compact Python names while preserving syntax and identifier identity."""
    tokens = tokenize.generate_tokens(StringIO(source).readline)
    names = {}
    ids = []
    for token in tokens:
        text = token.string
        if token.type == tokenize.NAME:
            if text not in CODE_NAMES:
                text = names.setdefault(text, IDENTIFIER_TOKENS[min(len(names), 8)])
            else:
                text = f"<{text}>"
            ids.append(CHARACTER_IDS[text])
            continue
        elif token.type == tokenize.STRING:
            text = "'s'"
        elif token.type == tokenize.INDENT:
            text = "\t"
        elif token.type == tokenize.DEDENT:
            continue
        elif token.type == tokenize.NEWLINE:
            text = "\n"
        elif token.type in (tokenize.COMMENT, tokenize.NL, tokenize.ENDMARKER):
            continue
        ids.extend(encode(text))
    if ids and ids[-1] == CHARACTER_IDS["\n"]:
        ids.pop()
    ids.extend(_structural_ids(source))
    return ids


def _integer(node):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        return node.value
    if (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
            and isinstance(node.operand, ast.Constant)
            and type(node.operand.value) is int):
        return -node.operand.value
    return None


def _loop_delta(node):
    if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id != "range":
        return None
    if not node.args:
        return None
    bound = node.args[0] if len(node.args) == 1 else node.args[1]
    if not isinstance(bound, ast.BinOp) or not isinstance(bound.left, ast.Call):
        return None
    call = bound.left
    if (not isinstance(call.func, ast.Name) or call.func.id != "len" or not call.args
            or not isinstance(call.args[0], ast.Name)):
        return None
    amount = _integer(bound.right)
    if amount is None:
        return None
    if isinstance(bound.op, ast.Sub):
        amount = -amount
    elif not isinstance(bound.op, ast.Add):
        return None
    return amount


def _structural_ids(source):
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    lengths = {}
    for statement in tree.body:
        if isinstance(statement, (ast.Assign, ast.AnnAssign)):
            value = statement.value
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            if isinstance(value, (ast.List, ast.Tuple)):
                for target in targets:
                    if isinstance(target, ast.Name):
                        lengths[target.id] = len(value.elts)

    features = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
            size = lengths.get(node.value.id)
            index = _integer(node.slice)
            if size is not None and index is not None:
                size_token = f"<container_size_{size}>" if size <= 64 else "<container_size_many>"
                index_token = (f"<access_index_{index}>" if -64 <= index <= 64 else
                               ("<access_index_low>" if index < -32 else "<access_index_high>"))
                features.extend((CHARACTER_IDS[size_token], CHARACTER_IDS[index_token]))
        elif isinstance(node, ast.For):
            delta = _loop_delta(node.iter)
            if delta is not None:
                token = (f"<loop_delta_{delta}>" if -16 <= delta <= 16 else
                         ("<loop_delta_low>" if delta < -8 else "<loop_delta_high>"))
                features.append(CHARACTER_IDS[token])
    return ([CHARACTER_IDS["<structure>"]] + features) if features else []


def decode(tokens):
    return "".join(
        ALPHABET[token] if UNKNOWN < token < len(TEXT_ALPHABET) else "Ã¯Â¿Â½" for token in tokens
    )


class WindowsModel:
    def __init__(self, path=ARTIFACTS / "thermoreply.dll"):
        self.library = ctypes.CDLL(str(path))
        self.generate = self.library.thermoreply_generate
        self.generate.argtypes = (
            ctypes.POINTER(ctypes.c_uint16),
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_size_t,
        )
        self.generate.restype = ctypes.c_size_t

    def ask(self, source):
        source = dedent(source).strip("\r\n")
        if len(source) > MAX_SOURCE or source.count("\n") >= MAX_LINES:
            return GUIDANCE
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            return GUIDANCE
        if not tree.body or all(
            isinstance(statement, ast.Expr) and isinstance(statement.value, (ast.Name, ast.Constant))
            for statement in tree.body
        ):
            return GUIDANCE
        # Parsing validates the input form only. No AST rule selects or repairs
        # a diagnosis: CLI and production BLE both expose the learned answer.
        return self.infer(source)

    def infer(self, source):
        tokens = prompt_ids(source)
        if not 1 <= len(tokens) <= MAX_QUESTION or UNKNOWN in tokens:
            raise ValueError(f"Use 1..{MAX_QUESTION} supported source tokens")
        prompt = (ctypes.c_uint16 * len(tokens))(*tokens)
        answer = (ctypes.c_uint8 * MAX_ANSWER)()
        count = self.generate(prompt, len(prompt), answer, len(answer))
        text = decode(answer[:count])
        return text if text and count < MAX_ANSWER and "Ã¯Â¿Â½" not in text else UNSURE


def main():
    parser = argparse.ArgumentParser(description="ThermoReply Python code reviewer")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("code", nargs="?", help="Example: result = total / 0")
    inputs.add_argument("--file", type=Path, help="Review a UTF-8 Python snippet from a file")
    args = parser.parse_args()
    model = WindowsModel()
    if args.file is not None:
        try:
            print(model.ask(args.file.read_text(encoding="utf-8-sig")))
        except (OSError, UnicodeError):
            parser.error(f"Could not read {args.file} as a UTF-8 file.")
        return
    if args.code is not None:
        print(model.ask(args.code))
        return
    print("Type or paste Python code. A blank line submits it. Type :quit to exit.")
    lines = []
    try:
        while True:
            line = input("... " if lines else "Code: ")
            if line == ":quit":
                break
            if line.strip():
                lines.append(line)
            elif lines:
                print(model.ask("\n".join(lines)))
                lines.clear()
    except (EOFError, KeyboardInterrupt):
        if lines:
            print(model.ask("\n".join(lines)))


if __name__ == "__main__":
    main()
