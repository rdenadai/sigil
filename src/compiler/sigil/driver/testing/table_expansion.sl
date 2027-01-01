# Discovery of `@parametrize` and `@case` (SEP-122). The hidden discovery test of a declaration
# evaluates its sources in a process of its own, before any row runs. Each row becomes a case
# of the schedule, with the explicit cases that it runs first.
import std.chrono.time as time
import std.files.io as io
import std.files.path as path
import std.formats.encoding as encoding
import std.system.process as process
from property_cache import FileLock, is_decimal
from test_properties import property_failure_file
from test_report import TestOutcome
from test_case import ScheduledCase, Trial

extern 'C' fn unlink(filename: string) -> int32

const TIMEOUT: int32 = 60

# A declaration with sources, as its compiled program knows it.
export record TableDeclaration:
    name: string
    index: int64
    discovery: int64
    # The test of the explicit cases, when there are any.
    explicit: Option[int64] = None
    parameterized: bool
    # The parameters that are generated: not those of the rows, not fixtures.
    generated: list[string]
    # Whether `from` or `@given` gives the values of a parameter.
    generated_by_code: bool = false

export class TableFile:
    pub program: string
    pub filename: string
    pub written: string
    pub source: string
    pub folder: string
    pub lock: FileLock

    fn new(program: string, filename: string, written: string, source: string, folder: string, lock: FileLock):
        self.program = program
        self.filename = filename
        self.written = written
        self.source = source
        self.folder = folder
        self.lock = lock

record Item:
    source: int64
    position: int64
    label: string
    print: string
    value: string
    # The typed encoding, for a solver.
    encoded: string

fn unescaped(text: string) -> string:
    let parts: list[string] = []
    let escape = false
    for letter in text:
        if escape:
            let plain = match letter:
                c't' => '\t'
                c'n' => '\n'
                c'r' => '\r'
                _ => string(letter)
            parts.append(plain)
            escape := false
        else if letter == c'\\':
            escape := true
        else:
            parts.append(string(letter))
    return ''.join(parts)

fn read_items(text: string) -> list[Item]:
    let items: list[Item] = []
    let positions: map[int64, int64] = {}
    for line in text.split('\n'):
        let fields = line.split('\t')
        if fields.len() != 5:
            continue
        let source = int64(fields.get(0))
        let position = positions.get(source, 0)
        positions.set(source, position + 1)
        items.append(Item { source: source, position: position, label: unescaped(fields.get(1)), print: fields.get(2),
                            value: unescaped(fields.get(3)),
                            encoded: unescaped(fields.get(4)) })
    return items

# The number of a scalar in the typed encoding, as a solver takes it.
fn scalar_value(encoded: string) -> Option[int64]:
    for tag in ['i64:', 'i32:', 'i8:', 'y', 'c', 'b']:
        if encoded.starts_with(tag):
            let digits = encoded.slice(tag.len(), encoded.len())
            let number = digits.starts_with('-') ? digits.slice(1, digits.len()) : digits
            if is_decimal(number, '9223372036854775807'):
                return int64(digits)
    return None

# What the row fixes: each parameter that has a scalar value, and the first that has none.
fn bind_row(scheduled: ScheduledCase, item: Item):
    let names = item.value.split(' = ').get(0).split(', ')
    let body = item.encoded.slice(3, item.encoded.len())
    let parts: list[string] = []
    if names.len() == 1:
        parts.append(body.slice(0, body.len() - 1))
    else:
        # A tuple of scalars is `T{count}[a;b;]`; a part with more inside has a bracket.
        let open = body.find('[') ?? 0
        let inside = body.slice(open + 1, body.len() - 1)
        if not inside.contains('['):
            parts := inside.split(';')
    for position in 0..names.len():
        let number: Option[int64] = position < parts.len() ? scalar_value(parts.get(position)) : None
        if number is int64:
            scheduled.bound.set(names.get(position), number)
        else if scheduled.unbound == '':
            scheduled.unbound := `the solver cannot bind the value of '{names.get(position)}'`

