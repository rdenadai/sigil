"""Random programs that try to hide an effect in a function that is declared pure.

Each candidate starts as `pure fn` and loses the word when the analyzer rejects it. The program then calls every
function that stayed pure twice with equal arguments, and runs all the impure code of the program in between. A pure
function must print nothing, leave its arguments and the module as they were, and give the same result both times.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass, field

# The types of the values that a program passes around.
NUMBER = "int32"
LIST = "list[int32]"
NESTED = "list[list[int32]]"
WEAK = "Callable[int32, int32]"
PURE = "Callable[int32, int32] & {}"
GIVES = "Callable[int32, list[int32]] & {}"
STORE = "list[Callable[int32, int32]]"
TAKES = "Callable[list[int32], list[int32], int32]"
CLASSES = ("A", "B", "D", "E")
PROTOCOLS = ("Val", "PureVal")
PARAMETERS = (
    LIST,
    LIST,
    NESTED,
    WEAK,
    PURE,
    PURE,
    GIVES,
    STORE,
    "A",
    "B",
    "D",
    "Val",
    "PureVal",
    "Keep",
    "Hold",
    "Duo",
)
KINDS = (NUMBER, LIST, NESTED, WEAK, PURE, GIVES, STORE, TAKES, *CLASSES, *PROTOCOLS, "Hold", "Keep", "Duo", "Made")
RESULTS = (NUMBER, NUMBER, LIST, LIST, NESTED, "A", GIVES, "Duo", "Duo")

HEADER = """effect Ask:
    fn ask() -> int32:
        ...
effect Give:
    fn give(xs: list[int32]) -> list[int32]:
        ...
protocol Val:
    fn m0(self, x: int32) -> int32
    fn m1(self, xs: list[int32]) -> list[int32]
protocol PureVal:
    pure fn m0(self, x: int32) -> int32
    pure fn m1(self, xs: list[int32]) -> list[int32]
let G0: list[int32] = [1, 2]
let G1: list[int32] = [5]
let N0: int32 = 3
let GG: list[list[int32]] = [[6], [3]]
fn size(xs: list[int32]) -> int32:
    let n: int32 = 0
    for x in xs:
        n += 1
    return n
fn show(xs: list[int32]) -> None:
    for x in xs:
        print(x)
    print('.')
fn show_all(xs: list[list[int32]]) -> None:
    for x in xs:
        show(x)
    print(';')
fn inc(x: int32) -> int32:
    return (x + 1) % 1000
fn same(x: int32) -> int32:
    return x
fn noisy(x: int32) -> int32:
    print(x)
    return x
fn count(x: int32) -> int32:
    N0 := (N0 + 1) % 1000
    return (x + N0) % 1000
fn fresh(x: int32) -> list[int32]:
    return [x]
fn give(x: int32) -> list[int32]:
    return G1
let GF: Callable[int32, int32] = inc
class S:
    pub static items: list[int32] = [7]
class Hold:
    pub f: Callable[int32, int32] = inc
class Plain:
    pub fn m0(self, x: int32) -> int32:
        return x
    pub fn m1(self, xs: list[int32]) -> list[int32]:
        return xs
class Keep:
    pub xs: list[int32]
    pub fn new(self, xs: list[int32]):
        self.xs = xs
class Duo:
    pub a: Keep = Keep([1])
    pub b: Keep = Keep([2])
let K0: Keep = Keep([3])
fn same_list(xs: list[int32]) -> list[int32]:
    return xs
fn same_keep(k: Keep) -> Keep:
    return k
fn first_grows(a: list[int32], b: list[int32]) -> int32:
    a.append(1)
    return size(b)
fn second_grows(b: list[int32], a: list[int32]) -> int32:
    a.append(1)
    return size(b)
fn none_grows(b: list[int32], a: list[int32]) -> int32:
    return (size(a) + size(b)) % 1000
