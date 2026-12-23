"""Random programs with classes, and the output that the same classes give in Python.

Python has the same method resolution order and the same `super`, and its classes need no types, so the model has no
part of what these programs test: specialization, layouts, vtables, and the names of classes across modules.
"""

from __future__ import annotations

import contextlib
import io
import random
from dataclasses import dataclass, field

# A type is a name, or a pair ("list", type). A type parameter is a name in upper case.
type Kind = str | tuple[str, "Kind"]
NAMES = ["Box", "Node", "Item", "Cell"]


def text(kind: Kind) -> str:
    return kind if isinstance(kind, str) else f"list[{text(kind[1])}]"


def substitute(kind: Kind, bindings: dict[str, Kind]) -> Kind:
    if isinstance(kind, str):
        return bindings.get(kind, kind)
    return ("list", substitute(kind[1], bindings))


def show(value: object) -> str:
    return "[" + ", ".join(map(show, value)) + "]" if isinstance(value, list) else str(value)


@dataclass
class Class:
    index: int
    module: int
    name: str
    parameters: list[str]
    bases: list[tuple[int, list[Kind]]]
    methods: set[str] = field(default_factory=set)


class Program:
    """Build one program; with `several`, classes may have more than one base."""

    def __init__(self, seed: int, several: bool) -> None:
        self.chooser = random.Random(seed)
        self.several = several
        self.modules = self.chooser.randint(1, 3)
        self.classes: list[Class] = []
        self.python: list[type] = []
        self.model = "def cnt(v): return len(v)\n"
        # The last module is the program itself.
        self.sources = ["" for _ in range(self.modules)]
        self.imports: list[dict[str, str]] = [{} for _ in range(self.modules)]
        self.value = 0

    def random_kind(self, parameters: list[str]) -> Kind:
        kind: Kind = self.chooser.choice([*parameters, *parameters, "int32", "string"])
        return ("list", kind) if self.chooser.random() < 0.3 else kind

    def literal(self, kind: Kind) -> tuple[str, str]:
        """Return a new value of a concrete type, in Sigil and in Python."""
        self.value += 1
        if kind == "int32":
            return str(self.value), str(self.value)
        if kind == "string":
            return f"`s{{{self.value}}}`", f"'s{self.value}'"
        first, model = self.literal(kind[1])  # type: ignore[arg-type]
        return f"[{first}]", f"[{model}]"

    def expression(self, kind: Kind, have: Kind, name: str) -> tuple[str, str]:
        """Return a value of a type that may contain the type of `name`."""
        if kind == have:
            return name, name
        if isinstance(kind, tuple):
            inner, model = self.expression(kind[1], have, name)
            return f"[{inner}]", f"[{model}]"
        return self.literal(kind)

    def order(self, index: int) -> list[int]:
        return [int(kind.__name__[1:]) for kind in self.python[index].__mro__[:-1]]

    def base_bindings(self, index: int, arguments: list[Kind]) -> dict[int, list[Kind]] | None:
        """Return the type arguments of every base, or None if one base has two lists of them."""
        found = {index: arguments}
        bindings = dict(zip(self.classes[index].parameters, arguments, strict=True))
        for base, kinds in self.classes[index].bases:
            nested = self.base_bindings(base, [substitute(kind, bindings) for kind in kinds])
            if nested is None or any(found.setdefault(key, value) != value for key, value in nested.items()):
                return None
        return found

    def reference(self, module: int, index: int, arguments: list[Kind], *, base: bool = False) -> str:
        """Name a class in a module, and import it there the first time in one of the three ways.

        Without `several`, no base class is written through its module.
        """
        target = self.classes[index]
        written = f"[{', '.join(map(text, arguments))}]" if arguments else ""
        if target.module == module:
            return target.name + written
        known = self.imports[module]
        key = f"{target.module}.{index}"
        if base and not self.several and "." in known.get(key, ""):
            key += ".base"
        if key not in known:
            taken = {other.name for other in self.classes if other.module == module} | set(known.values())
            ways = ["plain", "alias"] if base and not self.several else ["plain", "alias", "qualified"]
            way = self.chooser.choice(ways)
            if way == "qualified":
                known[key] = f"m{target.module}.{target.name}"
            elif way == "plain" and target.name not in taken and not self.reserved(module, target.name):
                known[key] = target.name
            else:
                known[key] = f"As{index}"
        return known[key] + written

    def reserved(self, module: int, name: str) -> bool:
        """Keep a name for a class that this module declares later."""
        return (module, name) in self.names

    def base_arguments(self, base: int, parameters: list[str]) -> list[Kind]:
        count = len(self.classes[base].parameters)
        # A constructor has a value of its first type parameter only, to pass to `super`.
        usable = [parameters if self.several or position else parameters[:1] for position in range(count)]
        return [self.random_kind(names) for names in usable]

    def add_class(self, module: int, name: str) -> None:
        chooser, index = self.chooser, len(self.classes)
        parameters = chooser.sample(["T", "U", "V"], chooser.choice([0, 1, 1, 2]))
        while True:
            count = min(index, chooser.choice([0, 1, 1, 1, 2, 2, 3] if self.several else [0, 1, 1, 1]))
            chosen = chooser.sample(range(index), count)
            bases = [(base, self.base_arguments(base, parameters)) for base in chosen]
            try:
                kind = type(f"K{index}", tuple(self.python[base] for base in chosen) or (object,), {})
            except TypeError:
                continue
            self.classes.append(Class(index, module, name, parameters, bases))
            if self.base_bindings(index, list(parameters)) is not None:
                self.python.append(kind)
                break
            self.classes.pop()
        self.write_class(self.classes[index])

    def inherited(self, index: int, method: str) -> bool:
        return any(method in self.classes[owner].methods for owner in self.order(index)[1:])

    def write_class(self, item: Class) -> None:
        index = item.index
        head = f"[{', '.join(item.parameters)}]" if item.parameters else ""
        bases = ", ".join(self.reference(item.module, base, kinds, base=True) for base, kinds in item.bases)
        source = f"export class {item.name}{head}{f'({bases})' if bases else ''}:\n"
        model = f"class K{index}({', '.join(f'K{base}' for base, _ in item.bases)}):\n"
        first: Kind = item.parameters[0] if item.parameters else "string"
        last: Kind = item.parameters[-1] if item.parameters else "int32"
        self.value += 1
        source += f"    pub n{index}: int32 = {self.value}\n    pub l{index}: list[{text(last)}] = []\n"
        fields = f"        self.n{index} = {self.value}\n        self.l{index} = []\n"
        if self.several:
            source += f"    pub x{index}: list[{text(first)}] = []\n"
            model += "    def __init__(self):\n        for kind in type(self).__mro__[:-1]: kind.fill(self)\n"
            model += f"    def fill(self):\n{fields}        self.x{index} = []\n"
        else:
            source += f"    pub x{index}: {text(first)}\n    fn new(x{index}: {text(first)}):\n"
            model += f"    def __init__(self, x{index}):\n{fields}"
            for base, kinds in item.bases:
                wanted: Kind = kinds[0] if kinds else "string"
                argument, argument_model = self.expression(wanted, first, f"x{index}")
                source += f"        super({argument})\n"
                model += f"        super().__init__({argument_model})\n"
            source += f"        self.x{index} = x{index}\n"
            model += f"        self.x{index} = x{index}\n"
        source += f"    pub fn own{index}(self) -> int32:\n        self.n{index} := self.n{index} + 1\n"
        source += f"        return self.n{index} + int32(len(self.l{index}))\n"
        model += f"    def own{index}(self):\n        self.n{index} += 1\n        return self.n{index} + len(self.l{index})\n"
        source += f"    pub fn add{index}(self, v: {text(last)}) -> None:\n        self.l{index}.append(v)\n"
        model += f"    def add{index}(self, v): self.l{index}.append(v)\n"
        source += f"    pub fn def{index}(self, k: int32 = cnt([[1], [2]]), w: list[{text(first)}] = []) -> int32:\n"
        source += "        return k + int32(len(w))\n"
        model += f"    def def{index}(self, k=2, w=()): return k + len(w)\n"
        self.write_overrides(item, source, model)

    def write_overrides(self, item: Class, source: str, model: str) -> None:
        chooser, index = self.chooser, item.index
        if chooser.random() < 0.6:
            again = self.inherited(index, "chain")
            item.methods.add("chain")
            before = "{super.chain()} " if again else ""
            source += f"    pub {'override ' if again else ''}fn chain(self) -> string:\n"
            source += f"        return `{before}{index}:{{self.own{index}()}}`\n"
            model += "    def chain(self):\n        return "
            model += ("super().chain() + ' ' + " if again else "") + f"f'{index}:{{self.own{index}()}}'\n"
        for name in ("one", "two"):
            if chooser.random() < 0.4:
                again = self.inherited(index, name)
                item.methods.add(name)
                source += f"    pub {'override ' if again else ''}fn {name}[W](self, w: W) -> string:\n"
                source += f"        return `{name}{index} {{cnt([w, w])}} {{self.own{index}()}}`\n"
                model += f"    def {name}(self, w):\n        return f'{name}{index} 2 {{self.own{index}()}}'\n"
        earlier = [other for other in self.classes[:index] if self.base_bindings(other.index, other.parameters)]
        if earlier and chooser.random() < 0.6:
            # Build another class from the type parameters of this one, without growing them.
            other = chooser.choice(earlier)
            kinds: list[Kind] = [chooser.choice([*item.parameters, "int32", "string"]) for _ in other.parameters]
            built, built_model = self.construct(item.module, other.index, kinds, item)
            source += f"    pub fn build{index}(self) -> int32:\n        let made = {built}\n"
            source += f"        return made.own{other.index}() + made.def{other.index}()\n"
            model += f"    def build{index}(self):\n        made = {built_model}\n"
            model += f"        return made.own{other.index}() + made.def{other.index}()\n"
            item.methods.add(f"build{index}")
        self.sources[item.module] += source
        self.model += model

    def construct(self, module: int, index: int, kinds: list[Kind], inside: Class | None = None) -> tuple[str, str]:
        """Return an expression that builds a class, in the program or in a method of `inside`."""
        name = self.reference(module, index, kinds)
        if self.several:
            return f"{name}()", f"K{index}()"
        wanted: Kind = kinds[0] if kinds else "string"
        if inside is not None and wanted in inside.parameters:
            place = f"self.x{inside.index}" if wanted == inside.parameters[0] else ""
            if not place:  # no value of that type at hand
                kinds[0] = inside.parameters[0]
                return self.construct(module, index, kinds, inside)
            return f"{name}({place})", f"K{index}({place})"
        value, model = self.literal(wanted)
        return f"{name}({value})", f"K{index}({model})"

    def write_main(self) -> None:
        chooser, module = self.chooser, self.modules - 1
        functions, main = "", "fn main() -> None:\n"
        for item in chooser.sample(self.classes, min(len(self.classes), 5)):
            kinds = [self.random_kind([]) for _ in item.parameters]
            index = item.index
            built, built_model = self.construct(module, index, kinds)
            if item.module != module and chooser.random() < 0.4:
                # Only the result type of a function names the class.
                self.sources[item.module] += f"export fn mk{index}() -> {self.reference(item.module, index, kinds)}:\n"
                here, built_model = self.construct(item.module, index, kinds)
                self.sources[item.module] += f"    return {here}\n"
                self.imports[module][f"fn{index}"] = f"mk{index}"
                built = f"mk{index}()"
            main += f"    let o{index} = {built}\n"
            self.model += f"o{index} = {built_model}\n"
            bindings = self.base_bindings(index, kinds)
            assert bindings is not None
            for step, base in enumerate(self.order(index)):
                view = f"v{index}_{step}"
                kind = self.reference(module, base, bindings[base])
                if chooser.random() < 0.5:
                    main += f"    let {view}: {kind} = o{index}\n"
                else:
                    functions += f"fn pass{view}(value: {kind}) -> {kind}:\n    let held: Option[{kind}] = value\n"
                    functions += "    return held ?? value\n"
                    main += f"    let {view} = pass{view}(o{index})\n"
                self.model += f"{view} = o{index}\n"
                main += self.use(view, base, self.base_bindings(base, bindings[base]) or {})
        self.sources[module] += functions + main

    def use(self, view: str, static: int, bindings: dict[int, list[Kind]]) -> str:
        """Use an object as one of its classes: every field and method that this class knows."""
        main = ""

        def line(call: str) -> None:
            nonlocal main
            main += f"    print({view}.{call})\n"
            self.model += f"print(show({view}.{call.split('[W=')[0]}))\n"

        for owner in self.order(static):
            item = self.classes[owner]
            last = bindings[owner][-1] if item.parameters else "int32"
            value, model = self.literal(last)
            main += f"    {view}.add{owner}({value})\n    {view}.n{owner} := {view}.n{owner} + 3\n"
            self.model += f"{view}.add{owner}({model})\n{view}.n{owner} += 3\n"
            for call in (f"l{owner}", f"x{owner}", f"own{owner}()", f"def{owner}()"):
                line(call)
            if f"build{owner}" in item.methods:
                line(f"build{owner}()")
        known = set().union(*(self.classes[owner].methods for owner in self.order(static)))
        if "chain" in known:
            line("chain()")
        for name in ("one", "two"):
            if name in known:
                value, model = self.literal(self.random_kind([]))
                main += f"    print({view}.{name}({value}))\n"
                self.model += f"print({view}.{name}({model}))\n"
        return main

    def build(self) -> tuple[dict[str, str], str]:
        """Return the files of the program, with `main.sl` as its root, and its expected output."""
        count = self.chooser.randint(self.modules + 1, 7)
        modules = sorted(self.chooser.choices(range(self.modules), k=count))
        self.names = set()
        planned = []
        for module in modules:
            free = [name for name in NAMES if (module, name) not in self.names]
            name = self.chooser.choice(free) if free else f"Extra{len(planned)}"
            self.names.add((module, name))
            planned.append((module, name))
        for module, name in planned:
            self.add_class(module, name)
        self.write_main()
        files = {}
        for module, source in enumerate(self.sources):
            head = ""
            for key, name in self.imports[module].items():
                if key.startswith("fn"):
                    owner = self.classes[int(key[2:])].module
                    head += f"from m{owner} import {name}\n"
                    continue
                owner, index = map(int, key.split(".")[:2])
                real = self.classes[index].name
                if "." in name:
                    head += f"import m{owner}\n" if f"import m{owner}\n" not in head else ""
                else:
                    head += f"from m{owner} import {real}{f' as {name}' if name != real else ''}\n"
            helper = "fn cnt[X](v: list[X]) -> int32:\n    return int32(len(v))\n"
            files["main.sl" if module == self.modules - 1 else f"m{module}.sl"] = head + helper + source
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(self.model, {"show": show})
        return files, output.getvalue()


def program(seed: int, *, several: bool = False) -> tuple[dict[str, str], str]:
    return Program(seed, several).build()
