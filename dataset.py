"""Paired Python examples with disjoint program shapes across splits."""

from itertools import product

from thermoreply import BOUNDS, DIVISION, EMPTY_LIST, OK, UNSURE, prompt_ids

LOOPS = {
    "train": (
        "for i in range(len(items){extra}):\n    print(items[i])",
        "for j in range(0,len(values){extra}):\n    entry = values[j]",
        "for k in range(len(results){extra}):\n    item = results[k]",
        "for i in range(len(numbers){extra}):\n    total += numbers[i]",
        "for i in range(len(items){extra}):\n    output.append(items[i])",
        "for i in range(len(items){extra}):\n    result = items[i] + 2",
        "for i in range(len(items){extra}):\n    print(items[i] - 4)",
        "for i in range(len(items){extra}):\n    print(5 + items[i])",
        "for i in range(len(items){extra}):\n    output.append(abs(items[i]))",
        "for i in range(len(items){extra}): print(items[i])",
        "for i in range(0,len(items){extra},1):\n    print(items[i])",
    ),
    "validation": (
        "for i in range(0,len(xs){extra}):\n    print(xs[i])",
        "for j in range(len(numbers){extra}):\n    result.append(numbers[j]+3)",
    ),
    "test": (
        "for i in range(len(digits){extra}):\n    print(digits[i]+1)",
        "for pos in range(0,len(rows){extra},1):\n    seen.append(rows[pos])",
        "for k in range(len(points){extra}):\n    b = (points[k])",
        "for pos in range(len(labels){extra}):\n    seen.append(str(labels[pos]))",
    ),
}
DIVISIONS = {
    "train": (
        "result = {a} {op} {b}",
        "print({a} {op} {b})",
        "result = total {op} {b}",
        "result = ({a} {op} {b}) + 1",
        "print(total {op} {b})",
        "total = {a}\nresult = total {op} {b}",
        "result = ({a}) {op} ({b})",
    ),
    "validation": (
        "result = 1 + ({a} {op} {b})",
        "total = {a}\nprint(total {op} {b})",
    ),
    "test": (
        "print(-{a} {op} {b})",
        "result = ({a} + 1) {op} {b}",
        "total = {a}\nresult = (total {op} {b})",
    ),
}
LISTS = {
    "train": (
        "items = [{values}]\nprint(items[{index}])",
        "entries = [{values}]\nfirst = entries[{index}]",
        "data = [{values}]\nentry = data[{index}] + 1",
        "values = [{values}]; print(values[{index}])",
        "items = [{values}]\nitems[{index}] = 2",
        "numbers = [{values}]\nprint(numbers[{index}]+3)",
        "numbers = [{values}]\nprint(numbers[{index}]-7)",
        "values = [{values}]\nproduct = values[{index}]*3",
        "items = [{values}]\nprint(2*items[{index}])",
        "items = [{values}]\nprint(items[{index}]*4)",
        "items = [{values}]\nprint(3-items[{index}])",
        "items = [{values}]\nprint(4+items[{index}])",
        "items = [{values}]\nprint((items[{index}])-2)",
        "items = [{values}]\nprint(items[{index}]+7)",
        "items = [{values}]\nprint((items[{index}]))",
        "items = [{values}]\nentry = 3 - items[{index}]",
        "items = [{values}]\nentry = (items[{index}]) + 6",
        "items = [{values}]\nentry = abs(items[{index}])",
        "items = [{values}]\nentry = items[{index}] - 2",
        "items = [{values}]\nentry = (items[{index}] * 4)",
        "items = [{values}]; entry = items[{index}] + 2",
        "items = [{values}]; entry = abs(items[{index}])",
        "items = [{values}]; entry = (items[{index}])",
        "items = [{values}]; print(items[{index}]-5)",
        "items = [{values}]; entry = items[{index}]; print(entry)",
        "items = [{values}]\nentry = items[{index}]\nprint(entry)",
    ),
    "validation": (
        "items = [{values}]\nprint(abs(items[{index}]))",
        "items = [{values}]\noutput.append(items[{index}])",
        "items = [{values}]\nprint(1 - (items[{index}]))",
        "items = [{values}]\nentry = (items[{index}] + 9)",
        "items = [{values}]; entry = 6 - items[{index}]",
    ),
    "test": (
        "samples = [{values}]\nprint(samples[{index}] * 2)",
        "rows = [{values}]\ntop = (rows[{index}])",
        "items = [{values}]; result = items[{index}]",
    ),
}
FRESH_LISTS = (
    "a = [{values}]\nprint(10-a[{index}])",
    "a = [{values}]\nprint((a[{index}])+8)",
)
ROBUST_LISTS = (
    "a = [{values}]\nprint(not a[{index}])",
    "a = [{values}]\nprint(2 + (a[{index}] * 3))",
    "a = [{values}]; result = (a[{index}],)",
    "a = [{values}]\nprint([a[{index}]])",
    "a = [{values}]\nresult = abs(-a[{index}])",
    "a = [{values}]\nresult = 2 * (a[{index}] - 1)",
    "a = [{values}]\nresult = (a[{index}] == 3)",
    "a = [{values}]\nprint(a[({index})])",
    "a = [{values}]\nprint(-a[{index}])",
    "a = [{values}]\nresult = 1 + abs(a[{index}])",
)
UNKNOWN = {
    "train": (
        "print(message)",
        "message = 'hello'\nprint(message)",
        "answer = len(items)",
        "word = 'hi'\nprint(word.upper())",
        "for i in range(len(items) + 1):\n    print(i)",
        "for i in range(0, len(items) + 2):\n    print(i)",
        "for i in range(len(items) + 1):\n    output.append(i)",
        "for i in range(len(items)+1):\n    print(other[i])",
        "items = []\nprint(len(items))",
        "items = []\nprint(items)",
        "items = []\nitems.append(1)",
        "items = []\nif items:\n    print(items[0])",
        "items = [1]\nprint(items[4])",
        "items = [1,2]\nanswer = items[3]",
        "print(sorted(items))",
        "point = values[0]",
        "print(values[0])",
        "print(values[-1])",
        "result = a / b",
        "print(a / divisor)",
        "result = a // b",
        "result = a % b",
        "total = 0\nprint(total)",
        "x = x + 1",
        "result = 2 ** 3",
        "x = 1\ny = 0\nprint(y)",
        "print(settings['key'])",
        "text = 'word'\nprint(text.replace('w','m'))",
        "def hello():\n    return 'hello'",
        "def double(x):\n    return x * 2",
        "a = {1,2,3}\nprint(a)",
        "if a == 0:\n    print(a)",
        "print([1,2,3])",
        "result = f(8, 0)",
        "result = 3 * 0",
        "print(3 + 0)",
        "print(0)",
        "print(1)",
        "print(3)",
        "result = None",
        "print(range(len(items) + 1))",
        "for i in range(len(items)):\n    print(i)",
        "items = []\nfor i in range(len(items)):\n    print(items[i])",
    ),
    "validation": (
        "print(len(items) + 1)",
        "items = []\nprint(sum(items))",
        "result = (10 / divisor)",
        "print(items[2])",
        "answer = 0 * sum(points)",
        "for i in range(len(items) + 3):\n    print(i)",
    ),
    "test": (
        "print(min(points))",
        "print(nums[0] + 2)",
        "items = []\nprint(bool(items))",
        "print(result // divisor)",
        "x = len(rows) + 1",
        "for i in range(0, len(items) + 1):\n    output.append(i)",
        "items = []\nif items:\n    first = items[0]",
        "message = 'hello'",
    ),
}


