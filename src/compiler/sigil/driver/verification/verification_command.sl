import std.files.path as path
from analyzer_symbols import Signature
from parser_ast import Node
from parser_decorators import attribute_wrapper
from compiler_diagnostics import Diagnostic, SourceFailure, diagnostic_json, diagnostic_text, write_report
from source_unit import CompileUnit
from verification_removal import Removal
from verification_cache import AnswerCache
from verification_conditions import Subject
from verification_program import Program, nodes_of, node_site
from verification_proofs import MAY_NOT_END, Proofs, subject_key
from verification_report import Checked, Questions, Refuting, refuting_arguments, verification_finding
from verification_solver import BUILD_RESOURCES, CHECK_RESOURCES, SolverProblem, VerificationSolver
from verification_solver import find_verification_solver

record VerificationReport:
    partial: int64 = 0
    removed: int64 = 0
    proven: int64 = 0
    unproven: int64 = 0
    skipped: int64 = 0
    error: Option[SolverProblem] = None

fn first_contract(node: Node) -> Option[Node]:
    if node.kind == 'ContractClause':
        return node
    for child in node.children:
        let found = first_contract(child)
        if found is Node:
            return found
    return None

# The flags of the parameter list say whether a function is pure.
fn is_pure_method(method: Node) -> bool:
    for child in method.children:
        if child.kind == 'FunctionDeclaration':
            for part in child.children:
                if part.kind == 'Parameters' and part.value.contains('pure'):
                    return true
    return false

# Methods are not followed. One that is pure, has a contract, or is strict
# says so, because nothing shows that it keeps its promise.
fn method_findings(program: Program, index: int64, strict: bool, only_strict: bool) -> list[Diagnostic]:
    let unit = program.units.get(index).unit
    let found: list[Diagnostic] = []
    for node in unit.nodes:
        let declaration = node
        loop declaration.kind == 'ExportDeclaration' or attribute_wrapper(declaration.kind):
            declaration := declaration.children.get(declaration.children.len() - 1)
        if declaration.kind != 'ClassDeclaration':
            continue
        let requires_proof = strict or unit.strict_functions.contains(declaration.value)
        if only_strict and not requires_proof:
            continue
        # The reference also reports the contract of a method as code that
        # is not a function, after the methods of the class.
        let clauses: list[Diagnostic] = []
        for member in declaration.children:
            let clause = first_contract(member)
            let obliged = requires_proof or is_pure_method(member) or clause is Node or has_obligation(program, index, member)
            if member.kind != 'ClassMethod' or not obliged:
                continue
            found.append(apply_verification_severity(
                verification_finding(member.token, 'E0427', `'{declaration.value}.{member.value}' is not verified: it is a method`),
                requires_proof))
            if clause is Node:
                clauses.append(apply_verification_severity(
                    verification_finding(clause.token, 'E0427', 'this code is not verified: only functions are'),
                    requires_proof))
        for finding in clauses:
            found.append(finding)
    return found

fn apply_verification_severity(issue: Diagnostic, strict: bool) -> Diagnostic:
    if not strict:
        return issue
    let help = issue.help == '' ? 'The code is strict, so it needs a proof of each check' : issue.help
    return Diagnostic { ...issue, severity: 'error', help: help }

# Places name each file as its findings do.
fn with_places(note: string, units: list[CompileUnit], entry: CompileUnit, filename: string, root: string) -> string:
    let found = note
    for unit in units:
        let display = unit.filename == entry.filename ? filename : path.relative(unit.filename, root) ?? unit.filename
        found := found.replace(`', at {unit.filename}:`, `', at {display}:`)
    return found

fn emit_verification_text(unit: CompileUnit, filename: string, entries: list[Diagnostic]) -> None:
    if entries.len() != 0:
        let failure = SourceFailure { message: '', filename: filename, lines: unit.source, entries: entries }
        write_report(2, diagnostic_text(filename, failure))

# A function, and whether it needs a proof.
class Planned:
    pub subject: Subject
    pub strict: bool

    fn new(subject: Subject, strict: bool):
        self.subject = subject
        self.strict = strict

