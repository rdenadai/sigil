"""Purity of the functions of a whole program, computed only for the functions that a question reaches.

The analyzer already resolved every name, call and type, so a program that never says `pure` or `& {}` pays nothing
here. Effects on the caller and on the module are facts of a function; they follow its calls to a fixed point.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from src.analyzer.contracts.names import is_made
from src.analyzer.json_methods import json_function
from src.analyzer.ownership.marks import finishes_object
from src.analyzer.purity.bodies import BodyScanner
from src.analyzer.purity.cells import MODULE, Cell
from src.analyzer.purity.facts import (
    BOUND_CALL,
    ESCAPE,
    GLOBAL_WRITE,
    LEAK,
    MODULE_READ,
    NOT_EFFECTS,
    PARAMETER_WRITE,
    PROMISE,
    Cause,
    Fact,
    Facts,
    rank,
    signature_of,
)
from src.analyzer.purity.frames import Frame, Specialized
from src.analyzer.purity.texts import TO_STRING
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import (
    FunctionType,
    GenericType,
    JunctionType,
    OptionType,
    PartType,
    PrimitiveType,
    RangeType,
    EnumType,
    RecordType,
    ResultType,
    SemanticType,
    TupleType,
    TypeParameterType,
    UnionType,
)
from src.analyzer.walk import executed_nodes
from src.parser.decorators.statements import FINISHES
from src.parser.schema import ASTNode, ASTType


@dataclass(eq=False, slots=True)
class Unit:
    """Code that runs together but is no function: module statements, initializers, or the default of a parameter."""

    name: str
    home: Any
    nodes: tuple[ASTNode, ...]
    parameters: tuple[str, ...] = ()
    # A generic function and the types of its parameters: the unit does what their methods do.
    given: tuple[Any, dict[str, SemanticType]] | None = None
    # The unit runs the core method with the name of the unit on `self`, which has this type.
    shown: SemanticType | None = None


def _never(fact: Fact) -> bool:
    return False


def is_open(fact: Fact) -> bool:
    """Whether a type argument decides."""
    return fact[0] in {BOUND_CALL, PROMISE}


@dataclass(frozen=True, slots=True)
class Impurity:
    """Why a call or a function is not pure: a chain of statements, from the one asked about to the effect."""

    fact: Fact
    steps: tuple[Cause, ...]


class PurityAnalysis:
    """Answers `call_impurity(call)` and `function_impurity(symbol)` for the analyzed modules of a program."""

    def __init__(self, homes: Iterable[Any]) -> None:
        self.homes = tuple(homes)
        self.checks: dict[int, Any] = {}
        # The parts of unknown types that facts name, by their names there.
        self.parts: dict[str, PartType] = {}
        self.broken_promises: dict[int, tuple] = {}
        self.module_variables: dict[int, VariableSymbol] = {}
        self._numbers: dict[int, int] = {}
        self.decorated: set[int] = set()
        self._facts: dict[int, Facts] = {}
        self._units: dict[int, Any] = {}
        self._dependents: dict[int, dict[int, None]] = {}
        self._pending: dict[int, Any] = {}
        self._scanning: list[int] = []
        self._scanners: dict[int, BodyScanner] = {}
        # The facts of local functions and lambdas, which are scanned with the function around them.
        self._local_facts: dict[int, Facts] = {}
        self._can_change: dict[SemanticType, bool] = {}
        # The code that contains each call, and what the calls of local names call in the code that was asked about.
        self._around: dict[int, Any] = {}
        self._callees: dict[int, Cell] = {}
        self._json_functions: dict[str, FunctionSymbol] = {}
        self._indexed = False
        # The change of each module variable that something changes, once the whole program is read.
        self._writers: dict[int, Cause] | None = None

    # The questions.

    def function_impurity(self, symbol: FunctionSymbol) -> Impurity | None:
        """Why a function can have an effect, or None. A type parameter with an unpromised method counts as one."""
        self.index()
        if signature_of(symbol).pure:
            return None
        unit = self.unit(symbol)
        if unit is not None and id(unit) not in self.decorated and not signature_of(symbol).effects:
            return self.first_impurity(unit)
        node = symbol.declaration if isinstance(symbol.declaration, ASTNode) else ASTNode(ASTType.CALL_EXPRESSION)
        call = ASTNode(ASTType.CALL_EXPRESSION, symbol.name, [], node.token, {"resolved_symbol": symbol})
        return self.call_impurity(call, self.homes[-1])

    def override_impurity(self, symbol: FunctionSymbol) -> Impurity | None:
        """Why an override breaks the promise of its base: an effect of its own before one that a type can bring."""
        unit = self.unit(symbol)
        own = self.first_impurity(unit, is_open) if unit is not None and id(unit) not in self.decorated else None
        return own or self.function_impurity(symbol)

    def method_impurity(self, method: FunctionSymbol, owner: ClassSymbol, kind: SemanticType, home: Any) -> Any:
        """Why a method can have an effect for a class with these type arguments, or None."""
        unit = self.unit(method)
        if unit is None or signature_of(method).effects:
            return self.function_impurity(method)
        impurity = None if signature_of(method).pure else self.first_impurity(unit, is_open)
        if impurity is None and any(map(is_open, self.solved(unit).found)):
            holder = self.owner_of(method)
            name = owner.name_of_base(holder) if holder is not None else None
            bindings = home._base_type_bindings(owner, name, kind) if name is not None else {}
            impurity = self.first_impurity(Unit(method.name, self.home_of(unit), (), given=(unit, bindings)))
        return impurity

    def call_impurity(self, call: ASTNode, home: Any) -> Impurity | None:
        """Why a call of an analyzed module can have an effect of any kind, or None when it has none at all."""
        self.index()
        if (around := self._code_around(call)) is not None:
            # Only the function around the call knows which local functions it can reach.
            self.solved(around)
            self._callees.update(self._scanners[id(around)].called)
        return self.first_impurity(Unit("", home, (call,)))

    def provided_impurity(self, name: str, kind: SemanticType, node: ASTNode, home: Any) -> Impurity | None:
        """Why the text, the comparison or the hash of a value of this type can have an effect, or None."""
        return self.first_impurity(Unit(name, home, (node,), shown=kind), is_open)

    def _code_around(self, call: ASTNode) -> Any:
        if not self._around:
            for unit in (*self._all_functions(), *self._units_of_modules()):
                nodes = unit.nodes if isinstance(unit, Unit) else self._functions[id(unit)][1]
                for node in executed_nodes(nodes):
                    self._around.setdefault(id(node), unit)
        return self._around.get(id(call))

    def local_callee(self, call: ASTNode) -> Cell | None:
        """The functions that a call of a local name can reach, for a scan without the code around the call."""
        cell = self._callees.get(id(call))
        return Cell(functions=tuple(cell.find().functions.values()), opaque=cell.is_open) if cell is not None else None

    def first_impurity(self, unit: Any, ignore: Any = _never) -> Impurity | None:
        """The first statement of a unit that has an effect, in the order of the source."""
        return self.first_of(self.solved(unit), ignore)

    def first_of(self, facts: Facts, ignore: Any = _never) -> Impurity | None:
        found = [
            (fact, cause)
            for fact, cause in (
                (fact, min(facts.causes(fact), key=lambda item: rank(fact, item))) for fact in facts.found
            )
            if fact[0] not in NOT_EFFECTS
            and not ignore(fact)
            and (fact[0] != MODULE_READ or self.explains(fact, facts))
        ]
        if not found:
            return None
        fact, cause = min(found, key=lambda item: (*rank(*item), self.fact_name(item[0])))
        return Impurity(fact, self.chain(cause, facts.causes(fact)))

    def fact_name(self, fact: Fact) -> str:
        return " ".join(self.variable_name(part) if isinstance(part, int) else str(part) for part in fact)

    def explains(self, read: Fact, facts: Facts) -> bool:
        """Whether reading a module variable is an effect to report: a change of it by the same function says more."""
        return (GLOBAL_WRITE, read[1]) not in facts.found and self.is_written(read[1])

    def chain(self, start: Cause, others: Iterable[Cause] = ()) -> tuple[Cause, ...]:
        """Follow a fact from call to call, up to the statement that makes it true without a call."""
        before: dict[int, Cause | None] = {}
        seen: set[tuple[int, Fact]] = set()
        pending: list[tuple[Cause, Cause | None]] = [(cause, None) for cause in others if cause is not start]
        pending.append((start, None))
        while pending:
            cause, caller = pending.pop()
            if id(cause) in before:
                continue  # Its caller is on the way to it already.
            before[id(cause)] = caller
            causes: list[Cause] = []
            if cause.callee is not None:
                unit = self.unit(cause.callee) if isinstance(cause.callee, FunctionSymbol) else cause.callee
                # A local function that was also read alone knows its captured values under other names.
                known = [facts for facts in (self._local_facts.get(id(unit)), self._facts.get(id(unit))) if facts]
                causes = next((found for facts in known if (found := facts.causes(cause.fact))), [])
                causes = sorted(causes, key=lambda item: rank(cause.fact, item), reverse=True)
            if not causes:
                steps = [cause]
                while (caller := before[id(steps[-1])]) is not None:
                    steps.append(caller)
                return tuple(reversed(steps))
            if (id(unit), cause.fact) not in seen:
                seen.add((id(unit), cause.fact))
                pending.extend((following, cause) for following in causes)
        return (start,)

    # The fixed point.

    def facts(self, unit: Any) -> Facts:
        """What is known so far about a unit. The unit being scanned is scanned again when this grows."""
        key = id(unit)
        if self._scanning:
            self._dependents.setdefault(key, {})[self._scanning[-1]] = None
        if key not in self._facts:
            self._facts[key] = Facts()
            self._units[key] = unit
            self._pending[key] = unit
        return self._facts[key]

    def solved(self, unit: Any) -> Facts:
        self.index()
        self.facts(unit)
        while self._pending:
            key, current = self._pending.popitem()
            self._scanning.append(key)
            try:
                found = self._scan(current)
            finally:
                self._scanning.pop()
            known = self._facts[key]
            grown = known.grown(found)
            self._facts[key] = known.merged(found)
            if grown:
                for dependent in self._dependents.get(key, ()):
                    self._pending[dependent] = self._units[dependent]
        return self._facts[id(unit)]

    def _scan(self, unit: Any) -> Facts:
        if isinstance(unit, Unit):
            scanner = BodyScanner(self, unit.home)
            self._scanners[id(unit)] = scanner
            found = (
                scanner.scan_operation(unit.name, unit.shown, unit.nodes[0])
                if unit.shown is not None
                else scanner.scan_statements(unit.nodes, unit.parameters, unit.given)
            )
        else:
            home, children, kind = self._functions[id(unit)]
            scanner = BodyScanner(self, home)
            self._scanners[id(unit)] = scanner
            found = scanner.scan_function(unit, children, kind)
        self._local_facts.update({key: frame.facts for key, frame in scanner.functions.items() if key != id(unit)})
        return found

    # What is where. Built for the first question.

    def index(self) -> None:
        if self._indexed:
            return
        self._indexed = True
        self._functions: dict[int, tuple[Any, list[ASTNode], Any]] = {}
        self._methods: dict[str, list[FunctionSymbol]] = {}
        self._variables: set[int] = set()
        self._types: dict[str, Any] = {}
        self._owners: dict[int, ClassSymbol] = {}
        self._subclasses: dict[str, list[ClassSymbol]] = {}
        self._class_units: dict[int, Unit] = {}
        self._defaults: dict[int, dict[str, Unit]] = {}
        self._record_units: dict[str, list[tuple[str, Unit]]] = {}
        self._local_defaults: dict[int, Unit] = {}
        self._initializers: dict[int, tuple[Any, ASTNode]] = {}
        self._module_units: dict[int, Unit] = {}
        self._initial: dict[int, tuple[Any, ...]] = {}
        # The declarations with `@finishes`, and the parameter that each ends.
        self._finishing: dict[int, tuple[ASTNode, str]] = {}
        for home in self.homes:
            body = home._ast.get("body", [])
            symbols = home.current_scope.symbols.values()
            self._variables.update(id(symbol) for symbol in symbols if isinstance(symbol, VariableSymbol))
            self._module_units[id(home)] = Unit("module", home, tuple(body))
            for item in body:
                node = home._decorated_declaration(item)
                if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                    self._add_function(node.value, node.children, home, home.node_types.get(id(node)))
                    if (name := node.metadata.get(FINISHES)) is not None:
                        self._finishing[id(node.value)] = node, name
                    if item is not node:
                        self.decorated.add(id(node.value))
                elif node.type == ASTType.TEST_DECLARATION:
                    self._add_function(node.children[0].value, node.children[0].children, home, None)
                elif node.type == ASTType.CLASS_DECLARATION:
                    self._add_class(node, home)
                elif node.type == ASTType.RECORD_DECLARATION:
                    self._add_record(node, home)
                elif node.type == ASTType.PROTOCOL_DECLARATION:
                    for member in node.children:
                        if member.type == ASTType.PROTOCOL_METHOD:
                            self._add_defaults(member.value.fn, home)
                elif isinstance(symbol := node.metadata.get("declared_symbol"), VariableSymbol) and node.children:
                    self._initializers[id(symbol)] = home, node.children[0]

    def _add_function(self, function: Any, children: list[ASTNode], home: Any, kind: Any) -> None:
        symbol = home.current_scope.lookup(function.name) if kind is None else None
        if isinstance(symbol, FunctionSymbol) and getattr(symbol.declaration, "value", None) is function:
            kind = symbol.type
        self._functions[id(function)] = home, children, kind
        self._add_defaults(function, home)

    def _add_defaults(self, function: Any, home: Any) -> None:
        names = [parameter.name for parameter in function.params]
        for index, parameter in enumerate(function.params):
            if parameter.default is not None:
                self._defaults.setdefault(id(function), {})[parameter.name] = Unit(
                    function.name, home, (parameter.default,), tuple(names[:index])
                )

    def _add_class(self, node: ASTNode, home: Any) -> None:
        symbol = home.current_scope.lookup(node.value)
        if not isinstance(symbol, ClassSymbol):
            return
        self._types[symbol.type.name] = symbol
        self._variables.update(map(id, symbol.static_fields.values()))
        for method in symbol.methods.values():
            self._methods.setdefault(method.name, []).append(method)
        fields = tuple(child for child in node.children if child.type == ASTType.CLASS_ATTRIBUTE)
        self._class_units[id(symbol)] = Unit(symbol.name, home, fields, ("self",))
        for member in node.children:
            if member.type == ASTType.CLASS_METHOD:
                own = symbol.methods.get(member.value.fn.name)
                self._add_function(member.value.fn, member.children, home, own.type if own is not None else None)
                self._owners[id(member.value.fn)] = symbol
                if finishes_object(symbol, member.value.fn.name):
                    self._finishing[id(member.value.fn)] = member, "self"
        for base in symbol.base_symbols.values():
            self._subclasses.setdefault(base.type.name, []).append(symbol)

    def _add_record(self, node: ASTNode, home: Any) -> None:
        symbol = home.current_scope.lookup(node.value)
        if isinstance(symbol, RecordSymbol):
            self._types[symbol.type.name] = symbol
            self._record_units[symbol.type.name] = [
                (field.value.name, Unit(symbol.name, home, (field.children[0],)))
                for field in node.children
                if field.type == ASTType.RECORD_FIELD and field.children
            ]

    def register_lambda(self, node: ASTNode, home: Any) -> None:
        self._functions[id(node.value)] = home, node.children, home.node_types.get(id(node))

    def register(self, frame: Frame) -> Any:
        """The function of a frame that another scan left, as a unit of its own."""
        if isinstance(default := getattr(frame.function, "default", None), ASTNode):
            unit = Unit(frame.name, frame.home, (default,), tuple(frame.parameters))
            return self._local_defaults.setdefault(id(frame.function), unit)
        if frame.node is not None and not self.has_unit(frame.function):
            self._functions[id(frame.function)] = frame.home, frame.node.children, frame.kind
        return frame.function

    @staticmethod
    def nodes(root: Any) -> Iterator[ASTNode]:
        return executed_nodes([root])

    @staticmethod
    def declared(symbol: FunctionSymbol) -> Any:
        function = getattr(symbol.declaration, "value", None)
        return getattr(function, "fn", function)

    def unit(self, symbol: FunctionSymbol) -> Any:
        """The function that a symbol declares, or None when it has no body to read."""
        function = self.declared(symbol)
        return function if id(function) in self._functions else None

    def finishing(self, function: Any) -> tuple[ASTNode, str] | None:
        """The declaration of a function with `@finishes`, and the parameter that it ends."""
        return self._finishing.get(id(function))

    def is_pure(self, unit: Any) -> bool:
        """Whether a function is declared pure."""
        return getattr(unit, "is_pure", False) or isinstance(unit, FunctionSymbol) and signature_of(unit).pure

    def has_unit(self, function: Any) -> bool:
        self.index()
        return id(function) in self._functions

    def home_of(self, function: Any) -> Any:
        return self._functions[id(function)][0]

    def defaults(self, symbol: FunctionSymbol) -> dict[str, Unit]:
        """The code of each default of a function, or of a method that a protocol requires."""
        return self._defaults.get(id(self.declared(symbol)), {})

    @staticmethod
    def is_unit(code: Any) -> bool:
        return isinstance(code, Unit)

    def class_unit(self, symbol: ClassSymbol) -> Unit | None:
        unit = self._class_units.get(id(symbol))
        return unit if unit is not None and unit.nodes else None

    def record_units(self, symbol: Any) -> list[tuple[str, Unit]]:
        return self._record_units.get(symbol.type.name, []) if isinstance(symbol, RecordSymbol) else []

    def type_symbol(self, kind: SemanticType | None, home: Any) -> Any:
        kind = kind.base if isinstance(kind, GenericType) else kind
        name = getattr(kind, "name", None)
        if name is None or isinstance(kind, FunctionType):
            return None
        if name in self._types:
            return self._types[name]
        symbol = home._type_named(name)
        return symbol if isinstance(symbol, (ClassSymbol, ProtocolSymbol, RecordSymbol)) else None

    def json_function(self, kind: SemanticType, method: str) -> tuple[FunctionSymbol, dict[str, SemanticType]] | None:
        """The function behind `from_json`, `from_row` or `to_json` of a type that is no class, with what its type parameters are."""
        if (target := json_function(kind, method)) is None:
            return None
        name, arguments = target
        for home in self.homes if name not in self._json_functions else ():
            if isinstance(symbol := home._lookup_symbol_by_codegen_name(name), FunctionSymbol):
                self._json_functions[name] = symbol
                break
        symbol = self._json_functions.get(name)
        return None if symbol is None else (symbol, dict(zip(symbol.type_parameters, arguments, strict=True)))

    def owner_of(self, method: FunctionSymbol) -> ClassSymbol | None:
        return self.owner_of_function(self.unit(method))

    def owner_of_function(self, function: Any) -> ClassSymbol | None:
        return self._owners.get(id(function))

    @staticmethod
    def order(symbol: ClassSymbol) -> list[ClassSymbol]:
        """A class and its bases, in the order that finds a method."""
        return [owner for name in symbol.mro or (symbol.name,) if (owner := symbol.owner(name)) is not None]

    def with_subclasses(self, owner: ClassSymbol) -> tuple[ClassSymbol, ...]:
        return (owner, *self._subclasses.get(owner.type.name, ()))

    def conforming_classes(self, protocol: ProtocolSymbol, home: Any) -> list[ClassSymbol]:
        """The classes that an object with the type of a protocol can have, by the names of their members."""
        names = protocol.methods.keys() - {TO_STRING}  # Every class has a text.
        classes = (symbol for symbol in self._types.values() if isinstance(symbol, ClassSymbol))
        return [
            symbol
            for symbol in classes
            if all(home._find_method(symbol, name) for name in names)
            and all(home._find_attribute(symbol, name) for name in protocol.attributes)
        ]

    def implementations(self, owner: ClassSymbol, method: FunctionSymbol) -> list[FunctionSymbol]:
        """The methods that a call through a class can run: what each subclass finds in its own order."""
        found = {id(method): method}
        for subclass in self.with_subclasses(owner):
            base = next((base for base in self.order(subclass) if method.name in base.methods), None)
            if base is not None:
                found.setdefault(id(base.methods[method.name]), base.methods[method.name])
        return list(found.values())

    def after(self, owner: ClassSymbol, subclass: ClassSymbol) -> list[ClassSymbol]:
        """The classes that come after a class in the order of one of its subclasses."""
        order = self.order(subclass)
        position = next(index for index, base in enumerate(order) if base.unique_name == owner.unique_name)
        return order[position + 1 :]

    def next_methods(self, owner: ClassSymbol, name: str) -> list[FunctionSymbol]:
        """The methods that `super` can mean in a class, for objects of the class and of its subclasses."""
        found = {}
        for subclass in self.with_subclasses(owner):
            base = next((base for base in self.after(owner, subclass) if name in base.methods), None)
            if base is not None:
                found[id(base.methods[name])] = base.methods[name]
        return list(found.values())

    def calls_super(self, constructor: FunctionSymbol) -> bool:
        body = self._functions[id(unit)][1] if (unit := self.unit(constructor)) is not None else []
        return any(node.type == ASTType.CALL_EXPRESSION and node.value == "super" for node in executed_nodes(body))

    def next_constructors(self, owner: ClassSymbol) -> list[FunctionSymbol]:
        found = {}
        for subclass in self.with_subclasses(owner):
            for base in self.after(owner, subclass):
                if "new" in base.methods:
                    found[id(base.methods["new"])] = base.methods["new"]
        return list(found.values())

    def promised_methods(self, symbol: ClassSymbol) -> list[str]:
        """The methods that a base class declares pure."""
        found = {
            name: None
            for base in self.order(symbol)[1:]
            for name, method in base.methods.items()
            if name != "new" and signature_of(method).pure
        }
        return list(found)

    def methods_named(self, name: str) -> list[FunctionSymbol]:
        return self._methods.get(name, [])

    # Types.

    def can_change(self, kind: SemanticType | None, home: Any) -> bool:
        """Whether a value of a type, or a value inside it, can change."""
        if kind is None:
            return True
        if kind not in self._can_change:
            # A record that contains itself changes when something else in it does.
            self._can_change[kind] = False
            self._can_change[kind] = self._parts_can_change(kind, home)
        return self._can_change[kind]

    def _parts_can_change(self, kind: SemanticType, home: Any) -> bool:
        parts: tuple[SemanticType | None, ...] | None = None
        if isinstance(kind, (PrimitiveType, RangeType)):
            parts = ()
        elif isinstance(kind, OptionType):
            parts = (kind.inner,)
        elif isinstance(kind, ResultType):
            parts = kind.success, kind.error
        elif isinstance(kind, (UnionType, JunctionType)):
            parts = kind.members
        elif isinstance(kind, TupleType):
            parts = kind.elements
        elif isinstance(kind, GenericType) and isinstance(kind.base, RecordType):
            parts = (kind.base, *kind.arguments)
        elif isinstance(kind, EnumType):
            parts = tuple(field for variant in kind.variants() for field in kind.fields(variant).values())
        elif isinstance(kind, RecordType) and isinstance(symbol := self.type_symbol(kind, home), RecordSymbol):
            # The type arguments say what a field of the type of a parameter can hold.
            fields = (field.type for field in symbol.fields.values())
            parts = tuple(field for field in fields if not isinstance(field, TypeParameterType))
        return parts is None or any(self.can_change(part, home) for part in parts)

    # Module variables.

    def is_module_variable(self, symbol: VariableSymbol, home: Any) -> bool:
        """Whether a variable belongs to a module or a class, and not to a function."""
        return id(symbol) in self._variables

    def variable(self, symbol: VariableSymbol) -> int:
        """The number of a variable, in the order in which the program names them."""
        number = self._numbers.setdefault(id(symbol), len(self._numbers))
        self.module_variables[number] = symbol
        return number

    def variable_name(self, variable: int) -> str:
        name = self.module_variables[variable].name
        return f"static field '{name}'" if "." in name else f"module variable '{name}'"

    def initial_functions(self, symbol: VariableSymbol) -> tuple[Any, ...]:
        """The functions that a module variable can hold, when its declaration tells."""
        key = id(symbol)
        if key not in self._initial:
            self._initial[key] = ()
            if isinstance(symbol.type, FunctionType) and key in self._initializers:
                home, node = self._initializers[key]
                value = BodyScanner(self, home).scan_value(node)
                if value is not None and not value.find().opaque:
                    self._initial[key] = tuple(value.find().functions.values())
        return self._initial[key]

    def is_written(self, variable: int) -> bool:
        """Whether any code of the program changes a module variable after its declaration, or can do so."""
        symbol = self.module_variables[variable]
        if symbol.is_const and isinstance(symbol.type, PrimitiveType) and symbol.compile_time_value is not None:
            return False
        return self.writer(variable) is not None

    def writer(self, variable: int) -> Cause | None:
        """The statement that changes a module variable, or that gives it to code that can."""
        return self.writers().get(variable)

    def writers(self) -> dict[int, Cause]:
        if self._writers is None:
            self._writers = {}
            self.solve_everything()
            every = [*self._facts.values(), *self._local_facts.values()]
            # Two variables that can hold the same object change together.
            group: dict[int, set[int]] = {}
            for first, second in (pair for facts in every for pair in facts.aliases):
                joined = group.get(first, {first}) | group.get(second, {second})
                group.update(dict.fromkeys(joined, joined))
            found = self._changed_defaults()
            for facts in every:
                changes = [fact for fact in facts.found if fact[0] in {GLOBAL_WRITE, ESCAPE}]
                causes = [(fact, cause) for fact in changes for cause in facts.causes(fact)]
                # A caller that only passes on the change of another function is not where it happens.
                found += [(fact, self.chain(cause)[-1]) for fact, cause in causes if cause.fact != fact]
            places = {id(home): position for position, home in enumerate(self.homes)}
            for fact, cause in sorted(
                found, key=lambda item: (item[0][0] == ESCAPE, places[id(item[1].home)], *rank(*item))
            ):
                for owner in group.get(fact[1], {fact[1]}):
                    self._writers.setdefault(owner, cause)
        return self._writers

    def _changed_defaults(self) -> list[tuple[Fact, Cause]]:
        """A function that changes a parameter changes the variable that the parameter has as its default."""
        return [
            ((GLOBAL_WRITE, root.owner), self.chain(cause)[-1])
            for function, defaults in self._defaults.items()
            if function in self._functions
            for fact, cause in self._facts[function].found.items()
            if fact[0] in {PARAMETER_WRITE, LEAK} and fact[1] in defaults
            for _, root in self._facts[id(defaults[fact[1]])].result
            if root.kind == MODULE
        ]

    def solve_everything(self) -> None:
        self.index()
        for unit in (*self._units_of_modules(), *self._all_functions()):
            self.solved(unit)

    def _units_of_modules(self) -> list[Unit]:
        """The code that is in no function."""
        units = [*self._module_units.values(), *self._class_units.values()]
        units += [unit for fields in self._record_units.values() for _, unit in fields]
        return units + [unit for defaults in self._defaults.values() for unit in defaults.values()]

    def _all_functions(self) -> Iterator[Any]:
        for home in self.homes:
            for item in home._ast.get("body", []):
                node = home._decorated_declaration(item)
                if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                    yield node.value
                elif node.type == ASTType.TEST_DECLARATION:
                    yield node.children[0].value
                elif node.type == ASTType.CLASS_DECLARATION:
                    yield from (child.value.fn for child in node.children if child.type == ASTType.CLASS_METHOD)

    # Values.

    def value_impurity(self, scanner: BodyScanner, node: ASTNode, value: Any) -> Impurity | None:
        """Why a function value can have an effect: one of the functions that it can be has one."""
        unknown = Impurity(("unknown",), (Cause(node, scanner.home, "its type does not end with `& {}`"),))
        if value is None:
            return unknown
        function = isinstance(scanner.type_of(node), FunctionType)
        parts = [value.find()] if function else value.reachable(captured=False)
        cells = [cell for cell in parts if cell.functions or cell.is_exposed]
        if not cells or any(cell.is_exposed for cell in cells):
            return unknown
        for cell in cells:
            for target in list(cell.functions.values()):
                impurity = self.target_impurity(target, scanner)
                if impurity is not None:
                    return impurity
        return None

    def target_impurity(self, target: Any, scanner: BodyScanner) -> Impurity | None:
        given: Facts | None = None
        if isinstance(target, Specialized):
            target, given = target.function, target.given
        local = isinstance(target, Frame)
        unit = target.function if local else self.unit(target)
        impurity = None
        if local and not target.is_pure:
            facts = target.facts if scanner.is_own(target) else self.solved(self.register(target))
            impurity = self.first_of(facts, is_open if given is not None else _never)
        elif not local and not signature_of(target).pure:
            generic = given is not None and unit is not None and not signature_of(target).effects
            impurity = self.first_impurity(unit, is_open) if generic else self.function_impurity(target)
        return impurity or (self.first_of(given) if given is not None else None)

    # What the check of a whole program reads.

    def scanners(self, home: Any, owner: Any) -> Iterator[BodyScanner]:
        """The scanned code that can contain a value of a function, or of a module outside of its functions."""
        self.index()
        units: list[Any] = [owner] if owner is not None else []
        if owner is None:
            units += [self._module_units[id(home)], *self._class_units.values()]
            units += [unit for fields in self._record_units.values() for _, unit in fields]
        units = [unit for unit in units if not isinstance(unit, Unit) or unit.home is home]
        # A call evaluates the defaults that it omits, so it can ask about a value of another function.
        for unit in (*units, *(unit for defaults in self._defaults.values() for unit in defaults.values())):
            self.solved(unit)
            yield self._scanners[id(unit)]

    def classes(self, home: Any) -> list[ClassSymbol]:
        self.index()
        return [
            symbol
            for node in home._ast.get("body", [])
            if (declared := home._decorated_declaration(node)).type == ASTType.CLASS_DECLARATION
            and isinstance(symbol := home.current_scope.lookup(declared.value), ClassSymbol)
        ]

    def has_open_promise(self, function: Any) -> bool:
        self.index()
        return self.has_unit(function) and any(fact[0] in {BOUND_CALL, PROMISE} for fact in self.solved(function).found)


@dataclass(frozen=True, slots=True)
class ModulePurity:
    """The purity of one module, as `analysis["purity"]`: whether a call of it has an effect of any kind.

    It answers for every function, declared pure or not, once the whole program is analyzed. Code that runs before
    that adds a promise for the check instead; see `requests.py`.
    """

    program: PurityAnalysis
    home: Any

    def call_impurity(self, call: ASTNode) -> Impurity | None:
        return self.program.call_impurity(call, self.home)

    def function_impurity(self, symbol: FunctionSymbol) -> Impurity | None:
        return self.program.function_impurity(symbol)

    def candidates(self) -> list[ASTNode]:
        """The functions and methods that could be declared pure and are not."""
        found = []
        symbols = [symbol for symbol in self.home.current_scope.symbols.values() if isinstance(symbol, FunctionSymbol)]
        for owner in self.program.classes(self.home):
            symbols += [method for name, method in owner.methods.items() if name != "new" and not method.is_abstract]
        for symbol in symbols:
            unit = self.program.unit(symbol)
            own = unit is not None and self.program.home_of(unit) is self.home
            if (
                own
                and symbol.name != "main"
                and not is_made(symbol.name)
                and id(unit) not in self.program.decorated
                and not signature_of(symbol).pure
            ):
                if self.function_impurity(symbol) is None:
                    found.append(symbol.declaration)
        return found


__all__ = ["Impurity", "ModulePurity", "PurityAnalysis", "Unit"]
