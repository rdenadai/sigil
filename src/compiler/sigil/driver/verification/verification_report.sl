from analyzer_scalars import integer_literal
from compiler_diagnostics import Diagnostic
from lexer_core import Token
from parser_ast import Node
from verification_cache import AnswerCache
from verification_conditions import Conditions, Obligation, Subject, CallShown, Gap, NamedTerm, FollowResult, followed_conditions
from verification_program import Program, Target, node_site
from verification_script import Term, Script, value_term, width_of, FORM_VALUE
from verification_shown import Shown, leaves, number_of
from verification_solver import SolverAnswer, SolverProblem, VerificationSolver
from verification_solver import ask_verification_solver, verification_question

# Ask the solver about every obligation of a function, and say what it could
# not prove. Port of src/verification/report.py.

# Asks the solver, unless an earlier run saved the answer.
export class Questions:
    pub solver: VerificationSolver
    pub resources: int64
    pub cache: AnswerCache

    fn new(solver: VerificationSolver, resources: int64, cache: AnswerCache):
        self.solver = solver
        self.resources = resources
        self.cache = cache

async fn ask_question(questions: Questions, text: string) -> Result[SolverAnswer, SolverProblem]:
    let key = questions.cache.key(text)
    let saved = questions.cache.load(key, questions.resources)
    if saved is SolverAnswer:
        return Ok(saved)
    let answer = try await ask_verification_solver(questions.solver, text, questions.resources)
    questions.cache.store(key, answer, questions.resources)
    return Ok(answer)

# What the solver said of a function.
export class Checked:
    pub subject: Subject
    # None when a part of the function has no translation.
    pub found: Option[Conditions]
    pub findings: list[Diagnostic] = []
    # What the calls of lemmas in it need a complete proof of.
    pub rests: set[string] = {}
    # The functions that it took for proven, of those that matter to it.
    pub believed: set[string] = {}
    # What has no proof.
    pub refused: set[string] = {}

    fn new(subject: Subject, found: Option[Conditions]):
        self.subject = subject
        self.found = found

export fn verification_finding(token: Token, code: string, message: string, note: string = '', help: string = '') -> Diagnostic:
    return Diagnostic {
        stage: 'verify', code: code, message: message, note: note, help: help, severity: 'warning',
        line: token.line, column: token.column,
    }

fn quoted_clause(text: string) -> string:
    let delimiter = text.contains('\'') and not text.contains('"') ? '"' : '\''
    let escaped = text.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
    return ''.join([delimiter, escaped.replace(delimiter, ''.join(['\\', delimiter])), delimiter])

# Whether a line of the script came after the facts that are asked about.
fn after(line: int64, facts: int64) -> bool:
    return line < 0 or line >= facts

fn query(script: Script, facts: int64, goals: list[string], names: list[string], whole: bool) -> string:
    let source = whole ? script.whole_lines : script.lines
    let lines: list[string] = []
    for index in 0..facts:
        let line = source.get(index)
        if line != '':
            lines.append(line)
    for goal in goals:
        if goal != 'true':
            lines.append(`(assert {goal})`)
    return verification_question(lines, names, whole=whole)

async fn ask_facts(questions: Questions, script: Script, facts: int64, goals: list[string],
                   names: list[string]) -> Result[SolverAnswer, SolverProblem]:
    # A product is hard for the solver on bits, and easy with integers of mathematics. One with a constant is not
    # always, so there the integers have their turn when the bits were too hard.
    let bits: Option[SolverAnswer] = None
    if after(script.first_hard_product, facts):
        let answer = try await ask_question(questions, query(script, facts, goals, names, false))
        if answer.state != 'unknown' or answer.timed_out or after(script.first_product, facts):
            return Ok(answer)
        bits := answer
    let whole = try await ask_question(questions, query(script, facts, goals, names, true))
    if whole.state == 'unsat' or whole.state == 'sat' and after(script.first_unknown, facts):
        return Ok(whole)
    if bits is SolverAnswer:
        return Ok(bits)
    return await ask_question(questions, query(script, facts, goals, names, false))

fn holds_text(obligation: Obligation) -> string:
    return obligation.text.ends_with('`') ? `{obligation.text} holds` : obligation.text

fn undecided(obligation: Obligation, answer: SolverAnswer, what: string) -> Diagnostic:
    let limit = answer.timed_out ? 'time' : 'resource'
    return verification_finding(obligation.token, 'E0426', `the solver could not {what}`, note=`it reached its {limit} limit`)

