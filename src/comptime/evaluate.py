"""Give each `comptime` expression of a program its value, before the analysis of the program.

The expressions of a module that need no other value run together, in a slice of the program that goes through the
normal analysis and code generation. A value then replaces its expression, so an expression that needs it can run
next. Nothing here knows the rules of the language again: the slice finds out what an operand does and returns.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import repeat
from typing import Any

from src.analyzer.purity.check import PurityCheck
from src.analyzer.purity.program import Unit
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol, module_initializer_name
from src.codegen.base import CodegenError
from src.comptime.instrument import LAYOUT, MAX_DEPTH, OUT_OF_MEMORY, TRACE_CALLS, instrument
from src.comptime.names import ModuleNames, Site, declaration_of, read_module, variants_of
from src.comptime.runner import MEMORY, SIZE, STACK, UNLIMITED, WALL_SECONDS, Runner
from src.comptime.slices import PROBE, Slice, slice_of
from src.comptime.shapes import Description, describe
from src.comptime.values import DOUBT, PROBLEM, VALUE_TYPE, Value, set_value
from src.module_graph import ModuleGraph, attach_filename
from src.parser.schema import ASTNode, ASTType

UNKNOWN_VALUE = "E0405"
HAS_EFFECT = "E0406"
RESULT_TYPE = "E0407"
FAILED = "E0408"
LIMIT = "E0409"

# The processor time of the evaluations of a module.
SECONDS = 10.0
# How long a check waits for all of its evaluations. It does not report that they take longer.
CHECK_SECONDS = 2.0
_SHOWN_CALLS = 8

# In the syntax tree of every module of a program that has an expression without a value.
UNKNOWN_VALUES = "comptime_unknown"

_VARIABLES = {ASTType.CONSTANT_DECLARATION, ASTType.DESTRUCTURING_DECLARATION}


class Problem(Exception):
    """Why a site has no value."""

    def __init__(self, message: str, code: str = UNKNOWN_VALUE, *, note: str | None = None, help: str | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.note = note
        self.help = help
        # Whether the analysis of the program may report the reason itself.
        self.doubt = False

    def error(self, node: ASTNode) -> SemanticError:
        token = node.token
        return SemanticError(
            self.message,
            line=token.line if token else None,
            column=token.column if token else None,
            code=self.code,
            note=self.note,
            help=self.help,
            end_line=token.line if token and token.end_column is not None else None,
            end_column=token.end_column if token else None,
        )


@dataclass(slots=True)
class Prepared:
    """A slice that is ready to run."""

    code: str
    texts: list[str]
    expressions: list[dict[str, Any]]


class Evaluator:
    """Evaluates the expressions of one program."""

    def __init__(self, graph: ModuleGraph, runner: Runner | None, *, check: bool, steps: int = UNLIMITED) -> None:
        self.graph = graph
        self.steps = steps
        self.runner = runner
        self.check = check
        self.modules: dict[str, ModuleNames] = {}
        self.left: dict[str, float] = {}
        # The module variables that the evaluated code could read, with an expression that did.
        self.read: dict[tuple[str, str], tuple[str, ASTNode]] = {}

    def evaluate(self) -> None:
        self.read_modules()
        pending = [site for names in self.modules.values() for site in names.sites]
        while pending:
            waiting, ready = [], []
            for site in pending:
                part = slice_of(self.modules, [site])
                needed = [*site.inner, *(inner.node for inner in part.sites())]
                if any(PROBLEM in node.metadata for node in needed if node is not site.node):
                    # A cold check can defer the initializer without losing the
                    # fact that this operand reads a mutable collection.
                    if self.check:
                        self.read.update(dict.fromkeys(part.constants(), (site.module, site.node)))
                    site.node.metadata[PROBLEM] = None
                elif any(VALUE_TYPE not in node.metadata for node in needed):
                    waiting.append(site)
                else:
                    ready.append(site)
            if not ready and len(waiting) == len(pending):
                for site in waiting:
                    self.reject(site, Problem("the value of this `comptime` expression needs the value itself"))
                break
            for module in dict.fromkeys(site.module for site in ready):
                self.evaluate_sites(module, [site for site in ready if site.module == module])
            pending = waiting
        if any(PROBLEM in site.node.metadata for names in self.modules.values() for site in names.sites):
            for unit in self.graph.modules.values():
                unit.ast[UNKNOWN_VALUES] = True

    def read_modules(self, wanted: frozenset[int] = frozenset()) -> None:
        variants = variants_of(self.graph.modules.values())
        for name, unit in self.graph.modules.items():
            # A standard module has no `comptime`. Its refinement types have conditions to evaluate.
            opened = not name.startswith("std.") or any(
                declaration_of(node).type == ASTType.REFINEMENT_DECLARATION for node in unit.ast["body"]
            )
            self.modules[name] = read_module(unit, wanted, variants) if opened else ModuleNames(unit)

    def reject(self, site: Site, problem: Problem) -> None:
        site.node.metadata[PROBLEM] = None if problem.doubt else problem.error(site.node)
        if problem.doubt:
            site.node.metadata[DOUBT] = problem.error(site.node)

    def evaluate_sites(self, module: str, sites: Sequence[Site]) -> None:
        """Evaluate the sites of one module whose operands need no other value."""
        open_sites = []
        digests = {}
        for site in sites:
            try:
                part = self.checked_slice(site)
            except Problem as problem:
                self.reject(site, problem)
                continue
            digests[id(site)] = digest = part.digest(self.graph, site)
            self.read.update(dict.fromkeys(part.constants(), (module, site.node)))
            known = self.runner.known_value(digest) if self.runner is not None else None
            if known is not None:
                set_value(site.node, known)
            else:
                open_sites.append(site)
        for site, value in self.values(module, open_sites):
            set_value(site.node, value)
            if self.runner is not None:
                self.runner.keep_value(digests[id(site)], value)

    def checked_slice(self, site: Site) -> Slice:
        """The slice of a site whose operand reads only what the compiler can know."""
        if site.unknown is not None:
            raise Problem(
                f"the value of '{site.unknown}' is not known at compile time",
                help="`comptime` can read literals, functions and constants of a module, and a local `const` made of them",
            )
        part = slice_of(self.modules, [site])
        if (variable := part.variable()) is not None:
            raise Problem(
                f"`comptime` cannot read '{variable}', because a `let` of a module can change",
                help=f"Make '{variable}' a `const`, or pass its value as an argument",
            )
        if (function := part.c_function()) is not None:
            raise Problem(f"`comptime` cannot call '{function}', because the compiler does not have the C function")
        return part

    def values(self, module: str, sites: Sequence[Site]) -> list[tuple[Site, Value]]:
        """Run some sites, and reject those that fail. A problem of one must not hide the values of the others."""
        if not sites:
            return []
        if self.runner is None:
            for site in sites:
                site.node.metadata[PROBLEM] = None
            return []
        try:
            prepared, kinds = self.prepare(module, sites)
            outcomes = self.run(module, prepared)
        except (Problem, OSError, RuntimeError) as error:
            if len(sites) > 1:
                return [found for site in sites for found in self.values(module, [site])]
            problem = error if isinstance(error, Problem) else Problem(f"cannot evaluate this expression: {error}")
            self.reject(sites[0], problem)
            return []
        found = []
        for site, kind, outcome in zip(sites, kinds, outcomes or repeat(None), strict=False):
            if outcome is None or self.check and outcome.get("failure") in {"time", "budget", "blocked"}:
                site.node.metadata[PROBLEM] = None  # Only a build knows it.
            elif "value" in outcome:
                found.append((site, Value(kind.shape, outcome["value"], kind.fields)))
            else:
                self.reject(site, failure(outcome, prepared.texts))
        return found

    def run(self, module: str, prepared: Prepared) -> list[dict[str, Any]] | None:
        assert self.runner is not None
        code, expressions = prepared.code, prepared.expressions
        if self.check:
            left = self.left.setdefault("", CHECK_SECONDS)
            if left <= 0:
                return None
            started = time.monotonic()
            # With a limit of steps, these are the conditions of types, which keep their check when they fail.
            quick = self.steps != UNLIMITED
            outcomes = self.runner.run(
                code, expressions, SECONDS, wall_seconds=left, steps=self.steps, quick_code=quick
            )
            self.left[""] = left - (time.monotonic() - started)
            return outcomes
        left = self.left.get(module, SECONDS)
        if left <= 0:
            return [{"failure": "budget"} for _ in expressions]
        outcomes = self.runner.run(code, expressions, left, steps=self.steps)
        for outcome in outcomes or ():
            if outcome.get("failure") == "time" and left < 0.9 * SECONDS:
                outcome["failure"] = "budget"  # The others used a part of its time.
            left -= outcome["seconds"]
        self.left[module] = left
        return outcomes

    def prepare(self, module: str, sites: Sequence[Site]) -> tuple[Prepared, list[Description]]:
        """Compile the sites to a module, after the checks that the slice needs."""
        from src.module_compiler import analyze_module_graph, compile_module_graph

        if os.name != "posix":
            raise Problem("`comptime` is not available on this system yet")
        program = slice_of(self.modules, sites).program(self.graph, sites)
        try:
            analyses = analyze_module_graph(program)
        except (SemanticError, ExceptionGroup) as errors:
            # A group can come out of the analysis as a plain one.
            first: Any = errors.exceptions[0] if isinstance(errors, ExceptionGroup) else errors
            if not isinstance(first, SemanticError):
                raise
            problem = Problem(f"cannot evaluate this expression: {first.message}", note=first.note)
            problem.doubt = True
            raise problem from None
        reject_effects(program, analyses)
        kinds: list[Description] = []
        records = analyses[module]["module_record_symbols"]
        expressions = []
        initializers = [module_initializer_name(name) for name in program.initialization_order]
        for index in range(len(sites)):
            symbol = analyses[module]["symbols"][f"{PROBE}{index}"]
            kind = describe(symbol.type, records)
            if kind is None:
                raise Problem(
                    f"a `comptime` value cannot have the type {symbol.type}",
                    RESULT_TYPE,
                    help="Return a number, bool, byte, char or string, or a collection, tuple, record, enum or Option "
                    "of them",
                )
            kinds.append(kind)
            functions = [*initializers, probe_function(index)]
            expressions.append(
                {"name": symbol.codegen_name, "shape": kind.shape, "fields": kind.fields, "functions": functions}
            )
        from src.comptime.probes import ProbeGenerator

        try:
            code = compile_module_graph(program, analyses, generator=ProbeGenerator)
        except CodegenError as error:
            raise Problem(f"cannot evaluate this expression: {error}") from None
        kept = {name for expression in expressions for name in (expression["name"], *expression["functions"])}
        kept.update(LAYOUT + key for kind in kinds for key in kind.structs)
        instrumented, texts = instrument(without_unused(code, kept), function_names(analyses))
        return Prepared(instrumented, texts, expressions), kinds


def probe_function(index: int | str) -> str:
    return f"sigil.comptime.run.{index}"


def reject_effects(program: ModuleGraph, analyses: dict[str, Any]) -> None:
    """Reject an operand that does more than return a value, and one that reads a constant made that way."""
    if any(analysis.get("uses_async") for name, analysis in analyses.items() if not name.startswith("std.")):
        raise Problem("async code cannot run at compile time", HAS_EFFECT)
    for name in program.initialization_order:
        if name.startswith("std."):
            continue
        purity = analyses[name]["purity"]
        for node in analyses[name]["body"]:
            declaration = declaration_of(node)
            if declaration.type not in _VARIABLES:
                continue
            impurity = purity.program.first_impurity(Unit("", purity.home, (declaration,)))
            if impurity is None:
                continue
            known = getattr(declaration.value, "name", "")
            subject = "this expression" if known.startswith(PROBE) else f"'{known}', which this expression reads,"
            raise Problem(
                f"`comptime` needs an expression without effects, but {subject} {PurityCheck.described(impurity)}",
                HAS_EFFECT,
                help="Move the effect out of the code that runs at compile time",
            )


def function_names(analyses: dict[str, Any]) -> dict[str, str]:
    """The name in the program of each function that a call chain can show, by its name in the generated code."""
    names = {}
    for analysis in analyses.values():
        for symbol in analysis["symbols"].values():
            if isinstance(symbol, FunctionSymbol) and symbol.codegen_name:
                names[symbol.codegen_name] = symbol.name
            elif isinstance(symbol, ClassSymbol):
                for method in symbol.methods.values():
                    if method.codegen_name:
                        names[method.codegen_name] = f"{symbol.name}.{method.name}"
    # The functions that the lowering of a contract makes are no part of the source.
    return {code: name for code, name in names.items() if "$" not in name}


def without_unused(code: str, kept: Iterable[str]) -> str:
    """Drop what the expressions do not reach: it may need parts of the runtime that are not there."""
    from llvmlite import binding  # type: ignore[import-untyped]

    from src.module_compiler import drop_unused, keep_only

    module = binding.parse_assembly(code)
    keep_only(module, set(kept))
    drop_unused(module)
    return str(module)


def failure(outcome: dict[str, Any], texts: list[str]) -> Problem:
    """Explain why an evaluation did not end with a value."""
    kind = outcome["failure"]
    text, _, details = outcome.get("text", "").partition("\n")
    if kind == "trap" and 0 < outcome["reason"] < len(texts):
        text = text or texts[outcome["reason"]]
    if text.removeprefix("Runtime error: ") == OUT_OF_MEMORY or kind == "stopped" and not text:
        kind = "memory"  # The C library can abort without a message when it gets no memory.
    lines = [line.strip().replace("--> ", "at ") for line in details.splitlines()]
    note = ", ".join(filter(None, [*lines, call_chain(outcome, texts)])) or None
    limits = {
        "budget": f"the evaluations of this module take longer than {SECONDS:.0f} seconds of processor time together",
        "time": f"the evaluation takes longer than {SECONDS:.0f} seconds of processor time",
        "blocked": f"the evaluation did not end after {WALL_SECONDS:.0f} seconds",
        "stack": f"the calls are too deep for the {STACK // 1024**2} MiB of stack that an evaluation has",
        "size": f"the value is larger than {SIZE // 1024**2} MiB",
        "depth": f"the value has more than {MAX_DEPTH} values inside each other",
        "memory": f"the evaluation needs more than {MEMORY // 1024**2} MiB of memory",
    }
    if kind in limits:
        return Problem(limits[kind], LIMIT, note=note)
    if kind == "missing":
        return Problem(f"this expression needs '{text}', which cannot run at compile time")
    return Problem(f"the evaluation failed: {text or 'an operation has no result'}", FAILED, note=note)


def call_chain(outcome: dict[str, Any], texts: list[str]) -> str | None:
    """The open calls at the end of an evaluation, the last one first; a run of equal ones counts as one."""
    calls = [texts[number] for number in outcome.get("calls", ()) if 0 < number < len(texts)]
    if not calls:
        return None
    runs: list[list[Any]] = []
    for name in reversed(calls):
        if runs and runs[-1][0] == name:
            runs[-1][1] += 1
        else:
            runs.append([name, 1])
    shown = [f"'{name}'" + (f" ({count} calls)" if count > 1 else "") for name, count in runs]
    if len(shown) > _SHOWN_CALLS:
        shown = [*shown[: _SHOWN_CALLS - 1], "...", shown[-1]]
    start = "" if outcome.get("depth", 0) <= TRACE_CALLS else f"{outcome['depth']} calls were open, the first ones "
    return f"{start}in " + ", called by ".join(shown)


def report_doubts(evaluator: Evaluator) -> None:
    """Report the problems that the analysis of the program did not find itself."""
    for names in evaluator.modules.values():
        for site in names.sites:
            doubt = site.node.metadata.get(DOUBT) or site.node.metadata.get(PROBLEM)
            if doubt is not None:
                raise _reported(doubt, names.unit.filename)


def reject_changed(evaluator: Evaluator, purity: Any, analyses: dict[str, Any]) -> None:
    """Reject the use of a constant whose object the program changes: only the whole program shows that."""
    for (module, name), (reader, node) in evaluator.read.items():
        symbol = analyses[module]["symbols"].get(name)
        if not isinstance(symbol, VariableSymbol):
            continue
        if purity.is_written(purity.variable(symbol)):
            problem = Problem(f"`comptime` cannot read '{name}', because the program changes a part of it")
            raise _reported(problem.error(node), evaluator.graph.modules[reader].filename)


def _reported(error: SemanticError, filename: str) -> SemanticExceptionGroup:
    attach_filename(error, filename)
    return SemanticExceptionGroup("Semantic analysis errors occurred", [error])


__all__ = ["Evaluator", "Problem", "reject_changed", "report_doubts"]
