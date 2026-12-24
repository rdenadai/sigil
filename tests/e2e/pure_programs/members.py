"""Random programs that hide an effect behind what a protocol, a bound or a generic base class promises.

The members of the protocols have function types with and without `& {}`, and defaults that can have an effect. Classes
extend a generic class with a bound, and override a generic method. Each part says `pure` or `& {}` at random, so most
programs start with promises that some class does not keep.
"""

from __future__ import annotations

import random

from tests.e2e.pure_programs.calls import PURE, WEAK, Program

HEADER = """let N0: int32 = 1
let seen: list[int32] = []
fn inc(x: int32) -> int32:
    return x + 1
fn noisy(x: int32) -> int32:
    print(x)
    return x
fn count(x: int32) -> int32:
    N0 := N0 + x
    return x
fn grow(xs: list[int32]) -> int32:
    xs.append(1)
    return 1
class Quiet:
    pub fn size(self) -> int32:
        return 1
    pub fn to_string(self) -> string:
        return 'q'
    pub static fn make() -> int32:
        return 1
class Loud:
    pub fn size(self) -> int32:
        print('!')
        return 1
    pub fn to_string(self) -> string:
        N0++
        return 'l'
    pub static fn make() -> int32:
        seen.append(2)
        return 1
"""
FUNCTIONS = ("inc", "inc", "noisy", "count")
DEFAULTS = ("1", "inc(1)", "noisy(1)", "count(1)", "N0", "grow(seen)", "grow([1])")
OBJECTS = ("Quiet", "Quiet", "Loud")


