"""Semantic symbols, lexical scopes, built-ins, and module registries."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field, fields
from typing import Any

from src.analyzer.type_parts import component_types
from src.analyzer.types import (
    AssociatedType,
    ClassType,
    EnumType,
    FunctionType,
    GenericType,
    JunctionType,
    SemanticType,
    TypeParameterType,
    UnionType,
    UnknownType,
    substitute_type,
)


@dataclass(slots=True)
class Symbol:
    name: str
    type: SemanticType
    codegen_name: str | None = field(default=None, kw_only=True)


_MODULE_PREFIX = "sigil_module_"
_MODULE_PART = re.compile(r"(\d{1,9})_")
_SOURCE_NAME = re.compile(r"[A-Za-z_]\w*")


def module_codegen_prefix(module_name: str) -> str:
    return _MODULE_PREFIX + "".join(f"{len(part)}_{part}_" for part in module_name.split("."))


def source_names(text: str) -> str:
    """Replace each module-qualified codegen name in a message with the name its module declares."""
    pieces = []
    position = 0
    while (start := text.find(_MODULE_PREFIX, position)) != -1:
        index = start + len(_MODULE_PREFIX)
        parts = 0
        # Each module part is length-prefixed and ends with `_`, so a part may itself contain underscores.
        while (part := _MODULE_PART.match(text, index)) and text.startswith("_", part.end() + int(part.group(1))):
            index = part.end() + int(part.group(1)) + 1
            parts += 1
        qualified = parts > 0 and text.startswith("__", index) and _SOURCE_NAME.match(text, index + 2) is not None
        pieces.append(text[position:start] if qualified else text[position:index])
        position = index + 2 if qualified else index
    return "".join(pieces) + text[position:]


def qualified_codegen_name(module_name: str | None, name: str) -> str:
    return f"{module_codegen_prefix(module_name)}__{name}" if module_name else name


def is_persistent_class(codegen_name: str) -> bool:
    """Tell whether a class is one whose objects never change once they are built, as all of std.collections are.

    A frozen copy can then share an object when the type arguments of its class cannot change either.
    """
    return codegen_name.startswith(qualified_codegen_name("std.collections", ""))


def persistent_arguments(semantic_type: SemanticType) -> tuple[SemanticType, ...] | None:
    """Return the types that a persistent collection holds, or None for any other type."""
    if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, ClassType):
        return semantic_type.arguments if is_persistent_class(semantic_type.base.name) else None
    return None


def linkable_codegen_name(module_name: str | None, name: str) -> str:
    """Name a function or global so that it can never replace a C library or runtime symbol."""
    return qualified_codegen_name(module_name, name) if module_name else f"sigil__{name}"


def module_initializer_name(module_name: str) -> str:
    return f".sigil.module.init.{module_codegen_prefix(module_name)}"


@dataclass(slots=True)
class VariableSymbol(Symbol):
    value: Any = None
    compile_time_integer: int | None = None
    is_mutable: bool = False
    is_const: bool = False
    is_initialized: bool = False
    is_pub: bool = False
    initializer_effects: frozenset[str] = frozenset()
    callable_target: FunctionSymbol | None = None
    reassigned: bool = False


@dataclass(slots=True)
class FunctionSymbol(Symbol):
    signature: FunctionType = field(default_factory=lambda: FunctionType("callable"))
    declaration: Any = None
    is_static: bool = False
    is_abstract: bool = False
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    is_builtin: bool = False
    is_pub: bool = False
    native_intrinsic: str | None = field(default=None, kw_only=True)
    # A native that only the Sigil file of its own std module can call.
    is_private_native: bool = field(default=False, kw_only=True)
    c_function: CFunction | None = field(default=None, kw_only=True)


@dataclass(frozen=True, slots=True)
class CFunction:
    """The C side of an `extern 'C'` function: an import from C, or a Sigil function exported to C."""

    symbol: str
    export: bool = False
    variadic: bool = False
    # An import with a cfn[...] parameter, which only a direct call can fill.
    callback: bool = False


@dataclass(slots=True)
class EffectSymbol(Symbol):
    operations: dict[str, tuple[tuple[SemanticType, ...], SemanticType]] = field(default_factory=dict)


@dataclass(slots=True)
class ClassSymbol(Symbol):
    bases: tuple[str, ...] = ()
    mro: tuple[str, ...] = ()
    base_types: tuple[SemanticType, ...] = ()
    base_substitutions: tuple[dict[str, SemanticType], ...] = ()
    attributes: dict[str, VariableSymbol] = field(default_factory=dict)
    methods: dict[str, FunctionSymbol] = field(default_factory=dict)
    # Variables of the module, which `attributes` does not repeat.
    static_fields: dict[str, VariableSymbol] = field(default_factory=dict)
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    protocol_implementations: dict[str, SemanticType] = field(default_factory=dict)
    protocol_specializations: dict[str, dict[tuple[SemanticType, ...], SemanticType]] = field(default_factory=dict)
    # Protocols that only some specializations have: `Box[string]` can satisfy one that `Box[int32]` does not.
    partial_protocols: set[str] = field(default_factory=set)
    is_abstract: bool = False
    declaration: Any = None
    base_symbols: dict[str, ClassSymbol] = field(default_factory=dict)
    initializer_effects: frozenset[str] = frozenset()

    @property
    def unique_name(self) -> str:
        return self.codegen_name or self.name

    def owner(self, name: str) -> ClassSymbol | None:
        """Return the class that a name of the resolution order means; it says nothing outside of this class."""
        return self if name == self.name else self.base_symbols.get(name)

    def name_of_base(self, target: ClassSymbol) -> str | None:
        """Return the name of a class in the resolution order of this one, or None if it is not a base."""
        if target.unique_name == self.unique_name:
            return self.name
        return next((name for name, base in self.base_symbols.items() if base.unique_name == target.unique_name), None)

    def method_roots(self, name: str) -> tuple[ClassSymbol, ...]:
        """Return the classes that introduce a method in this hierarchy, the last in the resolution order first.

        Each has a vtable slot for the method, which its subclasses keep.
        """
        owners = [owner for owner in (self, *self.base_symbols.values()) if name in owner.methods]
        return tuple(
            owner for owner in reversed(owners) if not any(name in base.methods for base in owner.base_symbols.values())
        )


@dataclass(slots=True)
class RecordSymbol(Symbol):
    fields: dict[str, VariableSymbol] = field(default_factory=dict)
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    protocol_implementations: dict[str, SemanticType] = field(default_factory=dict)
    protocol_specializations: dict[str, dict[tuple[SemanticType, ...], SemanticType]] = field(default_factory=dict)
    # Protocols that only some specializations have: `Box[string]` can satisfy one that `Box[int32]` does not.
    partial_protocols: set[str] = field(default_factory=set)
    declaration: Any = None
    # The enum whose variant this record holds.
    enum: EnumSymbol | None = field(default=None, compare=False, repr=False)
    # The type arguments that a variant with a result type fixes: `-> Expr[int64]` gives `T` the type int64.
    fixed_arguments: dict[str, SemanticType] = field(default_factory=dict)

    @property
    def noun(self) -> str:
        return "Variant" if self.enum else "Record"

    def applied(self, bindings: dict[str, SemanticType]) -> SemanticType:
        """The type of a literal: an enum for a variant, which is no type itself."""
        arguments = tuple(bindings[name] for name in self.type_parameters)
        if self.enum:
            return self.enum.applied(arguments)
        return GenericType(self.type, arguments) if arguments else self.type


@dataclass(slots=True)
class EnumSymbol(Symbol):
    """A closed set of variants, in declaration order: the position of a variant is its tag."""

    variants: dict[str, RecordSymbol] = field(default_factory=dict)
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    declaration: Any = None

    def applied(self, arguments: tuple[SemanticType, ...]) -> EnumType:
        return EnumType(self.codegen_name or self.name, self, arguments)

    def equalities(self, variant: str, arguments: tuple[SemanticType, ...]) -> dict[str, SemanticType] | None:
        """Return what each type parameter in `arguments` is when a value is this variant, or None if it cannot be."""
        fixed = self.variants[variant].fixed_arguments
        pairs = [
            (kind, fixed[name]) for name, kind in zip(self.type_parameters, arguments, strict=True) if name in fixed
        ]
        return solve_types(tuple(kind for kind, _ in pairs), tuple(kind for _, kind in pairs))


@dataclass(slots=True)
class HandleSymbol(Symbol):
    """An opaque type of a standard module. Only natives create its values."""

    # Only the Sigil file of the module can name it.
    is_private_native: bool = field(default=False, kw_only=True)
    type_parameters: tuple[str, ...] = field(default=(), kw_only=True)


@dataclass(slots=True)
class ProtocolSymbol(Symbol):
    attributes: dict[str, VariableSymbol] = field(default_factory=dict)
    methods: dict[str, FunctionSymbol] = field(default_factory=dict)
    associated_types: tuple[str, ...] = ()
    type_parameters: tuple[str, ...] = ()
    type_parameter_bounds: tuple[str | Any | None, ...] = ()
    declaration: Any = None
    # The protocols it extends, whose members the tables above repeat. None: not resolved yet.
    parents: tuple[SemanticType, ...] | None = None

    @property
    def is_bound_only(self) -> bool:
        """Report whether no value can have this type: it needs a static method, or it is a bound `A & B`."""
        return any(method.is_static for method in self.methods.values()) or " & " in self.name


def _bind(form: Any, actual: Any, found: dict[str, SemanticType]) -> None:
    """Collect what each type parameter of a form stands for in the type at the same place."""
    if isinstance(form, TypeParameterType):
        found.setdefault(form.name, actual)
    elif type(form) is type(actual) and isinstance(form, tuple):
        for pair in zip(form, actual, strict=False):
            _bind(*pair, found)
    elif type(form) is type(actual) and isinstance(form, SemanticType):
        for part in fields(form):
            _bind(getattr(form, part.name), getattr(actual, part.name), found)


def _is_undecided(kind: SemanticType) -> bool:
    """Tell whether two choices of its type parameters could make a type equal to the same other type."""
    for part in component_types(kind):
        if isinstance(part, (AssociatedType, UnknownType)):
            return True
        if isinstance(part, (FunctionType, JunctionType, UnionType)) and any(
            isinstance(inner, TypeParameterType) for inner in component_types(part)
        ):
            return True
    return False


def solve_types(forms: tuple[SemanticType, ...], kinds: tuple[SemanticType, ...]) -> dict[str, SemanticType] | None:
    """Find the type parameters that make each form the type at its place; None when no types can.

    A `Union[T, bool]` is a `Union[int64, bool]` for more than one `T`, so such a form gives nothing.
    """
    if any(map(_is_undecided, forms)):
        return {}
    found: dict[str, SemanticType] = {}
    _bind(forms, kinds, found)
    return found if tuple(substitute_type(form, found) for form in forms) == kinds else None


def protocol_implementation(
    symbol: ClassSymbol | RecordSymbol, protocol: str, arguments: tuple[SemanticType, ...]
) -> SemanticType | None:
    """Return the form in which one specialization of a class or record has a protocol, or None if it does not."""
    specializations = symbol.protocol_specializations.get(protocol, {})
    known = specializations.get(arguments)
    if known is None:
        # A generic body checks a form such as `Pair[int32, U]`, which stands for each `U`.
        for form, implementation in specializations.items():
            found: dict[str, SemanticType] = {}
            _bind(form, arguments, found)
            if found and tuple(substitute_type(kind, found) for kind in form) == arguments:
                return substitute_type(implementation, found)
    if known is None and (not arguments or protocol not in symbol.partial_protocols):
        known = symbol.protocol_implementations.get(protocol)
    return known


@dataclass(slots=True)
class NumericLiteralSymbol(Symbol):
    conversion: Any = None
    declaration: Any = None
    module_name: str | None = None
    origin_scope: SymbolTable | None = None
    origin_literals: dict[str, NumericLiteralSymbol] = field(default_factory=dict)


@dataclass(slots=True)
class ModuleSymbol(Symbol):
    members: dict[str, Symbol] = field(default_factory=dict)
    codegen_symbols: dict[str, Symbol] = field(default_factory=dict)
    numeric_literals: dict[str, NumericLiteralSymbol] = field(default_factory=dict)


@dataclass(slots=True)
class RefinementSymbol(Symbol):
    """`type Port = int32 where ...`."""

    # The conditions, those of a refined base first, and the function that checks each.
    clauses: tuple[Any, ...] = ()
    checks: tuple[Any, ...] = ()
    check: FunctionSymbol | None = None
    convert: FunctionSymbol | None = None
    # The limits that the conditions give a value; see src/analyzer/refinements/domain.py.
    domain: Any = None
    declaration: Any = field(default=None, repr=False)


class SymbolTable:
    """Lexical scope with local declaration checks and parent lookup."""

    # Symbols of the outermost scope that are defined when something looks them up.
    fallback: dict[str, Symbol] = {}

    def __init__(self, enclosing_scope: SymbolTable | None = None) -> None:
        self._symbols: dict[str, Symbol] = {}
        self._variable_bindings: Counter[int] = Counter()
        self.enclosing_scope = enclosing_scope
        self.is_function = False

    @property
    def symbols(self) -> dict[str, Symbol]:
        return self._symbols

    def define(self, name: str, value: Symbol) -> None:
        previous = self._symbols.get(name)
        if isinstance(previous, VariableSymbol):
            previous_id = id(previous)
            self._variable_bindings[previous_id] -= 1
            if not self._variable_bindings[previous_id]:
                del self._variable_bindings[previous_id]
        self._symbols[name] = value
        if isinstance(value, VariableSymbol):
            self._variable_bindings[id(value)] += 1

    def contains_variable(self, variable: VariableSymbol) -> bool:
        """Check identity across enclosing bindings, including aliases and shadowed names."""
        scope: SymbolTable | None = self
        identity = id(variable)
        while scope is not None:
            if identity in scope._variable_bindings:
                return True
            scope = scope.enclosing_scope
        return False

    def contains_local(self, name: str) -> bool:
        return name in self._symbols

    def lookup(self, name: str) -> Symbol | None:
        symbol = self._symbols.get(name)
        if symbol is not None:
            return symbol
        if self.enclosing_scope is not None:
            return self.enclosing_scope.lookup(name)
        if name in self.fallback:
            symbol = self.fallback.pop(name)
            self.define(name, symbol)
            return symbol
        if name is None or "." not in name:  # a header outside a function has no current name to look up
            return None
        # `fs.File` names a member of an imported module, and `Shape.Circle` a variant of an enum.
        module, *path = name.split(".")
        member = self._symbols.get(module)
        for part in path:
            if isinstance(member, EnumSymbol):
                member = member.variants.get(part)
            else:
                member = member.members.get(part) if isinstance(member, ModuleSymbol) else None
        return member

    def captures(self, name: str) -> bool:
        """Report whether ``name`` is a local of a function that encloses this one."""
        scope: SymbolTable | None = self
        crossed = False
        while scope is not None and name not in scope._symbols:
            crossed = crossed or scope.is_function
            scope = scope.enclosing_scope
        return crossed and scope is not None and scope.enclosing_scope is not None

    def child(self) -> SymbolTable:
        return SymbolTable(enclosing_scope=self)


def unknown_symbol(name: str) -> VariableSymbol:
    return VariableSymbol(name=name, type=UnknownType(f"unresolved symbol: {name}"))


__all__ = [
    "ClassSymbol",
    "EffectSymbol",
    "FunctionSymbol",
    "EnumSymbol",
    "HandleSymbol",
    "ModuleSymbol",
    "NumericLiteralSymbol",
    "ProtocolSymbol",
    "RecordSymbol",
    "Symbol",
    "SymbolTable",
    "VariableSymbol",
    "unknown_symbol",
    "qualified_codegen_name",
    "module_codegen_prefix",
    "module_initializer_name",
]