def pairs(split):
    for template, offset in product(LOOPS[split], (1, 2, 3)):
        yield (template.format(extra=f"+{offset}"), BOUNDS), (template.format(extra=""), OK)
        if split == "train":
            yield (template.format(extra=f"+{offset}"), BOUNDS), (
                template.format(extra=f"-{offset}"), OK,
            )
    numbers = {"train": (2, 4, 6, 8, 10, 12), "validation": (5, 14), "test": (7, 11, 18)}
    for template, operator, number in product(DIVISIONS[split], ("/", "//", "%"), numbers[split]):
        denominator = number % 5 + 1
        yield (template.format(a=number, op=operator, b=0), DIVISION), (
            template.format(a=number, op=operator, b=denominator), OK,
        )
    for template, index, values in product(LISTS[split], (0, -1), ("1", "4,5", "7,8,9")):
        yield (template.format(values="", index=index), EMPTY_LIST), (
            template.format(values=values, index=index), OK,
        )


def examples(split):
    records = [example for pair in pairs(split) for example in pair]
    records.extend((source, UNSURE) for source in UNKNOWN[split])
    by_prompt = {}
    for source, answer in records:
        prompt = tuple(prompt_ids(source))
        if prompt in by_prompt:
            if by_prompt[prompt][1] != answer:
                raise ValueError(f"Conflicting labels for {source!r}")
        else:
            by_prompt[prompt] = (source, answer)
    return list(by_prompt.values())


def fresh_list_pairs():
    for template, index in product(FRESH_LISTS, (0, -1)):
        yield (template.format(values="", index=index), EMPTY_LIST), (
            template.format(values="4,8", index=index), OK,
        )


def robust_list_pairs():
    for template, index in product(ROBUST_LISTS, (0, -1)):
        yield (template.format(values="", index=index), EMPTY_LIST), (
            template.format(values="3,9", index=index), OK,
        )