class MemberGenerator:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.program = Program(HEADER.splitlines())

    def line(self, indent: int, text: str, instead: str | None = None) -> None:
        if instead is not None:
            self.program.instead[len(self.program.lines) + 1] = "    " * indent + instead
        self.program.lines.append("    " * indent + text)

    def mark(self) -> str:
        return "pure " if self.random.random() < 0.6 else ""

    def clause(self) -> str:
        return PURE if self.random.random() < 0.6 else WEAK

    # What the protocols ask for, and the classes that may have it.

    def functions(self) -> None:
        """A protocol with function types, `Fit` with the same types, and classes with their own."""
        own = self.clause(), self.clause(), self.clause()
        pure_run = self.mark()
        parent = self.random.random() < 0.5
        self.line(0, "protocol Held:" if parent else "protocol Fun:")
        self.line(1, f"f: {own[0]}")
        if parent:
            self.line(0, "protocol Fun(Held):")
        self.line(1, f"{self.mark()}fn pick(self) -> ({own[1]})")
        self.line(1, f"{pure_run}fn run(self, g: {own[2]}) -> int32")
        for name in ("Fit", "F0", "F1", "F2"):
            kinds = own if name == "Fit" else tuple(self.random.choice((kind, self.clause())) for kind in own)
            self.line(0, f"class {name}:")
            given = self.random.choice(FUNCTIONS)
            self.line(1, f"pub f: {kinds[0]} = {given if name != 'Fit' else 'inc'}", f"pub f: {kinds[0]} = inc")
            self.line(1, f"pub fn pick(self) -> ({kinds[1]}):")
            self.line(2, f"return {self.random.choice(FUNCTIONS) if name != 'Fit' else 'inc'}", "return inc")
            self.line(1, f"pub fn run(self, g: {kinds[2]}) -> int32:")
            self.line(2, f"return {self.random.choice(('g(1)', '1')) if name != 'Fit' else '1'}")

    def defaults(self) -> None:
        """A protocol whose method has defaults, and one that extends it."""
        self.line(0, "protocol Def:")
        first, second = (self.random.choice(DEFAULTS) for _ in range(2))
        self.line(1, f"{self.mark()}fn m(self, xs: list[int32], x: int32 = {first}, y: int32 = {second}) -> int32")
        self.line(1, f"{self.mark()}fn put(self, xs: list[int32], x: int32 = grow(xs)) -> int32")
        self.line(1, f"{self.mark()}fn text(self, x: string = `{{{self.random.choice(OBJECTS)}()}}`) -> string")
        self.line(0, "protocol Child(Def):")
        self.line(1, "fn size(self) -> int32")
        self.line(0, "protocol Maker:")
        self.line(1, f"static {self.mark()}fn build(x: int32 = {self.random.choice(DEFAULTS)}) -> int32")
        self.line(0, "class D0:")
        for head, result in (
            ("fn m(self, xs: list[int32], x: int32, y: int32) -> int32", "x + y"),
            ("fn put(self, xs: list[int32], x: int32) -> int32", "x"),
            ("fn text(self, x: string) -> string", "x"),
            ("fn size(self) -> int32", "1"),
            ("static fn build(x: int32) -> int32", "x"),
        ):
            self.line(1, f"pub {head}:")
            self.line(2, f"return {result}")

    def bounded(self) -> None:
        """Generic classes with a bound, and classes that extend them with a type argument."""
        self.line(0, "protocol Sized:")
        self.line(1, f"{self.mark()}fn size(self) -> int32")
        self.line(0, "protocol Plain:")
        self.line(1, f"{self.mark()}fn size(self) -> int32")
        self.line(0, "protocol Texty:")
        self.line(1, f"{self.mark()}fn to_string(self) -> string")
        self.line(0, "protocol Made:")
        self.line(1, f"static {self.mark()}fn make() -> int32")
        for index in range(3):
            bound, call = self.random.choice(
                (
                    ("Sized", "self.item.size()"),
                    ("Plain & Sized", "self.item.size()"),
                    ("Made", "T.make()"),
                    ("Texty", "`{self.item}`.len()"),
                )
            )
            kind = "int64" if "len" in call else "int32"
            self.line(0, f"class Box{index}[T: {bound}]:")
            self.line(1, "pub item: T")
            self.line(1, "fn new(item: T):")
            self.line(2, "self.item = item")
            self.line(1, f"pub pure fn total{index}(self) -> {kind}:")
            self.line(2, f"return {call}")
            base = f"Box{index}"
            if self.random.random() < 0.4:
                self.line(0, f"class Mid{index}[U: {bound}](Box{index}[U]):")
                self.line(1, "fn new(item: U):")
                self.line(2, "super(item)")
                base = f"Mid{index}"
            given = self.random.choice(OBJECTS)
            self.line(0, f"class B{index}({base}[{given}]):")
            self.line(1, "fn new():")
            self.line(2, f"super({given}())")

    def shapes(self) -> None:
        """An abstract generic method, and overrides that show the value that the call gives."""
        self.line(0, "abstract class Shape:")
        self.line(1, "pub pure fn show[U](self, item: U) -> string:")
        self.line(2, "pass")
        for index in range(2):
            name = self.random.choice("UV")
            self.line(0, f"class S{index}(Shape):")
            head = f"fn show[{name}](self, item: {name}) -> string:"
            self.line(1, f"pub override {self.mark()}{head}", f"pub override pure {head}")
            self.line(2, f"return {self.random.choice(('`{item}`', 'string([item])', 'string(1)'))}", "return 's'")

    # The functions that can be pure.

    def candidate(self, name: str) -> None:
        pick = self.random.choice
        arguments: tuple[str, ...]
        kind = pick(("fun", "fun", "def", "def", "box", "box", "shape", "static"))
        result, instead = "int32", "1"
        if kind == "fun":
            head = pick(("(p: Fun", "[T: Fun](p: T"))
            body = pick(("f(1)", "f(2)", "g(1)", "p.run(inc)", "p.run(noisy)", "p.run(f)"))
            arguments = (f"{pick(('F0', 'F1', 'F2'))}()",)
        elif kind == "def":
            head = pick(("(p: Def", "(p: Child", "[T: Def](p: T", "[T: Child](p: T", "[T: Child & Maker](p: T"))
            head += ", xs: list[int32]"
            body = pick(
                ("p.m(xs)", "p.m(xs, 1)", "p.m(xs, y=1)", "p.m(xs, 1, 2)", "p.put(xs)", "p.put([1])", "p.text()")
            )
            arguments = "D0()", "[1]"
        elif kind == "static":
            head, body, arguments = "[T: Maker](p: T", pick(("T.build()", "T.build(2)")), ("D0()",)
        elif kind == "box":
            index = pick("012")
            head, body, arguments = f"(p: B{index}", f"p.total{index}()", (f"B{index}()",)
            result = "string"
        else:
            head, body = "(p: Shape", f"p.show({pick((*OBJECTS, 'Quiet'))}())"
            arguments = (f"S{pick('01')}()",)
        if body == "p.text()" or kind == "shape":
            result, instead = "string", "'1'"
        elif kind == "box":
            body, instead = f"string({body})", "'1'"
        self.line(0, f"pure fn {name}{head}) -> {result}:")
        if body in {"f(1)", "f(2)", "p.run(f)"}:
            self.line(1, "let f = p.f")
        elif body == "g(1)":
            self.line(1, "let g = p.pick()")
        self.line(1, f"return {body}", f"return {instead}")
        self.program.instead_first.add(len(self.program.lines))
        self.program.candidates[name] = list(arguments), result

    def main(self) -> None:
        self.line(0, "fn world(xs: list[int32]) -> None:")
        self.line(1, "print(`{N0} {seen} {xs}`)")
        self.line(0, "fn main() -> None:")
        for name, (arguments, _) in self.program.candidates.items():
            for attempt in "12":
                self.line(1, f"let xs_{name}_{attempt} = [1]")
                holder = f"p_{name}_{attempt}"
                self.line(1, f"let {holder} = {arguments[0]}")
                given = holder + (f", xs_{name}_{attempt}" if len(arguments) > 1 else "")
                self.line(1, f"print('#before {name}')")
                self.line(1, f"world(xs_{name}_{attempt})")
                self.line(1, f"print('#call {name}')")
                fitting = f"let r_{name}_{attempt} = {name}(Fit())" if arguments[0][0] == "F" else None
                self.line(1, f"let r_{name}_{attempt} = {name}({given})", fitting)
                self.line(1, f"print('#after {name}')")
                self.line(1, f"world(xs_{name}_{attempt})")
                self.line(1, f"print('#result {name}')")
                self.line(1, f"print(r_{name}_{attempt})")
                self.line(1, f"print('#churn {name}')")
                self.line(1, "N0 := N0 + 3")

    def generate(self) -> Program:
        self.functions()
        self.defaults()
        self.bounded()
        self.shapes()
        for letter in "abcdefghijkl":
            self.candidate(f"t{letter}")
        self.main()
        return self.program


__all__ = ["MemberGenerator"]
