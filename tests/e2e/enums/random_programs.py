"""Random programs with enum values, and what a Python model says that they print.

A model value is a tuple: the variant and its fields. Python lists stand for Sigil lists, which are shared; a field
of a variant takes a copy, because a variant never changes.
"""

from __future__ import annotations

from random import Random
from typing import Any

HEADER = """enum Item:
    Num { value: int32 }
    Text { text: string }
    Pair { left: Item, right: Item }
    Many { items: list[Item] }
    Maybe { inner: Option[Item] }
    Empty

fn pass_on(item: Item) -> Item:
    return item

fn swap(item: Item) -> Item:
    return match item:
        Pair { left, right } => Item.Pair { left: right, right: left }
        other => other

"""
FIELDS = {
    "Num": ("value",),
    "Text": ("text",),
    "Pair": ("left", "right"),
    "Many": ("items",),
    "Maybe": ("inner",),
    "Empty": (),
}
VARIANTS = list(FIELDS)


def show(value: Any) -> str:
    if isinstance(value, list):
        return f"[{', '.join(map(show, value))}]"
    if not isinstance(value, tuple):
        return str(value)
    name, *fields = value
    written = ", ".join(f"{field}: {show(item)}" for field, item in zip(FIELDS[name], fields, strict=True))
    return f"{name} {{ {written} }}" if fields else name