# Whether a function has something to prove: it is pure or strict, has a
# contract, or has to keep one of another function.
fn has_obligation(program: Program, unit: int64, node: Node) -> bool:
    for part in nodes_of([node]):
        if part.kind == 'ContractClause':
            return true
        if part.kind == 'CallExpression':
            let target = program.find(unit, part.value)
            if target is not None:
                for clause in target.routine.body:
                    if clause.kind == 'ContractClause' and clause.value in ['requires', 'decreases']:
                        return true
            else if program.units.get(unit).kinds.get(node_site(part), '').starts_with('.refined.'):
                return true
        else if part.kind == 'RecordLiteral':
            let layout = program.record(unit, program.units.get(unit).kinds.get(node_site(part), ''))
            if layout is not None and layout.invariants.len() != 0:
                return true
    return false

const DECLARATIONS: list[string] = [
    'ClassDeclaration', 'TestDeclaration', 'RecordDeclaration', 'EnumDeclaration', 'RefinementDeclaration',
    'ProtocolDeclaration', 'ImportStatement', 'ExternDeclaration',
]

# The functions of one file to verify, in the order of the source.
fn planned_subjects(program: Program, index: int64, strict: bool) -> list[Planned]:
    let unit = program.units.get(index).unit
    let found: list[Planned] = []
    for item in unit.nodes:
        let node = item
        let decorated = false
        loop node.kind == 'ExportDeclaration' or attribute_wrapper(node.kind):
            decorated := decorated or node.kind == 'Decorator'
            node := node.children.get(node.children.len() - 1)
        if node.kind != 'FunctionDeclaration' and node.kind != 'MainDeclaration':
            if node.kind not in DECLARATIONS and has_obligation(program, index, node):
                found.append(Planned(Subject('', index, node), strict))
            continue
        if node.value.starts_with('$') or node.value.starts_with('.'):
            continue
        let is_main = node.kind == 'MainDeclaration'
        let name = is_main ? 'main' : node.value
        let routine = program.units.get(index).routines.get(name)
        if routine is Signature and (routine.native_intrinsic != '' or routine.c_import_name != ''):
            continue
        let attribute = unit.strict_functions.contains(name)
        let wanted = attribute or has_obligation(program, index, node)
        if routine is Signature:
            wanted := wanted or routine.pure or routine.proof_only
        if not wanted:
            continue
        let subject = Subject(name, index, node)
        subject.is_main := is_main
        if not is_main:
            let generic = false
            for part in node.children:
                if part.kind == 'TypeParameters' and part.children.len() != 0:
                    generic := true
            if decorated:
                subject.reason := 'a decorator replaces it'
            else if generic:
                subject.reason := 'it is generic'
            else if routine is not Signature:
                subject.reason := 'it is not a function that can be called by its name'
            else if routine.asynchronous:
                subject.reason := 'it is async'
            else:
                subject.routine := routine
        found.append(Planned(subject, strict or attribute))
    return found

async fn report_unit(program: Program, index: int64, planned: list[Planned], proofs: Proofs, entries: list[Diagnostic],
                     strict: bool, only_strict: bool, removal: Option[Removal]) -> Result[VerificationReport, SolverProblem]:
    let report = VerificationReport {}
    let unit = program.units.get(index).unit
    for item in planned:
        let subject = item.subject
        let checked = proofs.checked.get(subject_key(subject))
        if checked is not Checked:
            continue
        let routine = subject.routine
        let is_lemma = false
        if routine is Signature:
            is_lemma := routine.proof_only
        # A lemma without a proof is the reason that strict code has none.
        if not item.strict and only_strict and not is_lemma:
            continue
        let doubt = proofs.doubt(checked)
        if doubt != '':
            let help = doubt == MAY_NOT_END ? 'A proof by induction needs a `decreases`' : ''
            checked.findings.append(verification_finding(subject.node.token, 'E0425',
                                    `the calls of the lemma '{subject.name}' give no fact: {doubt}`, help=help))
        let conditions = checked.found
        if conditions is None:
            report := VerificationReport { ...report, skipped: report.skipped + 1 }
        else if checked.findings.len() != 0:
            report := VerificationReport { ...report, unproven: report.unproven + 1 }
        else:
            let ending: int64 = conditions.partial ? 1 : 0
            report := VerificationReport { ...report, proven: report.proven + 1, partial: report.partial + ending }
        if removal is Removal and conditions is not None:
            try await removal.add(subject, conditions, checked.refused)
        for finding in checked.findings:
            entries.append(apply_verification_severity(finding, item.strict))
    # Keep the findings in the order of the source.
    let at_start: int64 = 0
    for finding in method_findings(program, index, strict, only_strict):
        loop at_start < entries.len() and entries.get(at_start).line < finding.line:
            at_start += 1
        entries.insert(at_start, finding)
        at_start += 1
        report := VerificationReport { ...report, skipped: report.skipped + 1 }
    return Ok(report)

