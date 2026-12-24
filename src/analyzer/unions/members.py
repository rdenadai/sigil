"""Member sets of union and Option subjects, and the member checks shared by patterns and type tests."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.types import (
    NONE,
    ArrayType,
    ClassType,
    EnumType,
    ClassValueType,
    FunctionType,
    GenericType,
    IteratorType,
    JunctionType,
    OptionType,
    PointerType,
    ProtocolType,
    RangeType,
    ResultType,
    SemanticType,
    TypeParameterType,
    UnionType,
    UnknownType,
    can_assign,
)
from src.parser.schema import ASTNode, ASTType
from src.analyzer.type_system.rows import is_row_type


def subject_members(subject: SemanticType) -> tuple[SemanticType, ...] | None:
    """Return the members a type pattern or type test selects from; ``NONE`` stands for absence."""
    if isinstance(subject, UnionType):
        return subject.members
    if isinstance(subject, OptionType):
        inner = subject.inner
        return (NONE, *(inner.members if isinstance(inner, UnionType) else (inner,)))
    return None


def selected_members(selected: SemanticType) -> tuple[SemanticType, ...]:
    return selected.members if isinstance(selected, UnionType) else (selected,)


def member_set_type(members: tuple[SemanticType, ...]) -> SemanticType:
    """Return one member's own type, or the union of several."""
    return members[0] if len(members) == 1 else UnionType(members)


def remaining_type(subject: SemanticType, selected: SemanticType) -> SemanticType | None:
    """Return the subject type without the selected members, or None when nothing useful remains."""
    members = subject_members(subject) or ()
    chosen = set(selected_members(selected))
    rest = tuple(member for member in members if member not in chosen)
    present = tuple(member for member in rest if member != NONE)
    if not present:
        return None
    if isinstance(subject, OptionType):
        # The absent member stays possible, so the type stays an Option.
        return OptionType(member_set_type(present)) if NONE in rest else member_set_type(present)
    return member_set_type(present)


def display_member(member: SemanticType) -> str:
    return "None" if member == NONE else str(member)


def union_use_help(source: object, target: object, default: str | None) -> str | None:
    """Suggest taking a member out when a union is used where one of its members is expected."""
    if not isinstance(source, UnionType):
        return default
    wanted = target.members if isinstance(target, UnionType) else (target,)
    if not set(wanted) <= set(source.members):
        return default
    return f"Take the {target} member out with `match` or an `is {target}` test"