# The names of the values that a counterexample shows, and the paths of the calls among them.
fn asked_names(found: Conditions, obligation: Obligation) -> list[string]:
    let parts: list[Term] = []
    for entry in found.parameters:
        parts.append(entry.value)
    for entry in obligation.states:
        parts.append(entry.value)
    for index in 0..obligation.calls:
        let call = found.calls.get(index)
        for argument in call.arguments:
            parts.append(argument)
        parts.append(call.result)
        parts.append(value_term('bool', call.path))
    let names: list[string] = []
    let seen: set[string] = {}
    for value in parts:
        for leaf in leaves(value):
            let text = leaf.text
            if text == 'true' or not (text.starts_with('v') or text.starts_with('t')) or seen.contains(text):
                continue
            # An element that was read later has a name that this question does not know.
            if (integer_literal(text.slice(1, text.len())) ?? 0) <= obligation.names:
                seen.add(text)
                names.append(text)
    return names

fn counterexample(program: Program, found: Conditions, obligation: Obligation, answer: SolverAnswer) -> Diagnostic:
    let shown = Shown(answer.values, program, found.unit, found.script.texts)
    let parts: list[string] = []
    let seen: set[string] = {}
    for entry in found.parameters:
        let part = `{entry.name} = {shown.text(entry.value)}`
        if not seen.contains(part):
            seen.add(part)
            parts.append(part)
    let uses_calls = false
    for index in 0..obligation.calls:
        let call = found.calls.get(index)
        if shown.text(value_term('bool', call.path)) != 'true':
            continue
        let arguments: list[string] = []
        for argument in call.arguments:
            arguments.append(shown.text(argument))
        let part = `{call.name}({', '.join(arguments)}) = {shown.text(call.result)}`
        uses_calls := true
        if not seen.contains(part):
            seen.add(part)
            parts.append(part)
    let example = ', '.join(parts)
    let states: list[string] = []
    for entry in obligation.states:
        states.append(`{entry.name} = {shown.text(entry.value)}`)
    if states.len() != 0:
        let in_loop = `in the loop {', '.join(states)}`
        example := example == '' ? in_loop : `{example}; {in_loop}`
    let notes: list[string] = []
    if example != '':
        notes.append(`counterexample: {example}`)
    if obligation.states.len() != 0:
        let place = obligation.in_loop ? 'in the middle of the loop' : 'after a loop'
        notes.append(`it is from a state {place}, which may never occur; a stronger invariant can exclude it`)
    if obligation.place != '':
        notes.append(obligation.place)
    let help = uses_calls ? 'Only the contract of a called function is known here; a stronger `ensures` can help' : ''
    if obligation.message != '':
        notes.append(`the message of the clause is {quoted_clause(obligation.message)}`)
    return verification_finding(obligation.token, 'E0425', `cannot prove that {holds_text(obligation)}`,
                                note='; '.join(notes), help=help)

export async fn check_obligation(questions: Questions, program: Program, found: Conditions,
                          obligation: Obligation) -> Result[Option[Diagnostic], SolverProblem]:
    let script = found.script
    if obligation.consistency:
        let answer = try await ask_facts(questions, script, obligation.facts, [obligation.path], [])
        if answer.state == 'sat':
            return Ok(None)
        if answer.state == 'unknown':
            return Ok(undecided(obligation, answer, `decide whether {obligation.text} can hold`))
        if obligation.before > 0:
            let start = try await ask_facts(questions, script, obligation.before, [obligation.path], [])
            if start.state == 'unsat':
                return Ok(None)  # The program does not get here at all.
        let message = obligation.text.starts_with('the assumptions') ?
            `{obligation.text} can never hold together, so everything would follow from them` :
            `{obligation.text} promises what no value can keep, so everything would follow from it`
        return Ok(verification_finding(obligation.token, 'E0428', message, help='Change the clauses that contradict each other'))
    if obligation.goal == 'true':  # Kept only to say which checks at entry are proven: no question decides it.
        return Ok(None)
    let names = asked_names(found, obligation)
    let answer = try await ask_facts(questions, script, obligation.facts, [obligation.path, `(not {obligation.goal})`], names)
    if answer.state == 'unsat':
        return Ok(None)
    if answer.state == 'unknown':
        return Ok(undecided(obligation, answer, `prove or refute that {holds_text(obligation)}`))
    return Ok(counterexample(program, found, obligation, answer))