"""


@dataclass
class Program:
    """The lines of a program. A line that the analyzer rejects is replaced by its other text."""

    lines: list[str] = field(default_factory=list)
    instead: dict[int, str] = field(default_factory=dict)
    candidates: dict[str, tuple[list[str], str]] = field(default_factory=dict)
    # Lines that get their other text when a function that they call does not keep its promise.
    instead_first: set[int] = field(default_factory=set)

    def text(self) -> str:
        return "\n".join(self.lines) + "\n"


class Generator:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.program = Program(HEADER.splitlines())
        # What the code at the current point can call: a name, its parameters and its result.
        self.functions: list[tuple[str, list[str], str]] = []
        self.methods = 0
        self.names = 0
        self.depth = 0
        self.can_make = False

    # Text.

    def line(self, indent: int, text: str, instead: str | None = None) -> None:
        if instead is not None:
            self.program.instead[len(self.program.lines) + 1] = "    " * indent + instead
        self.program.lines.append("    " * indent + text)

    def name(self, prefix: str = "v") -> str:
        self.names += 1
        return f"{prefix}{self.names}"

    def pick(self, *options: Callable[[], str]) -> str:
        return self.random.choice(options)()

    # Expressions.

    def value(self, kind: str, names: dict[str, str]) -> str:
        """An expression of a type. Two expressions deep, only names and literals are left."""
        known = [name for name, own in names.items() if own == kind]
        if known and self.random.random() < 0.55:
            return self.random.choice(known)
        self.depth += 1
        try:
            return self.make(kind, names) if self.depth < 4 else self.simple(kind, names)
        finally:
            self.depth -= 1

    def simple(self, kind: str, names: dict[str, str]) -> str:
        known = [name for name, own in names.items() if own == kind]
        if known and self.random.random() < 0.7:
            return self.random.choice(known)
        plain = {
            NUMBER: ("1", "2", "3"),
            LIST: ("[4]", "[8, 9]", "[1]", "G0", "G1"),
            NESTED: ("[[1], [2]]", "GG", "[G0, [3]]"),
            WEAK: ("inc", "same", "inc", "noisy", "count", "GF"),
            PURE: ("inc", "same", "inc", "noisy", "count"),
            GIVES: ("fresh", "give"),
            STORE: ("[inc, same]", "[inc, noisy]"),
            "Hold": ("Hold()",),
            "Keep": ("Keep([4])", "Keep(G0)", "K0"),
            "Duo": ("Duo()",),
            "Made": ("Made()",),
            TAKES: ("first_grows", "second_grows", "none_grows"),
        }
        if kind in CLASSES:
            return f"{self.random.choice(CLASSES[CLASSES.index(kind) :] if kind != 'B' else ('B', 'E'))}()"
        if kind in PROTOCOLS:
            return f"{self.random.choice(CLASSES)}()"
        return self.random.choice(plain[kind])

    def call(self, kind: str, names: dict[str, str]) -> str:
        """Call a function of the program with this result."""
        found = [item for item in self.functions if item[2] == kind]
        if not found:
            return self.simple(kind, names)
        name, parameters, _ = self.random.choice(found)
        return f"{name}({', '.join(self.value(parameter, names) for parameter in parameters)})"

    def make(self, kind: str, names: dict[str, str]) -> str:
        def value(part: str) -> str:
            return self.value(part, names)

        def of(*kinds: str) -> list[str]:
            return [name for name, own in names.items() if own in kinds]

        options: list[Callable[[], str]] = [lambda: self.simple(kind, names), lambda: self.call(kind, names)]
        objects = of(*CLASSES, *PROTOCOLS)
        if kind == NUMBER:
            options += [lambda: f"(({value(NUMBER)} + {value(NUMBER)}) % 1000)", lambda: f"size({value(LIST)})"]
            options += [lambda: "N0"]
            options += [lambda name=name: f"{name}({value(NUMBER)})" for name in of(WEAK, PURE) for _ in "12"]
            options += [lambda name=name: f"{name}.n" for name in of(*CLASSES, "Made")]
            options += [lambda name=name: f"{name}({value(LIST)}, {value(LIST)})" for name in of(TAKES) for _ in "123"]
            options += [lambda name=name: f"{name}.m0({value(NUMBER)})" for name in objects if self.methods > 0]
            if objects and self.methods > 0:
                options += [lambda: f"through({self.random.choice(objects)}, {value(NUMBER)})"]
        elif kind == LIST:
            options += [lambda: f"[{value(NUMBER)}, {value(NUMBER)}]", lambda: f"[...{value(LIST)}]"]
            options += [lambda: "S.items", lambda: f"({value(NUMBER)} > 2 ? {value(LIST)} : {value(LIST)})"]
            options += [lambda name=name: f"{name}.get(0)" for name in of(NESTED)]
            options += [lambda name=name: f"{name}({value(NUMBER)})" for name in of(GIVES) for _ in "12"]
            options += [lambda name=name: f"{name}.xs" for name in of(*CLASSES, "Keep") for _ in "12"]
            options += [lambda name=name: f"{name}.{self.random.choice('ab')}.xs" for name in of("Duo") for _ in "12"]
            options += [lambda name=name: f"{name}.l" for name in of("Made")]
            options += [lambda name=name: f"{name}.m1({value(LIST)})" for name in objects if self.methods > 1]
        elif kind == NESTED:
            options += [lambda: f"[{value(LIST)}, {value(LIST)}]"] * 2
        elif kind == STORE:
            options += [lambda: f"[{value(WEAK)}, {value(WEAK)}]"]
        elif kind in {WEAK, PURE}:
            options += [lambda: f"lambda q: int32 -> int32 => {self.value(NUMBER, {**names, 'q': NUMBER})}"] * 2
            options += [lambda name=name: f"{name}.get(0)" for name in of(STORE) if kind == WEAK]
            options += [lambda name=name: f"{name}.f" for name in of("Hold") if kind == WEAK]
        elif kind == GIVES:
            options += [lambda: f"lambda q: int32 -> list[int32] => {self.value(LIST, {**names, 'q': NUMBER})}"] * 2
        elif kind == "Keep":
            options += [lambda: f"Keep({value(LIST)})"] * 2
            options += [lambda name=name: f"{name}.{self.random.choice('ab')}" for name in of("Duo") for _ in "12"]
            options += [lambda name=name: f"{name}.k" for name in of("Made")]
        elif kind == TAKES:
            options += [lambda: f"({value(NUMBER)} > 2 ? {value(TAKES)} : {value(TAKES)})"] * 3
        return self.pick(*options)

    # Statements.

    def block(self, indent: int, names: dict[str, str], count: int) -> None:
        names = dict(names)
        for _ in range(count):
            self.statement(indent, names)

    def declare(self, indent: int, names: dict[str, str], kind: str, instead: str | None = None) -> None:
        name = self.name()
        text = self.value(kind, names)
        self.line(indent, f"let {name}: {kind} = {text}", f"let {name}: {kind} = {instead or self.safe(kind)}")
        names[name] = kind

    @staticmethod
    def safe(kind: str) -> str:
        """An expression without an effect that nothing can reject."""
        if kind in {*CLASSES, *PROTOCOLS}:
            return "Plain()" if kind in PROTOCOLS else f"{kind}()"
        return {
            NUMBER: "1",
            LIST: "[4]",
            NESTED: "[[1], [2]]",
            WEAK: "inc",
            PURE: "inc",
            GIVES: "fresh",
            STORE: "[inc, same]",
            "Hold": "Hold()",
            "Keep": "Keep([4])",
            "Duo": "Duo()",
            "Made": "1",
            TAKES: "none_grows",
        }[kind]

    def statement(self, indent: int, names: dict[str, str]) -> None:
        def of(*kinds: str) -> list[str]:
            return [name for name, own in names.items() if own in kinds]

        def write(text: str) -> Callable[[], None]:
            return lambda: self.line(indent, text, "inc(1)")

        kinds = (NUMBER, LIST, LIST, LIST, NESTED, WEAK, PURE, GIVES, STORE, "Hold", "Keep", "Duo", "Duo", TAKES)
        kinds += ("Made",) if self.can_make else ()
        kinds += ("A", "B", "E", "Val") if self.methods > 1 else ()
        options: list[Callable[[], None]] = [lambda: self.declare(indent, names, self.random.choice(kinds))] * 5
        options += [write(f"{name}.append({self.value(NUMBER, names)})") for name in of(LIST) for _ in "12"]
        options += [write(f"{name}.append({self.value(LIST, names)})") for name in of(NESTED)]
        options += [write(f"{name}.append({self.value(WEAK, names)})") for name in of(STORE)]
        options += [write(f"{name}.xs := {self.value(LIST, names)}") for name in of(*CLASSES, "Keep")]
        options += [write(f"{name}.xs.append(1)") for name in of(*CLASSES, "Keep")]
        options += [write(f"{name}.n := {self.value(NUMBER, names)}") for name in of(*CLASSES)]
        options += [write(f"{name}.n{self.random.choice(('++', '--'))}") for name in of(*CLASSES)]
        for name in of("Duo"):
            part = self.random.choice("ab")
            options += [write(f"{name}.{part}.xs := {self.value(LIST, names)}"), write(f"{name}.{part}.xs.append(1)")]
            options += [lambda name=name: self.fill_both(indent, names, name)] * 2
        functions = [name for name in of(WEAK, TAKES) if name.startswith("v")]
        options += [
            write(f"({name}, {other}) := ({other}, {name})")
            for name in functions
            for other in functions
            if name < other and names[name] == names[other]
        ]
        options += [lambda name=name: self.maybe_assign(indent, names, name) for name in of(LIST) if name[0] == "v"]
        options += [write(f"{name}.f := {self.value(WEAK, names)}") for name in of("Hold")]
        options += [
            write(f"{name} := {self.value(names[name], names)}")
            for name in names
            if name.startswith("v") and names[name] not in {PURE, GIVES}
        ]
        if self.random.random() < 0.12:
            options += [
                write("N0--"),
                write(f"N0 := {self.value(NUMBER, names)}"),
                write(f"print({self.value(NUMBER, names)})"),
            ]
            options += [
                write(f"G0.append({self.value(NUMBER, names)})"),
                write(f"S.items := {self.value(LIST, names)}"),
            ]
            options += [write(f"GG.append({self.value(LIST, names)})"), write(f"GF := {self.value(WEAK, names)}")]
        if indent < 3:
            options += [
                lambda: self.branch(indent, names),
                lambda: self.loop(indent, names),
                lambda: self.local(indent, names),
                lambda: self.filler(indent, names),
            ]
            # The compiler cannot follow every handler inside a method yet.
            options += [lambda: self.handle(indent, names)] if "self" not in names else []
        self.random.choice(options)()

    def fill_both(self, indent: int, names: dict[str, str], pair: str) -> None:
        """Store one object in both fields, or make both hold one list."""
        if self.random.random() < 0.6:
            self.declare(indent, names, "Keep")
            kept = list(names)[-1]
            texts = [f"{pair}.a := {kept}", f"{pair}.b := {kept}"]
        else:
            self.declare(indent, names, LIST)
            kept = list(names)[-1]
            texts = [f"{pair}.a.xs := {kept}", f"{pair}.b.xs := {kept}"]
        for text in self.random.sample(texts, 2):
            self.line(indent, text, "inc(1)")

    def maybe_assign(self, indent: int, names: dict[str, str], name: str) -> None:
        """Assign inside an expression that may not run, or in a condition."""
        value = f"size(({name} := {self.value(LIST, names)}))"
        test = f"{self.value(NUMBER, names)} > {self.random.randrange(4)}"
        form = self.random.randrange(4)
        if form == 0:
            word, limit = self.random.choice((("and", 0), ("or", 9)))
            self.line(indent, f"let {self.name('c')}: bool = {test} {word} {value} > {limit}", "inc(1)")
        elif form == 1:
            self.line(indent, f"let {self.name('c')}: int32 = ({test} ? 1 : {value})", "inc(1)")
        elif form == 2:
            self.line(indent, f"if {test}:", "if inc(1) > 1:")
            self.line(indent + 1, "inc(1)")
            self.line(indent, f"else if {value} > 1:", "else if inc(1) > 1:")
            self.line(indent + 1, "inc(1)")
        else:
            count = self.name("c")
            self.line(indent, f"let {count} = {self.random.randrange(3)}")
            self.line(indent, f"loop {count} < 2 and {value} >= 0:", f"loop {count} < 2:")
            self.line(indent + 1, f"{count}++")

    def filler(self, indent: int, names: dict[str, str]) -> None:
        """A local function that shares what it captures with its argument, and one or two calls of it."""
        target = self.random.choice(("Keep", "Duo"))
        name = self.name("g")
        self.line(indent, f"fn {name}(w: {target}) -> None:")
        frozen = {"w": target}
        for index, (key, own) in enumerate(names.items()):
            if own in KINDS:
                self.line(indent + 1, f"let {name}_{index} = {key}")
                frozen[f"{name}_{index}"] = own
        if self.random.random() < 0.5:
            self.declare(indent + 1, frozen, self.random.choice((LIST, "Keep")))
        for part in ("w",) if target == "Keep" else ("w.a", "w.b"):
            text = f"{part}.xs := {self.value(LIST, frozen)}"
            self.line(indent + 1, text, "inc(1)")
        for _ in range(self.random.randrange(1, 3)):
            self.line(indent, f"{name}({self.value(target, names)})", "inc(1)")

    def made(self) -> None:
        """A class whose fields start as objects of the module, and a constructor that says that it is pure."""
        self.line(0, "class Made:")
        self.line(1, f"pub l: list[int32] = {self.random.choice(('same_list(G0)', 'same_list(G1)', '[1]'))}")
        self.line(1, f"pub k: Keep = {self.random.choice(('same_keep(K0)', 'Keep([1])', 'Keep(same_list(G1))'))}")
        self.line(1, "pub n: int32 = 0")
        self.line(1, "pub pure fn new(self):")
        self.line(2, "self.n++")
        for _ in range(self.random.randrange(3)):
            text = self.random.choice(
                (
                    "self.l.append(1)",
                    "self.k.xs.append(1)",
                    "self.l := [2]",
                    "self.k.xs := [2]",
                    "self.n := size(self.l)",
                )
            )
            self.line(2, text, "inc(1)")
        self.can_make = True

    def branch(self, indent: int, names: dict[str, str]) -> None:
        self.line(indent, f"if {self.value(NUMBER, names)} > 1:", "if inc(1) > 1:")
        self.block(indent + 1, names, 2)

    def loop(self, indent: int, names: dict[str, str]) -> None:
        nested = [name for name, kind in names.items() if kind == NESTED]
        if nested and self.random.random() < 0.6:
            item = self.name("e")
            self.line(indent, f"for {item} in [...{self.random.choice(nested)}]:")
            names = {**names, item: LIST}
        else:
            self.line(indent, "for i in range(2):")
        self.block(indent + 1, names, 2)

    def local(self, indent: int, names: dict[str, str]) -> None:
        name = self.name("g")
        result, kind = self.random.choice(((NUMBER, WEAK), (LIST, GIVES)))
        self.line(indent, f"fn {name}(w: int32, u: int32 = {self.value(NUMBER, names)}) -> {result}:", None)
        self.program.instead[len(self.program.lines)] = (
            f"{'    ' * indent}fn {name}(w: int32, u: int32 = 1) -> {result}:"
        )
        # A captured name cannot get another value, and the compiler cannot assign a field of a captured object yet.
        frozen = {"w": NUMBER, "u": NUMBER}
        for index, (key, own) in enumerate(names.items()):
            if own in KINDS:
                self.line(indent + 1, f"let {name}_{index} = {key}")
                frozen[f"{name}_{index}"] = own
        self.block(indent + 1, frozen, self.random.randrange(2))
        self.line(indent + 1, f"return {self.value(result, frozen)}", f"return {self.safe(result)}")
        self.functions.append((name, [NUMBER], result))
        alias = self.name("h")
        self.line(indent, f"let {alias} = {name}")
        names[alias] = WEAK if kind == WEAK else GIVES
        self.functions.pop()

    def handle(self, indent: int, names: dict[str, str]) -> None:
        # A handler takes only names as arguments, for now.
        given = self.name()
        self.line(indent, f"let {given}: {LIST} = {self.value(LIST, names)}", f"let {given}: {LIST} = [1]")
        name = self.name()
        if self.random.random() < 0.4:
            self.line(indent, f"let {name}: int32 = handle asker({given}):", f"let {name}: int32 = handle asker([1]):")
            self.line(
                indent + 1, f"effect Ask.ask() => resume {self.value(NUMBER, names)}", "effect Ask.ask() => resume 1"
            )
            names[name] = NUMBER
            return
        self.line(indent, f"let {name}: {LIST} = handle giver({given}):", f"let {name}: {LIST} = handle giver([1]):")
        self.line(indent + 1, "effect Give.give(ys):")
        inner = {**names, "ys": LIST}
        inner = {key: own for key, own in inner.items() if not key.startswith("v") or own != NUMBER}
        if self.random.random() < 0.6:
            self.line(indent + 2, f"if size(ys) > {self.random.randrange(3)}:")
            self.line(indent + 3, f"abort {self.value(LIST, inner)}", "abort [1]")
        if self.random.random() < 0.4:
            self.line(indent + 2, "ys.append(3)", "inc(1)")
        self.line(indent + 2, f"return resume {self.value(LIST, inner)}", "return resume [1]")
        names[name] = LIST

    # Declarations.

    def function(
        self, name: str, parameters: list[str], result: str, count: int, indent: int = 0, head: str = ""
    ) -> None:
        names = {f"p{index}": kind for index, kind in enumerate(parameters)}
        if head:
            names |= {"self": head}
        else:
            written = ", ".join(f"p{index}: {kind}" for index, kind in enumerate(parameters))
            self.line(indent, f"pure fn {name}({written}) -> {f'({result})' if result == GIVES else result}:")
            self.program.candidates[name] = parameters, result
        for _ in range(count):
            self.statement(indent + 1, names)
        self.line(indent + 1, f"return {self.value(result, names)}", f"return {self.safe(result)}")

    def classes(self) -> None:
        """Two methods in a diamond of classes: any of them can be missing, and any can call `super`."""
        chosen = [name for name in ("A", "B", "D", "E")]
        bodies: dict[tuple[str, str], bool] = {}
        for name in chosen:
            for method in ("m0", "m1"):
                bodies[name, method] = name == "A" or self.random.random() < (0.3 if name == "E" else 0.6)
        for name, bases in (("A", ""), ("B", "(A)"), ("D", "(A)"), ("E", "(B, D)")):
            self.line(0, f"class {name}{bases}:")
            if name == "A":
                self.line(1, "pub n: int32 = 1")
                self.line(1, f"pub xs: list[int32] = {self.random.choice(('[]', '[2]'))}")
            else:
                self.line(1, f"pub k{name}: int32 = 0")
            for level, (method, parameter, result) in enumerate((("m0", NUMBER, NUMBER), ("m1", LIST, LIST))):
                if not bodies[name, method]:
                    continue
                word = "x" if parameter == NUMBER else "xs"
                override = "" if name == "A" else "override "
                self.line(1, f"pub {override}pure fn {method}(self, {word}: {parameter}) -> {result}:")
                names = {"self": name, word: parameter}
                self.methods = level
                for _ in range(self.random.randrange(2)):
                    self.statement(2, names)
                inherited = [f"super.{method}({self.value(parameter, names)})"] if name != "A" else []
                text = self.random.choice([*inherited * 2, self.value(result, names)])
                self.line(2, f"return {text}", f"return {self.safe(result)}")
        self.methods = 2
        self.made()

    def generate(self) -> Program:
        for index in range(3):
            parameters = [self.random.choice(PARAMETERS[:8]) for _ in range(self.random.randrange(1, 3))]
            result = self.random.choice((NUMBER, LIST, LIST, GIVES))
            self.function(f"b{index}", parameters, result, self.random.randrange(3))
            self.functions.append((f"b{index}", parameters, result))
        for text in (
            "fn asker(xs: list[int32]) -> int32 & {Ask}:\n    return (perform Ask.ask() + size(xs)) % 1000",
            "fn giver(xs: list[int32]) -> list[int32] & {Give}:\n    let ys = perform Give.give(xs)",
        ):
            for line in text.splitlines():
                self.line(0, line)
        if self.random.random() < 0.5:
            self.line(1, "ys.append(4)")
        self.line(1, self.random.choice(("return ys", "return xs", "return [...ys]")))
        self.classes()
        self.line(0, "pure fn through[T: Val](v: T, x: int32) -> int32:")
        self.line(1, "return v.m0(x)")
        for index in range(6):
            parameters = [self.random.choice(PARAMETERS) for _ in range(self.random.randrange(1, 4))]
            result = self.random.choice(RESULTS)
            self.function(f"t{index}", parameters, result, self.random.randrange(1, 5))
            self.functions.append((f"t{index}", parameters, result))
        self.main()
        return self.program

    # The program that checks what a pure function promises.

    def main(self) -> None:
        self.line(0, "fn world() -> None:")
        for line in ("print(N0)", "show(G0)", "show(G1)", "show_all(GG)", "show(S.items)", "show(K0.xs)", "print(';')"):
            self.line(1, line)
        self.line(0, "fn churn(n: int32) -> None:")
        self.line(1, "let r = n")
        for name, (parameters, result) in self.program.candidates.items():
            given = ", ".join(self.value(kind, {}) for kind in parameters)
            instead = ", ".join(self.safe(kind) for kind in parameters)
            holder = self.name("r")
            self.line(1, f"let {holder} = {name}({given})", f"let {holder} = {name}({instead})")
            if result == LIST and self.random.random() < 0.5:
                self.line(1, f"{holder}.append(9)")
            elif result == "Duo" and self.random.random() < 0.7:
                # A pure function gives each caller an object of its own.
                self.line(1, f"{holder}.{self.random.choice('ab')}.xs.append(9)")
            elif result in CLASSES and self.random.random() < 0.5:
                self.line(1, f"{holder}.xs.append(9)")
        for text in (
            "G0.append(9)",
            "K0.xs.append(9)",
            "N0 := (N0 + 7) % 1000",
            "S.items := [4, 4]",
            "GG.append([1])",
            "GF := noisy",
        ):
            if self.random.random() < 0.2:
                self.line(1, text)
        self.line(0, "fn main() -> None:")
        for name, (parameters, result) in self.program.candidates.items():
            self.check(name, parameters, result)

    def check(self, name: str, parameters: list[str], result: str) -> None:
        """Print the world and the arguments around two calls. `#` starts a part, for `violation`."""
        state = self.random.getstate()
        texts = []
        for attempt in ("1", "2"):
            self.random.setstate(state)
            given = []
            for index, kind in enumerate(parameters):
                argument = f"{name}_{attempt}_{index}"
                self.line(
                    1, f"let {argument}: {kind} = {self.literal(kind)}", f"let {argument}: {kind} = {self.safe(kind)}"
                )
                given.append((argument, kind))
            self.line(1, f"print('#before {name}')")
            self.world(given)
            self.line(1, f"print('#call {name}')")
            self.line(1, f"let {name}_{attempt} = {name}({', '.join(argument for argument, _ in given)})")
            self.line(1, f"print('#after {name}')")
            self.world(given)
            self.line(1, f"print('#result {name}')")
            self.show(f"{name}_{attempt}", result)
            self.line(1, f"print('#churn {name}')")
            self.line(1, "churn(1)")
            texts.append(given)

    def literal(self, kind: str) -> str:
        """An argument that is equal every time, whatever the program did before."""
        numbers = self.random.choice(("[4]", "[8, 9]", "[]"))
        name = self.random.choice(CLASSES)
        return {
            LIST: numbers,
            NESTED: f"[{numbers}, [2]]",
            WEAK: self.random.choice(("inc", "same")),
            PURE: self.random.choice(("inc", "same", "lambda q: int32 -> int32 => (q + 5) % 1000")),
            GIVES: self.random.choice(("fresh", "lambda q: int32 -> list[int32] => [q, q]")),
            STORE: "[inc, same]",
            "Hold": "Hold()",
            "Keep": f"Keep({numbers})",
            "Duo": "Duo()",
            "Val": f"{name}()",
            "PureVal": f"{name}()",
            "B": self.random.choice(("B()", "E()")),
            "D": self.random.choice(("D()", "E()")),
        }.get(kind, f"{name}()")

    def world(self, given: list[tuple[str, str]]) -> None:
        self.line(1, "world()")
        for argument, kind in given:
            self.show(argument, kind)

    def show(self, name: str, kind: str) -> None:
        if kind == NUMBER:
            self.line(1, f"print({name})")
        elif kind == LIST:
            self.line(1, f"show({name})")
        elif kind == NESTED:
            self.line(1, f"show_all({name})")
        elif kind in CLASSES:
            self.line(1, f"print({name}.n)")
            self.line(1, f"show({name}.xs)")
        elif kind == "Keep":
            self.line(1, f"show({name}.xs)")
        elif kind == "Duo":
            self.line(1, f"show({name}.a.xs)")
            self.line(1, f"show({name}.b.xs)")
        elif kind == GIVES:
            self.line(1, f"show({name}(1))")


def settle(program: Program, errors: Callable[[str], list[tuple[str | None, int | None, str]]]) -> set[str]:
    """Repair the program until the analyzer accepts it, and return the functions that stayed pure."""
    pure = set(program.candidates)
    for _ in range(400):
        found = errors(program.text())
        if not found:
            return pure
        # One repair can answer more than one error.
        repaired: set[int | None] = set()
        for code, line, message in found:
            if line in repaired:
                continue
            repaired.add(line)
            assert line is not None, (code, message)
            text = program.lines[line - 1]
            if method := re.search(r"'(?:[ABDE]\.)?(m\d)' (?:overrides|from)", message):
                # A pure method needs pure overrides, so none of them says `pure` any more.
                promise = f"pure fn {method.group(1)}"
                first = next(index for index, line in enumerate(program.lines) if line == "class A:")
                for index in range(first, len(program.lines)):
                    program.lines[index] = program.lines[index].replace(promise, promise[5:])
                continue
            if (fits := re.search(r"does not fit '[^']+': (?:'\w+\.(\w+)'|its text) is not pure", message)) is not None:
                # No protocol asks for a pure method with this name any more.
                promise = f"pure fn {fits.group(1) or 'to_string'}("
                for index, known in enumerate(program.lines):
                    if known.startswith(("    pure fn ", "    static pure fn ")):
                        program.lines[index] = known.replace(promise, promise[5:])
                continue
            named = re.match(r"'([\w.]+)' is declared pure but", message)
            owner = named.group(1) if named else None
            if owner not in pure and line in program.instead_first and line in program.instead:
                owner, text = None, ""
            if owner is not None or code == "E0393" and "pure fn" in text:
                name = (owner or "").rsplit(".")[-1]
                heads = [
                    index
                    for index in (*range(line, len(program.lines)), *range(line))
                    if re.match(rf"\s*(pub )?(override )?(pure )?(async )?fn {name}\w*[(\[]", program.lines[index])
                ]
                position = heads[-1]
                program.lines[position] = program.lines[position].replace("pure ", "", 1)
                pure.discard(owner or "")
            elif line in program.instead:
                program.lines[line - 1] = program.instead.pop(line)
            else:
                raise AssertionError((code, line, message, text))
    raise AssertionError("the program does not settle")


def violation(output: str, pure: set[str]) -> str | None:
    """What a function that is declared pure did, from the output of the program."""
    parts = re.findall(r"^#(\w+) (\w+)\n(.*?)(?=^#|\Z)", output, re.MULTILINE | re.DOTALL)
    results: dict[str, str] = {}
    before = ""
    for kind, name, text in parts:
        if name not in pure:
            continue
        if kind == "before":
            before = text
        elif kind == "call" and text:
            return f"{name} prints {text!r}"
        elif kind == "after" and text != before:
            return f"{name} changes {before!r} to {text!r}"
        elif kind == "result" and results.setdefault(name, text) != text:
            return f"{name} gives {results[name]!r} and then {text!r}"
    return None
