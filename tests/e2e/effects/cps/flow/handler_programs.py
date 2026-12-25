"""Random programs of functions, handlers and clauses, and a direct interpreter of SEP-022 for them.

A program is a tree of tuples. Expressions: ("text", s), ("name", n), ("join", parts), ("call", f, arguments),
("perform", effect, arguments), ("resume", value), ("handle", computation, {effect: (parameters, block)}) and
("method", m, omitted, [receiver, argument]): when the argument is `omitted`, it is the default of the parameter.
Statements: ("let", n, value), ("set", n, value), ("print", value), ("return", value), ("loop", count, block),
("drop", value), ("if", n, text, block, block), ("match", call, n, statement, statement) and ("try", block, value),
whose `finally` prints the value. Every value is a string. An object of the class `Item` is the string in its field, in a variable whose name starts with "o".
"""

import copy
import random


EFFECTS = {"Ask": ("next", 1), "Out": ("put", 1), "Two": ("pick", 2)}
PRELUDE = "".join(
    f"effect {effect}:\n    fn {name}({', '.join(f'a{i}: string' for i in range(count))}) -> string:\n        ...\n"
    for effect, (name, count) in EFFECTS.items()
)
PRELUDE += """fn good(x: string) -> Result[string, string]:
    return Ok(x)
fn bad(x: string) -> Result[string, string]:
    return Err(x)
fn join(a: string, b: string) -> string:
    return `{a}{b}`
"""
# Each method has an effect of its own, and a default that performs may have another one.
METHODS = {
    "both": ("Two", "pick", "x, self.text", [("name", "x"), ("name", "text")], None),
    "late": ("Ask", "next", "self.text", [("name", "text")], "Out"),
    "twin": ("Ask", "next", "x", [("name", "x")], "Ask"),
    "calm": (None, None, None, None, "Two"),
}
OBJECT = "o"


def _default(effect):
    return "perform", effect, [("text", "d")] * EFFECTS[effect][1]


def _methods():
    """Return the source of the class, and its methods as functions whose first parameter is the field."""
    source = "class Item:\n    text: string\n    fn new(text: string):\n        self.text = text\n"
    functions = {}
    for name, (effect, operation, written, arguments, default) in METHODS.items():
        value = f" = {_expression_source(_default(default), '')[1:-1]}" if default else ""
        result, parts = "string", [("name", "text"), ("name", "x")]
        text = "{self.text}{x}"
        if effect:
            result += f" & {{{effect}}}"
            parts.append(("perform", effect, arguments))
            text += f"{{perform {effect}.{operation}({written})}}"
        source += f"    fn {name}(self, x: string{value}) -> {result}:\n        return `{text}`\n"
        functions[name] = ["text", "x"], [("return", ("join", parts))], False
    return source, functions


LETTERS = "abcd"
# A clause that resumes twice doubles the work left, so a program over these limits is not used.
STEPS, LINES, DEPTH, TEXT = 20_000, 60, 400, 200


class TooLong(Exception):
    pass


class _Scope(dict):
    """The variables of a function or a clause. `suspended` holds the computation that a clause can resume."""

    def __init__(self, parent=None, suspended=None):
        super().__init__()
        self.parent, self.suspended = parent, suspended

    def owner(self, name):
        return self if name in self else self.parent.owner(name)

    def __deepcopy__(self, memo):
        copied = memo[id(self)] = _Scope()
        copied.update(self)
        copied.parent = copy.deepcopy(self.parent, memo)
        copied.suspended = copy.deepcopy(self.suspended, memo)
        return copied


class _Frame:
    """One entry of the interpreter stack: what remains to do in `kind` when a value arrives."""

    def __init__(self, kind, node=None, scope=None, count=0):
        self.kind, self.node, self.scope, self.count = kind, node, scope, count
        self.position, self.values = 0, []

    def __deepcopy__(self, memo):
        # The program itself is never changed, so the copy shares its nodes.
        copied = _Frame(self.kind, self.node, copy.deepcopy(self.scope, memo), self.count)
        copied.position, copied.values = self.position, list(self.values)
        return copied


def _resumes(node):
    """Report a `resume` in a part of a clause. One in a nested clause belongs to that clause."""
    if isinstance(node, list):
        return any(map(_resumes, node))
    if node[0] == "resume":
        return True
    children = node[1:2] if node[0] == "handle" else node[1:]
    return any(_resumes(child) for child in children if isinstance(child, (list, tuple)))


