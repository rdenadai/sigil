"""Which types can take the place of another one, and what the numeric types share."""

from __future__ import annotations

from src.analyzer.types.base import (
    BOOL,
    BYTE,
    CALLABLE,
    CHAR,
    COMPLEX,
    FLOAT32,
    FLOAT64,
    INT8,
    INT32,
    INT64,
    NONE,
    OBJECT,
    STRING,
    UNKNOWN,
    CStringType,
    PrimitiveType,
    SemanticType,
    UnknownType,
)
from src.analyzer.types.composite import (
    ArrayType,
    CFunctionPointerType,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    MapType,
    OptionType,
    RangeType,
    ResultType,
    TupleType,
    UnionType,
)
from src.analyzer.types.handles import MatrixType
from src.analyzer.types.substitution import TO_BASE, substitute_type

# In the order of `sigil_matrix_dtype` in src/runtime/matrix/matrix.h.
MATRIX_ELEMENTS = (BOOL, INT8, INT32, INT64, FLOAT32, FLOAT64)
_NUMERIC_ORDER = (BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX)
# The types with `<`, `min`, `max`, and `list.sort`, in the order of `sigil_comparisons` in src/runtime/lists.c.
ORDERED_TYPES = (BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, CHAR, STRING)
_NUMERIC_INDEX = {kind: index for index, kind in enumerate(_NUMERIC_ORDER)}
_PRINT_SUFFIXES: dict[SemanticType, str] = {
    BYTE: "i32",
    INT8: "i32",
    CHAR: "char",
    INT32: "i32",
    INT64: "i64",
    FLOAT32: "f32",
    FLOAT64: "f64",
    COMPLEX: "complex",
    BOOL: "bool",
    STRING: "string",
}


def builtin_print_suffix(semantic_type: SemanticType) -> str | None:
    """Select the runtime printer of a value that is not a collection. Junctions have separate printers."""
    return _PRINT_SUFFIXES.get(semantic_type)


def is_printable(semantic_type: SemanticType) -> bool:
    """Report whether ``print`` accepts a concrete type. A collection depends on its elements."""
    if isinstance(semantic_type, MapType):
        return is_printable(semantic_type.key) and is_printable(semantic_type.value)
    if isinstance(semantic_type, TupleType):
        return all(is_printable(element) for element in semantic_type.elements)
    if isinstance(semantic_type, ArrayType) or (
        isinstance(semantic_type, CollectionType) and semantic_type.name.startswith(("list[", "set["))
    ):
        return is_printable(semantic_type.element)
    if isinstance(semantic_type, MatrixType):
        return True
    return builtin_print_suffix(semantic_type) is not None


def promote_numeric(left: SemanticType, right: SemanticType) -> SemanticType:
    """Return the least-wide numeric type for two operands."""
    if left not in _NUMERIC_INDEX or right not in _NUMERIC_INDEX:
        return UNKNOWN
    return _NUMERIC_ORDER[max(_NUMERIC_INDEX[left], _NUMERIC_INDEX[right])]


def same_type_argument(target: SemanticType, value: SemanticType) -> bool:
    """Return whether two type arguments select the same generic class.

    Generic classes are invariant: each specialization has its own layout, and a
    shared object cannot be copied into another one without losing its identity.
    """
    return target == value or (can_assign(target, value) and can_assign(value, target))


def narrows(value: SemanticType, target: SemanticType) -> bool:
    """Tell whether a value of the refined type ``value`` passed the check of the refined type ``target``."""
    if isinstance(value, UnionType):
        return all(narrows(member, target) for member in value.members)
    while value != target:
        if value.parent is None:
            return False
        value = value.parent
    return True


def keeps_refinement(target: SemanticType, value: SemanticType) -> bool:
    """Whether a collection keeps its refined element: another name for it could otherwise store any base value."""
    from src.analyzer.type_parts import holds_refinement

    return target == value or not holds_refinement(value)


def entered_type(value: SemanticType, place: SemanticType | None) -> SemanticType:
    """Return the type of an element of a new literal whose declared element type is ``place``.

    Nothing else names the literal yet, so an `Option[Small]` in it may become an `Option[int32]`.
    """
    from src.analyzer.type_parts import holds_refinement

    if place is None or value == place or not holds_refinement(value) or not can_assign(place, value):
        return value
    base = substitute_type(value, TO_BASE)
    if base == substitute_type(place, TO_BASE):
        return place
    return value if holds_refinement(place) else base