class UnionMemberMixin(AnalyzerBase):
    """Resolve the type in ``n: T`` and ``e is T`` against the subject's members."""

    def _require_member_subject(self, subject: SemanticType, node: ASTNode) -> tuple[SemanticType, ...]:
        members = subject_members(subject)
        if isinstance(subject, JunctionType):
            self._raise_error(
                f"Type test requires a union or Option subject, got junction {subject}",
                node,
                TypeMismatchError,
                code="E0323",
                note="A junction holds several values at once; it is not a union",
                help="Operations on a junction already apply to each member with its own type",
            )
        if is_row_type(subject):
            self._raise_error(
                f"Type test on row value of type {subject}",
                node,
                TypeMismatchError,
                code="E0313",
                note="A row hides the record type it holds",
                help="Use a row tail '...R' to keep the caller's record type",
            )
        if members is None:
            self._raise_error(
                f"Type test requires a union or Option subject, got {subject}",
                node,
                TypeMismatchError,
                code="E0323",
                note="The answer is known from the static type"
                if not isinstance(subject, TypeParameterType)
                else "A type parameter is not a union; its answer would differ between specializations",
                help="Compare with `==`, or use `match`, to test the variant"
                if isinstance(subject, EnumType)
                else "Test a value whose type is Union[...] or Option[...]",
            )
        return members  # type: ignore[return-value]

    def _resolve_member_type(self, type_node: ASTNode, subject: SemanticType, node: ASTNode) -> SemanticType:
        """Return the selected member, or the narrower union of several members."""
        members = self._require_member_subject(subject, node)
        selected = self._type_from_ast(type_node)
        present = tuple(member for member in members if member != NONE)
        wanted = selected_members(selected)
        if (
            isinstance(selected, (UnknownType, JunctionType))
            or selected == NONE
            or any(member not in present for member in wanted)
        ):
            name = str(type_node.value) if isinstance(selected, UnknownType) else str(selected)
            self._raise_error(
                f"{name} is not a member of {subject}",
                type_node if type_node.token is not None else node,
                TypeMismatchError,
                code="E0322",
                note=f"members are {', '.join(display_member(member) for member in members)}",
                help="Test for one of the members"
                if not isinstance(subject, OptionType)
                else "Test for one of the members, or match None for absence",
            )
        return selected

    def _reject_none_test_on_union(self, union: UnionType, node: ASTNode) -> None:
        """A union never holds None, so ``is None`` and a ``None`` pattern on it are errors."""
        options = [member for member in union.members if isinstance(member, OptionType)]
        help_text = (
            f"Match the Option member, `o: {options[0]} => ...`, and test `o is None` inside it"
            if options
            else "Remove the test; use Option[...] for a value that may be absent"
        )
        self._raise_error(
            f"None is not a member of {union}",
            node,
            TypeMismatchError,
            code="E0322",
            note="A union cannot hold None; absence lives in its Option members"
            if options
            else "A union cannot hold None",
            help=help_text,
        )

    def _related_class_members(self, union: UnionType) -> tuple[SemanticType, SemanticType] | None:
        """Return two class members where one inherits from the other."""
        classes = [
            member
            for member in union.members
            if isinstance(member, ClassType) or isinstance(member, GenericType) and isinstance(member.base, ClassType)
        ]
        for index, first in enumerate(classes):
            for second in classes[index + 1 :]:
                if self._is_assignable(first, second) or self._is_assignable(second, first):
                    return first, second
        for refined in union.members:
            for other in union.members if refined.wide is not None else ():
                base, wide = refined.wide or refined, other.wide or other
                if other is not refined and (can_assign(base, wide) or can_assign(wide, base)):
                    return other, refined
        return None

    def _contained_union(self, semantic_type: SemanticType, kind: str, find) -> tuple | None:
        """Return ``(union, *find(union))`` for the first union in ``semantic_type`` that ``find`` flags."""
        cache = self.__dict__.setdefault(f"_{kind}_union_cache", {})
        name = semantic_type.name
        if name in cache:
            return cache[name]
        found = None
        if isinstance(semantic_type, UnionType) and (flagged := find(semantic_type)) is not None:
            found = (semantic_type, *flagged)
        else:
            for child in _child_types(semantic_type):
                if (found := self._contained_union(child, kind, find)) is not None:
                    break
        cache[name] = found
        return found

    def _first_report(self, kind: str, union: UnionType) -> bool:
        reported = self.__dict__.setdefault(f"_reported_{kind}_unions", set())
        if union.name in reported:
            return False
        reported.add(union.name)
        return True

    def _reject_protocol_union(self, semantic_type: SemanticType, node: ASTNode | None) -> None:
        """Reject a union with a row (E0312), protocol or other member that has no union payload, once per type."""
        found = self._contained_union(semantic_type, "protocol", _protocol_member)
        if found is None:
            return
        union, member = found
        # `[None, f]` passes through a union with None on its way to a declared `list[Option[...]]`.
        # Left undeclared, the None member is the error that gets reported.
        if isinstance(member, _NO_UNION_PAYLOAD) and NONE in union.members:
            return
        if not self._first_report("protocol", union):
            return
        if isinstance(member, _NO_UNION_PAYLOAD):
            self._report_unsupported_member(union, member, node)
            return
        row = is_row_type(member)
        help = "Use the record or class types themselves as union members"
        # A literal that mixes protocol values and records infers the union; a declared element type avoids it.
        collection = _LITERAL_COLLECTIONS.get(node.type) if node is not None else None
        if collection is not None:
            misfit = next((other for other in union.members if not self._conforms(member, other, node)), None)
            help = (
                f"Annotate the {collection} as {collection}[{member}], or u{help[1:]}"
                if misfit is None
                else f"{misfit} does not satisfy {member}, so leave it out of the {collection}, or u{help[1:]}"
            )
        try:
            self._raise_error(
                f"{union} has {'row type' if row else 'protocol'} member {member}",
                node,
                TypeMismatchError,
                code="E0312" if row else "E0300",
                note=f"A union tags each member by its concrete type, and a {'row' if row else 'protocol'} value hides it",
                help=help,
            )
        except SemanticError as error:
            self.diagnostics.append(error)

    def _report_unsupported_member(self, union: UnionType, member: SemanticType, node: ASTNode | None) -> None:
        try:
            self._raise_error(
                f"{union} cannot hold a member of type {member}",
                node,
                TypeMismatchError,
                code="E0300",
                note="A union holds scalars, strings, collections, maps, tuples, records, classes, Option values and Tasks",
                help=f"Keep the value of type {member} in its own variable, field or collection",
            )
        except SemanticError as error:
            self.diagnostics.append(error)

    def _report_refined_member(
        self, union: UnionType, other: SemanticType, refined: SemanticType, node: ASTNode | None
    ) -> None:
        try:
            self._raise_error(
                f"{union} cannot tell {refined} from {other}",
                node,
                TypeMismatchError,
                code="E0325",
                note=f"A value of {refined} has the representation of {refined.wide}, so nothing in it says which one it is",
                help=f"Use {refined} with members that no {refined.wide} converts to, or a record for each meaning",
            )
        except SemanticError as error:
            self.diagnostics.append(error)

    def _conforms(self, protocol: SemanticType, value: SemanticType, node: ASTNode | None) -> bool:
        try:
            return self._is_assignable(protocol, value, node)
        except SemanticError:
            return False

    def _reject_related_union(self, semantic_type: SemanticType, node: ASTNode | None) -> None:
        """Reject a union with two class members related by inheritance (E0325), once per type."""
        if "[" not in semantic_type.name:
            return
        self._reject_protocol_union(semantic_type, node)
        found = self._contained_union(semantic_type, "related", self._related_class_members)
        if found is None or not self._first_report("related", found[0]):
            return
        union, first, second = found
        if second.wide is not None:
            self._report_refined_member(union, first, second, node)
            return
        base, derived = (first, second) if self._is_assignable(first, second) else (second, first)
        try:
            self._raise_error(
                f"{union} has class members related by inheritance",
                node,
                TypeMismatchError,
                code="E0325",
                note=f"{derived} extends {base}; a {derived} held as {base} would be stored as {base}",
                help=f"Use {base} alone, or members that are not related by inheritance",
            )
        except SemanticError as error:
            # Types are also built while collecting signatures, outside any visit that would catch this.
            self.diagnostics.append(error)

    def _reject_none_union_member(self, semantic_type: SemanticType, node: ASTNode | None) -> None:
        """Union validity checks run where a union type is written or inferred."""
        super()._reject_none_union_member(semantic_type, node)
        self._reject_related_union(semantic_type, node)

    def _record_type(self, node: ASTNode, semantic_type: SemanticType) -> SemanticType:
        recorded = super()._record_type(node, semantic_type)
        self._reject_related_union(semantic_type, node)
        return recorded


_LITERAL_COLLECTIONS: dict[str, str] = {ASTType.LIST_LITERAL: "list", ASTType.SET_LITERAL: "set"}

_NO_UNION_PAYLOAD = (
    ArrayType,
    ClassValueType,
    FunctionType,
    IteratorType,
    JunctionType,
    PointerType,
    RangeType,
    ResultType,
)


def _protocol_member(union: UnionType) -> tuple[SemanticType] | None:
    for member in union.members:
        if (
            isinstance(member, (ProtocolType, *_NO_UNION_PAYLOAD))
            or isinstance(member, GenericType)
            and isinstance(member.base, ProtocolType)
        ):
            return (member,)
    return None


def _child_types(semantic_type: SemanticType) -> tuple[SemanticType, ...]:
    children: list[SemanticType] = []
    for name in ("inner", "success", "error", "element", "key", "value", "returns"):
        child = getattr(semantic_type, name, None)
        if isinstance(child, SemanticType):
            children.append(child)
    for name in ("members", "elements", "arguments", "parameters"):
        children.extend(child for child in getattr(semantic_type, name, ()) if isinstance(child, SemanticType))
    return tuple(children)