def _last_resumes(block, resumed=False):
    """Return the ids of the `return resume` values before which no other `resume` of the clause can run.

    One in a loop or in a `try`, which has a `finally`, is not the last step of its clause.
    """
    found = set()
    for statement in block:
        if statement[0] == "return" and statement[1][0] == "resume" and not resumed and not _resumes(statement[1][1]):
            found.add(id(statement[1]))
        elif statement[0] == "if":
            found |= _last_resumes(statement[3], resumed) | _last_resumes(statement[4], resumed)
            # A block that ends with a `return` does not reach what follows.
            resumed |= any(_resumes(inner) for inner in statement[3:] if inner[-1][0] != "return")
            continue
        resumed |= _resumes(statement)
    return found


class Interpreter:
    def __init__(self, functions):
        self.functions, self.stack, self.printed = {**functions, **_methods()[1]}, [], []
        self.last = set()

    def run(self, block):
        self._enter(block, _Scope())
        value = None
        for _ in range(STEPS):
            if not self.stack:
                return self.printed
            if len(self.stack) > DEPTH or len(self.printed) > LINES or len(value or "") > TEXT:
                break
            value = self._statement() if value is None else self._receive(value)
        raise TooLong

    def _enter(self, block, scope):
        self.stack += [_Frame("function", scope=scope), _Frame("block", block, scope)]

    def _leave(self, frame):
        """Run what a frame that ends or is dropped still has to do."""
        if frame.kind == "finally":
            self.printed.append(self._evaluate(frame.node, frame.scope))
        elif frame.kind == "function" and frame.scope.suspended is not None:
            self._drop(frame.scope)

    def _drop(self, scope):
        """Drop the computation that a clause did not continue, its newest frame first."""
        suspended, scope.suspended = scope.suspended, None
        for frame in reversed(suspended):
            self._leave(frame)

    def _drop_finished(self, suspended):
        """Drop the originals of the clauses that only wait to return a resumed copy: an outer handler takes over."""
        for index in reversed(range(len(suspended))):
            frame = suspended[index]
            if frame.kind != "function" or frame.scope.suspended is None:
                continue
            waiting = []
            for above in suspended[index + 1 :]:
                if above.kind in {"function", "handle"}:
                    break
                waiting.append(above)
            if (
                index + len(waiting) + 1 < len(suspended)
                and waiting[-1].kind == "statement"
                and waiting[-1].node[0] == "return"
                and waiting[-1].node[1][0] == "resume"
                and not any(above.kind == "finally" for above in waiting)
            ):
                self._drop(frame.scope)

    def _statement(self):
        """Start the next statement of the block on the stack. Return the value it starts with, or None."""
        frame = self.stack[-1]
        if frame.position == len(frame.node):
            if frame.count > 1:
                frame.count, frame.position = frame.count - 1, 0
                return None
            self.stack.pop()
            while self.stack and self.stack[-1].kind in {"finally", "function"}:
                self._leave(self.stack.pop())  # Only `main` ends without a `return`.
            return None
        statement = frame.node[frame.position]
        frame.position += 1
        if statement[0] == "loop":
            self.stack.append(_Frame("block", statement[2], frame.scope, statement[1]))
        elif statement[0] == "if":
            _, name, text, taken, skipped = statement
            block = taken if frame.scope.owner(name)[name] == text else skipped
            self.stack.append(_Frame("block", block, frame.scope))
        elif statement[0] == "try":
            self.stack += [_Frame("finally", statement[2], frame.scope), _Frame("block", statement[1], frame.scope)]
        else:
            self.stack.append(_Frame("statement", statement, frame.scope))
            return self._evaluate(statement[1] if statement[0] == "match" else statement[-1], frame.scope)
        return None

    def _evaluate(self, node, scope):
        """Return the value of an expression, or None when a statement must run first."""
        if node[0] == "shown":  # The value that a `finally` prints reads only variables.
            return "".join(self._evaluate(part, scope) for part in node[1])
        while node[0] in {"resume", "handle"}:
            self.stack.append(_Frame(node[0], node, scope))
            node = node[1]
        if node[0] == "text":
            return node[1]
        if node[0] == "name":
            return scope.owner(node[1])[node[1]]
        self.stack.append(_Frame("operands", node, scope))
        return self._evaluate(node[-1][0], scope)

    def _receive(self, value):
        """Give a value to the entry on top of the stack. Return the next value, or None when a statement is next."""
        frame = self.stack[-1]
        if frame.kind == "operands":
            frame.values.append(value)
            operands = frame.node[-1]
            if len(frame.values) < len(operands):
                return self._evaluate(operands[len(frame.values)], frame.scope)
            self.stack.pop()
            return self._apply(frame.node, frame.values)
        self.stack.pop()
        if frame.kind == "resume":
            return self._resume(frame.node, frame.scope, value)
        if frame.kind == "statement":
            return self._finish(frame.node, frame.scope, value)
        return value

    def _apply(self, node, values):
        if node[0] == "join":
            return "".join(values)
        if node[0] in {"call", "method"}:
            if node[1] in {"good", "bad"}:
                return node[1], values[0]
            parameters, block, _ = self.functions[node[1]]
            scope = _Scope()
        else:
            handler = max(
                index for index, frame in enumerate(self.stack) if frame.kind == "handle" and node[1] in frame.node[2]
            )
            suspended = self.stack[handler:]
            del self.stack[handler:]
            self._drop_finished(suspended)
            parameters, block = suspended[0].node[2][node[1]]
            self.last |= _last_resumes(block)
            scope = _Scope(suspended[0].scope, suspended)
        scope.update(zip(parameters, values, strict=True))
        self._enter(block, scope)
        return None

    def _resume(self, node, scope, value):
        """Go on with the computation when this is the last step of the clause, and with a copy of it otherwise.

        A copy shares the variables that belong to what is around the handler.
        """
        if id(node) in self.last:
            suspended, scope.suspended = scope.suspended, None
            self.stack += suspended
            return value
        shared = {}
        for around in (*(frame.scope for frame in self.stack), scope.suspended[0].scope):
            while around is not None:
                shared[id(around)] = around
                around = around.parent
        self.stack += copy.deepcopy(scope.suspended, shared)
        return value

    def _finish(self, statement, scope, value):
        if statement[0] == "match":
            outcome, scope[statement[2]] = value
            self.stack.append(_Frame("block", [statement[3 if outcome == "good" else 4]], scope))
        elif statement[0] == "let":
            scope[statement[1]] = value
        elif statement[0] == "set":
            scope.owner(statement[1])[statement[1]] = value
        elif statement[0] == "print":
            self.printed.append(value)
        elif statement[0] == "drop":
            pass
        else:
            while (left := self.stack.pop()).kind != "function":
                self._leave(left)
            self._leave(left)
            return value
        return None