def takes_junction(parameter: SemanticType) -> bool:
    """Report whether a parameter receives a whole junction; any other parameter gets one member for each call."""
    while isinstance(parameter, OptionType):
        parameter = parameter.inner
        if parameter == BOOL:
            return False
    if isinstance(parameter, UnionType):
        return any(member != BOOL and takes_junction(member) for member in parameter.members)
    return parameter == BOOL or isinstance(parameter, JunctionType)


def can_assign(target: SemanticType, value: SemanticType) -> bool:
    """Return whether ``value`` can be assigned to ``target``."""
    if isinstance(target, UnknownType) or isinstance(value, UnknownType):
        return True
    if target.wide is not None:
        # Only a check gives a value this type.
        return narrows(value, target)
    if value.wide is not None and not isinstance(target, (OptionType, UnionType)):
        value = value.wide
    if isinstance(target, FunctionType) and isinstance(value, FunctionType):
        return (
            # One that never blocks fits where one may. The other effects belong to a handler, so they have to be the same.
            target.effects in (value.effects, value.effects | {"Blocking"})
            and (value.pure or not target.pure)
            and len(target.parameters) == len(value.parameters)
            and all(
                _same_callable_type(expected, actual)
                for expected, actual in zip(target.parameters, value.parameters, strict=True)
            )
            and _same_callable_type(target.returns, value.returns)
        )
    if isinstance(target, CFunctionPointerType) and isinstance(value, FunctionType):
        # The analyzer checks that the argument is a function C can call; see _check_c_callback.
        return not value.effects and (value.parameters, value.returns) == (
            target.signature.parameters,
            target.signature.returns,
        )
    if isinstance(target, JunctionType) and isinstance(value, JunctionType):
        return target.mode == value.mode and all(
            any(can_assign(allowed_type, member_type) for allowed_type in target.members)
            for member_type in value.members
        )
    if target == BOOL and isinstance(value, JunctionType):
        return all(
            all(can_assign(BOOL, nested_member) for nested_member in member_type.members)
            if isinstance(member_type, JunctionType)
            else can_assign(BOOL, member_type)
            for member_type in value.members
        )
    if target == value:
        return True
    if value == NONE and isinstance(target, OptionType):
        return True
    if target == FLOAT32 and value in {BYTE, INT8, INT32}:
        return True
    if target == FLOAT64 and value in {BYTE, INT8, INT32, INT64, FLOAT32}:
        return True
    if target == COMPLEX and value in set(_NUMERIC_ORDER[:-1]):
        return True
    if target == INT32 and value in {BYTE, INT8}:
        return True
    if target == INT64 and value in {BYTE, INT8, INT32}:
        return True
    if target == OBJECT and isinstance(value, ClassType):
        return True
    if isinstance(target, PrimitiveType) and target == CALLABLE and isinstance(value, FunctionType):
        return True
    value_class = value.base if isinstance(value, GenericType) else value
    if isinstance(target, ClassType) and isinstance(value_class, ClassType):
        return target.name == value_class.name or target.name in value_class.bases
    if isinstance(target, GenericType) and isinstance(value, GenericType):
        return (
            target.base == value.base
            and len(target.arguments) == len(value.arguments)
            and all(
                same_type_argument(expected, actual)
                if isinstance(target.base, ClassType)
                else can_assign(expected, actual)
                for expected, actual in zip(target.arguments, value.arguments, strict=True)
            )
        )
    if isinstance(target, OptionType) and isinstance(value, OptionType):
        return can_assign(target.inner, value.inner)
    if isinstance(target, ResultType) and isinstance(value, ResultType):
        return can_assign(target.success, value.success) and can_assign(target.error, value.error)
    if isinstance(target, IteratorType) and isinstance(value, IteratorType):
        return can_assign(target.element, value.element)
    if isinstance(target, CollectionType) and isinstance(value, CollectionType):
        target_kind = target.name.split("[", 1)[0]
        value_kind = value.name.split("[", 1)[0]
        return (
            target_kind == value_kind
            and can_assign(target.element, value.element)
            and _keeps_purity(target.element, value.element)
            and keeps_refinement(target.element, value.element)
        )
    if isinstance(target, MapType) and isinstance(value, MapType):
        return (
            can_assign(target.key, value.key)
            and can_assign(target.value, value.value)
            and _keeps_purity(target.value, value.value)
            and keeps_refinement(target.key, value.key)
            and keeps_refinement(target.value, value.value)
        )
    if isinstance(target, TupleType) and isinstance(value, TupleType):
        if target.variadic:
            element = target.elements[0]
            if value.variadic:
                return can_assign(element, value.elements[0])
            return bool(value.elements) and all(can_assign(element, actual) for actual in value.elements)
        return (
            not value.variadic
            and len(target.elements) == len(value.elements)
            and all(
                can_assign(expected, actual) for expected, actual in zip(target.elements, value.elements, strict=True)
            )
        )
    if isinstance(target, RangeType) and isinstance(value, RangeType):
        return can_assign(target.element, value.element)
    if isinstance(target, OptionType):
        if isinstance(value, UnionType) and NONE in value.members:
            # Only a literal mixes None with values; its elements convert one by one.
            return all(can_assign(target, member) for member in value.members)
        return can_assign(target.inner, value)
    if isinstance(target, UnionType) and isinstance(value, UnionType):
        return all(can_assign(target, member) for member in value.members)
    if isinstance(target, UnionType):
        return any(can_assign(member, value) for member in target.members)
    if isinstance(value, UnionType):
        return all(can_assign(target, member) for member in value.members)
    return False


