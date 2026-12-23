"""Random programs that move objects between the parts of larger objects, and change them later.

`pure_program_generator` covers the calls of a program. This one covers what the parts of a value can share: objects of
several levels, entries of a map, trees, generators and lazy stages that go on after the caller has their object, and
tasks. Its programs have the same shape, so `settle` and `violation` read both.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from tests.e2e.pure_program_generator import Program

LIST = "list[int32]"
LEAVES = "list[Leaf]"
MAP = "map[string, Leaf]"
PAIR = "tuple[Leaf, Leaf]"
# The fields of each class, and the class of each.
FIELDS = {
    "Leaf": {"xs": LIST},
    "L1": {"a": "Leaf", "b": "Leaf"},
    "L2": {"a": "L1", "b": "L1"},
    "L3": {"a": "L2", "b": "L2"},
    "L4": {"a": "L3", "b": "L3"},
    "Tree": {"leaf": "Leaf", "other": "Leaf", "kids": "list[Tree]"},
    "Flow": {"leaf": "Leaf", "it": "Iterator[Leaf]"},
}
PLAIN = {
    LIST: "[1]",
    "int32": "1",
    LEAVES: "[Leaf(), Leaf()]",
    MAP: "{'a': Leaf(), 'b': Leaf()}",
    PAIR: "(Leaf(), Leaf())",
    "list[Tree]": "[Tree()]",
}
PARAMETERS = (LIST, LIST, "Leaf", "Leaf", "L1", "L2", "L3", "L4", "Tree", "Tree", LEAVES, MAP)
RESULTS = (LIST, "Leaf", "Leaf", "L1", "L2", "L4", "Tree", LEAVES, MAP, PAIR, "Flow", "int32")

HEADER = """class Leaf:
    pub xs: list[int32] = [0]
class L1:
    pub a: Leaf = Leaf()
    pub b: Leaf = Leaf()
class L2:
    pub a: L1 = L1()
    pub b: L1 = L1()
class L3:
    pub a: L2 = L2()
    pub b: L2 = L2()
class L4:
    pub a: L3 = L3()
    pub b: L3 = L3()
class Tree:
    pub leaf: Leaf = Leaf()
    pub other: Leaf = Leaf()
    pub kids: list[Tree] = []
class Flow:
    pub leaf: Leaf = Leaf()
    pub it: Iterator[Leaf] = iter([Leaf()])
fn show(xs: list[int32]) -> None:
    for x in xs:
        print(x)
    print('.')
fn show_tree(t: Tree, depth: int32) -> None:
    show(t.leaf.xs)
    show(t.other.xs)
    if depth > 0:
        for kid in t.kids:
            show_tree(kid, depth - 1)
    print(';')
fn bump(leaf: Leaf) -> Leaf:
    leaf.xs.append(7)
    return leaf
fn keep(leaf: Leaf) -> Leaf:
    return leaf
fn twice(leaf: Leaf) -> Iterator[Leaf]:
    yield leaf
    leaf.xs.append(8)
    yield leaf
fn made(xs: list[int32]) -> Iterator[Leaf]:
    let own = Leaf()
    yield own
    let kept = own.xs
    own.xs := xs
    yield own
    kept.append(9)
    own.xs.append(9)
    yield own
fn flow(leaf: Leaf) -> Flow:
    let f = Flow()
    f.leaf := leaf
    f.it := twice(leaf)
    return f
fn spread(t: Tree, leaf: Leaf, depth: int32) -> None:
    t.other := leaf
    if depth > 0:
        for kid in [...t.kids]:
            spread(kid, leaf, depth - 1)
fn close(t: Tree) -> None:
    for kid in t.kids:
        kid.leaf := kid.other
        for low in kid.kids:
            low.other := low.leaf
fn grown(leaf: Leaf, depth: int32) -> Tree:
    let t = Tree()
    t.leaf := leaf
    if depth > 0:
        t.kids := [grown(t.other, depth - 1), grown(leaf, depth - 1)]
    return t
fn deepest(t: Tree) -> Tree:
    for kid in t.kids:
        return deepest(kid)
    return t
fn child(t: Tree) -> Tree:
    for kid in t.kids:
        return kid
    return t
fn last(t: Tree) -> Tree:
    let found = t
    for kid in t.kids:
        found := kid
    return found
