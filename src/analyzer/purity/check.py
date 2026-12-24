"""Report each function, value, override and witness that promises to be pure and is not."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from src.analyzer.contracts.lemmas import called_lemma
from src.analyzer.contracts.names import in_clause, shown
from src.analyzer.contracts.writes import written
from src.analyzer.purity.facts import (
    BOUND_CALL,
    CAPTURE_WRITE,
    HANDLER_WRITE,
    MODULE_READ,
    PARAMETER_WRITE,
    PROMISE,
    Cause,
    Fact,
    Facts,
    signature_of,
)
from src.analyzer.purity.program import Impurity, PurityAnalysis, is_open
from src.analyzer.purity.requests import PureFunction, PureTarget, PureValue, PureWitness
from src.analyzer.purity.texts import CLONE, COMPARE, EQUALS, HASH, OPERATIONS, TO_STRING
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import FunctionSymbol
from src.parser.schema import ASTNode, ASTType

HAS_EFFECT = "E0390"
CHANGES_VALUE = "E0391"
READS_VARIABLE = "E0392"
NOT_PURE = "E0393"
# How an error names the result of each operation that the compiler provides.
_PROVIDED = {TO_STRING: "text", EQUALS: "'=='", HASH: "hash", COMPARE: "order", CLONE: "copy"}
_LEMMA = "The lemma"
_LEMMA_CALL = "The call of the lemma"
_CHANGES = {PARAMETER_WRITE, CAPTURE_WRITE, HANDLER_WRITE}


class PurityCheck:
    def __init__(self, program: PurityAnalysis, filenames: Sequence[str]) -> None:
        self.program = program
        self.program.index()
        self.homes = program.homes
        self.filenames = {id(home): filename for home, filename in zip(self.homes, filenames, strict=True)}
        self.program.checks = {id(value.node): value for home in self.homes for value in home._pure_values}

    def errors(self, home: Any) -> list[SemanticError]:
        found = [self.function_error(home, item) for item in home._pure_functions]
        found += [self.value_error(home, item) for item in home._pure_values]
        found += [self.target_error(home, item) for item in home._pure_targets]
        found += [error for item in home._pure_witnesses for error in self.witness_errors(item)]
        found += list(self.override_errors(home))
        found += list(self.promise_errors(home))
        unique = {(error.code, error.line, error.column): error for error in found if error is not None}
        return sorted(unique.values(), key=lambda error: (error.line or 0, error.column or 0))

    # Declarations.

    def function_error(self, home: Any, item: PureFunction) -> SemanticError | None:
        function = item.function
        name = "The lambda" if function.name == "<lambda>" else f"'{function.name}'"

        def allowed(fact: Fact) -> bool:
            # A type parameter keeps or breaks the promise where the function gets its types. A constructor writes
            # the fields of an object that no one else has yet.
            return fact[0] in {BOUND_CALL, PROMISE} or (
                function.name == "new" and fact[0] == PARAMETER_WRITE and fact[1] == "self"
            )

        facts = self.facts(home, function, item.owner)
        if facts is None:
            return self.error(NOT_PURE, item.node, f"{name} is declared pure in a place that cannot be checked")
        impurity = self.program.first_of(facts, allowed)
        lemma = called_lemma(function.name)
        if lemma is not None:
            start = f"{_LEMMA_CALL} '{lemma}' never runs, but it"
        elif getattr(function, "is_lemma", False):
            start = f"{_LEMMA} {name} is only a proof, but it"
        else:
            start = f"{name} is declared pure but"
        if impurity is not None:
            return self.impurity_error(home, impurity, start)
        if in_clause(name) or lemma is not None:
            for child in item.node.children:
                if (change := written(child)) is not None:
                    node, variable = change
                    what = f"the variable '{variable}'" if variable else "a variable"
                    return self.error(READS_VARIABLE, node, f"{start} changes {what}")
        symbol = home.current_scope.lookup(function.name)
        if (
            id(function) in self.program.decorated
            and isinstance(symbol, FunctionSymbol)
            and not signature_of(symbol).pure
        ):
            return self.error(
                NOT_PURE,
                item.node,
                f"{name} is declared pure but its decorator can return a function that is not",
                help="Declare that the decorator returns `(Callable[...] & {})`",
            )
        return None

    def facts(self, home: Any, function: Any, owner: Any) -> Facts | None:
        if self.program.has_unit(function):
            return self.program.solved(function)
        frames = (scanner.functions.get(id(function)) for scanner in self.program.scanners(home, owner))
        return next((frame.facts for frame in frames if frame is not None), None)

    def target_error(self, home: Any, item: PureTarget) -> SemanticError | None:
        facts = self.facts(home, item.function, item.owner)
        impurity = self.program.first_of(facts) if facts is not None else None
        if impurity is None:
            return None
        return self.not_pure(
            home,
            item.node,
            f"'{item.function.name}' is not pure",
            impurity,
            "the decorator takes a `Callable[...] & {}`",
        )

    @staticmethod
    def described(impurity: Impurity) -> str:
        """What the function does, in the words of the declaration that it breaks."""
        kind = impurity.fact[0]
        if kind == PARAMETER_WRITE:
            what = "`self`" if impurity.fact[1] == "self" else f"its parameter '{impurity.fact[1]}'"
            return f"changes {what}"
        if kind == CAPTURE_WRITE:
            return "changes a value of the function around it"
        if kind == HANDLER_WRITE:
            return "changes a value that comes from a handler or a `perform`"
        first, last = impurity.steps[0], impurity.steps[-1]
        text = first.text if first is last else f"{first.text}, which {last.text}"
        return f"{text}, which can change" if kind == MODULE_READ else text

    def impurity_error(self, home: Any, impurity: Impurity, start: str) -> SemanticError:
        first = impurity.steps[0]
        kind = impurity.fact[0]
        code = CHANGES_VALUE if kind in _CHANGES else READS_VARIABLE if kind == MODULE_READ else HAS_EFFECT
        help = "Remove the statement, or drop `pure`"
        note = None
        if kind == PARAMETER_WRITE:
            change = impurity.steps[-1].help or (
                "Change a copy that has a name of its own, or finish the changes of a new object before you store it"
            )
            help = f"{change}, or drop `pure`"
        elif kind == MODULE_READ:
            help = "Pass the value as an argument, or make the variable a `const`"
            if self.program.module_variables[impurity.fact[1]].is_const:
                help = "Pass the value as an argument, or change a copy of it where it changes"
            writer = self.program.writer(impurity.fact[1])
            note = f"It changes at {self.place(writer, home)}" if writer is not None else None
        elif (better := impurity.steps[-1].help) is not None:
            help = f"{better}, or drop `pure`"
        if kind in _CHANGES and len(impurity.steps) == 1:
            note = f"The function {first.text}"
        message = f"{start} {self.described(impurity)}"
        return self.error(code, first.node, message, note=self.steps(home, impurity, note), help=help)

    def steps(self, home: Any, impurity: Impurity, note: str | None) -> str | None:
        """Follow an indirect effect from call to call."""
        parts = [note] if note is not None else []
        for caller, step in zip(impurity.steps, impurity.steps[1:]):
            parts.append(f"{self.name(caller.callee)} {step.text} at {self.place(step, home)}")
        return "; ".join(parts) or None

    def name(self, unit: Any) -> str:
        owner = self.program.owner_of_function(
            unit if not isinstance(unit, FunctionSymbol) else self.program.unit(unit)
        )
        name = getattr(unit, "name", "")
        return "The lambda" if name == "<lambda>" else f"'{owner.name}.{name}'" if owner is not None else f"'{name}'"

    def place(self, cause: Cause, home: Any) -> str:
        line = cause.node.token.line if cause.node.token is not None else 0
        filename = self.filenames.get(id(cause.home), "")
        return f"line {line}" if cause.home is home else f"{filename.rsplit('/', 1)[-1]}:{line}"

    # Values, protocols and classes.

    def value_error(self, home: Any, item: PureValue) -> SemanticError | None:
        for scanner in self.program.scanners(home, item.owner):
            if id(item.node) in scanner.checked:
                node, value = scanner.checked[id(item.node)]
                impurity = self.program.value_impurity(scanner, node, value)
                if impurity is None:
                    return None
                name = f"'{node.value}'" if node.type == ASTType.IDENTIFIER else "This function"
                return self.not_pure(
                    home, item.node, f"{name} is not pure", impurity, "the type that receives it ends with `& {}`"
                )
        return self.error(NOT_PURE, item.node, "This value cannot be checked to be a pure function")

    def not_pure(
        self, home: Any, node: ASTNode, start: str, impurity: Impurity, why: str, *, help: str | None = None
    ) -> SemanticError:
        first = impurity.steps[0]
        note = f"A pure function is needed because {why}"
        if first.node is node:
            # Nothing but the type of the value is known.
            return self.error(NOT_PURE, node, f"{start}: {first.text}", note=note)
        places = f"See {self.place(first, home)}"
        if len(impurity.steps) > 1:
            places += f"; {self.steps(home, impurity, None)}"
        return self.error(
            NOT_PURE, node, f"{start}: it {self.described(impurity)}", note=f"{places}. {note}", help=help
        )

    def witness_errors(self, item: PureWitness) -> Iterator[SemanticError | None]:
        home = next(home for home in self.homes if item in home._pure_witnesses)
        for name, required in item.protocol.methods.items():
            if not signature_of(required).pure:
                continue
            fitting = item.owner
            method = home._find_method(fitting, name) if fitting is not None else None
            if fitting is None or method is None:
                if name in OPERATIONS:
                    yield self.provided_error(home, item, name)
                continue
            for target in [method] if method.is_static else self.program.implementations(fitting, method):
                impurity = self.program.method_impurity(target, fitting, item.kind, home)
                if impurity is not None:
                    owner = self.program.owner_of(target) or fitting
                    yield self.not_pure(
                        home,
                        item.node,
                        f"'{fitting.name}' does not fit '{item.protocol.name}': '{owner.name}.{name}' is not pure",
                        impurity,
                        f"the protocol declares '{name}' pure",
                    )
                    break

    def provided_error(self, home: Any, item: PureWitness, name: str) -> SemanticError | None:
        """The compiler shows, compares or hashes the type, and calls the methods of the objects in it."""
        impurity = self.program.provided_impurity(name, item.kind, item.node, home)
        if impurity is None:
            return None
        start = f"'{item.kind}' does not fit '{item.protocol.name}': its {_PROVIDED[name]} is not pure"
        return self.not_pure(home, item.node, start, impurity, f"the protocol declares '{name}' pure")

    def override_errors(self, home: Any) -> Iterator[SemanticError | None]:
        for owner in self.program.classes(home):
            for name in self.program.promised_methods(owner):
                order = self.program.order(owner)
                holder = next(base for base in order if name in base.methods)
                method = holder.methods[name]
                base = next(
                    base for base in order[1:] if name in base.methods and signature_of(base.methods[name]).pure
                )
                if signature_of(method).pure or method.is_static:
                    continue
                if holder is not owner and name in self.program.promised_methods(holder):
                    continue  # The class that has the method already breaks the promise.
                if (impurity := self.program.override_impurity(method)) is not None:
                    start = f"'{owner.name}.{name}' overrides a pure method but is not pure"
                    if holder is not owner:
                        start = f"'{owner.name}' takes '{name}' from '{holder.name}', which is not pure"
                    yield self.not_pure(
                        home,
                        method.declaration if holder is owner else owner.declaration,
                        start,
                        impurity,
                        f"'{base.name}.{name}' is declared pure",
                        help=f"Declare '{holder.name}.{name}' with `pure fn`, so that the type of '{impurity.fact[1]}' "
                        "is checked where the program gives it"
                        if is_open(impurity.fact)
                        else None,
                    )

    def promise_errors(self, home: Any) -> Iterator[SemanticError | None]:
        """A pure generic function whose type argument brings a method that is not pure."""
        if home is self.homes[0] and any(self.program.has_open_promise(item.function) for item in self.functions()):
            self.program.solve_everything()
        for node, owner, kind, unit, fact in self.program.broken_promises.values():
            if owner is home:
                # The call can reach the pure function through others that are not declared pure.
                steps = self.program.chain(Cause(node, home, "", unit, fact))
                pure = next((step.callee for step in steps if self.program.is_pure(step.callee)), None)
                if pure is None:
                    continue  # An override without `pure` made the promise: override_errors reports it.
                through = f"{self.name(unit)} calls {self.name(pure)}" if pure is not unit else None
                yield self.error(
                    NOT_PURE,
                    node,
                    f"{self.name(pure)} is declared pure but '{kind}.{fact[2]}' is not",
                    note=through,
                    help=f"Remove the effects of '{kind}.{fact[2]}', or use another type",
                )

    def functions(self) -> Iterator[PureFunction]:
        for home in self.homes:
            yield from home._pure_functions

    @staticmethod
    def error(
        code: str, node: ASTNode, message: str, *, note: str | None = None, help: str | None = None
    ) -> SemanticError:
        token = node.token
        if in_clause(message):
            help = "A contract only reads values, so do this work outside of it"
        elif message.startswith(_LEMMA_CALL):
            help = "Do this work before the call, and give the lemma the value"
        elif message.startswith(_LEMMA):
            help = "Remove the statement: no program runs a lemma"
        return SemanticError(
            shown(message),
            line=token.line if token else None,
            column=token.column if token else None,
            code=code,
            note=note and shown(note),
            help=help,
            end_line=token.line if token and token.end_column is not None else None,
            end_column=token.end_column if token else None,
        )


def purity_errors(program: PurityAnalysis, filenames: Sequence[str]) -> Iterator[tuple[str, list[SemanticError]]]:
    """Check the promises of every module of a program, in order. A program that makes none is not looked at."""
    if not any(home.uses_purity for home in program.homes):
        return
    check = PurityCheck(program, filenames)
    for home, filename in zip(program.homes, filenames, strict=True):
        if errors := check.errors(home):
            yield filename, errors


__all__ = ["PurityCheck", "purity_errors"]