# The stream of a row comes from the seed of the run and from its name, whatever else runs.
export fn row_seed(seed: string, name: string) -> string:
    let first: int64 = 0
    let second: int64 = 0
    for letter in encoding.utf8(`{seed}\t{name}`):
        first := (first * 257 + int64(letter)) % 2147483647
        second := (second * 263 + int64(letter)) % 2147483629
    return string(first * 2147483648 + second)

fn trials(items: list[Item]) -> list[Trial]:
    let found: list[Trial] = []
    for item in items:
        if item.source == 0:
            continue
        let environment: map[string, string] = {}
        environment.set('SIGIL_TEST_CASE_SOURCE', string(item.source))
        environment.set('SIGIL_TEST_CASE_ITEM', string(item.position))
        environment.set('SIGIL_TEST_CASE_PRINT', item.print)
        let place = `source {item.source}, item {item.label}`
        found.append(Trial { environment: environment, place: place, inputs: item.value })
    return found

fn failed_discovery(file: TableFile, name: string, message: string, stderr: string) -> ScheduledCase:
    let scheduled = ScheduledCase(file.program, file.filename, file.written, name, 0, false,
                                  property_failure_file(file.folder, file.source, name, file.lock), [])
    scheduled.failed := TestOutcome { filename: file.filename, name: name, message: message, stderr: stderr }
    return scheduled

# The cases of the rows of one declaration, without those that the filter leaves out.
fn rows(file: TableFile, table: TableDeclaration, items: list[Item], filter: string,
        taken: set[string]) -> list[ScheduledCase]:
    let selected: list[Item] = []
    for item in items:
        if item.source == 0:
            selected.append(item)
    let explicit = trials(items)
    let labelled = selected.len() != 0
    if not labelled:
        selected.append(Item { source: 0, position: 0, label: '', print: '', value: '', encoded: '' })
    let cases: list[ScheduledCase] = []
    for item in selected:
        let name = labelled ? `{table.name}[{item.label}]` : table.name
        if not name.contains(filter):
            continue
        if labelled and taken.contains(name):
            cases.append(failed_discovery(file, name, `discovery failed: two tests are named '{name}'`, ''))
            continue
        let saved = labelled ? `{name}#{item.print}` : name
        let scheduled = ScheduledCase(file.program, file.filename, file.written, name, table.index, table.parameterized,
                                      property_failure_file(file.folder, file.source, saved, file.lock), [])
        scheduled.trials := explicit
        scheduled.explicit := table.explicit ?? 0
        if labelled:
            scheduled.environment.set('SIGIL_TEST_ROW', string(item.position))
            scheduled.environment.set('SIGIL_TEST_ROW_PRINT', item.print)
            scheduled.environment.set('SIGIL_TEST_SLOT', `{table.index}.{item.position}`)
            scheduled.inputs := item.value
            scheduled.stream := true
            bind_row(scheduled, item)
        cases.append(scheduled)
    return cases

export async fn expand_table(file: TableFile, table: TableDeclaration, filter: string,
                             taken: set[string]) -> list[ScheduledCase]:
    let written = path.join(path.parent(file.program), `table.{table.discovery}`)
    let environment: map[string, string] = {}
    environment.set('SIGIL_TEST_TABLE', written)
    let task = process.run(file.program, [table.discovery.to_string()], env=environment)
    let ended = await time.timeout(task, time.seconds(float64(TIMEOUT)))
    let finished: Option[process.ProcessResult] = None
    match ended:
        Ok(inner) => match inner:
            Ok(result) => finished := result
            Err(_) => None
        Err(_) => None
    if finished is not process.ProcessResult:
        return [failed_discovery(file, table.name, `discovery failed: the sources did not end in {TIMEOUT}s`, '')]
    # Why a source was refused is on stdout, and why it stopped is on stderr.
    let stderr = `{encoding.from_utf8_lossy(finished.stdout)}{encoding.from_utf8_lossy(finished.stderr)}`
    let text = await io.read_text(written)
    unsafe:
        let _ = unlink(written)
    return match text:
        Ok(content) => rows(file, table, read_items(content), filter, taken)
        Err(_) => [failed_discovery(file, table.name, 'discovery failed', stderr)]
