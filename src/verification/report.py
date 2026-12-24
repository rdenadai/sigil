"""Ask the solver about every obligation of a program, and say what it could not prove."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from src.analyzer.types import BOOL
from src.module_graph import ModuleGraph
from src.parser.decorators import VERIFY_STRICT
from src.parser.schema import ASTNode
from src.verification.cache import AnswerCache
from src.verification.conditions import Conditions, Obligation, conditions
from src.verification.program import NotModelled, Program, Source, Subject
from src.verification.proofs import MAY_NOT_END, Checked, Proofs
from src.verification.removal import Removal
from src.verification.script import Value
from src.verification.shown import Shown, leaves, number_of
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
        partial = f" ({self.partial} only if they end)" if self.partial else ""
        removed = "" if self.removed is None else f"; removed {self.removed} check(s)"
        return (
            f"verified {self.proven} function(s){partial}, {self.unproven} not proven, "
            f"{self.skipped} not verified{removed}"
        )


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

        # A product is hard for the solver on bits, and easy with integers of mathematics. One with a constant is not
        # always, so there the integers have their turn when the bits were too hard.
        bits = None
        if is_known(script.first_hard_product):
            bits = ask(whole=False)
            if bits.state != "unknown" or bits.timed_out or is_known(script.first_product):
                return bits
        answer = ask(whole=True)
        if answer.state == "unsat" or answer.state == "sat" and is_known(script.first_unknown):
            return answer
        return bits or ask(whole=False)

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
        # An element that was read later has a name that this question does not know.
        terms = [value.term for value in shown if value.term[0] in "vt" and value.term != "true"]
        names = list(dict.fromkeys(term for term in terms if int(term[1:]) <= obligation.names))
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
                numbers = [number_of(answer.values[name], kind) for name, kind in kinds.items()]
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

    def _counterexample(self, calls: list[Any], obligation: Obligation, answer: Answer) -> tuple[str, bool]:
        text = Shown(answer.values, self._found.cases, self._found.script.texts).text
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


def _check(questions: Questions, program: Program, module: str, subject: Subject, proven: frozenset[Source]) -> Checked:
    try:
        found = conditions(program, module, subject, proven=proven)
    except NotModelled as gap:
        node = gap.node if gap.node is not None and gap.node.token is not None else subject.node
        if not subject.name:
            text = "this code is not verified: only functions are"
            return Checked(subject, None, [Finding("E0427", text, node)], rests=gap.rests)
        reason = gap.reason if gap.reason.startswith("it ") else f"it uses {gap.reason}"
        text = f"'{subject.name}' is not verified: {reason}"
        return Checked(subject, None, [Finding("E0427", text, node)], rests=gap.rests)
    verifier = Verifier(questions, found)
    checked = Checked(subject, found, [], rests=frozenset(found.rests))
    # The lemmas and functions whose missing proof can be the reason.
    unproven = " and ".join(repr(name) for _, name in sorted(found.rests - proven))
    for obligation in found.obligations:
        finding = verifier.check(obligation)
        if finding is not None:
            if unproven and finding.code == "E0425":
                finding.help = f"There is no complete proof of {unproven}, so a call of a lemma gives no fact here"
            checked.findings.append(finding)
            checked.refused.add(obligation.key)
            if finding.code == "E0428":
                break  # Whatever comes after a contradiction would count as proven.
    return checked


def solver_finding(error: SolverError) -> Finding:
    return Finding("E0429", str(error), severity="error", help=error.help)


def _accepts(wanted: str | None, version: str) -> bool:
    """Whether a version is the pinned one, or a part of it: `z3 4.13` accepts 4.13.0."""
    parts = (wanted or "").split()[1:]
    return not parts or f"{version}.".startswith(f"{parts[0]}.")


def verify(graph: ModuleGraph, analyses: dict[str, Any], request: Request = Request()) -> Report:
    """Verify the functions of a program that have something to prove. It never changes the program."""
    report = Report()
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
        proofs = Proofs(program, partial(_check, questions, program))
        chosen = [(module, subject) for module, subject, strict in subjects if strict or not request.only_strict]
        proofs.settle(chosen, [(module, subject) for module, subject, _ in subjects])
        removal = Removal(program, lambda found, item: Verifier(questions, found).check(item) is None, proofs.proven)
        for module, subject, strict in subjects:
            checked = proofs.checked.get(id(subject.node))
            # A lemma without a proof is the reason that strict code has none.
            if (
                checked is None
                or not strict
                and request.only_strict
                and not getattr(subject.node.value, "is_lemma", False)
            ):
                continue
            if (doubt := proofs.doubt(checked)) is not None:
                text = f"the calls of the lemma '{subject.name}' give no fact: {doubt}"
                checked.findings.append(
                    Finding(
                        "E0425",
                        text,
                        subject.node,
                        help="A proof by induction needs a `decreases`" if doubt == MAY_NOT_END else None,
                    )
                )
            if checked.found is None:
                report.skipped += 1
            elif checked.findings:
                report.unproven += 1
            else:
                report.proven += 1
                report.partial += checked.found.partial
            if request.removes and checked.found is not None:
                removal.add(module, subject, checked.found, checked.refused)
            for finding in checked.findings:
                finding.filename = graph.modules[module].filename
                if strict:
                    finding.severity = "error"
                    finding.help = finding.help or "The code is strict, so it needs a proof of each check"
                report.findings.append(finding)
        if request.removes:
            report.removed = removal.apply()
        questions.cache.save()
    except SolverError as error:
        report.findings.append(solver_finding(error))
    return report


__all__ = ["Questions", "Report", "Request", "Verifier", "solver_finding", "verify"]
