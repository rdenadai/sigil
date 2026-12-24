"""One random body as two programs: in one an operation is an ordinary function, in the other it is performed.

The handler answers with that same function, so both programs must print the same lines. The body needs no
interpreter, so it holds more of the language than the programs of `handler_programs.py`: named arguments, defaults,
fields, module variables that an operation replaces, optional calls, closures, protocols, unions and collections.
"""

import random


PRELUDE = """effect Out:
    fn put(k: string) -> string:
        ...
protocol Speaks:
    fn speak(self, x: string) -> string:
        ...
class Item:
    pub text: string
    pub items: list[string] = []
    fn new(text: string):
        self.text = text
    fn both(self, x: string, y: string = 'y') -> string:
        return `{self.text}{x}{y}`
    fn late(self, x: string, y: string = OP('l')) -> stringEFFECTS:
        return `{self.text}{x}{y}`
    fn deep(self, x: string) -> stringEFFECTS:
        return `{self.text}{x}{OP(x)}`
    fn me(self) -> Item:
        print(`me {self.text}`)
        return self
    fn speak(self, x: string) -> string:
        return `<{self.text}{x}>`
    fn found(self, x: string) -> Option[string]:
        return x == self.text ? None : x
class Loud(Item):
    pub mark: string = '!'
    override fn speak(self, x: string) -> string:
        return `<<{self.text}{x}>>`
class Box:
    pub item: Item
    pub other: Option[Item] = None
    fn new(item: Item):
        self.item = item
let item: Item = Item('G')
let box: Box = Box(Item('B'))
let call: Callable[string, string] = lambda x: string => `f{x}`
let turn: int32 = 0
fn answer(k: string) -> string:
    print(k)
    turn := (turn + 1) % 7
    if turn == 1:
        item := Item(`G{turn}`)
    else if turn == 2:
        box.item := Item(`B{turn}`)
    else if turn == 3:
        call := lambda x: string => `F{x}`
    else if turn == 4:
        box.item.items := []
        box.other := box.other is None ? Item('O') : None
    return `{k}'`
fn say(k: string) -> string:
    print(`say {k}`)
    return k
fn join(a: string, b: string, c: string = '.') -> string:
    return `({a}{b}{c})`
fn ask(a: string, b: string = OP('q')) -> stringEFFECTS:
    return `[{a}{b}]`
fn loud(k: string) -> LoudEFFECTS:
    return Loud(OP(k))
fn show(v: Union[int32, string]) -> string:
    return match v:
        n: int32 => `int {n}`
        s: string => s
fn same[T](v: T, k: string) -> TEFFECTS:
    OP(k)
    return v
"""