def effects(node, signatures):
    """Return the effects that an expression, a statement or a list of them may perform."""
    if isinstance(node, list):
        return set().union(*(effects(item, signatures) for item in node))
    found = set()
    if node[0] == "handle":
        found = effects(node[1], signatures) - set(node[2])
        return found.union(*(effects(block, signatures) for _, block in node[2].values()))
    if node[0] == "perform":
        found.add(node[1])
    elif node[0] == "call":
        found |= signatures.get(node[1], set())
    elif node[0] == "method" and METHODS[node[1]][0]:
        found.add(METHODS[node[1]][0])
    return found.union(*(effects(child, signatures) for child in node[1:] if isinstance(child, (list, tuple))))


class Generator:
    def __init__(self, seed):
        self.random = random.Random(seed)
        self.names = 0
        self.functions, self.signatures = {}, {}
        for index in range(self.random.randint(2, 5)):
            parameters = [self._name() for _ in range(self.random.randint(1, 2))]
            fails = self.random.random() < 0.3
            block = self._block(parameters, [], 2)
            if fails:
                value = self._expression(parameters, 2)
                block[-1] = ("return", ("call", self.random.choice(["good", "bad"]), [value]))
            self.functions[f"f{index}"] = parameters, block, fails
            self.signatures[f"f{index}"] = effects(block, self.signatures)
        self.main = self._main()

    def _name(self):
        self.names += 1
        return f"v{self.names}"

    def _atom(self, names):
        names = [name for name in names if not name.startswith(OBJECT)]
        if names and self.random.random() < 0.65:
            return "name", self.random.choice(names)
        return "text", self.random.choice(LETTERS)

    def _operands(self, count, names, depth, clause):
        return [self._expression(names, depth - 1, clause) for _ in range(count)]

    def _expression(self, names, depth, clause=False):
        choice = self.random.random()
        if depth <= 0 or choice < 0.2:
            return self._atom(names)
        if choice < 0.4:
            return "join", self._operands(self.random.randint(2, 3), names, depth, clause)
        if clause and choice < 0.6:
            return "resume", self._expression(names, depth - 1, clause)
        if choice < 0.78:
            effect = self.random.choice(sorted(EFFECTS))
            return "perform", effect, self._operands(EFFECTS[effect][1], names, depth, clause)
        if choice < 0.9:
            return self._method(names, depth, clause)
        plain = [name for name, (_, _, fails) in self.functions.items() if not fails]
        if not plain:
            return self._atom(names)
        name = self.random.choice(plain)
        return "call", name, self._operands(len(self.functions[name][0]), names, depth, clause)

    def _method(self, names, depth, clause=False):
        """Call a method of a variable, or of a new object whose field may come from a value that suspends."""
        name = self.random.choice(sorted(METHODS))
        objects = [name for name in names if name.startswith(OBJECT)]
        if objects and self.random.random() < 0.5:
            receiver = "name", self.random.choice(objects)
        else:
            receiver = self._expression(names, depth - 1, clause)
        default = METHODS[name][-1]
        omitted = default is not None and self.random.random() < 0.6
        argument = _default(default) if omitted else self._expression(names, depth - 1, clause)
        return "method", name, omitted, [receiver, argument]

    def _handle(self, names, assigned, depth):
        """Return a `handle` of a computation that performs, or None."""
        computation = self._expression(names, 2)
        performed = sorted(effects(computation, self.signatures))
        if not performed:
            return None
        clauses = {}
        for effect in self.random.sample(performed, self.random.randint(1, len(performed))):
            parameters = [self._name() for _ in range(EFFECTS[effect][1])]
            clauses[effect] = parameters, self._block(names + parameters, assigned, depth - 1, clause=True)
        return "handle", computation, clauses

    def _value(self, names, assigned, depth, clause):
        handled = self._handle(names, assigned, depth) if depth > 0 and self.random.random() < 0.4 else None
        return handled or self._expression(names, 2, clause)

    def _match(self, names, assigned, clause):
        """Match on the result of a call, which may have effects."""
        name = self.random.choice([*(name for name, (_, _, fails) in self.functions.items() if fails), "good", "bad"])
        count = len(self.functions[name][0]) if name in self.functions else 1
        bound = self._name()
        arms = [("set", self.random.choice(assigned), self._expression([*names, bound], 1, clause)) for _ in range(2)]
        return "match", ("call", name, self._operands(count, names, 2, clause)), bound, *arms

    def _block(self, names, assigned, depth, clause=False, nested=False):
        names, assigned, block = list(names), list(assigned), []
        for _ in range(self.random.randint(1, 3)):
            choice = self.random.random()
            if choice < 0.1:
                name = OBJECT + self._name()
                block.append(("let", name, self._expression(names, 1, clause)))
                names.append(name)
            elif choice < 0.35 or not assigned:
                name = self._name()
                block.append(("let", name, self._value(names, assigned, depth, clause)))
                names.append(name)
                assigned.append(name)
            elif choice < 0.55:
                target = self.random.choice(assigned)
                block.append(("set", target, self._value(names, assigned, depth, clause)))
            elif choice < 0.6:
                handled = self._handle(names, assigned, depth) if depth > 0 else None
                block.append(("drop", handled or self._method(names, 2, clause)))
            elif choice < 0.65:
                block.append(("print", self._expression(names, 2, clause)))
            elif choice < 0.8:
                block.append(self._match(names, assigned, clause))
            elif depth > 0 and choice > 0.95:
                block.append(("try", self._block(names, assigned, depth - 1, clause, nested=True), self._shown(names)))
            elif depth > 0:
                inner = [self._block(names, assigned, depth - 1, clause, nested=True) for _ in range(2)]
                # A variable to assign to always exists here, and it holds a string.
                condition = self.random.choice(assigned), self.random.choice(LETTERS)
                block.append(("loop", 2, inner[0]) if choice < 0.9 else ("if", *condition, *inner))
        if not nested:
            if clause and assigned and self.random.random() < 0.3:
                early = [("return", ("resume", self._expression(names, 1, clause)))]
                condition = self.random.choice(assigned), self.random.choice(LETTERS)
                block.append(("if", *condition, early, self._block(names, assigned, 0, clause, nested=True)))
            if clause:
                value = self._expression(names, 2, clause)
                value = ("resume", value) if self.random.random() < 0.4 else value
            else:
                value = self._value(names, assigned, depth, False)
            last = ("return", value)
            block.append(("try", [last], self._shown(names)) if self.random.random() < 0.4 else last)
        return block or [("print", self._atom(names))]

    def _shown(self, names):
        """Return what a `finally` prints: a mark of its own, and a variable."""
        self.names += 1
        return "shown", [("text", f"end{self.names} "), self._atom(names)]

    def _main(self):
        """Handle a call of each function in a value that also reads a variable that the clauses change."""
        block = [("let", "seen", ("text", "a"))]
        for index, (name, (parameters, _, fails)) in enumerate(self.functions.items()):
            if fails or not self.signatures[name]:
                continue
            performed = "perform", self.random.choice(sorted(self.signatures[name])), None
            asked = (*performed[:2], [("text", "q")] * EFFECTS[performed[1]][1])
            computation = "join", [("call", name, [asked] * len(parameters)), ("name", "seen")]
            clauses = {}
            for effect in sorted(self.signatures[name]):
                clause = [self._name() for _ in range(EFFECTS[effect][1])]
                body = self._block([*clause, "seen"], ["seen"], 1, clause=True)
                if effects(body, self.signatures):
                    body = [("set", "seen", ("join", [("name", clause[0]), ("text", "b")]))]
                    body.append(("return", ("resume", ("name", clause[-1]))))
                clauses[effect] = clause, body
            block += [("let", f"r{index}", ("handle", computation, clauses)), ("print", ("name", f"r{index}"))]
        return [*block, ("print", ("name", "seen"))]


