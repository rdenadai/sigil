import std.files.path as path
from analyzer_symbols import Signature
from analyzer_comptime_eval import constant_site
from parser_ast import Node
from parser_decorators import attribute_wrapper
from compiler_diagnostics import Diagnostic, SourceFailure, diagnostic_json, diagnostic_text, write_report
from lexer_core import Token
from source_unit import CompileUnit, arithmetic_proof_site
from verification_sequences import SequenceProofs, guarded_sequence_reads
from verification_ranges import local_proofs
from verification_conditions import FunctionProof, ProofObligation, verification_conditions
from verification_solver import BUILD_RESOURCES, CHECK_RESOURCES, SolverAnswer, SolverProblem, VerificationSolver
from verification_solver import ask_verification_solver, find_verification_solver, verification_question

record VerificationReport:
    partial: int64 = 0
    proven: int64 = 0
    unproven: int64 = 0
    skipped: int64 = 0
    error: Option[SolverProblem] = None

fn verification_finding(token: Token, code: string, message: string, note: string = '', help: string = '') -> Diagnostic:
    return Diagnostic {
        stage: 'verify', code: code, message: message, note: note, help: help, severity: 'warning',
        line: token.line, column: token.column,
    }

fn query_for(proof: FunctionProof, obligation: ProofObligation) -> string:
    let lines: list[string] = []
    for index in 0..obligation.facts:
        lines.append(proof.facts.get(index))
    if obligation.goal != '':
        lines.append(`(assert (not {obligation.goal}))`)
    let names = proof.names.clone()
    for variable in obligation.loop_values:
        names.append(variable.symbol)
    return verification_question(lines, obligation.consistency ? [] : names, whole=true)

# The same bit pattern denotes -1 for int8 and 255 for byte. Full-width
# bit vectors already have their signed representation in the int64 model.
fn model_number(value: int64, kind: string) -> int64:
    if kind == 'int8' and value >= 128:
        return value - 256
    if kind == 'int32' and value >= 2147483648:
        return value - 4294967296
    return value

fn quoted_clause(text: string) -> string:
    let delimiter = text.contains('\'') and not text.contains('"') ? '"' : '\''
    let escaped = text.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
    return ''.join([delimiter, escaped.replace(delimiter, ''.join(['\\', delimiter])), delimiter])

fn counterexample(proof: FunctionProof, obligation: ProofObligation, answer: SolverAnswer) -> string:
    let values: list[string] = []
    for index in 0..proof.names.len():
        let value = answer.values.get(proof.names.get(index))
        if value is int64:
            let name = proof.parameters.get(index)
            let kind = proof.kinds.get(index)
            let written = kind == 'bool' ? (value == 0 ? 'false' : 'true') : string(model_number(value, kind))
            let label = kind == 'string' or kind.starts_with('list[') ? `len({name})` : name
            values.append(`{label} = {written}`)
    let parts: list[string] = []
    if values.len() != 0:
        parts.append(', '.join(values))
    let state: list[string] = []
    for variable in obligation.loop_values:
        let value = answer.values.get(variable.symbol)
        if value is int64:
            let written = variable.kind == 'bool' ? (value == 0 ? 'false' : 'true') : string(model_number(value, variable.kind))
            state.append(`{variable.name} = {written}`)
    if state.len() != 0:
        parts.append(`in the loop {', '.join(state)}`)
        parts.append('it is from a state in the middle of the loop, which may never occur')
        parts.append('a stronger invariant can exclude it')
    let notes: list[string] = []
    if parts.len() != 0:
        notes.append(`counterexample: {'; '.join(parts)}`)
    if obligation.clause_message != '':
        notes.append(`the message of the clause is {quoted_clause(obligation.clause_message)}`)
    return '; '.join(notes)

