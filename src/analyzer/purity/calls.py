"""What each kind of call adds to the facts of the body that makes it."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from src.analyzer.expressions.builtin_members import MUTATING_METHODS
from src.analyzer.purity.cells import ELEMENT, Cell, Root, join
from src.analyzer.purity.facts import (
    BLOCKING,
    BOUND_CALL,
    CAPTURE_WRITE,
    CONSOLE,
    EXTERNAL,
    PARAMETER_WRITE,
    PROMISE,
    UNKNOWN,
    Fact,
    Facts,
    signature_of,
)
from src.analyzer.standard import PURE_NATIVES, changes_its_argument
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, VariableSymbol
from src.analyzer.types import (
    ClassType,
    FunctionType,
    GenericType,
    JunctionType,
    SemanticType,
    TypeParameterType,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType

_CALLBACKS = frozenset({"transform", "filter", "each", "reduce"})
# Builtins that give one of their arguments back, maybe inside a Result or a Task.
_SAME_VALUE = frozenset({"Ok", "Err", "min", "max", "abs", "spawn"})
_ITERATORS = frozenset({"iter", "take", "skip", "next", "to_list"})
_NO_EFFECT = frozenset({"len", "range", "assert_eq", "assert_ne", "assert_matches"})
Arguments = dict[str, Cell | None]


class CallScannerMixin:
    program: Any
    home: Any
    frame: Any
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
        result: Arguments = {}
        omitted = node.metadata.get("bound_argument_defaults", ())
        for name, argument, missing in zip(names, nodes, omitted, strict=False):
            result[name] = None if missing else self.argument(argument)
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
    ) -> Cell:
        """Add the facts of a function to those of this body, and return its result."""
        facts = self.program.facts(unit)
        if promised:
            facts = facts.promised()
        self.apply_effects(facts, unit, arguments, node, bindings, name)
        return self.apply_structure(facts, arguments)

    def apply_effects(
        self: Any,
        facts: Facts,
        unit: Any,
        arguments: Arguments,
        node: ASTNode,
        bindings: dict[str, SemanticType],
        name: str = "",
    ) -> None:
        text = self.calls(name or getattr(unit, "name", ""))
        for fact in facts.found:
            kind = fact[0]
            if kind == PARAMETER_WRITE:
                if (cell := arguments.get(fact[1])) is not None:
                    for part in list(cell.parts(fact[2])):
                        self.write(part, node, text, unit, fact)
            elif kind in {BOUND_CALL, PROMISE}:
                self.bound_call(fact, bindings.get(fact[1]), node, text, unit)
            elif kind != CAPTURE_WRITE:
                self.add(fact, node, text, unit, fact)

    def apply_structure(self: Any, facts: Facts, arguments: Arguments) -> Cell:
        for first, second in facts.links:
            join(self.root_cell(first, arguments), self.root_cell(second, arguments))
        result = Cell(opaque=True)
        for path, root in facts.result:
            join(result.walk(path), self.root_cell(root, arguments))
        return result

    def root_cell(self: Any, root: Root, arguments: Arguments) -> Cell | None:
        if root.kind != "parameter":
            return Cell(root, opaque=True)
        cell = arguments.get(root.owner)
        return cell.walk(root.path) if cell is not None else None

    def bound_call(self: Any, fact: Fact, kind: Any, node: ASTNode, text: str, unit: Any) -> None:
        """Decide a call through a type parameter by the type that the caller gives it."""
        promise = fact[0] == PROMISE
        if isinstance(kind, UnknownType):
            self.add((UNKNOWN,), node, text)
            return
        if kind is None or isinstance(kind, TypeParameterType):
            self.add((fact[0], kind.name if kind is not None else fact[1], fact[2]), node, text, unit, fact)
            return
        base = kind.base if isinstance(kind, GenericType) else kind
        method = None
        owner = self.program.type_symbol(base, self.home)
        if isinstance(owner, ClassSymbol):
            method = self.home._find_method(owner, fact[2])
        elif isinstance(owner, ProtocolSymbol):
            method = owner.methods.get(fact[2])
        if method is None or signature_of(method).pure:
            return
        if isinstance(owner, ProtocolSymbol):
            found = {(UNKNOWN,)}
        else:
            found = {
                fact
                for target in self.program.implementations(owner, method)
                for fact in self.program.facts(self.program.unit(target)).found
                if fact[0] not in {BOUND_CALL, PROMISE}
            }
        if found and promise:
            self.program.broken_promises.setdefault(id(node), (node, self.home, kind, unit, fact))
        for effect in found:
            if effect[0] != PARAMETER_WRITE:
                self.add(effect, node, f"{text} with {kind}", method, effect)
            elif not promise:
                self.add((UNKNOWN,), node, f"{text} with {kind}", method, effect)

    # Calls of a function, by symbol or by value.

    def _call_expression(self: Any, node: ASTNode) -> Cell | None:
        return self.call(node, str(node.value), node.children)

    def call(self: Any, node: ASTNode, name: str, children: Sequence[ASTNode]) -> Cell | None:
        if "assert_comparison" in node.metadata or "assert_pattern" in node.metadata:
            for child in children:
                self.expression(child)
            return None
        if "junction_callable_receiver_expression" in node.metadata:
            return self.call_indexed(node, children)
        if name == "super":
            return self.call_super(node, children)
        symbol = node.metadata.get("resolved_symbol") or self.home.current_scope.lookup(name)
        known, value = self.lookup(name)
        if known and not isinstance(symbol, ClassSymbol):
            arguments = self.arguments(node, children)
            return self.call_value(value, getattr(symbol, "type", None), arguments, node, name)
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
            return self.call_value(self.module_variable(symbol, node), symbol.type, arguments, node, name)
        self.arguments(node, children)
        self.add((UNKNOWN,), node, self.calls(name))
        return Cell(opaque=True)

    def call_function(
        self: Any,
        symbol: FunctionSymbol,
        arguments: Arguments,
        node: ASTNode,
        bindings: dict[str, SemanticType],
        owner: str = "",
    ) -> Cell | None:
        target = self.function_target(symbol)
        name = f"{owner}.{symbol.name}" if owner else symbol.name
        if not isinstance(target, FunctionSymbol):
            return self.call_local(target, arguments, node, bindings)
        signature = signature_of(symbol)
        text = self.calls(name)
        if symbol.native_intrinsic is not None:
            return self.call_native(symbol, arguments, node, text)
        if symbol.c_function is not None and not symbol.c_function.export:
            if BLOCKING in signature.effects:
                self.add((BLOCKING,), node, f"{text}, a C function that can block")
            elif not signature.pure:
                self.add((EXTERNAL,), node, f"{text}, a C function that is not declared with `& {{}}`")
            return Cell(opaque=True)
        unit = self.program.unit(symbol)
        if unit is None:
            self.add((UNKNOWN,), node, f"{text}, which cannot be checked")
            return Cell(opaque=True)
        if id(unit) in self.program.decorated:
            if not signature.pure:
                self.add((UNKNOWN,), node, f"{text}, whose decorator does not return a `Callable[...] & {{}}`")
            return self.any_argument(arguments)
        return self.apply_unit(unit, name, arguments, node, bindings, promised=signature.pure)

    def call_local(
        self: Any, target: Any, arguments: Arguments, node: ASTNode, bindings: dict[str, SemanticType]
    ) -> Cell | None:
        """Call a local function or a lambda, whose captured values are values of this body."""
        if self.functions.get(id(target.function)) is not target:
            if not self.program.has_unit(target.function):
                self.add((UNKNOWN,), node, self.calls("a lambda"))
                return self.any_argument(arguments)
            pure = target.function.is_pure
            return self.apply_unit(target.function, "a lambda", arguments, node, bindings, promised=pure)
        if not target.done:
            # A recursive call: its arguments are values of the same parameters.
            for name, cell in arguments.items():
                join(target.parameters.get(name), cell)
            return target.result
        self.frame.local_calls.append((target, arguments, node, bindings))
        inside = target.summary()
        result = self.apply_structure(inside, arguments)
        return join(result, target.result if target.captured else None)

    def call_value(
        self: Any, value: Cell | None, kind: Any, arguments: Arguments, node: ASTNode, name: str
    ) -> Cell | None:
        """Call a function value: by its type when the type says enough, else by the functions it can be."""
        effects = kind.effects if isinstance(kind, FunctionType) else frozenset()
        if BLOCKING in effects:
            self.add((BLOCKING,), node, f"{self.calls(name)}, whose type says that it can block")
        value = value.find() if value is not None else Cell(opaque=True)
        known = bool(value.functions) and not value.opaque
        if isinstance(kind, FunctionType) and kind.pure and not known:
            return self.any_argument(arguments)
        if not known:
            self.add((UNKNOWN,), node, f"{self.calls(name)}, whose type does not end with `& {{}}`")
            return self.any_argument(arguments)
        result = None
        for target in list(value.functions.values()):
            named = self.renamed(target, arguments)
            symbol = isinstance(target, FunctionSymbol)
            parameters = target.type_parameters if symbol else target.function.type_parameters
            written = node.metadata.get("resolved_type_arguments", ())
            types = written if len(written) == len(parameters) else (UnknownType(),) * len(parameters)
            bindings = dict(zip(parameters, types, strict=True))
            part = (self.call_function if symbol else self.call_local)(target, named, node, bindings)
            result = join(result, part)
        return result

    def renamed(self: Any, target: Any, arguments: Arguments) -> Arguments:
        """Match arguments to the names of the function; a call through a type only has positions."""
        function = target.function if not isinstance(target, FunctionSymbol) else None
        names = (
            [parameter.name for parameter in function.params]
            if function is not None
            else list(target.type.parameter_names)
        )
        if set(arguments) <= set(names):
            return arguments
        return dict(zip(names, arguments.values(), strict=False))

    def any_argument(self: Any, arguments: Arguments) -> Cell:
        """The result of a function with no body to read: it can hold any argument."""
        result = Cell(opaque=True)
        for cell in arguments.values():
            join(result, cell)
            if cell is not None:
                join(result.field(ELEMENT), cell)
        return result

    def apply_defaults(
        self: Any, symbol: FunctionSymbol, node: ASTNode, arguments: Arguments, bindings: dict[str, SemanticType]
    ) -> None:
        """Evaluate the default of each parameter that a call omits."""
        omitted = node.metadata.get("bound_argument_defaults", ())
        names = node.metadata.get("bound_argument_names", ())
        for name, missing in zip(names, omitted, strict=False):
            if missing and (unit := self.program.default_unit(symbol, name)) is not None:
                text = f"{symbol.name}' for the default of '{name}"
                arguments[name] = self.apply_unit(unit, text, arguments, node, bindings)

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
            return None
        if name == "input":
            self.add((BLOCKING,), node, "calls 'input', which reads the keyboard")
            return None
        first = values[0] if values else None
        element = first.field(ELEMENT) if first is not None else None
        if name in _CALLBACKS:
            return self.call_stage(node, name, children, values)
        if name in _ITERATORS:
            if name != "iter" and first is not None:
                self.consume(first, children[0], node)
            result = Cell()
            join(result.field(ELEMENT), element)
            return element if name == "next" else result
        if name == "cancel":
            self.write(first, node, "cancels a task")
            return None
        if name in _SAME_VALUE:
            same: Cell | None = None
            for value in values:
                same = join(same, value)
            return same
        if name not in _NO_EFFECT:
            self.add((UNKNOWN,), node, self.calls(name))
        return None

    def call_stage(self: Any, node: ASTNode, name: str, children: list[ASTNode], values: list) -> Cell | None:
        source, callback = values[0], values[-1]
        kind = self.type_of(children[-1])
        self.consume(source, children[0], node)
        element = source.field(ELEMENT) if source is not None else None
        seed = values[1] if name == "reduce" else None
        given = {"0": element} if name != "reduce" else {"0": seed, "1": element}
        result = self.call_value(callback, kind, given, node, self.shown(children[-1]))
        if name == "reduce":
            return join(seed, result)
        if name == "each":
            return None
        stream = Cell()
        join(stream.field(ELEMENT), element if name == "filter" else result)
        return stream

    def shown(self: Any, node: ASTNode) -> str:
        return str(node.value) if node.type == ASTType.IDENTIFIER else "the callback"

    def call_native(self: Any, symbol: FunctionSymbol, arguments: Arguments, node: ASTNode, text: str) -> Cell:
        if BLOCKING in signature_of(symbol).effects:
            self.add((BLOCKING,), node, f"{text}, which can block")
        elif symbol.codegen_name not in PURE_NATIVES:
            self.add((EXTERNAL,), node, f"{text}, which works outside of the program")
        elif changes_its_argument(symbol.codegen_name):
            self.write(next(iter(arguments.values()), None), node, text)
        return Cell()

    # Members.

    def _class_member_access(self: Any, node: ASTNode) -> Cell | None:
        data = node.metadata
        if "junction_member_plan" in data:
            return self.junction_member(node)
        if isinstance(access := data.get("module_value_access"), ASTNode):
            symbol = data["module_value_symbol"]
            return self.descend(self.module_variable(symbol, node), access.children[0], node)
        if "module_member" in data:
            return self.named(data.get("resolved_symbol"), node)
        if not node.children:
            return self.receiver(node)
        member = node.children[0]
        if "module_member_call" in data or "module_class_static_call" in data:
            while member.type != ASTType.CALL_EXPRESSION:
                member = member.children[0]
            if "module_member_call" in data:
                return self.call(member, str(member.value), member.children)
            return self.call_method(member, None, node)
        return self.descend(self.receiver(node), member, node)

    def receiver(self: Any, node: ASTNode) -> Cell | None:
        """The value before the first dot of a member access."""
        data = node.metadata
        if isinstance(expression := data.get("junction_receiver_expression"), ASTNode):
            return self.expression(expression)
        name = "self" if node.value == "super" else str(node.value)
        known, value = self.lookup(name)
        if known:
            return value
        symbol = data.get("resolved_receiver_symbol") or data.get("resolved_local_receiver")
        symbol = symbol or data.get("receiver_symbol") or self.home.current_scope.lookup(name)
        return self.named(symbol, node) if isinstance(symbol, VariableSymbol) else None

    def descend(self: Any, holder: Cell | None, member: ASTNode, node: ASTNode) -> Cell | None:
        while True:
            if member.type == ASTType.CALL_EXPRESSION:
                return self.call_method(member, holder, node)
            holder = holder.field(str(member.value)) if holder is not None else None
            if not member.children:
                return holder
            member = member.children[0]

    def member_holder(self: Any, target: ASTNode) -> tuple[Cell | None, str]:
        """The object whose field a member access names, and the name of the field."""
        if isinstance(access := target.metadata.get("module_value_access"), ASTNode):
            holder, member = self.module_variable(target.metadata["module_value_symbol"], target), access.children[0]
        else:
            holder, member = self.receiver(target), target.children[0]
        while member.children:
            holder = holder.field(str(member.value)) if holder is not None else None
            member = member.children[0]
        if "junction_member_plan" in target.metadata and holder is not None:
            holder = holder.field(ELEMENT)  # The write reaches every value of the junction.
        return holder, str(member.value)

    def _safe_member_expression(self: Any, node: ASTNode) -> Cell | None:
        value = self.expression(node.children[0])
        access = node.metadata.get("safe_member_access")
        if not isinstance(access, ASTNode):
            return self.other(node)
        self.scopes.append((self.frame, {str(access.value): value}))
        result = self.expression(access)
        self.scopes.pop()
        return result

    def _string_template(self: Any, node: ASTNode) -> None:
        for child in node.children:
            value = self.expression(child)
            method = self.home._called_methods.get(id(child))
            if method is not None:
                kind = self.type_of(child)
                self.call_class_method(method, kind, {"self": value}, child)

    def call_method(self: Any, member: ASTNode, receiver: Cell | None, node: ASTNode) -> Cell | None:
        name = str(member.value)
        arguments = self.arguments(member, member.children)
        data = member.metadata
        if "builtin_member" in data:
            return self.call_builtin_method(name, data["builtin_member"], receiver, arguments, node)
        method = self.home._called_methods.get(id(member))
        if method is None:
            return self.call_requirement(member, receiver, arguments)
        arguments = {**arguments, "self": receiver}
        bindings = dict(zip(method.type_parameters, data.get("resolved_type_arguments", ()), strict=False))
        self.apply_defaults(method, member, arguments, bindings)
        if name == "new":
            owner = self.program.type_symbol(data.get("receiver_type"), self.home)
            return self.construct(owner, data.get("receiver_type"), arguments, member)
        kind = data.get("receiver_type")
        return self.call_class_method(method, kind, arguments, member, bindings, exact="super_class" in data)

    def call_class_method(
        self: Any,
        method: FunctionSymbol,
        kind: SemanticType | None,
        arguments: Arguments,
        node: ASTNode,
        bindings: dict[str, SemanticType] | None = None,
        *,
        exact: bool = False,
    ) -> Cell | None:
        """Call a method and, unless it is static or reached through `super`, every override that can run instead."""
        base = kind.base if isinstance(kind, GenericType) else kind
        owner = self.program.type_symbol(base, self.home) or self.program.owner_of(method)
        targets: Iterable[FunctionSymbol] = (method,)
        if owner is not None and not exact and not method.is_static and not signature_of(method).pure:
            targets = self.program.implementations(owner, method)
        result = None
        for target in targets:
            holder = self.program.owner_of(target)
            types = {**(bindings or {}), **self.class_bindings(owner, holder, kind)}
            self.verb = "calls" if target is method else "can call the override"
            called = self.call_function(target, arguments, node, types, holder.name if holder is not None else "")
            self.verb = "calls"
            result = join(result, called)
        return result

    def class_bindings(self: Any, owner: Any, holder: Any, kind: Any) -> dict[str, SemanticType]:
        if owner is None or holder is None or not isinstance(kind, (ClassType, GenericType)):
            return {}
        name = owner.name_of_base(holder)
        return self.home._base_type_bindings(owner, name, kind) if name is not None else {}

    def call_requirement(self: Any, member: ASTNode, receiver: Cell | None, arguments: Arguments) -> Cell:
        """Call a method of a protocol, through a protocol value or a bounded type parameter."""
        data = member.metadata
        kind = data.get("default_type_substitutions", {}).get("Self")
        text = self.calls(f"{kind}.{member.value}" if kind is not None else str(member.value))
        given = {**arguments, "self": receiver}
        protocol = self.home.current_scope.lookup(str(data.get("resolved_method_owner")))
        if not isinstance(protocol, ProtocolSymbol) and kind is not None:
            bound = self.home._lookup_symbol_by_codegen_name(str(data.get("resolved_method_owner")))
            protocol = bound or self.program.type_symbol(kind, self.home)
        method = protocol.methods.get(str(member.value)) if isinstance(protocol, ProtocolSymbol) else None
        if method is None or BLOCKING in signature_of(method).effects:
            self.add((UNKNOWN,) if method is None else (BLOCKING,), member, text)
        elif signature_of(method).pure:
            pass
        elif isinstance(kind, TypeParameterType):
            self.add((BOUND_CALL, kind.name, str(member.value)), member, text)
        else:
            self.add((UNKNOWN,), member, f"{text}, which the protocol does not declare pure")
        return self.any_argument(given)

    def call_builtin_method(
        self: Any, name: str, full_name: str, receiver: Cell | None, arguments: Arguments, node: ASTNode
    ) -> Cell | None:
        if full_name.startswith("pointer."):
            if name in {"read", "write"}:
                self.add((EXTERNAL,), node, "uses the memory behind a C pointer")
            return Cell(opaque=True)
        if receiver is None:
            return Cell()
        element = receiver.field(ELEMENT)
        if name in MUTATING_METHODS:
            self.write(receiver, node, f"calls '{name}' on it")
            for cell in arguments.values():
                join(element, cell)
        if name in {"keys", "values"}:
            result = Cell()
            join(result.field(ELEMENT), element)
            return result
        if name == "get":
            join(element, arguments.get("default"))
        return element

    def construct(self: Any, symbol: Any, kind: Any, arguments: Arguments, node: ASTNode) -> Cell:
        """Create an object: the initializers of its fields and its constructor run."""
        created = Cell()
        if not isinstance(symbol, ClassSymbol):
            self.add((UNKNOWN,), node, "creates an object that cannot be checked")
            return created
        for owner in (symbol, *symbol.base_symbols.values()):
            types = self.class_bindings(symbol, owner, kind) if isinstance(kind, GenericType) else {}
            if (fields := self.program.class_unit(owner)) is not None:
                self.apply_unit(fields, symbol.name, {"self": created}, node, types)
            constructor = owner.methods.get("new")
            if constructor is not None and (owner is symbol or "new" not in symbol.methods):
                given = {**(arguments if owner is symbol else {}), "self": created}
                self.apply_defaults(constructor, node, given, types)
                self.call_function(constructor, given, node, types, owner.name)
        return created

    def call_super(self: Any, node: ASTNode, children: Sequence[ASTNode]) -> None:
        arguments = {**self.arguments(node, children), "self": self.lookup("self")[1]}
        owner = self.program.owner_of_function(self.frame.function)
        for base in owner.base_symbols.values() if owner is not None else ():
            if (constructor := base.methods.get("new")) is not None:
                self.call_function(constructor, arguments, node, {}, base.name)

    def record_defaults(self: Any, node: ASTNode) -> None:
        symbol = self.program.type_symbol(self.type_of(node), self.home)
        supplied = {str(child.value) for child in node.children}
        if any(child.type == ASTType.SPREAD_EXPRESSION for child in node.children):
            return
        for name, unit in self.program.record_units(symbol):
            if name not in supplied:
                self.apply_unit(unit, f"{symbol.name}' for the default of '{name}", {}, node, {})

    # Junctions.

    def junction_member(self: Any, node: ASTNode) -> Cell | None:
        """A member of a junction is a member of each of its values, which the analyzer checked one by one."""
        value = self.receiver(node)
        element = value.field(ELEMENT) if value is not None else None
        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION:
            self.arguments(node.children[0], node.children[0].children)
        result = Cell()

        def visit(plan: Any) -> None:
            if isinstance(plan, ASTNode):
                part = plan.children[0] if plan.children else None
                if part is not None:
                    join(result.field(ELEMENT), self.descend(element, part, node))
            elif isinstance(plan, (list, tuple)):
                for item in plan:
                    visit(item)

        visit(node.metadata["junction_member_plan"])
        return result

    def call_indexed(self: Any, node: ASTNode, children: Sequence[ASTNode]) -> Cell | None:
        """Call one member of a junction of functions."""
        receiver = node.metadata["junction_callable_receiver_expression"]
        self.expression(receiver)
        arguments = self.arguments(node, children)
        kind = self.type_of(receiver)
        members = kind.members if isinstance(kind, JunctionType) else (kind,)
        for member in members:
            self.call_value(None, member, arguments, node, "a function of the junction")
        return self.any_argument(arguments)


__all__ = ["CallScannerMixin"]
