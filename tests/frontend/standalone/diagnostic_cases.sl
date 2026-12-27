import std.files.io as io
import std.files.path as path
import std.formats.encoding as encoding
import std.formats.json as json
from std.formats.json import FromJson
import std.system.env as env
import std.system.process as process

@derive(FromJson)
record CheckCase:
    source: string
    reference: list[string]

@derive(FromJson)
record Diagnostic:
    code: Option[string]

@derive(FromJson)
record CheckReport:
    diagnostics: list[Diagnostic]

async fn check(compiler: string, source: string, expected: list[string]) -> Result[bool, Error]:
    let checked = try await process.run(compiler, ['check', '--format=json', source])
    let output = encoding.from_utf8_lossy(checked.stdout)
    if checked.status.code != 0 or checked.stderr.len() > 0:
        print(`FAIL {source}: {encoding.from_utf8_lossy(checked.stderr)}`)
        return Ok(false)
    let envelope = try json.parse_as[CheckReport](output)
    let actual: list[string] = []
    for item in envelope.diagnostics:
        actual.append(item.code ?? '<missing code>')
    if actual == expected:
        return Ok(true)
    print(`FAIL {source}: expected {expected}, got {actual}`)
    return Ok(false)

async fn audit(compiler: string, fixture: string, build: string) -> Result[bool, Error]:
    let text = try await io.read_text(fixture)
    let cases = try json.parse_as[list[CheckCase]](text)
    let passed: int64 = 0
    for index in 0..cases.len():
        let item = cases.get(index)
        let source = path.join(build, `case_{index}.sl`)
        try await io.write_text(source, item.source)
        if try await check(compiler, source, item.reference):
            passed += 1
    print(`diagnostics: {passed} passed, {cases.len() - passed} failed`)
    return Ok(passed == cases.len())

async fn main() -> int32:
    let args = env.args()
    if args.len() != 3:
        print('usage: diagnostic_cases COMPILER FIXTURE BUILD_DIR')
        return 2
    return match await audit(args.get(0), args.get(1), args.get(2)):
        Ok(passed) => passed ? 0 : 1
        Err(issue) => report_failure(issue.message)

fn report_failure(message: string) -> int32:
    print(message)
    return 1