fn proof_finding(proof: FunctionProof, obligation: ProofObligation, answer: SolverAnswer) -> Option[Diagnostic]:
    if answer.state == 'unknown':
        let limit = answer.timed_out ? 'time' : 'resource'
        let prefix = 'cannot prove '
        let reason = 'decide the obligation'
        if obligation.consistency:
            reason := `decide whether {obligation.message} can hold`
        else if obligation.message.starts_with(prefix):
            let statement = obligation.message.slice(prefix.len(), obligation.message.len())
            reason := `prove or refute {statement}`
        return verification_finding(obligation.token, 'E0426', `the solver could not {reason}`,
                                    note=`it reached its {limit} limit`)
    if obligation.consistency and answer.state == 'unsat' and obligation.reachable_before >= 0:
        return verification_finding(obligation.token, 'E0428',
                                    `{obligation.message} promises what no value can keep, so everything would follow from it`,
                                    help='Change the clauses that contradict each other')
    if obligation.consistency and answer.state == 'unsat':
        return verification_finding(obligation.token, 'E0428',
                                    `{obligation.message} can never hold together, so everything would follow from them`,
                                    help='Change the clauses that contradict each other')
    if not obligation.consistency and answer.state == 'sat':
        let help = obligation.after_calls ? 'Only the contract of a called function is known here; a stronger `ensures` can help' : ''
        return verification_finding(obligation.token, 'E0425', obligation.message, note=counterexample(proof, obligation, answer), help=help)
    return None

fn verification_subject(routine: Signature, strict: bool) -> bool:
    # Names with these starts are code that the compiler made from the source.
    if routine.native_intrinsic != '' or routine.c_import_name != '' or routine.name.starts_with('$') or routine.name.starts_with('.'):
        return false
    if routine.pure or routine.proof_only or strict:
        return true
    for node in routine.body:
        if node.kind == 'ContractClause':
            return true
    return false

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
fn method_findings(unit: CompileUnit, strict: bool, only_strict: bool) -> list[Diagnostic]:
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
            if member.kind != 'ClassMethod' or not (requires_proof or is_pure_method(member) or clause is Node):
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

record ProofVisit:
    index: int64
    finish: bool = false

# Schedule dependencies before their callers without trusting a lemma in advance.
# A back edge leaves the pending lemma absent from the proven map in verify_unit.
fn verification_order(unit: CompileUnit) -> list[Signature]:
    let routines = unit.analysis.signatures
    let calls = unit.analysis.erased_lemma_statements
    if calls.len() == 0:
        return routines
    let targets: map[string, int64] = {}
    for index in 0..routines.len():
        let routine = routines.get(index)
        if routine.proof_only and not routine.class_callable:
            targets.set(routine.name, index)
    let ordered: list[Signature] = []
    let visited: set[int64] = {}
    let pending: list[ProofVisit] = []
    let nodes: list[Node] = []
    for index in 0..routines.len():
        pending.append(ProofVisit { index: index })
        loop pending.len() != 0:
            let visit = pending.get(pending.len() - 1)
            let _ = pending.pop()
            let routine = routines.get(visit.index)
            if visit.finish:
                ordered.append(routine)
                continue
            if visited.contains(visit.index):
                continue
            visited.add(visit.index)
            pending.append(ProofVisit { index: visit.index, finish: true })
            for statement in routine.body:
                nodes.append(statement)
            loop nodes.len() != 0:
                let node = nodes.get(nodes.len() - 1)
                let _ = nodes.pop()
                if node.kind == 'CallExpression' and calls.contains(constant_site(node)):
                    let target = targets.get(node.value)
                    if target is int64 and not visited.contains(target):
                        pending.append(ProofVisit { index: target })
                for child in node.children:
                    nodes.append(child)
    return ordered

