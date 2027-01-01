"""What each kind of call adds to the facts of the body that makes it."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from src.analyzer.expressions.builtin_members import MUTATING_METHODS
from src.analyzer.json_methods import JSON_METHODS
from src.analyzer.ownership.marks import finished_parameter
from src.analyzer.core_methods import ARITHMETIC, NEW_FROM_FIELDS
from src.analyzer.purity.cells import ELEMENT, PARAMETER, REACHABLE, Cell, Root, join
from src.analyzer.purity.facts import (
    BLOCKING,
    BOUND_CALL,
    CAPTURE_WRITE,
    CONSOLE,
    EFFECT,
    ESCAPE,
    EXTERNAL,
    LATE_WRITE,
    LEAK,
    NOT_EFFECTS,
    PARAMETER_WRITE,
    PROMISE,
    RESULT_WRITE,
    UNKNOWN,
    Fact,
    Facts,
    signature_of,
)
from src.analyzer.purity.frames import Frame, LocalCall, Specialized, ValueCall
from src.analyzer.purity.texts import CLONE, HASH, OPEN_TYPES, OPERATIONS
from src.analyzer.standard import PURE_NATIVES, changes_its_argument
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    PartType,
    ProtocolType,
    SemanticType,
    TypeParameterType,
    UnknownType,
    substitute_type,
)
from src.parser.schema import ASTNode, ASTType

# The step of a `PartType` that stands for a type and all that is inside it.
_INSIDE = "*"
# The methods of a built-in type that change it. A type argument with `add` is a number, a matrix or a record: a set
# conforms to no protocol with that name.
_CHANGES_ARGUMENT = MUTATING_METHODS - ARITHMETIC.keys()
_CALLBACKS = frozenset({"transform", "filter", "each", "reduce"})
# Builtins that give one of their arguments back, maybe inside a Result or a Task.
_SAME_VALUE = frozenset({"Ok", "Err", "min", "max", "abs", "spawn"})
_ITERATORS = frozenset({"iter", "take", "skip", "next", "to_list"})
_NO_EFFECT = frozenset({"len", "range", "assert_eq", "assert_ne", "assert_matches"})
Arguments = dict[str, Cell | None]


def _inside(whole: SemanticType) -> PartType:
    return PartType(PartType(whole, _INSIDE), _INSIDE)


class CallScannerMixin:
    program: Any
    home: Any
    frame: Any
    summaries: dict[int, Facts]
    # Changes for a call that only some subclass makes.
    verb = "calls"

    def calls(self, name: str) -> str:
        return f"{self.verb} a lambda" if name in {"<lambda>", "a lambda"} else f"{self.verb} '{name}'"

    # Arguments.

    def arguments(self: Any, node: ASTNode, children: Sequence[ASTNode]) -> Arguments:
        """The cell of each parameter; every argument is evaluated once."""
        for child in children:
            value = child.children[0] if child.type == ASTType.NAMED_ARGUMENT else child
            self.values[id(value)] = self.expression(value)
        names = node.metadata.get("bound_argument_names", ())
        nodes = node.metadata.get("bound_arguments", ())
        omitted = node.metadata.get("bound_argument_defaults", ()) or (False,) * len(nodes)
        result: Arguments = {}
        for name, argument, missing in zip(names, nodes, omitted, strict=False):
            if not missing:
                result[name] = self.argument(argument)
        if not nodes:
            # Nothing says which parameter an argument is for, so the callee can change any of them.
            result = {f"{position} ": self.argument(child) for position, child in enumerate(children)}
        for child in children:
            if child.type == ASTType.SPREAD_EXPRESSION and (value := self.expression(child)) is not None:
                # Any parameter after the spread can hold one of its elements.
                for name in names:
                    result[name] = join(result.get(name), value.field(ELEMENT))
        return result

    def argument(self: Any, argument: Any) -> Cell | None:
        if not isinstance(argument, ASTNode) or argument.type == ASTType.SPREAD_EXPRESSION:
            return None  # The source of a spread is an argument of its own.
        return self.values.get(id(argument)) if id(argument) in self.values else self.expression(argument)

    # Applying what a callee does.

    def apply_unit(
        self: Any,
        unit: Any,
        name: str,
        arguments: Arguments,
        node: ASTNode,
        bindings: dict[str, SemanticType],
        *,
        promised: bool = False,
        created: bool = False,
    ) -> Cell:
        """Add the facts of a function to those of this body, and return its result."""
        facts = self.program.facts(unit)
        if promised:
            facts = facts.promised(getattr(unit, "name", ""))
            if any(isinstance(kind, UnknownType) for kind in bindings.values()):
                self.remove_constructor_promises(facts, unit, node, bindings)
        result = self.apply_structure(facts, arguments)
        self.apply_effects(facts, unit, arguments, node, bindings, name, result, created=created)
        return result

    def apply_effects(
        self: Any,
        facts: Facts,
        unit: Any,
        arguments: Arguments,
        node: ASTNode,
        bindings: dict[str, SemanticType],
        name: str = "",
        result: Cell | None = None,
        *,
        created: bool = False,
    ) -> None:
        text = self.calls(name or getattr(unit, "name", ""))
        for fact in facts.found:
            kind = fact[0]
            if kind in {PARAMETER_WRITE, LATE_WRITE}:
                if created and fact[1:] == ("self", ()):
                    continue  # No one else has the object yet.
                if kind == PARAMETER_WRITE and not fact[2]:
                    self.finish_argument(fact[1], arguments, node, text, unit, fact)
                for cell, path in self.written(arguments, fact):
                    self.write(cell, node, text, unit, fact, path=path, given=kind == PARAMETER_WRITE)
            elif kind == RESULT_WRITE:
                self.write(result, node, text, unit, fact, path=fact[1], given=False)
            elif kind == LEAK:
                self.apply_leak(fact, arguments, node, bindings, text)
            elif kind in {BOUND_CALL, PROMISE}:
                for argument in self.type_arguments(fact[1], bindings):
                    self.bound_call(fact, argument, node, text, unit)
            elif kind == EFFECT:
                # The type of a function already lists its effects. An initializer has no type.
                if self.program.is_unit(unit):
                    self.performs((fact[1],), node, name)
            elif kind not in {CAPTURE_WRITE, ESCAPE}:
                self.add(fact, node, text, unit, fact)

    def finish_argument(
        self: Any, name: str, arguments: Arguments, node: ASTNode, text: str, unit: Any, fact: Fact
    ) -> None:
        """End a value that nothing can change, such as a record: it has no cell, and the parameter still ends."""
        names, nodes = (node.metadata.get(key, ()) for key in ("bound_argument_names", "bound_arguments"))
        given = dict(zip(names, nodes, strict=False)).get(name)
        if arguments.get(name) is not None or not isinstance(given, ASTNode) or given.type != ASTType.IDENTIFIER:
            return
        frame, scope = next((item for item in reversed(self.scopes) if given.value in item[1]), (None, {}))
        if frame is self.frame and scope is frame.scope and given.value in frame.parameters:
            self.add((PARAMETER_WRITE, str(given.value), ()), node, text, unit, fact)

    def written(self: Any, arguments: Arguments, fact: Fact) -> list[tuple[Cell | None, tuple[str, ...]]]:
        """The values that a write to a part of a parameter can change, and which part of them."""
        if fact[1] in arguments:
            return [(arguments[fact[1]], fact[2])]
        # The call does not tell which argument this is.
        return [(cell, path) for cell in arguments.values() for path in ((), (REACHABLE,))]

    def apply_leak(
        self: Any, fact: Fact, arguments: Arguments, node: ASTNode, bindings: dict[str, SemanticType], text: str
    ) -> None:
        condition = fact[3:]
        conditions: list[tuple[str, ...]] = [] if condition else [()]
        for kind in self.type_arguments(condition[0], bindings) if condition else ():
            if isinstance(kind, TypeParameterType) or kind is None:
                conditions.append((self.fact_name(kind) if kind is not None else condition[0], condition[1]))
            elif not self.changes_nothing(kind, condition[1]):
                conditions.append(())
        if not conditions:
            return
        # A leak covers every part of the value.
        cells = [
            cell.walk(path[:-1] if path[-1:] == (REACHABLE,) else path)
            for cell, path in self.written(arguments, fact)
            if cell is not None
        ]
        for condition in dict.fromkeys(conditions):
            self.leak(cells, node, f"{text}, which can change it", condition)

    def changes_nothing(self: Any, kind: SemanticType, name: str) -> bool:
        """Whether the method that a type argument brings changes none of its arguments."""
        if name in OPERATIONS and not all(
            target is not None and self.writes_nothing(target) for target, _ in self.bound_core_methods(kind, name)
        ):
            return False
        base = kind.base if isinstance(kind, GenericType) else kind
        owner = self.program.type_symbol(base, self.home)
        method = self.home._find_method(owner, name) if isinstance(owner, ClassSymbol) else None
        if name in OPERATIONS and (method is None or self.is_core_method(method, owner)):
            return True
        if method is None:
            return not isinstance(base, (ClassType, ProtocolType, UnknownType)) and name not in _CHANGES_ARGUMENT
        return all(map(self.writes_nothing, self.program.implementations(owner, method)))

    def writes_nothing(self: Any, method: FunctionSymbol) -> bool:
        facts = self.program.facts(self.program.unit(method))
        return not any(fact[0] in {PARAMETER_WRITE, LEAK, UNKNOWN, BOUND_CALL} for fact in facts.found)

    def apply_structure(self: Any, facts: Facts, arguments: Arguments, result: Cell | None = None) -> Cell:
        """Join the arguments of a call as its callee joins them, and build what it gives."""
        for first, second in facts.links:
            join(self.root_cell(first, arguments), self.root_cell(second, arguments))
        for root in facts.stores:
            if (cell := self.root_cell(root, arguments)) is not None and not cell.constant:
                cell.find().opaque = True
        result = result or self.new(opaque=True)
        for path, root in facts.result:
            join(result.walk(path), self.root_cell(root, arguments))
        for place, other in facts.shared:
            join(result.walk(place), result.walk(other))
        return result

    def root_cell(self: Any, root: Root, arguments: Arguments) -> Cell | None:
        if root.kind != PARAMETER:
            return self.outside(root)
        if root.owner not in arguments:
            # The call does not tell which argument this is.
            cell = None
            for argument in arguments.values():
                cell = join(cell, argument.collapse() if argument is not None else None)
            return cell
        cell = arguments[root.owner]
        return cell.walk(root.path) if cell is not None else None

    def type_argument(self: Any, name: str, bindings: dict[str, SemanticType]) -> SemanticType | None:
        """The type that a call gives to a type parameter; None for a parameter of the code around the call.

        The name can also be an associated type of a protocol, which the class for its type parameter tells.
        """
        projection = name.startswith("@")
        if projection:
            # Track a direct projection through generic forwarding. A different
            # parameter may satisfy the same protocol with an unrelated type.
            receiver, _, name = name[1:].partition(":")
            value = bindings.get(receiver)
            if isinstance(value, TypeParameterType):
                return TypeParameterType(f"@{value.name}:{name}")
            if value is None:
                return None if receiver in self.own_types() else UnknownType()
            bindings = {receiver: value}
        elif (kind := bindings.get(name)) is not None:
            return kind
        found = set()
        for value in bindings.values():
            symbol = self.program.type_symbol(value, self.home)
            for known in (value, *getattr(symbol, "protocol_implementations", {}).values()):
                found |= {kind for item, kind in getattr(known, "associated_bindings", ()) if item == name}
        is_open = any(isinstance(value, OPEN_TYPES) for value in bindings.values())
        if len(found) == 1 and not is_open and not self.home._contains_type_parameter(kind := found.pop()):
            return kind
        return UnknownType() if projection or found or not is_open and name not in self.own_types() else None

    def fact_name(self: Any, kind: SemanticType) -> str:
        """Return the name of an open type in a fact, from which `type_arguments` finds the type again.

        A recursion can reach a part of a part, and so on without an end. So all that is further inside has one name.
        """
        if not isinstance(kind, PartType):
            return kind.name
        whole = kind.whole
        if isinstance(whole, PartType):
            while isinstance(whole, PartType):
                whole = whole.whole
            kind = _inside(whole)
        self.program.parts[kind.name] = kind
        return kind.name

    def type_arguments(self: Any, name: str, bindings: dict[str, SemanticType]) -> list[SemanticType | None]:
        """The types that a call gives to a name in a fact. None stands for a parameter of the code around the call."""
        part = self.program.parts.get(name)
        if part is None:
            return [self.type_argument(name, bindings)]
        if part.step != _INSIDE:
            kind = substitute_type(part, bindings)
            return [kind] if not isinstance(kind, PartType) or kind.exists else []
        root = substitute_type(part.whole.whole, bindings)
        return [
            _inside(kind) if isinstance(kind, OPEN_TYPES) else kind
            for kind in dict.fromkeys(component_types(root))
            if isinstance(kind, SemanticType) and (not isinstance(kind, PartType) or kind.exists)
        ]

    def own_types(self: Any) -> set[str]:
        """The type parameters of the code that is read."""
        functions = [frame.function for frame in self.stack if frame.function is not None]
        owner = self.program.owner_of_function(self.unit.function) if self.unit is not None else None
        return {name for item in (*functions, owner) for name in getattr(item, "type_parameters", ())}

    def bound_call(self: Any, fact: Fact, kind: Any, node: ASTNode, text: str, unit: Any) -> None:
        """Decide a call through a type parameter by the type that the caller gives it."""
        promise = fact[0] == PROMISE
        if isinstance(kind, UnknownType):
            self.break_promise(promise, "?", node, unit, fact)
            self.add((UNKNOWN,), node, text)
            return
        if kind is None or isinstance(kind, TypeParameterType):
            self.add((fact[0], self.fact_name(kind) if kind is not None else fact[1], fact[2]), node, text, unit, fact)
            return
        base = kind.base if isinstance(kind, GenericType) else kind
        owner = self.program.type_symbol(base, self.home)
        text = f"{text} with {kind}"
        if fact[2] in OPERATIONS:
            for part, operation in self.operations(kind, fact[2]):
                if isinstance(part, OPEN_TYPES):
                    self.add((fact[0], self.fact_name(part), operation), node, text, unit, fact)
            self.bound_methods(self.bound_core_methods(kind, fact[2]), fact, kind, node, text, unit)
            declared = self.home._find_method(owner, fact[2]) if isinstance(owner, ClassSymbol) else None
            if isinstance(owner, ProtocolSymbol):
                declared = owner.methods.get(fact[2])
            if declared is None or self.is_core_method(declared, owner):
                return
            # The method that the type parameter asks for only has the name of a core method.
        if fact[2] == "default" and (parts := self.composed_default(kind)) is not None:
            self.run_defaults(fact, parts, kind, node, text)
            return
        if fact[2] in JSON_METHODS and (found := self.program.json_function(kind, fact[2])) is not None:
            self.bound_methods([found], fact, kind, node, text, unit)
            return
        if isinstance(owner, ProtocolSymbol):
            method = owner.methods.get(fact[2])
            if method is None or not signature_of(method).pure:
                self.break_promise(promise, kind, node, unit, fact)
                self.add((UNKNOWN,), node, text)
            return
        method = self.home._find_method(owner, fact[2]) if isinstance(owner, ClassSymbol) else None
        if method is None:
            if isinstance(base, (ClassType, ProtocolType)) or fact[2] in _CHANGES_ARGUMENT:
                self.add((UNKNOWN,), node, text)
            return
        targets = [method] if method.is_static else self.program.implementations(owner, method)
        found = []
        for target in targets:
            holder = self.program.owner_of(target)
            types = {**self.unknown_types(owner, holder), **self.class_bindings(owner, holder, kind)}
            found.append((target, types))
        self.bound_methods(found, fact, kind, node, text, unit)

    def bound_core_methods(self: Any, kind: SemanticType, name: str) -> list[tuple[FunctionSymbol | None, dict]]:
        """The methods that show, compare or hash a type argument; None for one that is not known."""
        objects = [item for item in self.operations(kind, name) if not isinstance(item[0], OPEN_TYPES)]
        return [found for part, operation in objects for found in self.core_methods(part, operation)]

    def bound_methods(
        self: Any, targets: Iterable[tuple[Any, dict]], fact: Fact, kind: Any, node: ASTNode, text: str, unit: Any
    ) -> None:
        """Add what the methods that a type argument brings do."""
        promise, broken = fact[0] == PROMISE, False
        for target, types in targets:
            if target is None:
                broken = True
                self.add((UNKNOWN,), node, text)
                continue
            facts = self.program.facts(self.program.unit(target))
            for effect in (facts.promised(target.name) if signature_of(target).pure else facts).found:
                if effect[0] in {BOUND_CALL, PROMISE}:
                    # The type argument is generic, and has a type argument of its own.
                    for argument in self.type_arguments(effect[1], types):
                        self.bound_call(effect, argument, node, text, target)
                elif effect[0] == PARAMETER_WRITE:
                    broken = True
                    if not promise:
                        self.add((UNKNOWN,), node, text, target, effect)
                elif effect[0] == RESULT_WRITE and fact[2] in JSON_METHODS:
                    continue  # The generic function takes the result as one that can change later.
                elif effect[0] not in NOT_EFFECTS:
                    broken = True
                    self.add(effect, node, text, target, effect)
        self.break_promise(promise and broken, kind, node, unit, fact)

    def break_promise(self: Any, broken: bool, kind: Any, node: ASTNode, unit: Any, fact: Fact) -> None:
        if broken:
            self.program.broken_promises.setdefault(id(node), (node, self.home, kind, unit, fact))

    # A function that cannot be followed.

    def unfollowed(
        self: Any, held: Iterable[Cell | None], node: ASTNode, kind: Any, *, text: str = "", known: bool = False
    ) -> Cell | None:
        """The result of code that is only known by its type: it can be any part of what the code was given.

        `text` says that the code can change what it was given. Without `known`, the result can also be an object that
        the code keeps somewhere else.
        """
        cells = [cell for cell in held if cell is not None]
        if text:
            self.leak(cells, node, f"gives it to {text}, which can change it")
        if not self.can_change(kind):
            return None
        result = Cell(opaque=True).collapse()
        for cell in cells:
            for part in list(cell.reachable()):
                # Changing the result is changing the outside object, so it does not have to share the cell.
                for root in self.roots_of(part):
                    join(result, self.outside(root))
            if not cell.find().roots:
                join(result, cell)
        if not known:
            return join(result, self.unknown())
        # The code can still have the result, and change it later.
        self.write(result, node, "calls code that can change its result later", path=(REACHABLE,), given=False)
        return result.find()

    # Calls of a function, by symbol or by value.

    def _call_expression(self: Any, node: ASTNode) -> Cell | None:
        return self.call(node, str(node.value), node.children)

    def call(self: Any, node: ASTNode, name: str, children: Sequence[ASTNode]) -> Cell | None:
        if "lemma_call" in node.metadata:
            # Codegen leaves the call out, so its arguments are a pure function of the names around it.
            self.function_frame(node.metadata["lemma_call"], children, None, node)
            return None
        if "assert_comparison" in node.metadata or "assert_pattern" in node.metadata:
            # The message of a failure shows the values.
            values = [self.expression(child) for child in children]
            for value, child in zip(values, children, strict=True):
                self.text(value, self.type_of(child), child)
            if "assert_comparison" in node.metadata:
                self.compare_operands("==", children, values, node)
            return None
        if "junction_callable_receiver_expression" in node.metadata:
            return self.call_indexed(node, children)
        if name == "super":
            return self.call_super(node, children)
        if name == NEW_FROM_FIELDS:
            if "default_fields" in node.metadata:
                return self.default_object(node, children)
            made = Cell()
            for field, value in zip(
                node.metadata["fields"], [self.expression(child) for child in children], strict=True
            ):
                if value is not None:
                    join(made.field(field), value)
            return made
        symbol = node.metadata.get("resolved_symbol") or self.home.current_scope.lookup(name)
        known, value = self.lookup(name)
        if known and value is not None:
            self.called[id(node)] = value
        elif not known:
            # The call can be read without the function that declares the name.
            known, value = (value := self.program.local_callee(node)) is not None, value
        if known and not isinstance(symbol, ClassSymbol):
            arguments = self.arguments(node, children)
            return self.call_value(value, self.kind_of(value, symbol, node), arguments, node, name)
        if isinstance(symbol, ClassSymbol):
            return self.construct(symbol, self.type_of(node), self.arguments(node, children), node)
        if isinstance(symbol, FunctionSymbol):
            if symbol.is_builtin:
                return self.call_builtin(node, name, children)
            arguments = self.arguments(node, children)
            bindings = dict(zip(symbol.type_parameters, node.metadata.get("resolved_type_arguments", ()), strict=False))
            self.apply_defaults(symbol, node, arguments, bindings)
            return self.call_function(symbol, arguments, node, bindings)
        if isinstance(symbol, VariableSymbol):
            arguments = self.arguments(node, children)
            return self.call_value(self.named(symbol, node), symbol.type, arguments, node, name)
        arguments = self.arguments(node, children)
        self.add((UNKNOWN,), node, self.calls(name))
        return self.unfollowed(arguments.values(), node, self.type_of(node), text=f"'{name}'")

    def kind_of(self: Any, value: Cell | None, symbol: Any, node: ASTNode) -> Any:
        """The type of a called local name. The type of the call says as much when the name has no symbol."""
        return getattr(symbol, "type", None) or node.metadata.get("specialized_signature")

    def call_function(
        self: Any,
        symbol: FunctionSymbol,
        arguments: Arguments,
        node: ASTNode,
        bindings: dict[str, SemanticType],
        owner: str = "",
        *,
        promised: bool = False,
        created: bool = False,
    ) -> Cell | None:
        target = self.function_target(symbol)
        name = f"{owner}.{symbol.name}" if owner else symbol.name
        if not isinstance(target, FunctionSymbol):
            return self.call_local(target, arguments, node, bindings)
        signature = signature_of(symbol)
        text = self.calls(name)
        self.performs(signature.effects, node, name)
        if symbol.native_intrinsic is not None:
            return self.call_native(symbol, arguments, node, text, bindings)
        reason = ""
        unit = self.program.unit(symbol)
        if symbol.c_function is not None and not symbol.c_function.export:
            if (finished := finished_parameter(symbol)) is not None:
                self.write(arguments.get(finished), node, f"{text}, which finishes it")
                self.finish_argument(finished, arguments, node, f"{text}, which finishes it", None, ())
            if BLOCKING in signature.effects:
                self.add((BLOCKING,), node, f"{text}, a C function that can block")
            elif not signature.pure:
                help = f"If '{symbol.name}' has no effects, end its import with `& {{}}`"
                self.add((EXTERNAL,), node, f"{text}, a C function that is not declared with `& {{}}`", help=help)
        elif unit is None:
            reason = "which cannot be checked"
        elif id(unit) in self.program.decorated:
            if not signature.pure:
                reason = "whose decorator does not return a `Callable[...] & {}`"
        else:
            promised = promised or signature.pure
            return self.apply_unit(unit, name, arguments, node, bindings, promised=promised, created=created)
        if reason:
            self.add((UNKNOWN,), node, f"{text}, {reason}")
        changes = "" if signature.pure else f"'{name}'"
        return self.unfollowed(arguments.values(), node, signature.returns, text=changes)

    def call_local(
        self: Any, target: Frame, arguments: Arguments, node: ASTNode, bindings: dict[str, SemanticType]
    ) -> Cell | None:
        """Call a local function or a lambda, whose captured values are values of this body."""
        self.performs(target.kind.effects if target.kind is not None else (), node, target.name)
        if not self.is_own(target):
            return self.apply_unit(
                self.program.register(target), target.name, arguments, node, bindings, promised=target.is_pure
            )
        call = LocalCall(target, arguments, node, bindings, not target.done, self.late)
        self.frame.local_calls.append(call)
        if not target.done:
            # A recursive call: its arguments are values of the same parameters.
            for name, cell in arguments.items():
                join(target.parameters.get(name), cell)
            target.again = target.again or Cell()
            return target.again
        call.result = Cell(opaque=True)
        self.summaries = {}
        self.join_call(call)
        return call.result

    def call_value(
        self: Any,
        value: Cell | None,
        kind: Any,
        arguments: Arguments,
        node: ASTNode,
        name: str,
        *,
        late: bool = False,
    ) -> Cell | None:
        """Call a function value: by its type when the type says enough, else by the functions it can be."""
        if isinstance(kind, FunctionType):
            self.performs(kind.effects, node, name)
            if BLOCKING in kind.effects:
                self.add((BLOCKING,), node, f"{self.calls(name)}, whose type says that it can block")
        result = Cell() if self.can_change(getattr(kind, "returns", None)) else None
        call = ValueCall(self.frame, value or Cell(opaque=True), kind, arguments, node, name, result, late)
        self.value_calls.append(call)
        if self.repeats:
            # A later statement can give the name another function, which this call runs the next time.
            self.step = object()
        self.decide(call)
        return result

    def decide(self: Any, call: ValueCall) -> bool:
        """Apply the functions that a called value can be, and tell whether any of them is new."""
        value, node, name = call.value.find(), call.node, call.name
        promised = isinstance(call.kind, FunctionType) and call.kind.pure
        before = len(call.seen)
        around, self.frame, self.late = (self.frame, self.late), call.frame, call.late
        # In code that runs later, the caller can have put another function there.
        replaced = value.lent and (call.frame.yielded is not None or bool(call.frame.captured))
        if (value.is_open or replaced) and None not in call.seen:
            call.seen.add(None)
            if not promised:
                help = f"Write the type of '{name}' as `Callable[...] & {{}}`"
                self.add((UNKNOWN,), node, f"{self.calls(name)}, whose type does not end with `& {{}}`", help=help)
            elif any(node.metadata.get("bound_argument_defaults", ())):
                self.add((UNKNOWN,), node, f"{self.calls(name)} without an argument whose default is not known")
            held = (*call.arguments.values(), value)
            # A value that comes from a parameter brings what it can give; its caller knows it.
            known = any(root.kind == PARAMETER for root in value.roots)
            kind = getattr(call.kind, "returns", None)
            join(call.result, self.unfollowed(held, node, kind, text="" if promised else f"'{name}'", known=known))
        for key, target in list(value.functions.items()) if None not in call.seen else ():
            if key not in call.seen:
                call.seen.add(key)
                join(call.result, self.call_target(target, call))
        self.frame, self.late = around
        return len(call.seen) > before

    def call_target(self: Any, target: Any, call: ValueCall) -> Cell | None:
        written = call.node.metadata.get("resolved_type_arguments", ())
        if isinstance(target, Specialized):
            target, written = target.function, target.types
        symbol = isinstance(target, FunctionSymbol)
        parameters = target.type_parameters if symbol else target.function.type_parameters
        types = written if len(written) == len(parameters) else (UnknownType(),) * len(parameters)
        bindings = dict(zip(parameters, types, strict=True))
        arguments, omitted = self.renamed(target, call)
        self.apply_defaults(target, call.node, arguments, bindings, omitted)
        return (self.call_function if symbol else self.call_local)(target, arguments, call.node, bindings)

    def renamed(self: Any, target: Any, call: ValueCall) -> tuple[Arguments, set[str]]:
        """Match arguments to the parameters of the function by position, and tell which ones the call omits.

        The analyzer named the arguments of the call as one function or a type names them, and the value can be
        another function, with the same names in another order.
        """
        function = target.function if not isinstance(target, FunctionSymbol) else None
        names = (
            [parameter.name for parameter in function.params]
            if function is not None
            else list(target.type.parameter_names)
        )
        given = call.node.metadata.get("bound_argument_names", ())
        if not call.arguments.keys() <= set(given):
            given = tuple(call.arguments)  # A stage of a pipe has no names.
        own = dict(zip(given, names, strict=False))
        # A name without a place in the function stays, so the argument still counts as one that it can change.
        arguments = {own.get(name, f"{name} "): cell for name, cell in call.arguments.items()}
        return arguments, {own[name] for name in self.omitted(call.node) if name in own}

    @staticmethod
    def omitted(node: ASTNode) -> set[str]:
        """The parameters that a call leaves to their defaults."""
        names, omitted = (node.metadata.get(key, ()) for key in ("bound_argument_names", "bound_argument_defaults"))
        return {name for name, is_omitted in zip(names, omitted, strict=False) if is_omitted}

    def apply_defaults(
        self: Any,
        target: Any,
        node: ASTNode,
        arguments: Arguments,
        bindings: dict[str, SemanticType],
        omitted: set[str] | None = None,
    ) -> None:
        """Evaluate the default of each parameter that a call omits."""
        missing = self.omitted(node) if omitted is None else omitted
        if isinstance(target, Frame):
            defaults, owner = target.defaults, target.name
        else:
            defaults, owner = self.program.defaults(target), target.name
        for name, default in defaults.items():
            if name in arguments and name not in missing:
                continue
            if isinstance(default, Frame):
                value = self.call_local(default, dict(arguments), node, bindings)
            else:
                value = self.apply_unit(default, f"{owner}' for the default of '{name}", arguments, node, bindings)
            arguments[name] = join(arguments.get(name), value)

    # Builtins and natives.

    def call_builtin(self: Any, node: ASTNode, name: str, children: Sequence[ASTNode]) -> Cell | None:
        if (items := node.metadata.get("builtin_spread_arguments")) is not None:
            for child in children:
                self.expression(child)
            children = items
        children = [*children]
        values = [self.expression(child) for child in children]
        for child, value in zip(children, values, strict=True):
            self.values[id(child)] = value
        if name == "print":
            self.add((CONSOLE,), node, "prints")
            for child, value in zip(children, values, strict=True):
                self.text(value, self.type_of(child), child)
            return None
        if name == "input":
            self.add((BLOCKING,), node, "calls 'input', which reads the keyboard")
            return None
        first = values[0] if values else None
        element = self.element(first, self.type_of(children[0])) if children else None
        if name in _CALLBACKS:
            return self.call_stage(node, name, children, values)
        if name in _ITERATORS:
            if name != "iter" and first is not None:
                self.consume(first, children[0], node)
            if name == "next":
                return element
            result = Cell()
            if element is not None:
                join(result.field(ELEMENT), element)
            return result
        if name == "cancel":
            self.write(first, node, "cancels a task", stores=False)
            return Cell()
        if name in _SAME_VALUE:
            same: Cell | None = None
            for value in values:
                same = join(same, value)
            if name in {"min", "max"} and children:
                self.order(same, same, self.type_of(children[0]), node)
            return same if same is not None else Cell()
        if name in _NO_EFFECT:
            return Cell()
        self.add((UNKNOWN,), node, self.calls(name))
        return self.unfollowed(values, node, self.type_of(node), text=f"'{name}'")

    def call_stage(self: Any, node: ASTNode, name: str, children: list[ASTNode], values: list) -> Cell | None:
        source, callback = values[0], values[-1]
        kind = self.type_of(children[-1])
        self.consume(source, children[0], node)
        element = self.element(source, self.type_of(children[0]))
        seed = values[1] if name == "reduce" else None
        given = {"0": element} if name != "reduce" else {"0": seed, "1": element}
        late = name in {"transform", "filter"}
        result = self.call_value(callback, kind, given, node, self.shown(children[-1]), late=late)
        if name == "reduce":
            return join(seed, result)
        if name == "each":
            return None
        stream = Cell()
        if name != "filter":
            element = result
        if element is not None:
            join(stream.field(ELEMENT), element)
        return stream

    def shown(self: Any, node: ASTNode) -> str:
        return str(node.value) if node.type == ASTType.IDENTIFIER else "the callback"

    def call_native(
        self: Any,
        symbol: FunctionSymbol,
        arguments: Arguments,
        node: ASTNode,
        text: str,
        bindings: dict[str, SemanticType],
    ) -> Cell:
        if BLOCKING in signature_of(symbol).effects:
            self.add((BLOCKING,), node, f"{text}, which can block")
        elif symbol.codegen_name not in PURE_NATIVES:
            self.add((EXTERNAL,), node, f"{text}, which works outside of the program")
            self.leak(arguments.values(), node, f"gives it to '{symbol.name}', which can change it")
        elif changes_its_argument(symbol.codegen_name):
            self.write(next(iter(arguments.values()), None), node, text)
        elif symbol.native_intrinsic in {"sigil_value_hash", "sigil_value_secret_hash"}:
            self.operate(HASH, (arguments.get("value"),), bindings.get("T"), node)
        elif symbol.native_intrinsic == "sigil_value_clone":
            return self.operate(CLONE, (arguments.get("value"),), bindings.get("T"), node)
        elif symbol.native_intrinsic == "sigil_values_equal":
            self.compare(arguments.get("left"), arguments.get("right"), bindings.get("T"), node)
        return Cell()


__all__ = ["Arguments", "CallScannerMixin"]
