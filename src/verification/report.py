"""Ask the solver about every obligation of a program, and say what it could not prove."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.analyzer.symbols import source_names
from src.analyzer.types import BOOL, BYTE, NONE, EnumType, SemanticType
from src.module_graph import ModuleGraph
from src.parser.decorators import VERIFY_STRICT
from src.parser.schema import ASTNode
from src.verification.cache import AnswerCache
from src.verification.conditions import NO_KEY, Conditions, Key, Obligation, conditions
from src.verification.program import NotModelled, Program, Subject
from src.verification.script import WIDTHS, Hidden, Sum, Term, Value
from src.verification.sums import cases, leaves
from src.verification.solver import BUILD_RESOURCES, Answer, SolverError, ask, find_solver, question


class Finding(Exception):
    """Something that verification reports, in the shape that `src.diagnostics` reads."""

    stage = "verify"

    def __init__(
        self,
        code: str,
        message: str,
        node: ASTNode | None = None,
        filename: str | None = None,
        *,
        severity: str = "warning",
        note: str | None = None,
        help: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        token = node.token if node is not None else None
        self.line = token.line if token else None
        self.column = token.column if token else None
        self.filename = filename
        self.severity = severity
        self.note = note
        self.help = help


@dataclass(frozen=True, slots=True)
class Request:
    """What to verify, and where the answers of earlier runs are."""

    # Whether every function needs a proof, or only one with `@verify(strict)`.
    strict: bool = False
    # Whether the functions that need no proof are left out.
    only_strict: bool = False
    # The solver of the project, with the version that strict code accepts, as in `z3 4.13`; None for any z3.
    solver: str | None = None
    # The packages of the program, whose authors verify them.
    dependencies: frozenset[str] = frozenset()
    answers: Path | None = None
    saves_answers: bool = False
    resources: int = BUILD_RESOURCES
    # Whether codegen may leave out what is proven.
    removes: bool = False


@dataclass(slots=True)
class Report:
    findings: list[BaseException] = field(default_factory=list)
    # The functions of which every obligation holds, those with something unproven, and those that were not followed.
    proven: int = 0
    unproven: int = 0
    skipped: int = 0
    # The proven ones with a loop that nothing shows to end.
    partial: int = 0
    # The checks that the program can go without; None when nobody asked for that.
    removed: int | None = None

    @property
    def failed(self) -> bool:
        """Whether the solver was missing or broke, or a strict function has no proof. The rest is only a warning."""
        return any(getattr(finding, "severity", None) == "error" for finding in self.findings)

    @property
    def summary(self) -> str:
        """What was proven, or nothing when the solver was of no use."""
        if any(getattr(finding, "code", None) == "E0429" for finding in self.findings):
            return ""
        partial = f" ({self.partial} only if the loops end)" if self.partial else ""
        removed = "" if self.removed is None else f"; removed {self.removed} check(s)"
        return (
            f"verified {self.proven} function(s){partial}, {self.unproven} not proven, "
            f"{self.skipped} not verified{removed}"
        )


def _number(value: int, kind: SemanticType) -> int:
    """The number that these bits mean."""
    width = WIDTHS.get(kind, 0)
    return value - 2**width if kind not in {BOOL, BYTE} and value >= 2 ** (width - 1) else value


def _shown(value: int, kind: SemanticType) -> str:
    if kind == BOOL:
        return "true" if value else "false"
    return str(_number(value, kind))


class Questions:
    """Asks the solver, unless an earlier run saved the answer."""

    def __init__(self, request: Request) -> None:
        self.solver = find_solver(*(request.solver or "").split()[:1])
        self._resources = request.resources
        self.cache = AnswerCache(request.answers, str(self.solver), writes=request.saves_answers)

    def ask(self, lines: list[str], names: list[str], *, whole: bool = False) -> Answer:
        text = question(lines, names, whole=whole)
        key = self.cache.key(text)
        answer = self.cache.load(key, self._resources)
        if answer is None:
            answer = ask(self.solver, text, self._resources)
            self.cache.store(key, answer, self._resources)
        return answer


class Verifier:
    def __init__(self, questions: Questions, found: Conditions) -> None:
        self._questions = questions
        self._found = found

    def _ask(self, facts: int, *goals: str, names: list[str] | None = None) -> Answer:
        script = self._found.script
        asked = [f"(assert {goal})" for goal in goals if goal != "true"]

        def ask(*, whole: bool) -> Answer:
            lines = [*(script.whole_lines if whole else script.lines)[:facts], *asked]
            return self._questions.ask([line for line in lines if line], names or [], whole=whole)

        def is_known(line: int | None) -> bool:
            return line is None or line >= facts

        if not is_known(script.first_product):
            # A product is hard for the solver on bits, and easy with integers of mathematics.
            answer = ask(whole=True)
            if answer.state == "unsat" or answer.state == "sat" and is_known(script.first_unknown):
                return answer
        return ask(whole=False)

    def check(self, obligation: Obligation) -> Finding | None:
        if obligation.is_consistency:
            answer = self._ask(obligation.facts, obligation.path)
            if answer.state == "sat":
                return None
            if answer.state == "unknown":
                return self._undecided(obligation, answer, f"decide whether {obligation.text} can hold")
            if obligation.before and self._ask(obligation.before, obligation.path).state == "unsat":
                return None  # The program does not get here at all.
            return Finding(
                "E0428",
                f"{obligation.text} can never hold together, so everything would follow from them"
                if obligation.text.startswith("the assumptions")
                else f"{obligation.text} promises what no value can keep, so everything would follow from it",
                obligation.node,
                help="Change the clauses that contradict each other",
            )
        # The names of the values that a counterexample shows, and the paths of the calls among them.
        calls = self._found.calls[: obligation.calls]
        parts = [value for _, value in self._found.parameters]
        parts += [value for _, value in obligation.states]
        parts += [value for call in calls for value in (*call.arguments, call.result, Value(BOOL, call.path))]
        shown = [leaf for value in parts for leaf in leaves(value)]
        names = list(dict.fromkeys(value.term for value in shown if value.term[0] in "vt" and value.term != "true"))
        answer = self._ask(obligation.facts, obligation.path, f"(not {obligation.goal})", names=names)
        if answer.state == "unsat":
            return None
        if answer.state == "unknown":
            return self._undecided(obligation, answer, f"prove or refute that {self._holds(obligation)}")
        example, uses_calls = self._counterexample(calls, obligation, answer)
        notes = [f"counterexample: {example}"] if example else []
        if obligation.states:
            where = "in the middle of the loop" if obligation.in_loop else "after a loop"
            notes.append(f"it is from a state {where}, which may never occur; a stronger invariant can exclude it")
        if obligation.place:
            notes.append(obligation.place)
        help_text = None
        if uses_calls:
            help_text = "Only the contract of a called function is known here; a stronger `ensures` can help"
        if obligation.message:
            notes.append(f"the message of the clause is {obligation.message!r}")
        return Finding(
            "E0425",
            f"cannot prove that {self._holds(obligation)}",
            obligation.node,
            note="; ".join(notes) or None,
            help=help_text,
        )

    def refuting_arguments(self) -> list[list[int]]:
        """The arguments of each counterexample, as numbers in the order of the parameters."""
        found: list[list[int]] = []
        arguments = [value for _, value in self._found.parameters if isinstance(value, Value)]
        if len(arguments) != len(self._found.parameters):
            return found  # The generator of a value with cases makes more choices than one.
        for obligation in self._found.obligations:
            if obligation.is_consistency:
                continue
            kinds = {value.term: value.kind for value in arguments}
            answer = self._ask(obligation.facts, obligation.path, f"(not {obligation.goal})", names=list(kinds))
            if answer.state == "sat" and answer.values.keys() >= kinds.keys():
                numbers = [_number(answer.values[name], kind) for name, kind in kinds.items()]
                if numbers not in found:
                    found.append(numbers)
        return found

    @staticmethod
    def _holds(obligation: Obligation) -> str:
        return f"{obligation.text} holds" if obligation.text.endswith("`") else obligation.text

    @staticmethod
    def _undecided(obligation: Obligation, answer: Answer, what: str) -> Finding:
        reason = "it reached its time limit" if answer.timed_out else "it reached its resource limit"
        return Finding("E0426", f"the solver could not {what}", obligation.node, note=reason)

    @staticmethod
    def _shown_case(value: Sum, text: Callable[[Term], str]) -> str:
        """The value as Sigil writes it. The solver knows its tag as a number."""
        tag = text(value.tag)
        if not tag.isdecimal():
            return "?"
        name, fields = cases(value.kind)[int(tag)]
        parts = list(map(text, value.fields[int(tag)] or ()))
        if isinstance(value.kind, EnumType):
            name = f"{source_names(str(value.kind))}.{name}"
            named = ", ".join(f"{field}: {part}" for field, part in zip(fields, parts, strict=True))
            return f"{name} {{ {named} }}" if named else name
        return f"{name}({parts[0]})" if name and parts else name or parts[0]

    def _counterexample(self, calls: list[Any], obligation: Obligation, answer: Answer) -> tuple[str, bool]:
        def text(value: Term) -> str:
            if isinstance(value, Hidden):
                return "None" if value.kind == NONE else "..."
            if isinstance(value, Sum):
                return self._shown_case(value, text)
            if value.term.startswith("(_ bv"):
                return _shown(int(value.term[5:].split()[0]), value.kind)
            if value.term in {"true", "false"}:
                return value.term
            return _shown(answer.values[value.term], value.kind) if value.term in answer.values else "?"

        parts = [f"{name} = {text(value)}" for name, value in self._found.parameters]
        made = [
            f"{call.name}({', '.join(map(text, call.arguments))}) = {text(call.result)}"
            for call in calls
            if text(Value(BOOL, call.path)) == "true"
        ]
        shown = ", ".join(dict.fromkeys(parts + made))
        if states := ", ".join(f"{name} = {text(value)}" for name, value in obligation.states):
            shown = f"{shown}; in the loop {states}" if shown else f"in the loop {states}"
        return shown, bool(made)


def _verify_function(
    questions: Questions, program: Program, module: str, subject: Subject, report: Report
) -> list[Finding]:
    try:
        found = conditions(program, module, subject)
    except NotModelled as gap:
        report.skipped += 1
        node = gap.node if gap.node is not None and gap.node.token is not None else subject.node
        if not subject.name:
            return [Finding("E0427", "this code is not verified: only functions are", node)]
        reason = gap.reason if gap.reason.startswith("it ") else f"it uses {gap.reason}"
        return [Finding("E0427", f"'{subject.name}' is not verified: {reason}", node)]
    verifier = Verifier(questions, found)
    findings: list[Finding] = []
    refused = set()
    for obligation in found.obligations:
        finding = verifier.check(obligation)
        if finding is not None:
            findings.append(finding)
            refused.add(obligation.key)
            if finding.code == "E0428":
                break  # Whatever comes after a contradiction would count as proven.
    if findings:
        report.unproven += 1
    else:
        report.proven += 1
        report.partial += found.partial
    if report.removed is not None:
        report.removed += _remove_checks(questions, program, module, subject, found, refused)
    return findings


def _remove_checks(
    questions: Questions, program: Program, module: str, subject: Subject, found: Conditions, refused: set[Key]
) -> int:
    """Mark the operations that cannot stop the program, and return how many checks that saves.

    After a check without a proof the rest took it for a fact, as the program stops there. The proofs that count here
    do not use such facts, so the function is followed again without them until everything it uses is proven.
    """
    while refused and NO_KEY not in refused:
        found = conditions(program, module, subject, frozenset(refused))
        verifier = Verifier(questions, found)
        more = {item.key for item in found.obligations if item.key not in refused and verifier.check(item) is not None}
        if not more:
            break
        refused = refused | more
    if NO_KEY in refused:
        return 0  # The assumptions may contradict each other, so a proof would mean nothing.
    traps = [(node, trap) for (_, trap), (node, needs) in found.traps.items() if not needs & refused]
    for node, trap in traps:
        node.metadata.setdefault("proven_traps", set()).add(trap)
    return len(traps)


def solver_finding(error: SolverError) -> Finding:
    return Finding("E0429", str(error), severity="error", help=error.help)


def _accepts(wanted: str | None, version: str) -> bool:
    """Whether a version is the pinned one, or a part of it: `z3 4.13` accepts 4.13.0."""
    parts = (wanted or "").split()[1:]
    return not parts or f"{version}.".startswith(f"{parts[0]}.")


def verify(graph: ModuleGraph, analyses: dict[str, Any], request: Request = Request()) -> Report:
    """Verify the functions of a program that have something to prove. It never changes the program."""
    report = Report(removed=0 if request.removes else None)
    program = Program(graph, analyses, request.dependencies)
    subjects = [
        (module, subject, request.strict or VERIFY_STRICT in subject.node.metadata)
        for module, subject in program.subjects()
    ]
    try:
        questions = Questions(request)
        if any(strict for *_, strict in subjects) and not _accepts(request.solver, questions.solver.version):
            raise SolverError(
                f"sigil.toml asks for the solver {request.solver}, and this is {questions.solver}",
                "Install that version, or change `solver` under [verify]",
            )
        for module, subject, strict in subjects:
            if request.only_strict and not strict:
                continue
            for finding in _verify_function(questions, program, module, subject, report):
                finding.filename = graph.modules[module].filename
                if strict:
                    finding.severity = "error"
                    finding.help = finding.help or "The code is strict, so it needs a proof of each check"
                report.findings.append(finding)
        questions.cache.save()
    except SolverError as error:
        report.findings.append(solver_finding(error))
    return report


__all__ = ["Questions", "Report", "Request", "Verifier", "solver_finding", "verify"]
