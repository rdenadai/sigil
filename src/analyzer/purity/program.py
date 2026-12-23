"""Purity of the functions of a whole program, computed only for the functions that a question reaches.

The analyzer already resolved every name, call and type, so a program that never says `pure` or `& {}` pays nothing
here. Effects on the caller and on the module are facts of a function; they follow its calls to a fixed point.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from src.analyzer.purity.bodies import BodyScanner, Frame
from src.analyzer.purity.facts import (
    BOUND_CALL,
    GLOBAL_WRITE,
    MODULE_READ,
    PROMISE,
    Cause,
    Fact,
    Facts,
    signature_of,
)
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, ProtocolSymbol, RecordSymbol, VariableSymbol
from src.analyzer.types import FunctionType, GenericType, SemanticType
from src.analyzer.walk import executed_nodes
from src.parser.schema import ASTNode, ASTType


@dataclass(eq=False, slots=True)
class Unit:
    """Code that runs together but is no function: module statements, initializers, or the default of a parameter."""

    name: str
    home: Any
    nodes: tuple[ASTNode, ...]
    parameters: tuple[str, ...] = ()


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
        self.broken_promises: dict[int, tuple] = {}
        self.module_variables: dict[int, VariableSymbol] = {}
        self.decorated: set[int] = set()
        self._facts: dict[int, Facts] = {}
        self._units: dict[int, Any] = {}
        self._dependents: dict[int, set[int]] = {}
        self._pending: dict[int, Any] = {}
        self._scanning: list[int] = []
        self._scanners: dict[int, BodyScanner] = {}
        # The facts of local functions and lambdas, which are scanned with the function around them.
        self._local_facts: dict[int, Facts] = {}
        self._indexed = False
        self._everything = False

    # The questions.

    def function_impurity(self, symbol: FunctionSymbol) -> Impurity | None:
        """Why a function can have an effect, or None. A type parameter with an unpromised method counts as one."""
        self._index()
        if signature_of(symbol).pure:
            return None
        unit = self.unit(symbol)
        if unit is not None and id(unit) not in self.decorated and not signature_of(symbol).effects:
            return self.first_impurity(unit)
        node = symbol.declaration if isinstance(symbol.declaration, ASTNode) else ASTNode(ASTType.CALL_EXPRESSION)
        call = ASTNode(ASTType.CALL_EXPRESSION, symbol.name, [], node.token, {"resolved_symbol": symbol})
        return self.call_impurity(call, self.homes[-1])

    def call_impurity(self, call: ASTNode, home: Any) -> Impurity | None:
        """Why a call of an analyzed module can have an effect of any kind, or None when it has none at all."""
        self._index()
        impurity = self.first_impurity(Unit("", home, (call,)))
        symbol = call.metadata.get("resolved_symbol") or home._called_methods.get(id(call))
        effects: frozenset[str] = getattr(getattr(symbol, "type", None), "effects", frozenset())
        if impurity is None and effects:
            effect = min(effects)
            text = f"calls '{call.value}', which has the effect '{effect}'"
            return Impurity((effect,), (Cause(call, home, text),))
        return impurity

    def first_impurity(self, unit: Any, ignore: Any = lambda fact: False) -> Impurity | None:
        """The first statement of a unit that has an effect, in the order of the source."""
        return self.first_of(self.solved(unit), ignore)

    def first_of(self, facts: Facts, ignore: Any = lambda fact: False) -> Impurity | None:
        causes = [
            (cause, fact)
            for fact, cause in facts.found.items()
            if not ignore(fact) and (fact[0] != MODULE_READ or self.explains(fact, facts))
        ]
        if not causes:
            return None

        def position(item: tuple[Cause, Fact]) -> tuple[int, int]:
            token = item[0].node.token
            return (token.line, token.column) if token is not None else (0, 0)

        cause, fact = min(causes, key=position)
        return Impurity(fact, self.chain(cause))

    def explains(self, read: Fact, facts: Facts) -> bool:
        """Whether reading a module variable is an effect to report: a change of it by the same function says more."""
        return (GLOBAL_WRITE, read[1]) not in facts.found and self.is_written(read[1])

    def chain(self, cause: Cause) -> tuple[Cause, ...]:
        steps = [cause]
        while cause.callee is not None:
            unit = cause.callee
            if isinstance(unit, FunctionSymbol):
                unit = self.unit(unit)
            facts = self._local_facts.get(id(unit)) or self.facts(unit)
            following = facts.found.get(cause.fact)
            if following is None or following in steps:
                break
            cause = following
            steps.append(cause)
        return tuple(steps)

    # The fixed point.

    def facts(self, unit: Any) -> Facts:
        """What is known so far about a unit. The unit being scanned is scanned again when this grows."""
        key = id(unit)
        if self._scanning:
            self._dependents.setdefault(key, set()).add(self._scanning[-1])
        if key not in self._facts:
            self._facts[key] = Facts()
            self._units[key] = unit
            self._pending[key] = unit
        return self._facts[key]

    def solved(self, unit: Any) -> Facts:
        self._index()
        self.facts(unit)
        while self._pending:
            key, current = self._pending.popitem()
            self._scanning.append(key)
            try:
                found = self._scan(current)
            finally:
                self._scanning.pop()
            known = self._facts[key]
            if known.grown(found):
                self._facts[key] = known.merged(found)
                for dependent in self._dependents.get(key, ()):
                    self._pending[dependent] = self._units[dependent]
        return self._facts[id(unit)]

    def _scan(self, unit: Any) -> Facts:
        if isinstance(unit, Unit):
            scanner = BodyScanner(self, unit.home)
            self._scanners[id(unit)] = scanner
            found = scanner.scan_statements(unit.nodes, unit.parameters)
        else:
            home, children = self._functions[id(unit)]
            scanner = BodyScanner(self, home)
            self._scanners[id(unit)] = scanner
            found = scanner.scan_function(unit, children)
        self._local_facts.update({key: frame.facts for key, frame in scanner.functions.items() if key != id(unit)})
        return found

    # What is where. Built for the first question.

    def _index(self) -> None:
        if self._indexed:
            return
        self._indexed = True
        self._functions: dict[int, tuple[Any, list[ASTNode]]] = {}
        self._types: dict[str, Any] = {}
        self._owners: dict[int, ClassSymbol] = {}
        self._subclasses: dict[str, list[ClassSymbol]] = {}
        self._class_units: dict[int, Unit] = {}
        self._defaults: dict[tuple[int, str], Unit] = {}
        self._record_units: dict[str, list[tuple[str, Unit]]] = {}
        self._initializers: dict[int, tuple[Any, ASTNode]] = {}
        self._module_units: dict[int, Unit] = {}
        self._initial: dict[int, tuple[Any, ...]] = {}
        for home in self.homes:
            body = home._ast.get("body", [])
            self._module_units[id(home)] = Unit("module", home, tuple(body))
            for item in body:
                node = home._decorated_declaration(item)
                if node.type in {ASTType.FUNCTION_DECLARATION, ASTType.MAIN_DECLARATION}:
                    self._add_function(node.value, node.children, home)
                    if item is not node:
                        self.decorated.add(id(node.value))
                elif node.type == ASTType.TEST_DECLARATION:
                    self._add_function(node.children[0].value, node.children[0].children, home)
                elif node.type == ASTType.CLASS_DECLARATION:
                    self._add_class(node, home)
                elif node.type == ASTType.RECORD_DECLARATION:
                    self._add_record(node, home)
                elif isinstance(symbol := node.metadata.get("declared_symbol"), VariableSymbol) and node.children:
                    self._initializers[id(symbol)] = home, node.children[0]

    def _add_function(self, function: Any, children: list[ASTNode], home: Any) -> None:
        self._functions[id(function)] = home, children
        names = [parameter.name for parameter in function.params]
        for index, parameter in enumerate(function.params):
            if parameter.default is not None:
                self._defaults[id(function), parameter.name] = Unit(
                    function.name, home, (parameter.default,), tuple(names[:index])
                )

    def _add_class(self, node: ASTNode, home: Any) -> None:
        symbol = home.current_scope.lookup(node.value)
        if not isinstance(symbol, ClassSymbol):
            return
        self._types[symbol.type.name] = symbol
        fields = tuple(child for child in node.children if child.type == ASTType.CLASS_ATTRIBUTE)
        self._class_units[id(symbol)] = Unit(symbol.name, home, fields, ("self",))
        for member in node.children:
            if member.type == ASTType.CLASS_METHOD:
                self._add_function(member.value.fn, member.children, home)
                self._owners[id(member.value.fn)] = symbol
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
        self._functions[id(node.value)] = home, node.children

    @staticmethod
    def nodes(root: Any) -> Iterator[ASTNode]:
        return executed_nodes([root])

    def unit(self, symbol: FunctionSymbol) -> Any:
        """The function that a symbol declares, or None when it has no body to read."""
        declaration = symbol.declaration
        function = getattr(declaration, "value", None)
        function = getattr(function, "fn", function)
        return function if id(function) in self._functions else None

    def is_pure(self, unit: Any) -> bool:
        """Whether a function is declared pure."""
        return getattr(unit, "is_pure", False) or isinstance(unit, FunctionSymbol) and signature_of(unit).pure

    def has_unit(self, function: Any) -> bool:
        self._index()
        return id(function) in self._functions

    def home_of(self, function: Any) -> Any:
        return self._functions[id(function)][0]

    def default_unit(self, symbol: FunctionSymbol, name: str) -> Unit | None:
        unit = self.unit(symbol)
        return self._defaults.get((id(unit), name)) if unit is not None else None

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
        symbol = home.current_scope.lookup(name) or home._lookup_symbol_by_codegen_name(name)
        return symbol if isinstance(symbol, (ClassSymbol, ProtocolSymbol, RecordSymbol)) else None

    def owner_of(self, method: FunctionSymbol) -> ClassSymbol | None:
        return self.owner_of_function(self.unit(method))

    def owner_of_function(self, function: Any) -> ClassSymbol | None:
        return self._owners.get(id(function))

    def implementations(self, owner: ClassSymbol, method: FunctionSymbol) -> list[FunctionSymbol]:
        """The methods that a call through a class can run: the one it names, and the overrides of its subclasses."""
        found = [method]
        for subclass in self._subclasses.get(owner.type.name, ()):
            override = subclass.methods.get(method.name)
            if override is not None and all(override is not other for other in found):
                found.append(override)
        return found

    # Module variables.

    def variable(self, symbol: VariableSymbol) -> int:
        self.module_variables[id(symbol)] = symbol
        return id(symbol)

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
        """Whether any code of the program changes a module variable after its declaration."""
        return self.writer(variable) is not None

    def writer(self, variable: int) -> Cause | None:
        self.solve_everything()
        same = {variable}
        links = [(first, second) for facts in self._facts.values() for first, second in facts.links]
        grown = True
        while grown:
            grown = False
            for first, second in links:
                owners = {root.owner for root in (first, second) if root.kind == "module"}
                if len(owners) == 2 and owners & same and not owners <= same:
                    same |= owners
                    grown = True
        for facts in self._facts.values():
            for owner in same:
                if (cause := facts.found.get((GLOBAL_WRITE, owner))) is not None:
                    return self.chain(cause)[-1]
        return None

    def solve_everything(self) -> None:
        if not self._everything:
            self._everything = True
            self._index()
            for unit in (*self._module_units.values(), *self._class_units.values()):
                self.solved(unit)
            for function in list(self._all_functions()):
                self.solved(function)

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
        cells = [cell for cell in value.reachable() if cell.functions or cell.opaque]
        if not cells or any(cell.opaque for cell in cells):
            return unknown
        for cell in cells:
            for target in list(cell.functions.values()):
                impurity = self.target_impurity(target)
                if impurity is not None:
                    return impurity
        return None

    def target_impurity(self, target: Any) -> Impurity | None:
        if isinstance(target, Frame):
            if target.function.is_pure:
                return None
            return self.first_of(target.facts)
        return self.function_impurity(target)

    # What the check of a whole program reads.

    def scanners(self, home: Any, owner: Any) -> Iterator[BodyScanner]:
        """The scanned code that can contain a value of a function, or of a module outside of its functions."""
        units: list[Any] = [owner] if owner is not None else []
        if owner is None:
            units += [self._module_units[id(home)], *self._class_units.values()]
            units += [unit for fields in self._record_units.values() for _, unit in fields]
        units = [unit for unit in units if not isinstance(unit, Unit) or unit.home is home]
        # A call evaluates the defaults that it omits, so it can ask about a value of another function.
        for unit in (*units, *self._defaults.values()):
            self.solved(unit)
            yield self._scanners[id(unit)]

    def classes(self, home: Any) -> list[ClassSymbol]:
        self._index()
        return [
            symbol
            for node in home._ast.get("body", [])
            if (declared := home._decorated_declaration(node)).type == ASTType.CLASS_DECLARATION
            and isinstance(symbol := home.current_scope.lookup(declared.value), ClassSymbol)
        ]

    def has_open_promise(self, function: Any) -> bool:
        self._index()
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
                and id(unit) not in self.program.decorated
                and not signature_of(symbol).pure
            ):
                if self.function_impurity(symbol) is None:
                    found.append(symbol.declaration)
        return found


__all__ = ["Impurity", "ModulePurity", "PurityAnalysis", "Unit"]
