"""Lists and arrays: a length, and the elements that a function reads.

A list is an object that several names can share, so its variable has a reference, and the elements are in a cell of
their own, which every branch and every loop keeps as it keeps a variable. A function can change only the lists that it
made and that nothing else can hold. A record keeps a copy that never changes, which is the elements themselves.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.analyzer.types import INT64, ArrayType, OptionType, ResultType, SemanticType
from src.parser.schema import ASTNode, ASTType
from src.verification.program import NotModelled, element_of, is_list
from src.verification.script import (
    MOST_LENGTH,
    Changed,
    Chosen,
    Items,
    Joined,
    Ref,
    Script,
    Seq,
    Shape,
    Sum,
    Term,
    Unknown,
    Value,
    boolean,
    constant,
    number,
    parts,
)

# Where a list of which only the type is known is: a variable, a record, or another list, whose elements it shares.
SHARED, FROZEN, INSIDE = "shared", "frozen", "inside"
# A literal of more elements, or a list with more reads, is known only in part.
_MOST_ITEMS = 32
_MOST_READS = 64


class SequencesMixin:
    script: Script
    path: str
    cells: dict[int, Term]
    # The cells with the elements of a list, and the ones among them that no other code can change.
    objects: set[int]
    own: set[int]

    def _state(self, fact: str) -> None:
        """Something that is true whether the program gets here or not: what it says of a new value, or of one list."""
        if fact != "true":
            self.script.add_fact(fact)

    # Making.

    def _unknown_list(self: Any, kind: SemanticType, lists: str, length: Value | None = None) -> Term:
        if lists == INSIDE:
            return self.script.hide(kind)
        value = self._unknown(kind, length)
        return value if lists == FROZEN else self._new(value)

    def _unknown(self: Any, kind: SemanticType, length: Value | None = None) -> Seq:
        if isinstance(kind, ArrayType):
            length = constant(kind.length, INT64)
        elif length is None:
            length = self.script.declare(INT64)
            self._state(self._within(length, constant(MOST_LENGTH + 1, INT64)))
        return Seq(kind, length, Unknown(length))

    def _new(self: Any, value: Seq) -> Ref:
        """A list that is an object of its own."""
        self._cell += 1
        self.objects.add(self._cell)
        self.cells[self._cell] = value
        return Ref(value.kind, self._cell)

    def _made(self: Any, value: Seq) -> Ref:
        made = self._new(value)
        self.own.add(made.cell)
        return made

    def _list(self: Any, node: ASTNode) -> Ref:
        """`[1, ...others]` or `![1, 2]`."""
        kind = self._kind(node)
        if not is_list(kind):
            raise NotModelled(self._name(node), node)
        whole: Seq | None = None
        items: list[Term] = []

        def join(found: Seq) -> None:
            nonlocal whole
            whole = found if whole is None else self._joined(whole, found)

        def close() -> None:
            if items:
                join(Seq(kind, constant(len(items), INT64), Items(tuple(items))))
                items.clear()

        for child in node.children:
            if child.type != ASTType.SPREAD_EXPRESSION:
                items.append(self._element(child, element_of(kind)))
                continue
            close()
            source = self._contents(self._any(child.children[0]))
            if not isinstance(source, Seq) or element_of(kind) not in {
                element_of(source.kind),
                element_of(source.kind).wide,
            }:
                raise NotModelled("a spread of something other than such a list", child)
            join(Seq(kind, source.length, source.shape))
        close()
        return self._made(whole or Seq(kind, constant(0, INT64), Items(())))

    def _joined(self: Any, first: Seq, second: Seq) -> Seq:
        length = self.script.binary("+", first.length, second.length)[0]
        self._assume(self._within(length, constant(MOST_LENGTH + 1, INT64)))
        return Seq(first.kind, length, Joined(first, second))

    def _element(self: Any, node: ASTNode, kind: SemanticType) -> Term:
        """What goes into a list. A list in there can be changed through it."""
        value = self._part(node, kind)
        if self._holds_ref(value):
            self._share(value)
            return self.script.hide(value.kind)
        return value

    # Sharing.

    def _holds_ref(self, value: Term | None) -> bool:
        if isinstance(value, Sum):
            return any(self._holds_ref(part) for fields in value.fields for part in fields or ())
        return isinstance(value, Ref)

    def _share(self, value: Term) -> None:
        """Other code can hold the lists of a value from here on."""
        if isinstance(value, Ref):
            self.own.discard(value.cell)
        elif isinstance(value, Sum):
            for fields in value.fields:
                for part in fields or ():
                    self._share(part)

    def _contents(self, value: Term, cells: dict[int, Term] | None = None) -> Term:
        """A value with the elements that its lists have now."""
        if isinstance(value, Ref):
            return (self.cells if cells is None else cells)[value.cell]
        if isinstance(value, Sum) and self._holds_ref(value):
            fields = tuple(part and tuple(self._contents(item, cells) for item in part) for part in value.fields)
            return Sum(value.kind, value.tag, fields)
        return value

    def _is_settled(self: Any, value: Term) -> bool:
        """Whether a term says all of a value: it leads to no list and no object that keeps its name and changes."""
        if isinstance(value, Sum):
            return all(self._is_settled(part) for fields in value.fields for part in fields or ())
        kind = element_of(value.kind) if isinstance(value, Seq) else value.kind
        return self.program.never_changes(kind)  # type: ignore[no-any-return]

    def _made_again(self: Any, value: Term, contents: Term) -> Term:
        """An equal value whose lists are other objects, with these elements."""
        if isinstance(value, Ref):
            return self._new(contents)  # type: ignore[no-any-return]
        if isinstance(value, Sum) and self._holds_ref(value):
            assert isinstance(contents, Sum)
            pairs = zip(value.fields, contents.fields, strict=True)
            fields = tuple(one and tuple(map(self._made_again, one, other or ())) for one, other in pairs)
            return Sum(value.kind, value.tag, fields)
        return value

    def _choose(
        self: Any,
        condition: str,
        first: Term,
        second: Term,
        one: dict[int, Term] | None = None,
        other: dict[int, Term] | None = None,
    ) -> Term:
        """The value of one of two ways, whose lists have the elements in the cells `one` and `other`.

        For two different lists it is their elements, so nothing may change either of them from here on.
        """
        if condition not in {"true", "false"} and self._differ(first, second):
            first, second = self._settled(first, one), self._settled(second, other)
        return self.script.choose(condition, first, second)

    def _differ(self, first: Term, second: Term) -> bool:
        """Whether two values have different lists in the same place."""
        if isinstance(first, Sum) and isinstance(second, Sum):
            pairs = zip(first.fields, second.fields, strict=True)
            return any(self._differ(*both) for one, other in pairs for both in zip(one or (), other or ()))
        return first != second and (isinstance(first, Ref) or isinstance(second, Ref))

    def _settled(self: Any, value: Term, cells: dict[int, Term] | None) -> Term:
        self._share(value)
        self.settled += 1
        return self._contents(value, cells)

    def _join_cells(self: Any, condition: str, first: dict[int, Term], second: dict[int, Term]) -> dict[int, Term]:
        """The cells of before two ways, after them."""
        joined = {
            cell: self._choose(condition, first[cell], value, first, second)
            for cell, value in second.items()
            if cell in first
        }
        # A list that only one of them made: a value of that way can lead to it.
        for cells in (first, second):
            joined |= {cell: cells[cell] for cell in self.objects & (cells.keys() - joined.keys())}
        return joined

    def _forget_shared(self: Any, node: ASTNode) -> None:
        """Another function ran, which can change every list that it can reach."""
        if self.settled:
            raise NotModelled("a call that can change a list, after a choice between two lists", node)
        self.touched += 1
        for cell in self.objects - self.own:
            if cell in self.cells:
                self.cells[cell] = self._unknown(self.cells[cell].kind)

    def _can_hold_list(self, kind: SemanticType) -> bool:
        """Whether a variable of a type can lead to a list that something else changes."""
        kind = kind.wide or kind
        if isinstance(kind, OptionType):
            return self._can_hold_list(kind.inner)
        if isinstance(kind, ResultType):
            return self._can_hold_list(kind.success) or self._can_hold_list(kind.error)
        return is_list(kind)

    # Reading.

    def _within(self, index: Value, end: Value) -> str:
        """Whether an index is from 0 to before `end`."""
        above = self.script.compare("<=", constant(0, index.kind), index).term
        return self.script.both(above, self.script.compare("<", index, end).term)

    def _read(self: Any, value: Seq, index: Value) -> Term:
        """The element at an index that is known to be inside."""
        shape: Shape = value.shape
        if isinstance(shape, Unknown):
            return self._read_unknown(value, shape, index)
        if isinstance(shape, Changed):
            same = self.script.compare("==", index, shape.index).term
            if same == "true" or index == shape.index:
                return shape.value
            return self._choose(same, shape.value, self._read(shape.base, index))
        if isinstance(shape, Chosen):
            return self._choose(shape.condition, self._read(shape.first, index), self._read(shape.second, index))
        if isinstance(shape, Joined):
            position = number(index)
            start = number(shape.first.length)
            if position is not None and start is not None:
                if position < start:
                    return self._read(shape.first, index)
                return self._read(shape.second, constant(position - start, INT64))
            inside = self.script.compare("<", index, shape.first.length).term
            # Below the first length this has no meaning, and nobody reads it. It cannot overflow.
            rest = self.script.binary("-", index, shape.first.length)[0]
            return self._choose(inside, self._read(shape.first, index), self._read(shape.second, rest))
        position = number(index)
        if position is not None and 0 <= position < len(shape.items):
            return shape.items[position]
        if not 0 < len(shape.items) <= _MOST_ITEMS:
            return self._declared(element_of(value.kind), lists=INSIDE)
        found = shape.items[-1]
        for place, item in reversed(list(enumerate(shape.items[:-1]))):
            found = self._choose(self.script.compare("==", index, constant(place, INT64)).term, item, found)
        return found

    def _read_unknown(self: Any, value: Seq, shape: Unknown, index: Value) -> Term:
        known = next((element for place, element in shape.reads if place == index), None)
        if known is not None:
            return known
        path, self.path = self.path, self._within(index, shape.length)
        found = self._declared(element_of(value.kind), lists=INSIDE)
        self.path = path
        if len(shape.reads) < _MOST_READS:
            for place, element in shape.reads:
                same = self.script.compare("==", place, index).term
                if number(place) is None or number(index) is None:
                    for one, other in zip(parts(element), parts(found), strict=True):
                        equal = self.script.compare("==", one, other).term
                        self._state(self.script.either(self.script.negated(same), equal))
        shape.reads.append((index, found))
        for law in list(shape.laws):
            law(index)
        return found

    def _get(self: Any, value: Seq, index: Value, node: ASTNode) -> Term:
        self._oblige(self._within(index, value.length), "this index is inside of the sequence", node, trap="index")
        return self._read(value, index)

    # Statements about every element.

    def _every(self: Any, length: Value, sources: list[Seq], holds: Callable[[Value], str]) -> str:
        """Whether something holds for each index.

        For an unknown length the solver gets no quantifier: when the answer is yes, it holds for each index that is
        read, and when it is no, there is an index for which it does not hold.
        """
        most = min((most for source in sources if (most := self._most(source)) is not None), default=None)
        if most is not None and most <= _MOST_ITEMS:
            result = "true"
            for place in range(most):
                index = constant(place, INT64)
                away = self.script.negated(self.script.compare("<", index, length).term)
                result = self.script.both(result, self.script.either(away, holds(index)))
            return result
        answer = self.script.declare(boolean(True).kind).term
        away = self.script.declare(INT64)
        fails = self.script.both(self._within(away, length), self.script.negated(holds(away)))
        self._state(self.script.either(answer, fails))

        def law(index: Value) -> None:
            applies = self.script.both(answer, self._within(index, length))
            self._state(self.script.either(self.script.negated(applies), holds(index)))

        for source in sources:
            for index in self._places(source, law):
                law(index)
        return answer

    def _most(self, value: Seq) -> int | None:
        """A number of elements that a list never has more of."""
        shape = value.shape
        if (count := number(value.length)) is not None:
            return count
        if isinstance(shape, Unknown):
            return None
        if isinstance(shape, Changed):
            base = self._most(shape.base)
            return None if base is None else base + 1
        if isinstance(shape, Items):
            return len(shape.items)
        one, other = self._most(shape.first), self._most(shape.second)
        if one is None or other is None:
            return None
        return max(one, other) if isinstance(shape, Chosen) else one + other

    def _places(self, value: Seq, law: Callable[[Value], None]) -> list[Value]:
        """The indices of which something is known, and `law` for the ones that are read later."""
        shape = value.shape
        if isinstance(shape, Unknown):
            shape.laws.append(law)
            return [index for index, _ in shape.reads]
        if isinstance(shape, Changed):
            return [shape.index, *self._places(shape.base, law)]
        if isinstance(shape, Chosen):
            return [*self._places(shape.first, law), *self._places(shape.second, law)]
        if isinstance(shape, Joined):
            # The elements of the second part have other indices there, so nothing is said of them.
            return self._places(shape.first, law)
        return [constant(place, INT64) for place in range(min(len(shape.items), _MOST_ITEMS))]

    def _same_lists(self: Any, left: Seq, right: Seq, node: ASTNode) -> str:
        if left.shape is right.shape and left.length == right.length:
            # Every element is equal to itself, unless it is a number like nan, which has no translation.
            self._same(*[self._declared(element_of(left.kind), lists=INSIDE)] * 2, node)
            return "true"
        lengths = self.script.compare("==", left.length, right.length).term
        if number(left.length) is not None and number(right.length) is not None and lengths == "false":
            return "false"

        def holds(index: Value) -> str:
            return self._same(self._read(left, index), self._read(right, index), node)

        return self.script.both(lengths, self._every(left.length, [left, right], holds))

    def _contains(self: Any, value: Seq, wanted: Term, node: ASTNode) -> Value:
        def holds(index: Value) -> str:
            return self.script.negated(self._same(self._read(value, index), wanted, node))

        return Value(boolean(True).kind, self.script.negated(self._every(value.length, [value], holds)))

    # Methods.

    def _list_method(self: Any, call: ASTNode, target: Term, node: ASTNode) -> Term | None:
        value = self._contents(target)
        assert isinstance(value, Seq)
        name = str(call.value)
        arguments = call.children
        if any(child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} for child in arguments):
            raise NotModelled("a call with a named or a spread argument", node)
        if name == "len" and not arguments:
            return value.length
        if name == "clone" and self.program.runs_no_method(value.kind):
            return self._made(value)
        if name == "get" and len(arguments) == 1:
            index = self._index(arguments[0])
            # The argument can have changed the list.
            return self._get(self._contents(target), index, call)
        if name == "contains" and len(arguments) == 1:
            wanted = self._part(arguments[0], element_of(value.kind))
            return self._contains(self._contents(target), wanted, node)
        if name == "append" and len(arguments) == 1:
            element = self._element(arguments[0], element_of(value.kind))
            self._append(self._changeable(target, node), element)
            return None
        if name == "set" and len(arguments) == 2:
            index, element = self._index(arguments[0]), self._element(arguments[1], element_of(value.kind))
            cell = self._changeable(target, node)
            old = self.cells[cell]
            # Its check stays in the program: the runtime refuses the change of a list also for other reasons.
            self._oblige(self._within(index, old.length), "this index is inside of the sequence", call)
            self.cells[cell] = Seq(old.kind, old.length, Changed(old, index, element))
            return None
        raise NotModelled(f"the call of '{name}'", node)

    def _index(self: Any, node: ASTNode) -> Value:
        return self._plain(self._convert(node, INT64), node)

    def _append(self: Any, cell: int, element: Term) -> None:
        old = self.cells[cell]
        length = self.script.binary("+", old.length, constant(1, INT64))[0]
        self._assume(self._within(length, constant(MOST_LENGTH + 1, INT64)))
        self.cells[cell] = Seq(old.kind, length, Changed(old, old.length, element))

    def _changeable(self: Any, target: Term, node: ASTNode) -> int:
        if not isinstance(target, Ref) or target.cell not in self.own:
            raise NotModelled("a change of a list that other code can hold", node)
        return target.cell


__all__ = ["FROZEN", "INSIDE", "SHARED", "SequencesMixin"]