def _expression_source(node, indent, template=True):
    kind = node[0]
    if kind == "text":
        return f"'{node[1]}'"
    if kind == "name":
        return node[1]
    if kind == "resume":
        return f"(resume {_expression_source(node[1], indent, template)})"
    if kind == "handle":
        lines = [f"handle {_expression_source(node[1], indent)}:"]
        for effect, (parameters, block) in node[2].items():
            lines.append(f"{indent}    effect {effect}.{EFFECTS[effect][0]}({', '.join(parameters)}):")
            lines += _block_source(block, f"{indent}        ")
        return "\n".join(lines)
    if kind in {"join", "shown"} and template:
        parts = (part[1] if part[0] == "text" else f"{{{_expression_source(part, indent, False)}}}" for part in node[1])
        return f"`{''.join(parts)}`"
    operands = [_expression_source(operand, indent, template) for operand in node[-1]]
    if kind == "join":  # A template cannot hold another one.
        text = operands.pop()
        while operands:
            text = f"join({operands.pop()}, {text})"
        return text
    if kind == "perform":
        return f"(perform {node[1]}.{EFFECTS[node[1]][0]}({', '.join(operands)}))"
    if kind == "method":
        receiver = operands[0] if node[-1][0][-1][:1] == OBJECT else f"Item({operands[0]})"
        return f"{receiver}.{node[1]}({'' if node[2] else operands[1]})"
    return f"{node[1]}({', '.join(operands)})"