class _Body:
    def __init__(self, seed):
        self.random = random.Random(seed)
        self.count = 0

    def _letter(self):
        return f"'{self.random.choice('abcd')}'"

    def name(self):
        self.count += 1
        return f"v{self.count}"

    def _op(self, names, depth):
        return f"OP({self.text(names, depth - 1)})"

    def item(self, names, depth):
        """An expression of the class `Item`."""
        forms = ["item", "box.item", "Item({})", "loud({})", "item.me()", "same(box.item, {})"]
        return self.random.choice(forms).format(self.text(names, depth - 1))

    def flag(self, names, depth):
        left, right = self.text(names, depth - 1), self.text(names, depth - 1)
        operator = self.random.choice(["==", "!=", "<"])
        flag = f"({left} {operator} {right})"
        if depth > 1 and self.random.random() < 0.3:
            flag = f"({flag} {self.random.choice(['and', 'or'])} {self.flag(names, depth - 1)})"
        return flag

    def option(self, names, depth):
        """An expression of the type `Option[string]`."""
        method = self.random.choice(["both", "speak", "late", "deep"])
        return f"box.other?.{method}({self.text(names, depth - 1)})"

    def text(self, names, depth):
        """An expression of the type `string`."""
        if depth <= 0 or self.random.random() < 0.15:
            return self.random.choice([*names, self._letter(), "item.text", "box.item.text"])
        a, b = self.text(names, depth - 1), self.text(names, depth - 1)
        kind = self.random.randrange(17)
        if kind < 3:
            return self._op(names, depth)
        if kind == 3:
            return f"join({a}, {b})"
        if kind == 4:
            return f"join(b={a}, a={b})"
        if kind == 5:
            return f"ask({a})"
        if kind == 6:
            return f"({self.flag(names, depth - 1)} ? {a} : {b})"
        if kind == 7:
            return f"({self.option(names, depth)} ?? {b})"
        if kind == 8:
            return f"({self.option(names, depth - 1)} ?? {self.option(names, depth - 1)} ?? {b})"
        if kind == 9:
            return f"call({a})"
        if kind == 10:
            return f"show({self.random.choice(['turn', a])})"
        if kind == 11:
            return f"join({a}, c=say({b}), b='')"
        if kind == 12:
            return f"say({a})"
        receiver = self.random.choice(["item", "box.item", "item.me()", f"Item({self._letter()})"])
        arguments = self.random.choice([a, a, f"y={a}, x={b}", f"{a}, {b}"])
        if self.random.random() < 0.3:
            return f"{receiver}.{self.random.choice(['speak', 'deep'])}({a})"
        return f"{receiver}.{self.random.choice(['both', 'late'])}({arguments})"

    def template(self, names):
        """A template, which cannot hold another one or a quote of its own kind."""
        parts = (f"{{{self.text(names, 2)}}}" for _ in range(self.random.randint(1, 3)))
        return f"`{'-'.join(parts)}`"

    def value(self, names):
        return self.template(names) if self.random.random() < 0.25 else self.text(names, 3)

    def block(self, names, depth, indent):
        names, lines = list(names), []
        for _ in range(self.random.randint(2, 4)):
            kind, name = self.random.randrange(16), self.name()
            value = self.value(names)
            if kind < 3:
                lines.append(f"let {name}: string = {value}")
                names.append(name)
            elif kind == 3:
                lines.append(f"let {name}: Union[int32, string] = {value}")
                lines.append(f"print(show({name}))")
            elif kind == 4:
                lines.append(f"let {name}: Speaks = {self.item(names, 2)}")
                lines.append(f"print({name}.speak({value}))")
            elif kind == 5:
                lines.append(f"let {name}: Option[string] = {self.option(names, 2)}")
                lines.append(f"print({name} ?? {value})")
            elif kind == 6:
                lines.append(f"{self.random.choice(['item.text', 'box.item.text'])} := {value}")
            elif kind == 7:
                lines.append(f"box.item.items.append({value})")
                lines.append("print(box.item.items)")
            elif kind == 8:
                lines.append(f"for {name} in [{value}, {self.text(names, 2)}]:")
                lines.append(f"    print({name})")
            elif kind == 9:
                lines.append(f"let {name} = {{{value}: {self.text(names, 2)}}}")
                lines.append(f"print({name})")
            elif kind == 10:
                lines.append(f"let {name} = {self.flag(names, 2)} ? call : (lambda x: string => `n{{x}}`)")
                lines.append(f"print({name}({self.text(names, 2)}))")
            elif kind == 11:
                lines.append(f"let ({name}, {name}b) = ({value}, {self.text(names, 2)})")
                names += [name, f"{name}b"]
            elif kind == 12:
                lines.append(f"box.other := {self.item(names, 2)}")
            elif kind == 13 or depth == 0:
                lines.append(f"print({value})")
            else:
                opening = f"for {name} in 0..2:" if kind == 14 else f"if {self.flag(names, 2)}:"
                lines.append(opening)
                lines += self.block(names, depth - 1, "    ")
        return [f"{indent}{line}" for line in lines]


def differential_programs(seed):
    """Return the source of the ordinary program and of the one that performs."""
    body = _Body(seed)
    source = [*body.block(["s"], 2, "    "), f"    return {body.value(['s'])}"]
    program = f"{PRELUDE}fn body(s: string) -> stringEFFECTS:\n" + "\n".join(source)
    ending = "    print(`{item.text} {box.item.text} {box.item.items}`)\n"
    ordinary = f"{program}\nfn main() -> None:\n    let r: string = body('s')\n    print(r)\n{ending}"
    handler = "    let r: string = handle body('s'):\n        effect Out.put(k) => resume answer(k)\n"
    performing = f"{program}\nfn main() -> None:\n{handler}    print(r)\n{ending}"
    return (
        ordinary.replace("EFFECTS", "").replace("OP(", "answer("),
        performing.replace("EFFECTS", " & {Out}").replace("OP(", "perform Out.put("),
    )
