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
    abstract: bool = False
    # What a generic method does in this class: "abstract", "super" when it calls the next one, or "own".
    generic: dict[str, str] = field(default_factory=dict)


class Program:
    """Build one program; with `several`, classes may have more than one base."""

    def __init__(self, seed: int, several: bool) -> None:
        self.chooser = random.Random(seed)
        self.several = several
        self.modules = self.chooser.randint(1, 5)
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

    def reference(self, module: int, index: int, arguments: list[Kind]) -> str:
        """Name a class in a module, and import it there the first time in one of the three ways."""
        target = self.classes[index]
        written = f"[{', '.join(map(text, arguments))}]" if arguments else ""
        if target.module == module:
            return target.name + written
        known = self.imports[module]
        key = f"{target.module}.{index}"
        if key not in known:
            taken = {other.name for other in self.classes if other.module == module} | set(known.values())
            way = self.chooser.choice(["plain", "alias", "qualified"])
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
            self.classes.append(
                Class(index, module, name, parameters, bases, abstract=index > 0 and chooser.random() < 0.25)
            )
            if self.base_bindings(index, list(parameters)) is not None:
                self.python.append(kind)
                if self.plan_generic_methods(self.classes[index]):
                    break
                self.python.pop()
            self.classes.pop()
        self.write_class(self.classes[index])

    def plan_generic_methods(self, item: Class) -> bool:
        """Choose the generic methods, or return False if a `super` call would find an abstract one."""
        for name in ("one", "two"):
            inherited = [self.classes[owner].generic.get(name) for owner in self.order(item.index)[1:]]
            following = next((kind for kind in inherited if kind is not None), None)
            if following is None and item.abstract:
                item.generic[name] = "abstract"
            elif following == "abstract" and not item.abstract:
                item.generic[name] = "own"
            elif self.chooser.random() < 0.4:
                again = following not in (None, "abstract") and self.chooser.random() < 0.6
                item.generic[name] = "super" if again else "own"
            found = [kind for kind in (item.generic.get(name), *inherited) if kind is not None]
            if any(kind == "super" and after == "abstract" for kind, after in zip(found, found[1:], strict=False)):
                return False
            if not item.abstract and found[:1] == ["abstract"]:
                return False
            if item.generic.get(name):
                item.methods.add(name)
        return True

    def inherited(self, index: int, method: str) -> bool:
        return any(method in self.classes[owner].methods for owner in self.order(index)[1:])

    def write_class(self, item: Class) -> None:
        index = item.index
        head = f"[{', '.join(item.parameters)}]" if item.parameters else ""
        bases = ", ".join(self.reference(item.module, base, kinds) for base, kinds in item.bases)
        source = (
            f"export {'abstract ' if item.abstract else ''}class {item.name}{head}{f'({bases})' if bases else ''}:\n"
        )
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
            # Every level has optional parameters of these names, with their own defaults.
            self.value += 1
            source += f"    pub z{index}: int32 = 0\n    pub x{index}: {text(first)}\n"
            source += f"    fn new(x{index}: {text(first)}, z: int32 = {self.value}, y: list[{text(first)}] = []):\n"
            model += f"    def __init__(self, x{index}, z={self.value}, y=()):\n{fields}"
            for base, kinds in item.bases:
                wanted: Kind = kinds[0] if kinds else "string"
                argument, argument_model = self.expression(wanted, first, f"x{index}")
                more = self.chooser.choice(["", "", ", z", ", z=z + 1", ", 5", ", y=[]"])
                source += f"        super({argument}{more})\n"
                model += f"        super().__init__({argument_model}{more})\n"
            source += f"        self.x{index} = x{index}\n        self.z{index} := z + cnt(y)\n"
            model += f"        self.x{index} = x{index}\n        self.z{index} = z + len(y)\n"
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
        for name, kind in item.generic.items():
            again = "override " if self.inherited(index, name) else ""
            # The type parameter may have another name in each class, also the name of one of a base.
            own = chooser.choice([letter for letter in "TUVWQ" if letter not in item.parameters])
            source += f"    pub {again}fn {name}[{own}](self, w: {own}) -> string:\n"
            if kind == "abstract":
                source += "        pass\n"
                caller = f"call{name}{index}"
                item.methods.add(caller)
                source += f"    pub fn {caller}[{own}](self, w: {own}) -> string:\n"
                source += f"        return `{{self.{name}(w)}}/{{self.{name}([w])}}/{{self.{name}(1)}}`\n"
                model += f"    def {caller}(self, w):\n"
                model += f"        return f'{{self.{name}(w)}}/{{self.{name}([w])}}/{{self.{name}(1)}}'\n"
                continue
            passed = chooser.choice(["w", "w", "[w]", "'q'"])
            before = f"{{super.{name}({passed})}} " if kind == "super" else ""
            before_model = f"super().{name}({passed}) + ' ' + " if before else ""
            source += f"        return `{before}{name}{index} {{cnt([w, w])}} {{self.own{index}()}}`\n"
            model += f"    def {name}(self, w):\n"
            model += f"        return {before_model}f'{name}{index} 2 {{self.own{index}()}}'\n"
        earlier = [
            other
            for other in self.classes[:index]
            if not other.abstract and self.base_bindings(other.index, other.parameters)
        ]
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
        self.write_touch(item)

    def write_touch(self, item: Class) -> None:
        """Write a function, in the module of the class, that reads, writes and aliases each of its fields."""
        index = item.index
        head = f"[{', '.join(item.parameters)}]" if item.parameters else ""
        bindings = self.base_bindings(index, list(item.parameters)) or {}
        source = f"export fn touch{index}{head}(o: {item.name}{head}) -> int32:\n    let total: int32 = 0\n"
        model = f"def touch{index}(o):\n    total = 0\n"
        for owner in self.order(index):
            kinds = bindings[owner]
            last, first = (kinds[-1], kinds[0]) if kinds else ("int32", "string")
            shape: Kind = ("list", first) if self.several else first
            source += f"    let n{owner}: int32 = o.n{owner}\n    o.n{owner} := n{owner} + 1\n"
            source += (
                f"    let l{owner}: list[{text(last)}] = o.l{owner}\n    o.l{owner} := [...l{owner}, ...o.l{owner}]\n"
            )
            source += f"    let x{owner}: {text(shape)} = o.x{owner}\n    o.x{owner} := x{owner}\n"
            source += f"    total += o.n{owner} + cnt(o.l{owner}) + cnt([x{owner}, o.x{owner}])\n"
            model += f"    o.n{owner} += 1\n    o.l{owner} = [*o.l{owner}, *o.l{owner}]\n"
            model += f"    total += o.n{owner} + len(o.l{owner}) + 2\n"
        self.sources[item.module] += source + "    return total\n"
        self.model += model + "    return total\n"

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
        more = self.chooser.choice(["", "", ", 6", ", z=7", f", y=[{value}]"])
        return f"{name}({value}{more})", f"K{index}({model}{more.replace(value, model)})"

    def write_main(self) -> None:
        chooser, module = self.chooser, self.modules - 1
        functions, main = "", "fn main() -> None:\n"
        concrete = [item for item in self.classes if not item.abstract]
        for item in chooser.sample(concrete, min(len(concrete), 5)):
            kinds = [self.random_kind([]) for _ in item.parameters]
            index = item.index
            built, built_model = self.construct(module, index, kinds)
            if item.module != module and chooser.random() < 0.4:
                # Only the result type of a function names the class.
                self.sources[item.module] += f"export fn mk{index}() -> {self.reference(item.module, index, kinds)}:\n"
                here, built_model = self.construct(item.module, index, kinds)
                self.sources[item.module] += f"    return {here}\n"
                self.imports[module][f"fn{item.module}.mk{index}"] = f"mk{index}"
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
            fields = [f"l{owner}", f"x{owner}"] if self.several else [f"l{owner}", f"x{owner}", f"z{owner}"]
            for call in (*fields, f"own{owner}()", f"def{owner}()"):
                line(call)
            if f"build{owner}" in item.methods:
                line(f"build{owner}()")
        known = set().union(*(self.classes[owner].methods for owner in self.order(static)))
        if "chain" in known:
            line("chain()")
        module = self.classes[static].module
        if module != self.modules - 1:
            self.imports[self.modules - 1][f"fn{module}.touch{static}"] = f"touch{static}"
        main += f"    print(touch{static}({view}))\n"
        self.model += f"print(touch{static}({view}))\n"
        for name in sorted(name for name in known if name.startswith(("one", "two", "call"))):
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
                    owner = key[2:].split(".")[0]
                    head += f"from m{owner} import {name}\n"
                    continue
                owner, index = map(int, key.split("."))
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