fn gap_checked(subject: Subject, found: Conditions, gap: Gap) -> Checked:
    let token = gap.token ?? subject.node.token
    let message = 'this code is not verified: only functions are'
    if subject.name != '':
        let reason = gap.reason.starts_with('it ') ? gap.reason : `it uses {gap.reason}`
        message := `'{subject.name}' is not verified: {reason}`
    let checked = Checked(subject, None)
    checked.findings.append(verification_finding(token, 'E0427', message))
    checked.rests := found.rests
    return checked

# The names in `unit name` sources, as a list in the text of a help.
fn unproven_names(rests: set[string], proven: set[string]) -> string:
    let names: list[string] = []
    for source in rests:
        if proven.contains(source):
            continue
        let name = source.split(' ').pop() ?? source
        let at = names.len()
        loop at > 0 and name < names.get(at - 1):
            at -= 1
        names.insert(at, name)
    let quoted: list[string] = []
    for name in names:
        quoted.append(`'{name}'`)
    return ' and '.join(quoted)

export async fn check_subject(questions: Questions, program: Program, subject: Subject,
                              proven: set[string]) -> Result[Checked, SolverProblem]:
    let result = followed_conditions(program, subject, proven)
    let found = result.found
    let gap = result.gap
    if gap is Gap:
        return Ok(gap_checked(subject, found, gap))
    let checked = Checked(subject, found)
    checked.rests := found.rests
    let unproven = unproven_names(found.rests, proven)
    for obligation in found.obligations:
        let finding = try await check_obligation(questions, program, found, obligation)
        if finding is Diagnostic:
            let help = finding.help
            if unproven != '' and finding.code == 'E0425':
                help := `There is no complete proof of {unproven}, so a call of a lemma gives no fact here`
            checked.findings.append(Diagnostic { ...finding, help: help })
            checked.refused.add(obligation.key)
            if finding.code == 'E0428':
                break  # Whatever comes after a contradiction would count as proven.
    return Ok(checked)

# The arguments of each counterexample, as numbers in the order of the parameters.
# The values of the parameters that a row of a test fixes, as the literals of the solver.
export record Refuting:
    arguments: list[list[int64]]
    # Why the solver was not asked, or empty.
    reason: string = ''

fn bound_literal(value: int64, kind: string) -> Option[string]:
    if kind == 'bool':
        return value == 0 ? 'false' : 'true'
    let width = width_of(kind) == 0 and kind == 'char' ? int64(32) : width_of(kind)
    # The smallest int64 has no positive number of its own.
    if width == 0 or value < -9223372036854775807:
        return None
    if value < 0:
        return `(bvneg (_ bv{-value} {width}))`
    return `(_ bv{value} {width})`

export async fn refuting_arguments(questions: Questions, program: Program, subject: Subject,
                                   bound: map[string, int64] = {}) -> Result[Refuting, SolverProblem]:
    let result = followed_conditions(program, subject, {})
    let findings: list[list[int64]] = []
    let gap = result.gap
    if gap is Gap:
        return Ok(Refuting { arguments: findings, reason: `the solver cannot read the test: {gap.reason}` })
    let found = result.found
    let names: list[string] = []
    let asked: list[NamedTerm] = []
    let equalities: list[string] = []
    for entry in found.parameters:
        # A fixture is not generated: the solver leaves it free and gives no argument for it.
        let only = subject.generated
        if only is list[string] and not only.contains(entry.name) and bound.get(entry.name) is not int64:
            continue
        if entry.value.form != FORM_VALUE:
            # The generator of a value with cases makes more choices than one.
            return Ok(Refuting { arguments: findings, reason: `the solver cannot choose or bind '{entry.name}'` })
        let value = bound.get(entry.name)
        if value is int64:
            let written = bound_literal(value, entry.value.kind)
            if written is not string:
                return Ok(Refuting { arguments: findings, reason: `the solver cannot bind the value of '{entry.name}'` })
            equalities.append(`(= {entry.value.text} {written})`)
        else:
            asked.append(entry)
            names.append(entry.value.text)
    for obligation in found.obligations:
        if obligation.consistency:
            continue
        let goals = [obligation.path, `(not {obligation.goal})`]
        for equality in equalities:
            goals.append(equality)
        let answer = try await ask_facts(questions, found.script, obligation.facts, goals, names)
        if answer.state != 'sat':
            continue
        let numbers: list[int64] = []
        for entry in asked:
            let value = answer.values.get(entry.value.text)
            if value is int64:
                numbers.append(number_of(value, entry.value.kind))
        if numbers.len() == names.len() and not findings.contains(numbers):
            findings.append(numbers)
    return Ok(Refuting { arguments: findings })