def _keeps_purity(target: SemanticType, value: SemanticType) -> bool:
    """Whether a collection keeps promising `& {}`: another name for it could otherwise store a function that prints."""
    if isinstance(target, OptionType) and isinstance(value, OptionType):
        return _keeps_purity(target.inner, value.inner)
    return not isinstance(value, FunctionType) or not isinstance(target, FunctionType) or target.pure == value.pure


def _same_callable_type(left: SemanticType, right: SemanticType) -> bool:
    if isinstance(left, FunctionType) and isinstance(right, FunctionType):
        return (
            left.effects == right.effects
            and left.pure == right.pure
            and len(left.parameters) == len(right.parameters)
            and all(
                _same_callable_type(expected, actual)
                for expected, actual in zip(left.parameters, right.parameters, strict=True)
            )
            and _same_callable_type(left.returns, right.returns)
        )
    return left == right


def can_cast(source: SemanticType, target: SemanticType) -> bool:
    """Return whether an explicit cast is supported.

    Covers the conversions the codegen lowers today: numeric<->numeric
    widening/narrowing, string<->numeric parsing/formatting,
    string<->bool parsing/formatting, char->int32/int64/byte code points,
    and any-value->bool comparison.
    """
    numeric = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64, COMPLEX}
    real_numeric = numeric - {COMPLEX}
    if source == target:
        return True
    if source in real_numeric and target in real_numeric:
        return True
    if source in real_numeric and target == COMPLEX:
        return True
    if source == STRING and target in real_numeric:
        return True
    if source in real_numeric and target == STRING:
        return True
    if source == STRING and target == BOOL:
        return True
    if source == BOOL and target == STRING:
        return True
    if source == CHAR and target == STRING:
        return True
    if source == STRING and target == CHAR:
        return True
    if isinstance(source, CStringType) and target == STRING:
        # Copies the C bytes; invalid UTF-8 becomes U+FFFD as in input().
        return True
    if source == CHAR and target in {BYTE, INT32, INT64}:
        # The code point; byte traps above 255. Lossy or unrelated targets need an explicit int32 first.
        return True
    if target == BOOL:
        return source in real_numeric or source == STRING or source == BOOL
    return False


def union_member_for_value(source: SemanticType, target: UnionType) -> SemanticType | None:
    """Return the member a value converts into: its own type, the first numeric widening, else the first fit."""
    if source in target.members:
        return source
    return next(
        (
            kind
            for kind in (INT32, INT64, FLOAT32, FLOAT64, COMPLEX)
            if kind in target.members and can_assign(kind, source)
        ),
        next((kind for kind in target.members if can_assign(kind, source)), None),
    )