async fn verify_unit(unit: CompileUnit, solver: VerificationSolver, entries: list[Diagnostic],
                     strict: bool, only_strict: bool, resources: int64, removes: bool) -> VerificationReport:
    let report = VerificationReport {}
    let kinds: map[string, string] = {}
    if removes:
        for annotation in unit.analysis.annotations:
            kinds.set(arithmetic_proof_site(annotation.token, annotation.kind, annotation.value), annotation.inferred)
    let sequences = SequenceProofs(unit, kinds, removes)
    let lemmas: map[string, Signature] = {}
    for routine in verification_order(unit):
        if removes:
            guarded_sequence_reads(unit, routine, kinds, sequences)
        let attribute = unit.strict_functions.contains(routine.name)
        let requires_proof = strict or attribute
        if (only_strict and not requires_proof) or not verification_subject(routine, attribute):
            continue
        let proof = verification_conditions(unit, routine, lemmas=lemmas)
        let unsupported = proof.unsupported
        if unsupported is Token:
            if removes:
                local_proofs(unit, routine)
            entries.append(apply_verification_severity(verification_finding(unsupported, 'E0427', `'{routine.name}' is not verified: {proof.reason}`), requires_proof))
            report := VerificationReport { ...report, skipped: report.skipped + 1 }
            continue
        let proved = true
        let consistent = true
        let removable: list[string] = []
        for obligation in proof.obligations:
            let result = await ask_verification_solver(solver, query_for(proof, obligation), resources)
            let problem: Option[SolverProblem] = match result:
                Err(value) => value
                Ok(_) => None
            if problem is SolverProblem:
                return VerificationReport { ...report, error: problem }
            let issue: Option[Diagnostic] = match result:
                Ok(answer) => proof_finding(proof, obligation, answer)
                Err(_) => None
            if issue is Diagnostic and obligation.consistency and obligation.reachable_before > 0:
                # Nothing is wrong with a promise that the program never gets to.
                let start = ProofObligation { ...obligation, facts: obligation.reachable_before }
                let reached = await ask_verification_solver(solver, query_for(proof, start), resources)
                let unreachable = match reached:
                    Ok(answer) => answer.state == 'unsat'
                    Err(_) => false
                if unreachable:
                    continue
            if issue is Diagnostic:
                proved := false
                if obligation.consistency:
                    consistent := false
                entries.append(apply_verification_severity(issue, requires_proof))
            else if removes and obligation.removal != '':
                let accepted = match result:
                    Ok(answer) => answer.state == 'unsat'
                    Err(_) => false
                if accepted:
                    if obligation.recursive_entry:
                        # Only this edge is proved. A failing sibling retains
                        # its entry checks and its arithmetic overflow guards.
                        if consistent and not proof.has_loop and not routine.proof_only:
                            unit.verified_tail_calls.add(obligation.removal)
                    else:
                        removable.append(obligation.removal)
        if proved and not proof.partial and routine.proof_only and not routine.class_callable and routine.measure_group == '':
            lemmas.set(routine.name, routine)
        if removes and (not proved or proof.has_loop):
            local_proofs(unit, routine)
        if proved and not proof.has_loop and not routine.proof_only and routine.generics.names.len() == 0:
            for site in removable:
                unit.verified_arithmetic.add(site)
        if proved and proof.partial:
            report := VerificationReport { ...report, partial: report.partial + 1 }
        report := (proved ? VerificationReport { ...report, proven: report.proven + 1 } :
                   VerificationReport { ...report, unproven: report.unproven + 1 })
    # Keep the findings in the order of the source.
    let at_start: int64 = 0
    for finding in method_findings(unit, strict, only_strict):
        loop at_start < entries.len() and entries.get(at_start).line < finding.line:
            at_start += 1
        entries.insert(at_start, finding)
        at_start += 1
        report := VerificationReport { ...report, skipped: report.skipped + 1 }
    return report

fn apply_verification_severity(issue: Diagnostic, strict: bool) -> Diagnostic:
    if not strict:
        return issue
    let help = issue.help == '' ? 'The code is strict, so it needs a proof of each check' : issue.help
    return Diagnostic { ...issue, severity: 'error', help: help }

fn emit_verification_text(unit: CompileUnit, filename: string, entries: list[Diagnostic]) -> None:
    if entries.len() != 0:
        let failure = SourceFailure { message: '', filename: filename, lines: unit.source, entries: entries }
        write_report(2, diagnostic_text(filename, failure))