async fn verify_program(units: list[CompileUnit], solver: VerificationSolver, strict: bool,
                        findings: map[string, list[Diagnostic]], only_strict: bool, resources: int64, removes: bool,
                        answers: string, saved: string, saves_answers: bool) -> VerificationReport:
    let program = Program(units)
    let planned: list[list[Planned]] = []
    let chosen: list[Subject] = []
    let others: list[Subject] = []
    for index in 0..units.len():
        let unit = units.get(index)
        let found: list[Planned] = []
        if not unit.is_dependency:
            found := planned_subjects(program, index, strict)
        planned.append(found)
        for item in found:
            others.append(item.subject)
            if item.strict or not only_strict:
                chosen.append(item.subject)
    let cache = AnswerCache(removes ? '' : answers, removes ? '' : saved, `{solver.name} {solver.version}`, saves_answers)
    let questions = Questions(solver, resources, cache)
    let proofs = Proofs(program, questions)
    let total = VerificationReport {}
    let failure: Option[SolverProblem] = match await proofs.settle(chosen, others):
        Ok(_) => None
        Err(problem) => problem
    if failure is SolverProblem:
        return VerificationReport { error: failure }
    let removal: Option[Removal] = None
    if removes:
        removal := Removal(program, questions, proofs)
    for index in 0..units.len():
        let unit = units.get(index)
        if unit.is_dependency:
            continue
        let entries: list[Diagnostic] = []
        let answer = await report_unit(program, index, planned.get(index), proofs, entries, strict, only_strict, removal)
        let report = match answer:
            Ok(value) => value
            Err(problem) => VerificationReport { error: problem }
        if report.error is SolverProblem:
            return report
        findings.set(unit.filename, entries)
        total := VerificationReport {
            partial: total.partial + report.partial, proven: total.proven + report.proven,
            unproven: total.unproven + report.unproven, skipped: total.skipped + report.skipped,
        }
    if removal is Removal:
        total := VerificationReport { ...total, removed: removal.apply() }
    await questions.cache.save()
    return total

async fn configured_solver(unit: CompileUnit, strict: bool) -> Result[VerificationSolver, SolverProblem]:
    let selection = unit.verification_solver
    let name = selection == '' ? 'z3' : selection.split(' ').get(0)
    let solver = try await find_verification_solver(name)
    let version = selection == '' ? '' : selection.slice(name.len(), selection.len()).trim()
    if strict and version != '' and not `{solver.version}.`.starts_with(`{version}.`):
        return Err(SolverProblem {
            message: `sigil.toml asks for the solver {selection}, and this is {solver.name} {solver.version}`,
            help: 'Install that version, or change `solver` under [verify]',
        })
    return Ok(solver)

export fn needs_strict_verification(units: list[CompileUnit]) -> bool:
    if units.len() == 0:
        return false
    if units.get(units.len() - 1).verification_strict:
        return true
    for unit in units:
        if not unit.is_dependency and unit.strict_functions.len() != 0:
            return true
    return false

export async fn verify_source_units(input: string, format: string, units: list[CompileUnit],
                                   building: bool = false, only_strict: bool = false, removes: bool = false,
                                   answers: string = '', saved: string = '') -> int32:
    let entry = units.get(units.len() - 1)
    let findings: map[string, list[Diagnostic]] = {}
    let result = await configured_solver(entry, needs_strict_verification(units))
    let report = match result:
        Ok(solver) => await verify_program(units, solver, entry.verification_strict, findings, only_strict, building ? BUILD_RESOURCES : CHECK_RESOURCES, removes, answers, saved, building)
        Err(problem) => VerificationReport { error: problem }
    let failure = report.error
    let text = format != 'json'
    let failed = failure is SolverProblem
    let filename = path.name(input)
    let root = entry.verification_root == '' ? path.parent(entry.filename) : entry.verification_root
    let diagnostics: list[Diagnostic] = []
    if failure is SolverProblem:
        let problem = Diagnostic { stage: 'verify', code: 'E0429', message: failure.message, help: failure.help }
        if text:
            emit_verification_text(entry, filename, [problem])
        else:
            diagnostics.append(problem)
    else if text and not only_strict:
        let summary = removes ? `; removed {report.removed} check(s)` : ''
        let ending = report.partial == 0 ? '' : ` ({report.partial} only if they end)`
        write_report(2, `verified {report.proven} function(s){ending}, {report.unproven} not proven, {report.skipped} not verified{summary}\n`)
    for unit in units:
        let entries = findings.get(unit.filename, [])
        let display = unit.filename == entry.filename ? filename : path.relative(unit.filename, root) ?? unit.filename
        let shown: list[Diagnostic] = []
        for issue in entries:
            failed := failed or issue.severity == 'error'
            shown.append(Diagnostic { ...issue, filename: display, note: with_places(issue.note, units, entry, filename, root) })
        if text:
            emit_verification_text(unit, display, shown)
        else:
            for issue in shown:
                diagnostics.append(issue)
    if not text:
        print(diagnostic_json(filename, filename, diagnostics))
    return failed and text ? 1 : 0