def _block_source(block, indent):
    lines = []
    for statement in block:
        kind = statement[0]
        if kind == "loop":
            lines += [f"{indent}for i in 0..{statement[1]}:", *_block_source(statement[2], f"{indent}    ")]
        elif kind == "if":
            _, name, text, taken, skipped = statement
            lines += [f"{indent}if {name} == '{text}':", *_block_source(taken, f"{indent}    ")]
            lines += [f"{indent}else:", *_block_source(skipped, f"{indent}    ")]
        elif kind == "try":
            lines += [f"{indent}try:", *_block_source(statement[1], f"{indent}    "), f"{indent}finally:"]
            lines.append(f"{indent}    print({_expression_source(statement[2], indent)})")
        elif kind == "match":
            lines.append(f"{indent}match {_expression_source(statement[1], indent)}:")
            for name, arm in zip(("Ok", "Err"), statement[3:], strict=True):
                lines.append(f"{indent}    {name}({statement[2]}) => {_block_source([arm], '')[0]}")
        else:
            value = _expression_source(statement[-1], indent)
            if kind == "let" and statement[1].startswith(OBJECT):
                lines.append(f"{indent}let {statement[1]}: Item = Item({value})")
                continue
            opening = {"drop": "", "let": "let {}: string = ", "set": "{} := ", "print": "print(", "return": "return "}[
                kind
            ]
            lines.append(f"{indent}{opening.format(statement[1])}{value}{')' if kind == 'print' else ''}")
    return lines


def random_program(seed):
    """Return the source of a random program and the lines it prints, or None when it runs for too long."""
    generator = Generator(seed)
    try:
        printed = Interpreter(generator.functions).run(generator.main)
    except TooLong:
        return None
    lines = []
    for name, (parameters, block, fails) in generator.functions.items():
        result = "Result[string, string]" if fails else "string"
        if generator.signatures[name]:
            result += f" & {{{', '.join(sorted(generator.signatures[name]))}}}"
        lines.append(f"fn {name}({', '.join(f'{parameter}: string' for parameter in parameters)}) -> {result}:")
        lines += _block_source(block, "    ")
    lines += ["fn main() -> None:", *_block_source(generator.main, "    "), ""]
    return PRELUDE + _methods()[0] + "\n".join(lines), "\n".join([*printed, ""])