class RandomProgram:
    def __init__(self, seed: int) -> None:
        self.random = Random(seed)
        self.functions: list[str] = []
        self.body: list[str] = []
        self.output: list[str] = []
        self.items: dict[str, Any] = {}
        self.lists: dict[str, list[Any]] = {}
        self.count = 0
        for _ in range(3):
            self.declare(*self.value(2))
        for _ in range(14):
            self.step()
        for name, value in [*self.items.items(), *self.lists.items()]:
            self.print(name, value)

    def source(self) -> str:
        return (
            HEADER + "".join(self.functions) + "fn main() -> None:\n" + "".join(f"    {line}\n" for line in self.body)
        )

    def name(self, prefix: str) -> str:
        self.count += 1
        return f"{prefix}{self.count}"

    def print(self, code: str, value: Any) -> None:
        self.body.append(f"print({code})")
        self.output.append(show(value))

    def declare(self, code: str, value: Any) -> None:
        name = self.name("v")
        self.body.append(f"let {name} = {code}")
        self.items[name] = value

    # Values.

    def value(self, depth: int) -> tuple[str, Any]:
        """Return the source of an expression and its value in the model."""
        choice = self.random.randrange(10)
        if self.items and choice < 3:
            name = self.random.choice(list(self.items))
            return name, self.items[name]
        if choice == 3:
            code, value = self.value(depth - 1) if depth > 0 else self.value(0)
            return f"pass_on({code})", value
        if choice == 4 and depth > 0:
            code, value = self.value(depth - 1)
            return f"swap({code})", ("Pair", value[2], value[1]) if value[0] == "Pair" else value
        variant = self.random.choice(VARIANTS if depth > 0 else ["Num", "Text", "Empty"])
        if variant == "Empty":
            return "Item.Empty", ("Empty",)
        parts = [self.field(field, depth) for field in FIELDS[variant]]
        written = ", ".join(f"{field}: {code}" for field, (code, _) in zip(FIELDS[variant], parts, strict=True))
        return f"Item.{variant} {{ {written} }}", (variant, *(value for _, value in parts))

    def field(self, field: str, depth: int) -> tuple[str, Any]:
        number = self.random.randrange(5)
        if field == "value":
            return str(number), number
        if field == "text":
            return self.random.choice([(f"`t{{{number}}}`", f"t{number}"), (f"'t{number}'", f"t{number}")])
        if field == "items":
            if self.lists and self.random.random() < 0.5:
                name = self.random.choice(list(self.lists))
                return name, list(self.lists[name])
            parts = [self.value(depth - 1) for _ in range(self.random.randrange(3))]
            return f"[{', '.join(code for code, _ in parts)}]", [value for _, value in parts]
        if field == "inner" and self.random.random() < 0.3:
            return "None", None
        return self.value(depth - 1)

    # Statements.

    def step(self) -> None:
        action = self.random.randrange(8)
        if action == 0:
            self.declare(*self.value(3))
        elif action == 1:
            name = self.random.choice(list(self.items))
            code, value = self.value(2)
            self.body.append(f"{name} := {code}")
            self.items[name] = value
        elif action == 2:
            name = self.name("l")
            parts = [self.value(1) for _ in range(self.random.randrange(1, 3))]
            if self.lists and self.random.random() < 0.4:
                other = self.random.choice(list(self.lists))
                self.body.append(f"let {name} = {other}")
                self.lists[name] = self.lists[other]
            else:
                self.body.append(f"let {name}: list[Item] = [{', '.join(code for code, _ in parts)}]")
                self.lists[name] = [value for _, value in parts]
        elif action == 3 and self.lists:
            name = self.random.choice(list(self.lists))
            code, value = self.value(2)
            self.body.append(f"{name}.append({code})")
            self.lists[name].append(value)
        elif action == 4:
            (left, first), (right, second) = self.value(2), self.value(2)
            self.print(f"{left} == {right}", "true" if first == second else "false")
        else:
            self.match()

    def match(self) -> None:
        """Print the arm that a value selects, in a function with random patterns that cover every variant."""
        function = self.name("f")
        code, value = self.value(3)
        arms = []
        for _ in range(self.random.randrange(4)):
            pattern, test = self.pattern(self.random.choice([name for name in VARIANTS if FIELDS[name]]), 2)
            guard = self.random.random() < 0.2
            arms.append((f"{pattern} if label.len() > 9" if guard else pattern, (lambda _: None) if guard else test))
        for variant in self.random.sample(VARIANTS, len(VARIANTS)):
            whole = f"Item.{variant}" if self.random.random() < 0.5 else variant
            arms.append((whole, lambda item, variant=variant: "" if item[0] == variant else None))
        lines, expected = [], None
        for index, (pattern, test) in enumerate(arms):
            bound = self.random.random() < 0.3 and " if " not in pattern
            suffix = " as whole" if bound else ""
            lines.append(f"        {pattern}{suffix} => `{index} {'{whole}' if bound else '{label}'}`\n")
            if expected is None and test(value) is not None:
                expected = f"{index} {show(value) if bound else 'm'}"
        assert expected is not None
        self.functions.append(
            f"fn {function}(item: Item, label: string) -> string:\n    return match item:\n{''.join(lines)}\n"
        )
        self.print(f"{function}({code}, 'm')", expected)

    def pattern(self, variant: str, depth: int) -> tuple[str, Any]:
        """Return a pattern that does not cover its variant, and a test: it returns None for a value without match."""
        prefix = self.random.choice(["", "Item."])
        if variant == "Num":
            low = self.random.randrange(4)
            choice = self.random.choice([(f"{low}..={low + 1}", {low, low + 1}), (f"{low} or 9", {low, 9})])
            return f"{prefix}Num {{ value: {choice[0]} }}", self.fields(variant, [lambda item: item in choice[1]])
        if variant == "Text":
            text = f"t{self.random.randrange(5)}"
            return f"{prefix}Text {{ text: '{text}' }}", self.fields(variant, [lambda item: item == text])
        if variant == "Many":
            if self.random.random() < 0.5:
                return f"{prefix}Many {{ items: [] }}", self.fields(variant, [lambda item: item == []])
            code, test = self.nested(depth)
            return (
                f"{prefix}Many {{ items: [{code}, ...{self.name('rest')}] }}",
                self.fields(variant, [lambda item: bool(item) and test(item[0])]),
            )
        if variant == "Maybe":
            if self.random.random() < 0.4:
                return f"{prefix}Maybe {{ inner: None }}", self.fields(variant, [lambda item: item is None])
            code, test = self.nested(depth)
            return f"{prefix}Maybe {{ inner: {code} }}", self.fields(variant, [lambda i: i is not None and test(i)])
        code, test = self.nested(depth)
        if self.random.random() < 0.5:
            return f"{prefix}Pair {{ right: {code} }}", self.fields(variant, [lambda _: True, test])
        other, other_test = self.nested(depth)
        return f"{prefix}Pair {{ left: {other}, right: {code} }}", self.fields(variant, [other_test, test])

    def nested(self, depth: int) -> tuple[str, Any]:
        variant = self.random.choice(VARIANTS)
        if variant == "Empty" or depth == 0 or self.random.random() < 0.3:
            code, test = variant, self.fields(variant, [])
        else:
            code, test = self.pattern(variant, depth - 1)
        return code, lambda item: test(item) is not None

    @staticmethod
    def fields(variant: str, tests: list[Any]) -> Any:
        def test(value: Any) -> str | None:
            if value[0] != variant:
                return None
            return "" if all(check(item) for check, item in zip(tests, value[1:], strict=False)) else None

        return test
