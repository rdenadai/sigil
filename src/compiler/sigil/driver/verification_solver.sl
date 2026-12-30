import std.formats.encoding as encoding
import std.formats.regex as regex
import std.system.process as process
import std.chrono.time as time
from analyzer_scalars import integer_literal

export const BUILD_RESOURCES: int64 = 10000000
export const CHECK_RESOURCES: int64 = 1000000
const TIMEOUT: int64 = 120

export record VerificationSolver:
    name: string
    version: string

export record SolverProblem:
    message: string
    help: string = ''

export record SolverAnswer:
    state: string
    values: map[string, int64] = {}
    timed_out: bool = false

export async fn find_verification_solver(name: string = 'z3') -> Result[VerificationSolver, SolverProblem]:
    if name not in ['z3', 'cvc5']:
        return Err(SolverProblem { message: `unknown verification solver '{name}'` })
    let finished = await time.timeout(process.run(name, ['--version']), time.seconds(float64(TIMEOUT)))
    let answer = match finished:
        Ok(Ok(result)) => encoding.from_utf8_lossy(result.stdout)
        Ok(Err(issue)) => ''
        Err(_) => ''
    let version = regex.compile(r'(z3|cvc5) version ([0-9]+(\.[0-9]+)*)').find(answer.lower())
    if version is regex.Match and version.get(1) == name:
        return Ok(VerificationSolver { name: name, version: version.get(2) ?? '' })
    return match finished:
        Ok(Err(issue)) => Err(solver_launch_problem(name, issue))
        _ => Err(SolverProblem { message: `the solver '{name}' does not say its version` })

fn solver_launch_problem(name: string, issue: process.ProcessError) -> SolverProblem:
    if issue.reason == process.ProcessReason.NotFound:
        let tick = '`'
        return SolverProblem {
            message: `verification needs the solver {tick}{name}{tick}, which is not on PATH`,
            help: `Install {name}; without {tick}--verify{tick} and strict code, Sigil does not need it`,
        }
    return SolverProblem { message: `cannot run the solver '{name}': {issue.message}` }

export fn verification_question(lines: list[string], names: list[string], whole: bool = false) -> string:
    let logic = whole ? 'QF_NIA' : 'QF_BV'
    if whole and lines.contains('(declare-fun item (Int Int) Int)'):
        logic := 'QF_UFNIA'
    else if whole:
        # Induction introduces fresh integers with machine-width bounds.
        # A nonlinear search can exhaust the budget enumerating these even
        # when the entire query is linear. Keep general arithmetic for
        # products and quotients, including those inside a path condition.
        let induction = false
        let is_linear = true
        for line in lines:
            if line.starts_with('(declare-const loop_'):
                induction := true
            if line.contains('(* ') or line.contains('(div ') or line.contains('(mod '):
                is_linear := false
                break
        if induction and is_linear:
            logic := 'QF_LIA'
    let query = [`(set-logic {logic})`, ...lines, '(check-sat)']
    if names.len() != 0:
        query.append(`(get-value ({' '.join(names)}))`)
    query.append('')
    return '\n'.join(query)

fn bit_model_value(value: string) -> int64:
    let alphabet = '0123456789abcdef'
    let shift: int64 = value.starts_with('#b') ? 1 : 4
    let number: int64 = 0
    for digit in value.slice(2, value.len()):
        let place = alphabet.find(string(digit)) ?? 0
        number := (number << shift) | place
    return number

export fn verification_model(text: string) -> map[string, int64]:
    let positions = regex.compile(r'\(([A-Za-z0-9_]+) (#x[0-9a-f]+|#b[01]+|true|false|[0-9]+|\(- [0-9]+\))\)')
    let values: map[string, int64] = {}
    for part in positions.find_all(text):
        let name = part.get(1) ?? ''
        let value = part.get(2) ?? ''
        if value.starts_with('#'):
            values.set(name, bit_model_value(value))
        else if value in ['true', 'false']:
            values.set(name, value == 'true' ? 1 : 0)
        else:
            let negative = value.starts_with('(- ')
            let digits = negative ? value.slice(3, value.len() - 1) : value
            let parsed = integer_literal(digits)
            if parsed is int64:
                values.set(name, negative ? -parsed : parsed)
            else if negative and digits == '9223372036854775808':
                values.set(name, -9223372036854775808)
    return values

export async fn ask_verification_solver(solver: VerificationSolver, question: string, resources: int64) -> Result[SolverAnswer, SolverProblem]:
    let arguments = solver.name == 'z3' ? ['-in'] : ['--lang=smt2', '-']
    let options = `(set-option :produce-models true)\n(set-option :rlimit {resources})\n`
    let request = process.run(solver.name, arguments, input=encoding.utf8(''.join([options, question])))
    let finished = await time.timeout(request, time.seconds(float64(TIMEOUT)))
    return match finished:
        Ok(Ok(value)) => read_answer(solver, value)
        Ok(Err(issue)) => Err(solver_launch_problem(solver.name, issue))
        Err(_) => Ok(SolverAnswer { state: 'unknown', timed_out: true })

fn read_answer(solver: VerificationSolver, result: process.ProcessResult) -> Result[SolverAnswer, SolverProblem]:
    let output = encoding.from_utf8_lossy(result.stdout)
    let lines = output.split('\n')
    let state = lines.get(0).trim()
    if state not in ['unsat', 'sat', 'unknown']:
        let said = output.trim() == '' ? encoding.from_utf8_lossy(result.stderr).trim() : output.trim()
        let detail = said == '' ? 'no output' : said.split('\n').get(0)
        return Err(SolverProblem { message: `the solver '{solver.name}' did not answer: {detail}` })
    return Ok(SolverAnswer { state: state, values: state == 'sat' ? verification_model(output) : {} })
