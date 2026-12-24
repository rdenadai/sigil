"""Random programs whose pure functions show values, and call them through protocols and joined bounds.

What the text of an object does depends on its real class, which a base, a protocol, a list or a type parameter hides.
Each program gives its classes other `to_string`, `size` and `make`, and its protocols other `pure` marks.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from tests.e2e.pure_programs.calls import Program

HEADER = """class Leaf:
    pub xs: list[int32] = [0]
let seen: list[int32] = []
fn show(xs: list[int32]) -> None:
    for x in xs:
        print(x)
    print('.')
"""
# Statements that a method can start with.
EFFECTS = ("print('!')", "seen.append(1)", "self.leaf.xs.append(4)")
PLAIN_CLASSES = ("Word", "Sub", "Low", "Other")
# The classes that a value of each type can have.
CLASSES = {
    "Word": ("Word", "Sub", "Low"),
    "Sub": ("Sub", "Low"),
    "Low": ("Low",),
    "Other": ("Other",),
    "Duo": ("Duo",),
    "Box[Word]": ("Box[Word]",),
    "Box[int32]": ("Box[int32]",),
    **dict.fromkeys(("Measured", "Child", "Texty", "Grand", "Stringable"), (*PLAIN_CLASSES, "Duo", "Box[Word]")),
}
PROTOCOLS = ("Measured", "Child", "Texty", "Grand", "Stringable")
HOLDERS = ("list[{}]", "map[string, {}]", "Option[{}]", "Union[int32, {}]")
BOUNDS = (
    "Measured",
    "Child",
    "Grand",
    "Measured & Texty",
    "Texty & Measured",
    "Child & Stringable",
    "Measured & Child",
)


class TextGenerator:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.program = Program(HEADER.splitlines())
        # The generic functions that a candidate can call, and whether each needs an object.
        self.helpers: list[tuple[str, bool]] = []
        # How often a method has an effect. A program with few of them has more functions that stay pure.
        self.danger = self.random.choice((0.05, 0.15, 0.3))
        self.names = 0

    def line(self, indent: int, text: str) -> None:
        self.program.lines.append("    " * indent + text)

    def name(self) -> str:
        self.names += 1
        return f"v{self.names}"

    def mark(self) -> str:
        return "pure " if self.random.random() < 0.5 else ""

    # Classes and protocols.

    def method(self, head: str, results: tuple[str, ...], *, effects: tuple[str, ...] = EFFECTS) -> None:
        self.line(1, head)
        if self.random.random() < self.danger:
            self.line(2, self.random.choice(effects))
        self.line(2, f"return {self.random.choice(results)}")

    def methods(self, texts: tuple[str, ...], *, known: set[str], static: bool = True) -> set[str]:
        """Add some methods to a class that gets the known ones from its base."""
        added = set(known)
        for name, kind, results in (("to_string", "string", texts), ("size", "int64", ("self.leaf.xs.len()", "1"))):
            if self.random.random() < 0.6 or name == "size" and name not in known:
                override = "override " if name in known else ""
                self.method(f"pub {override}fn {name}(self) -> {kind}:", results)
                added.add(name)
        if static:
            self.method("pub static fn make() -> int64:", ("1", "2"), effects=EFFECTS[:2])
        return added

    def classes(self) -> None:
        known: dict[str, set[str]] = {}
        for name, base in (("Word", ""), ("Sub", "Word"), ("Low", "Sub"), ("Other", "")):
            self.line(0, f"class {name}({base}):" if base else f"class {name}:")
            self.line(1, f"pub {'leaf' if not base else name.lower()}: Leaf = Leaf()")
            texts = "'w'", "`{self.leaf.xs}`", "`{self.leaf}`"
            known[name] = self.methods(texts, known=known.get(base, set()), static=not base)
        self.line(0, "class Duo:")
        self.line(1, "pub leaf: Leaf = Leaf()")
        self.line(1, f"pub word: Word = {self.random.choice(CLASSES['Word'])}()")
        self.line(1, f"pub words: list[Word] = [{self.random.choice(CLASSES['Word'])}()]")
        self.methods(("'d'", "`{self.word}`", "string(self.words)", "`{self.leaf}`"), known=set())
        self.line(0, "class Box[T]:")
        self.line(1, "pub leaf: Leaf = Leaf()")
        self.line(1, "pub item: T")
        self.line(1, "fn new(item: T):")
        self.line(2, "self.item = item")
        self.methods(("'b'", "`{self.item}`", "string([self.item])"), known=set())
        self.line(0, "fn boxed(item: Word) -> Box[Word]:")
        self.line(1, "return Box(item)")

    def protocols(self) -> None:
        self.line(0, "protocol Measured:")
        self.line(1, f"{self.mark()}fn size(self) -> int64")
        self.line(0, "protocol Child(Measured):")
        self.line(1, f"{self.mark()}fn size(self) -> int64" if self.random.random() < 0.5 else "...")
        self.line(0, "protocol Texty(Stringable):")
        self.line(1, f"{self.mark()}fn to_string(self) -> string")
        self.line(0, "protocol Grand(Child, Texty):")
        self.line(1, "...")
        self.line(0, "protocol Maker:")
        self.line(1, f"static {self.mark()}fn make() -> int64")

    def generics(self) -> None:
        bodies = ("`{x}`", "string(x)", "string([x])", "`{Box[T](x)}`")
        for index in range(7):
            name, bound = f"h{index}", self.random.choice(BOUNDS)
            if index < 3:
                head, result = f"{name}[T](x: T) -> string", self.random.choice(bodies)
            elif index == 3:
                head, result = f"{name}[T: Maker](x: T) -> string", "string(T.make())"
            else:
                head = f"{name}[T: {bound}](x: T) -> string"
                result = self.random.choice(("string(x.size())", "`{x} {x.size()}`"))
            known = [other for other, needs_object in self.helpers if not needs_object]
            if known and index != 3 and self.random.random() < 0.3:
                result = f"{self.random.choice(known)}(x)"
            self.line(0, f"{self.mark()}fn {head}:")
            self.line(1, f"return {result}")
            self.helpers.append((name, index >= 3))

    # The functions that can be pure.

    def kind(self) -> str:
        kind = self.random.choice(tuple(CLASSES))
        if self.random.random() < 0.3 and kind != "Box[int32]":
            # A union cannot hold a protocol value.
            return self.random.choice(HOLDERS[:-1] if kind in PROTOCOLS else HOLDERS).format(kind)
        return kind

    @staticmethod
    def new(kind: str) -> str:
        return {"Box[Word]": "boxed(Sub())", "Box[int32]": "Box(1)"}.get(kind, f"{kind}()")

    def text(self, name: str, kind: str) -> str:
        """An expression that shows a value or calls one of its methods."""
        options = [f"string({name})", f"`<{{{name}}}>`", f"string([{name}])", f"string({{'k': {name}}})"]
        options += [f"{helper}({name})" for helper, needs_object in self.helpers if not needs_object]
        if kind in CLASSES:
            if kind not in PROTOCOLS:
                options += [f"{name}.to_string()", f"string({name}.size())"]
                options += [f"{helper}({name})" for helper, needs_object in self.helpers if needs_object] * 2
            elif kind in {"Measured", "Child", "Grand"}:
                options += [f"string({name}.size())"] * 3
            if kind in {"Texty", "Grand", "Stringable"}:
                options += [f"{name}.to_string()"] * 2
        return self.random.choice(options)

    def function(self, name: str) -> None:
        parameters = [self.kind() for _ in range(self.random.randrange(1, 4))]
        names = {f"p{index}": kind for index, kind in enumerate(parameters)}
        self.line(0, f"pure fn {name}({', '.join(f'{key}: {kind}' for key, kind in names.items())}) -> string:")
        self.line(1, "let result: list[string] = []")
        own: dict[str, str] = {}
        for _ in range(self.random.randrange(1, 4)):
            self.random.choice((self.show_one, self.show_one, self.make_one))(names, own)
        self.line(1, "return string(result.len())")
        self.program.candidates[name] = parameters, "string"

    def show_one(self, names: dict[str, str], own: dict[str, str]) -> None:
        shown = self.random.choice(list({**names, **own}))
        self.line(1, f"result.append({self.text(shown, {**names, **own}[shown])})")

    def make_one(self, names: dict[str, str], own: dict[str, str]) -> None:
        """A new object, which can get a part of a parameter, and can change after that."""
        kind = self.random.choice((*PLAIN_CLASSES, "Duo", "Box[Word]"))
        name = self.name()
        self.line(1, f"let {name} = {self.new(kind)}")
        given = [key for key, known in names.items() if known in CLASSES and known not in PROTOCOLS]
        steps: list[Callable[[], None]] = [lambda: self.line(1, f"result.append({self.text(name, kind)})")]
        if given and self.random.random() < 0.5:
            source = self.random.choice(given)
            part = self.random.choice((f"{source}.leaf", f"{source}.leaf.xs"))
            steps.append(lambda: self.line(1, f"{name}.{part.partition('.')[2]} := {part}"))
        if self.random.random() < 0.3:
            steps.append(lambda: self.line(1, f"{name}.leaf.xs.append(2)"))
        self.random.shuffle(steps)
        for step in steps:
            step()
        own[name] = kind

    # The program that checks what a pure function promises.

    def main(self) -> None:
        self.line(0, "fn main() -> None:")
        for name, (parameters, _) in self.program.candidates.items():
            shown: list[str] = ["seen"]
            for index, kind in enumerate(parameters):
                inner = next((known for known in CLASSES if kind.endswith((f"[{known}]", f" {known}]"))), None)
                held = inner is not None and kind not in CLASSES
                real = self.random.choice(CLASSES[inner if held and inner is not None else kind])
                argument = f"{name}_{index}"
                item = f"{argument}_item" if held else argument
                self.line(1, f"let {item} = {self.new(real)}")
                shown.append(f"{item}.leaf.xs")
                shown += [f"{item}.word.leaf.xs", f"{item}.words.get(0).leaf.xs"] if real == "Duo" else []
                shown += [f"{item}.item.leaf.xs"] if real == "Box[Word]" else []
                if held:
                    text = {"l": f"[{item}]", "m": f"{{'a': {item}}}"}.get(kind[0], item)
                    self.line(1, f"let {argument}: {kind} = {text}")
            arguments = ", ".join(f"{name}_{index}" for index in range(len(parameters)))
            for step in ("before", "after"):
                if step == "after":
                    self.line(1, f"print('#call {name}')")
                    self.line(1, f"let {name}_result = {name}({arguments})")
                self.line(1, f"print('#{step} {name}')")
                for path in shown:
                    self.line(1, f"show({path})")
            self.line(1, f"print('#done {name}')")

    def generate(self) -> Program:
        self.classes()
        self.protocols()
        self.generics()
        for index in range(12):
            self.function(f"t{index}")
        self.main()
        return self.program


__all__ = ["TextGenerator"]