fn solver_diagnostic(problem: SolverProblem) -> Diagnostic:
    return Diagnostic { stage: 'verify', code: 'E0429', message: problem.message, help: problem.help }

# A test with fixtures runs through a wrapper. The solver reads the function that holds its body, and
# chooses only the parameters of the wrapper, which are the generated ones.
fn body_subject(program: Program, index: int64, unit: CompileUnit, node: Node, routine: Signature) -> Subject:
    # Injection names the body after the module and the test. A test file is the entry module.
    let body = `.inject.main.{node.value}.testbody`
    for declaration in unit.nodes:
        if declaration.kind != 'FunctionDeclaration' or declaration.value != body:
            continue
        let written = program.units.get(index).routines.get(body)
        if written is Signature:
            let subject = Subject(body, index, declaration)
            subject.routine := written
            let names: list[string] = []
            for parameter in routine.parameters:
                names.append(parameter.value)
            subject.generated := names
            return subject
    let subject = Subject(node.value, index, node)
    subject.routine := routine
    return subject

export async fn property_refutations(units: list[CompileUnit], names: list[string]) -> Result[map[string, Refuting], Diagnostic]:
    let index = units.len() - 1
    let unit = units.get(index)
    let selection: Result[VerificationSolver, Diagnostic] = match await configured_solver(unit, false):
        Ok(value) => Ok(value)
        Err(problem) => Err(solver_diagnostic(problem))
    let solver = try selection
    let program = Program(units)
    let questions = Questions(solver, CHECK_RESOURCES, AnswerCache('', '', '', false))
    let findings: map[string, Refuting] = {}
    for node in unit.nodes:
        if node.kind != 'TestDeclaration' or not names.contains(node.value):
            continue
        let routine_node = node.children.get(0)
        let routine = program.units.get(index).routines.get(routine_node.value)
        if routine is not Signature or routine.parameters.len() == 0:
            continue
        if routine.test_generators.len() != 0:
            let reason = 'a parameter takes its values from `from` or `@given`'
            findings.set(node.value, Refuting { arguments: [], reason: reason })
            continue
        let subject = body_subject(program, index, unit, routine_node, routine)
        let answer: Result[Refuting, Diagnostic] = match await refuting_arguments(questions, program, subject):
            Ok(value) => Ok(value)
            Err(problem) => Err(solver_diagnostic(problem))
        let found = try answer
        findings.set(node.value, found)
    return Ok(findings)

# The arguments for the generated parameters of one row of a test, with the parameters of the row
# bound to its values (SEP-122). `body` is the function that holds the body of the test.
export async fn row_refutations(units: list[CompileUnit], body: string, bound: map[string, int64],
                                generated: list[string]) -> Result[Refuting, Diagnostic]:
    let index = units.len() - 1
    let unit = units.get(index)
    let selection: Result[VerificationSolver, Diagnostic] = match await configured_solver(unit, false):
        Ok(value) => Ok(value)
        Err(problem) => Err(solver_diagnostic(problem))
    let solver = try selection
    let program = Program(units)
    let questions = Questions(solver, CHECK_RESOURCES, AnswerCache('', '', '', false))
    for node in unit.nodes:
        if node.kind != 'FunctionDeclaration' or node.value != body:
            continue
        let routine = program.units.get(index).routines.get(body)
        if routine is not Signature:
            continue
        let subject = Subject(body, index, node)
        subject.routine := routine
        subject.generated := generated
        let answer: Result[Refuting, Diagnostic] = match await refuting_arguments(questions, program, subject, bound):
            Ok(value) => Ok(value)
            Err(problem) => Err(solver_diagnostic(problem))
        return Ok(try answer)
    return Ok(Refuting { arguments: [], reason: 'the body of the test was not found' })