async fn later(leaf: Leaf) -> int32:
    leaf.xs.append(6)
    return 1
async fn left_running(leaf: Leaf) -> Leaf:
    let task = spawn(later(leaf))
    return leaf
"""


class HeapGenerator:
    def __init__(self, seed: int) -> None:
        self.random = random.Random(seed)
        self.program = Program(HEADER.splitlines())
        # A name, its parameters and what its result holds.
        self.functions: list[tuple[str, list[str], str]] = []
        # The functions of `link`: a name, a class, whether the function makes the object, and the parts that are one.
        self.links: list[tuple[str, str, bool, list[tuple[str, str]]]] = []
        self.names = 0
        self.depth = 0
        self.is_async = self.random.random() < 0.3
        # A tuple keeps frozen copies of its elements, so a later change of one stops the program.
        self.has_tuples = self.random.random() < 0.1

    def line(self, indent: int, text: str) -> None:
        self.program.lines.append("    " * indent + text)

    def name(self, prefix: str = "v") -> str:
        self.names += 1
        return f"{prefix}{self.names}"

    # Expressions.

    def part(self, kind: str, names: dict[str, str]) -> str | None:
        """A path from a name to a part of a type."""
        found = self.parts(kind, names)
        return self.random.choice(found) if found else None

    @staticmethod
    def parts(kind: str, names: dict[str, str]) -> list[str]:
        found: list[str] = []
        pending = list(names.items())
        while pending:
            path, own = pending.pop()
            if own == kind:
                found.append(path)
            if path.count(".") < 5 and own not in {"Tree", "Flow"} or "." not in path:
                pending.extend((f"{path}.{name}", part) for name, part in FIELDS.get(own, {}).items())
            if own == LEAVES:
                pending.extend((f"{path}.get({index})", "Leaf") for index in range(2))
            elif own == MAP:
                pending.extend((f"{path}.get('{key}', Leaf())", "Leaf") for key in "ab")
            elif own == "Tree" and path.count("(") < 3:
                pending.extend((f"{step}({path})", "Tree") for step in ("child", "last"))
        return found

    def value(self, kind: str, names: dict[str, str]) -> str:
        path = self.part(kind, names)
        if path is not None and (self.depth > 2 or self.random.random() < 0.6):
            return path
        self.depth += 1
        try:
            return self.new(kind, names)
        finally:
            self.depth -= 1

    def new(self, kind: str, names: dict[str, str]) -> str:
        options: list[Callable[[], str]] = [lambda: PLAIN.get(kind, f"{kind}()")]
        if self.depth < 3:
            options += [lambda: self.call(kind, names)] * 2
            if kind == LIST:
                options += [lambda: f"[...{self.value(LIST, names)}]"]
            elif kind == "Leaf":
                options += [
                    lambda: f"{self.random.choice(('bump', 'keep'))}({self.value('Leaf', names)})",
                    lambda: f"{self.value(LEAVES, names)}.get(0)",
                    lambda: f"{self.value(MAP, names)}.get('a', {self.value('Leaf', names)})",
                    lambda: f"((try next({self.iterator(names)})) ?? Leaf())",
                ]
                options += [lambda: f"(await left_running({self.value('Leaf', names)}))"] * (2 if self.is_async else 0)
            elif kind == LEAVES:
                options += [lambda: f"[{self.value('Leaf', names)}, {self.value('Leaf', names)}]"] * 2
            elif kind == MAP:
                options += [lambda: f"{{'a': {self.value('Leaf', names)}, 'b': {self.value('Leaf', names)}}}"] * 2
            elif kind == PAIR:
                options += [lambda: f"({self.value('Leaf', names)}, {self.value('Leaf', names)})"] * 4
            elif kind == "Tree":
                options += [
                    lambda: f"grown({self.value('Leaf', names)}, 2)",
                    lambda: f"deepest({self.value('Tree', names)})",
                ]
            elif kind == "Flow":
                options += [lambda: f"flow({self.value('Leaf', names)})"] * 3
        return self.random.choice(options)()

    def call(self, kind: str, names: dict[str, str]) -> str:
        found = [item for item in self.functions if item[2] == kind]
        if not found:
            return PLAIN.get(kind, f"{kind}()")
        name, parameters, _ = self.random.choice(found)
        given = ", ".join(self.value(parameter, names) for parameter in parameters)
        return f"(try {'await ' if self.is_async else ''}{name}({given}))"

    def iterator(self, names: dict[str, str]) -> str:
        """Leaves that come one at a time. Some change after the caller has them."""
        leaves = f"iter({self.value(LEAVES, names)})"
        entries = f"iter({self.value(MAP, names)}) |> transform(lambda e => e.value)"
        generators = [item for item in self.functions if item[2] == "Iterator[Leaf]"]
        options = [
            f"twice({self.value('Leaf', names)})",
            f"made({self.value(LIST, names)})",
            f"{leaves} |> transform(bump)",
            f"{leaves} |> transform(keep)",
            f"{leaves} |> filter(lambda leaf => leaf.xs.len() > 1)",
            entries,
        ]
        for name, parameters, _ in generators:
            options += [f"{name}({', '.join(self.value(kind, names) for kind in parameters)})"] * 2
        return self.random.choice(options)

    # Statements.

    def statement(self, indent: int, names: dict[str, str], *, leave: Callable[[str], str] | None) -> None:
        """Add a statement. `leave` writes the end of the function from a value of its result."""
        options: list[Callable[[], None]] = [lambda: self.declare(indent, names)] * 4
        options += [lambda: self.store(indent, names)] * 5
        options += [lambda: self.change(indent, names)] * 3
        options += [lambda: self.tree(indent, names)]
        options += [lambda: self.next_ones(indent, names)] * 2
        if self.is_async:
            options += [lambda: self.line(indent, f"let {self.name('t')} = spawn(later({self.value('Leaf', names)}))")]
        if indent < 3:
            options += [lambda: self.loop(indent, names), lambda: self.entries(indent, names)] * 2
            options += [lambda: self.pattern(indent, names)] * (2 if self.has_tuples else 0)
            options += [lambda: self.branch(indent, names, leave)] * 2
        self.random.choice(options)()

    def scenario(self, indent: int, names: dict[str, str]) -> None:
        """Put a parameter in one part of a new object, and change another part.

        That is pure unless the two parts are one object, which only the code that made or filled the object knows.
        """
        own = {name: kind for name, kind in names.items() if name in self.owned}
        given = {name: kind for name, kind in names.items() if name[0] == "p"}
        if self.random.random() < 0.3:
            # What one round puts in an object from around the loop is there in the next one.
            self.line(indent, f"for {self.name('i')} in range(2):")
            indent, names = indent + 1, dict(names)
            if own and self.random.random() < 0.5:
                kind = self.random.choice([LIST, "Leaf"])
                path, value = self.part(kind, own), self.part(kind, {**own, **given})
                if path is not None and value is not None and "." in path and not path.endswith(")"):
                    self.line(indent, f"{self.part(LIST, own)}.append(5)")
                    self.line(indent, f"{path} := {value}")
        self.random.choice((self.linked, self.linked, self.linked, self.taken, self.held))(indent, names, own, given)

    def new_object(self, indent: int, names: dict[str, str], own: dict[str, str], kind: str, text: str) -> str:
        name = self.name()
        self.line(indent, f"let {name}: {kind} = {text}")
        self.owned.add(name)
        names[name] = own[name] = kind
        return name

    def linked(self, indent: int, names: dict[str, str], own: dict[str, str], given: dict[str, str]) -> None:
        """An object of several levels, and the functions that make two parts of it one."""
        kind = self.random.choice(("L2", "L3", "L4", "L4", "Tree"))
        makers = [item for item in self.links if item[1] == kind and item[2]]
        linkers = [item for item in self.links if item[1] == kind and not item[2]]
        text, known = f"{kind}()", []
        if makers and self.random.random() < 0.6:
            maker, _, _, known = self.random.choice(makers)
            text = f"{maker}()"
        name = self.new_object(indent, names, own, kind, text)
        if linkers and self.random.random() < 0.6:
            linker, _, _, more = self.random.choice(linkers)
            self.line(indent, f"{linker}({name})")
            known = [*known, *more]
        leaves = self.parts("Leaf", {name: kind})
        first, second = self.random.sample(leaves, 2)
        if known and self.random.random() < 0.6:
            first, second = (f"{name}.{part}" for part in self.random.sample(self.random.choice(known), 2))
        value = self.part(LIST, given)
        whole = self.part("Leaf", given)
        if whole is not None and self.random.random() < 0.3:
            self.line(indent, f"{first} := {whole}" if "." in first else f"{first}.xs := {whole}.xs")
        elif value is not None:
            self.line(indent, f"{first}.xs := {value}")
        self.line(indent, f"{second}.xs.append(1)")

    def taken(self, indent: int, names: dict[str, str], own: dict[str, str], given: dict[str, str]) -> None:
        """Take an object from an iterator, put a parameter in it, and let the iterator go on."""
        source = self.name("s")
        self.line(indent, f"let {source} = {self.iterator(own)}")
        if self.random.random() < 0.5 and own.get(source) is None:
            flow = self.new_object(indent, names, own, "Flow", f"flow({self.value('Leaf', own)})")
            source, first = f"{flow}.it", f"{flow}.leaf"
        else:
            first = self.new_object(indent, names, own, "Leaf", f"(try next({source})) ?? Leaf()")
        value = self.part(LIST, given)
        if value is not None and self.random.random() < 0.8:
            self.line(indent, f"{first}.xs := {value if self.random.random() < 0.7 else f'[...{value}]'}")
        self.new_object(indent, names, own, "Leaf", f"(try next({source})) ?? Leaf()")

    def held(self, indent: int, names: dict[str, str], own: dict[str, str], given: dict[str, str]) -> None:
        """Put a parameter in an object that a map, a list, a tree or a task also has."""
        leaf = self.new_object(indent, names, own, "Leaf", self.value("Leaf", own))
        value = self.part(LIST, given)
        other = self.new_object(indent, names, own, "Leaf", "Leaf()")
        kind = self.random.choice((MAP, LEAVES))
        text = f"{{'a': {leaf}, 'b': {other}}}" if kind == MAP else f"[{leaf}, {other}]"
        group = self.new_object(indent, names, own, kind, text)
        if value is not None:
            self.line(indent, f"{leaf}.xs := {value}")
        item = self.name("e")
        if kind == MAP and self.random.random() < 0.5:
            self.line(indent, f"for {item} in iter({group}) |> transform(lambda e => e.value):")
        else:
            self.line(indent, f"for {item} in iter({group}):")
            item += ".value" if kind == MAP else ""
        changed = self.random.choice((f"{item}.xs.append(3)", f"let _ = {item}.xs.len()", f"{other}.xs.append(3)"))
        self.line(indent + 1, changed)
        if self.is_async and self.random.random() < 0.5:
            self.line(indent, f"let {self.name('t')} = spawn(later({self.random.choice((leaf, other))}))")

    def link(self, name: str, kind: str, *, makes: bool) -> None:
        """A function that makes some parts of one object the same object."""
        self.line(0, f"fn {name}() -> {kind}:" if makes else f"fn {name}(o: {kind}) -> None:")
        if makes:
            self.line(1, f"let o = {'grown(Leaf(), 2)' if kind == 'Tree' else f'{kind}()'}")
        known = []
        for _ in range(self.random.randrange(1, 3)):
            part = "L1" if kind == "L4" and self.random.random() < 0.3 else "Leaf"
            places = [path for path in self.parts(part, {"o": kind}) if not path.endswith(")")]
            first, second = self.random.sample(places, 2)
            self.line(1, f"{first} := {second}")
            tails = [""] if part == "Leaf" else [".a", ".b"]
            known += [(first[2:] + tail, second[2:] + tail) for tail in tails if "(" not in first + second]
        if makes:
            self.line(1, "return o")
        self.links.append((name, kind, makes, known))

    def declare(self, indent: int, names: dict[str, str]) -> None:
        kind = self.random.choice((LIST, "Leaf", "Leaf", "L1", "L2", "L3", "L4", "Tree", LEAVES, MAP, "Flow"))
        text = self.value(kind, names)
        name = self.name()
        self.line(indent, f"let {name}: {kind} = {text}")
        names[name] = kind

    def store(self, indent: int, names: dict[str, str]) -> None:
        kind = self.random.choice((LIST, "Leaf", "Leaf", "L1", "L2", "L3"))
        path = self.part(kind, names)
        if path is None:
            return self.declare(indent, names)
        if path.isalnum() and path[0] == "v" or "." in path and not path.endswith((".value", ")")):
            self.line(indent, f"{path} := {self.value(kind, names)}")
        elif (leaves := self.part(LEAVES, names)) is not None:
            self.line(indent, f"{leaves}.append({self.value('Leaf', names)})")
        elif (groups := self.part(MAP, names)) is not None:
            self.line(indent, f"{groups}.set('a', {self.value('Leaf', names)})")
        else:
            self.change(indent, names)
        return None

    def change(self, indent: int, names: dict[str, str]) -> None:
        self.line(indent, f"{self.value(LIST, names)}.append(1)")

    def tree(self, indent: int, names: dict[str, str]) -> None:
        tree = self.value("Tree", names)
        self.line(
            indent,
            self.random.choice(
                (
                    f"spread({tree}, {self.value('Leaf', names)}, 2)",
                    f"close({tree})",
                    f"{tree}.kids.append({self.value('Tree', names)})",
                )
            ),
        )

    def next_ones(self, indent: int, names: dict[str, str]) -> None:
        """Take an object, do something with it, and let its generator or stage go on."""
        source = self.name("s")
        flow = self.part("Flow", names)
        self.line(indent, f"let {source} = {self.iterator(names)}")
        read = flow + ".it" if flow is not None and self.random.random() < 0.5 else source
        first = self.name()
        self.line(indent, f"let {first}: Leaf = (try next({read})) ?? Leaf()")
        names[first] = "Leaf"
        self.random.choice((self.store, self.change))(indent, names)
        self.line(indent, f"{first}.xs := {self.value(LIST, names)}" if self.random.random() < 0.5 else "let _ = 1")
        second = self.name()
        self.line(indent, f"let {second}: Leaf = (try next({read})) ?? Leaf()")
        names[second] = "Leaf"

    def loop(self, indent: int, names: dict[str, str]) -> None:
        item = self.name("e")
        if self.random.random() < 0.6:
            self.line(indent, f"for {item} in {self.iterator(names)}:")
        else:
            self.line(indent, f"for {item} in [...{self.value(LEAVES, names)}]:")
        inner = {**names, item: "Leaf"}
        for _ in range(2):
            self.statement(indent + 1, inner, leave=None)

    def entries(self, indent: int, names: dict[str, str]) -> None:
        item = self.name("e")
        self.line(indent, f"for {item} in iter({self.value(MAP, names)}):")
        self.line(indent + 1, f"{item}.value.xs.append(2)" if self.random.random() < 0.5 else "let _ = 1")
        inner = {**names, f"{item}.value": "Leaf"}
        self.statement(indent + 1, inner, leave=None)

    def pattern(self, indent: int, names: dict[str, str]) -> None:
        first, second = self.name(), self.name()
        pair = self.value(PAIR, names) if self.random.random() < 0.5 else self.new(PAIR, names)
        if self.random.random() < 0.6:
            self.line(indent, f"let ({first}, {second}) = {pair}")
            names |= {first: "Leaf", second: "Leaf"}
            if self.random.random() < 0.5:
                self.line(indent, f"({first}, {second}) := ({second}, {first})")
        else:
            taken = self.name()
            self.line(indent, f"let {taken}: Leaf = match {pair}:")
            inner = {**names, first: "Leaf", second: "Leaf"}
            chosen = self.random.choice((first, second))
            self.line(
                indent + 1,
                f"({first}, {second}) => {self.random.choice((f'bump({chosen})', self.value('Leaf', inner)))}",
            )
            names[taken] = "Leaf"

    def branch(self, indent: int, names: dict[str, str], leave: Callable[[str], str] | None) -> None:
        self.line(indent, f"if {self.value(LIST, names)}.len() > {self.random.randrange(3)}:")
        inner = dict(names)
        self.statement(indent + 1, inner, leave=leave)
        if leave is not None:
            self.line(indent + 1, leave(self.value(self.result, inner)))

    # Declarations.

    def function(self, name: str, parameters: list[str], result: str, *, candidate: bool) -> None:
        names = {f"p{index}": kind for index, kind in enumerate(parameters)}
        written = ", ".join(f"{key}: {kind}" for key, kind in names.items())
        head = f"{'pure ' if candidate else ''}{'async ' if self.is_async else ''}fn {name}({written})"
        self.line(0, f"{head} -> Result[{result}, PipelineError]:")
        self.result = result
        self.owned: set[str] = set()
        for _ in range(self.random.randrange(1, 3 if candidate else 5)):
            if candidate and self.random.random() < 0.85:
                self.scenario(1, names)
            else:
                self.statement(1, names, leave=lambda value: f"return Ok({value})")
        self.line(1, f"return Ok({self.value(result, names)})")
        if candidate:
            self.program.candidates[name] = parameters, result

    def generator(self, name: str, parameters: list[str]) -> None:
        """A generator that changes and yields some leaves, without any call that can fail."""
        names = {f"p{index}": kind for index, kind in enumerate(parameters)}
        self.line(0, f"fn {name}({', '.join(f'{key}: {kind}' for key, kind in names.items())}) -> Iterator[Leaf]:")
        outer, self.is_async = self.is_async, False
        functions, self.functions = self.functions, []
        self.depth = 3
        for _ in range(2):
            self.declare(1, names)
            self.random.choice((self.store, self.change))(1, names)
            self.line(1, f"yield {self.part('Leaf', names) or 'Leaf()'}")
        self.random.choice((self.store, self.change))(1, names)
        self.depth = 0
        self.is_async, self.functions = outer, functions

    def generate(self) -> Program:
        for index in range(2):
            parameters = self.parameters()
            self.generator(f"g{index}", parameters)
            self.functions.append((f"g{index}", parameters, "Iterator[Leaf]"))
        for index in range(6):
            self.link(f"k{index}", self.random.choice(("L2", "L3", "L4", "L4", "Tree")), makes=index % 2 == 0)
        for index in range(8):
            parameters, result = (
                self.parameters(),
                self.random.choice(RESULTS if self.has_tuples else RESULTS[:-3] + RESULTS[-2:]),
            )
            candidate = index > 2
            name = f"{'t' if candidate else 'h'}{index}"
            self.function(name, parameters, result, candidate=candidate)
            self.functions.append((name, parameters, result))
        self.main()
        return self.program

    def parameters(self) -> list[str]:
        return [self.random.choice(PARAMETERS) for _ in range(self.random.randrange(1, 4))]

    # The program that checks what a pure function promises.

    def main(self) -> None:
        self.line(0, "async fn rest() -> int32:")
        self.line(1, "return 1")
        self.line(0, f"{'async ' if self.is_async else ''}fn main() -> None:")
        for name, (parameters, _) in self.program.candidates.items():
            given = [(f"{name}_{index}", kind) for index, kind in enumerate(parameters)]
            for argument, kind in given:
                self.line(1, f"let {argument}: {kind} = {self.argument(kind)}")
            self.line(1, f"print('#before {name}')")
            self.show_all(given)
            self.line(1, f"print('#call {name}')")
            wait = "await " if self.is_async else ""
            self.line(1, f"let {name}_result = {wait}{name}({', '.join(argument for argument, _ in given)})")
            if self.is_async:
                for _ in range(3):
                    self.line(1, f"let {self.name('w')} = await rest()")
            self.line(1, f"print('#after {name}')")
            self.show_all(given)
            self.line(1, f"print('#done {name}')")

    @staticmethod
    def argument(kind: str) -> str:
        return {"Tree": "grown(Leaf(), 2)"}.get(kind, PLAIN.get(kind, f"{kind}()"))

    def show_all(self, given: list[tuple[str, str]]) -> None:
        for argument, kind in given:
            self.show(argument, kind)

    def show(self, path: str, kind: str) -> None:
        if kind == LIST:
            self.line(1, f"show({path})")
        elif kind == "Tree":
            self.line(1, f"show_tree({path}, 3)")
        elif kind == LEAVES:
            self.line(1, f"print({path}.len())")
            for index in range(2):
                self.line(1, f"show({path}.get({index}).xs)")
        elif kind == MAP:
            self.line(1, f"print({path}.len())")
            for key in "ab":
                self.line(1, f"show({path}.get('{key}', Leaf()).xs)")
        else:
            for name, part in FIELDS[kind].items():
                self.show(f"{path}.{name}", part)


__all__ = ["HeapGenerator"]