async fn verify_program(units: list[CompileUnit], solver: VerificationSolver, strict: bool,
                        findings: map[string, list[Diagnostic]], only_strict: bool, resources: int64, removes: bool) -> VerificationReport:
    let total = VerificationReport {}
    for unit in units:
        if unit.is_dependency:
            continue
        let entries: list[Diagnostic] = []
        let report = await verify_unit(unit, solver, entries, strict, only_strict, resources, removes)
        findings.set(unit.filename, entries)
        total := VerificationReport {
            partial: total.partial + report.partial, proven: total.proven + report.proven, unproven: total.unproven + report.unproven,
            skipped: total.skipped + report.skipped, error: report.error,
        }
        if total.error is SolverProblem:
            return total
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
                                   building: bool = false, only_strict: bool = false, removes: bool = false) -> int32:
    let entry = units.get(units.len() - 1)
    let findings: map[string, list[Diagnostic]] = {}
    let result = await configured_solver(entry, needs_strict_verification(units))
    let report = match result:
        Ok(solver) => await verify_program(units, solver, entry.verification_strict, findings, only_strict, building ? BUILD_RESOURCES : CHECK_RESOURCES, removes)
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
        let removed: int64 = 0
        if removes:
            for unit in units:
                removed += unit.verified_arithmetic.len() + unit.verified_tail_calls.len()
        let summary = removes ? `; removed {removed} check(s)` : ''
        let ending = report.partial == 0 ? '' : ` ({report.partial} only if they end)`
        write_report(2, `verified {report.proven} function(s){ending}, {report.unproven} not proven, {report.skipped} not verified{summary}\n`)
    for unit in units:
        let entries = findings.get(unit.filename, [])
        let display = unit.filename == entry.filename ? filename : path.relative(unit.filename, root) ?? unit.filename
        if text:
            emit_verification_text(unit, display, entries)
        for issue in entries:
            failed := failed or issue.severity == 'error'
            if not text:
                diagnostics.append(Diagnostic { ...issue, filename: display })
    if not text:
        print(diagnostic_json(filename, filename, diagnostics))
    return failed and text ? 1 : 0


fn solver_diagnostic(problem: SolverProblem) -> Diagnostic:
    return Diagnostic { stage: 'verify', code: 'E0429', message: problem.message, help: problem.help }

export async fn property_refutations(units: list[CompileUnit], names: list[string]) -> Result[map[string, list[list[int64]]], Diagnostic]:
    let unit = units.get(units.len() - 1)
    let selection: Result[VerificationSolver, Diagnostic] = match await configured_solver(unit, false):
        Ok(value) => Ok(value)
        Err(problem) => Err(solver_diagnostic(problem))
    let solver = try selection
    let selected: map[string, string] = {}
    for node in unit.nodes:
        if node.kind == 'TestDeclaration' and names.contains(node.value):
            selected.set(node.children.get(0).value, node.value)
    let findings: map[string, list[list[int64]]] = {}
    for routine in unit.analysis.signatures:
        let name = selected.get(routine.name)
        if name is not string or routine.parameters.len() == 0 or routine.test_generators.len() != 0:
            continue
        let proof = verification_conditions(unit, routine, property_test=true)
        if proof.unsupported is not None:
            continue
        let candidates: list[list[int64]] = []
        for obligation in proof.obligations:
            if obligation.consistency:
                continue
            let result: Result[SolverAnswer, Diagnostic] = match await ask_verification_solver(solver, query_for(proof, obligation), CHECK_RESOURCES):
                Ok(value) => Ok(value)
                Err(problem) => Err(solver_diagnostic(problem))
            let answer = try result
            if answer.state != 'sat':
                continue
            let values: list[int64] = []
            for index in 0..proof.names.len():
                let value = answer.values.get(proof.names.get(index))
                if value is int64:
                    values.append(model_number(value, proof.kinds.get(index)))
            if values.len() == proof.names.len() and not candidates.contains(values):
                candidates.append(values)
        findings.set(name, candidates)
    return Ok(findings)
