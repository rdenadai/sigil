module std.language.test_tables

# What the compiler calls for `@parametrize` and `@case` (SEP-122). A program does not import it.
# Every process of a test evaluates its sources again. The runner names the row and the explicit
# case in the environment, with the fingerprints that discovery found, so a source that changes
# between two processes fails the test instead of running another value.

import std.files.fs as fs
import std.system.env as env

const MAX_ITEMS: int64 = 10000
const MAX_ENCODED: int64 = 67108864
# The references to a new cursor inside `sigil_rows_cursor`: the local of the test, the argument,
# the parameter and the argument of `owners_of`. A cursor that something else holds has more.
const OWN_REFERENCES: int64 = 4

export record TableRow[T]:
    label: string
    value: T
    # The typed encoding of the value and its text, from before the row froze it.
    encoded: string
    text: string

fn row[T](label: string, value: T) -> TableRow[T]:
    let encoded = encoded_of(value)
    if encoded == '':
        fail(`the item '{label}' holds one list, set, map or array twice, a cycle, or a value that cannot be encoded`)
    return TableRow { label: label, value: value, encoded: encoded, text: shown_of(value) }

export fn sigil_rows_list[T](source: list[T]) -> list[TableRow[T]]:
    let rows: list[TableRow[T]] = []
    for item in source:
        rows.append(row(string(rows.len()), item))
    return rows

# The rows of an array, which the compiler copies into a list with `to_list`. Reading an array
# gives no error, so the empty list of that arm is never used.
export fn sigil_rows_array[T](source: Result[list[T], PipelineError]) -> list[TableRow[T]]:
    let empty: list[T] = []
    let items = match source:
        Ok(found) => found
        Err(_) => empty
    return sigil_rows_list(items)

fn pulled[T](source: Iterator[T], read: int64) -> Result[Option[T], string]:
    return match next(source):
        Ok(found) => Ok(found)
        Err(problem) => Err(`a source failed after {read} items: {problem.message}`)

# The items of a cursor up to its end or to the first one over a limit. A list can only hold what
# was read, so the limits are checked while reading, and an endless cursor stops at one of them.
fn drawn[T](source: Iterator[T]) -> Result[list[TableRow[T]], string]:
    let rows: list[TableRow[T]] = []
    let size: int64 = 0
    loop true:
        let found = try pulled(source, rows.len())
        if found is None:
            break
        if rows.len() == MAX_ITEMS:
            return Err('a source gives more than 10000 rows or cases')
        let item = row(string(rows.len()), found)
        size += item.encoded.len()
        if size > MAX_ENCODED:
            return Err('a test has more than 64 MiB of encoded inputs')
        rows.append(item)
    return Ok(rows)

# A cursor is read once, so each evaluation needs its own one. A cursor in a module, or one that a
# factory keeps, has another owner.
export fn sigil_rows_cursor[T](source: Iterator[T]) -> list[TableRow[T]]:
    if owners_of(source) > OWN_REFERENCES:
        fail('a source gives a shared cursor: it must make a new one every time')
    let rows: list[TableRow[T]] = []
    match drawn(source):
        Ok(found) => rows := found
        Err(message) => fail(message)
    return rows

# The rows of a map, in the order of the UTF-8 bytes of their keys.
export fn sigil_rows_map[T](source: map[string, T]) -> list[TableRow[T]]:
    let unsorted: list[TableRow[T]] = []
    let positions: map[string, int64] = {}
    let labels: list[string] = []
    for label, value in source:
        positions.set(label, unsorted.len())
        labels.append(label)
        unsorted.append(row(label, value))
    labels.sort()
    let rows: list[TableRow[T]] = []
    for label in labels:
        rows.append(unsorted.get(positions.get(label, 0)))
    return rows

# An async test calls these too, so they write with `print`, which does not block the other Tasks.
fn fail(message: string) -> None:
    print(message)
    assert false

fn number(name: string) -> int64:
    let text = env.get(name) ?? ''
    if text == '':
        return 0
    return int64(text)

# The source of the explicit case that this process runs, or 0.
export fn sigil_table_case_source() -> int64:
    return number('SIGIL_TEST_CASE_SOURCE')

fn fingerprint(text: string) -> string:
    let first: int64 = 0
    let second: int64 = 0
    for letter in text:
        first := (first * 1114121 + int64(int32(letter))) % 2147483647
        second := (second * 1114129 + int64(int32(letter))) % 2147483629
    return `{text.len()}.{first}.{second}`

fn picked[T](rows: list[TableRow[T]], position: string, expected: string) -> T:
    let index = number(position)
    if index >= rows.len():
        fail('a source gave fewer items than at discovery: it must give the same ones every time')
    let chosen = rows.get(index)
    let found = env.get(expected) ?? ''
    if found != '' and found != fingerprint(`{chosen.label}\t{chosen.encoded}`):
        fail(`a source gave another item '{chosen.label}' than at discovery: it must give the same ones every time`)
    return chosen.value

export fn sigil_table_row[T](rows: list[TableRow[T]]) -> T:
    return picked(rows, 'SIGIL_TEST_ROW', 'SIGIL_TEST_ROW_PRINT')

export fn sigil_table_case[T](rows: list[TableRow[T]]) -> T:
    return picked(rows, 'SIGIL_TEST_CASE_ITEM', 'SIGIL_TEST_CASE_PRINT')

fn escaped(text: string) -> string:
    return text.replace('\\', '\\\\').replace('\t', '\\t').replace('\n', '\\n').replace('\r', '\\r')

# One line of discovery for each item: source 0 is the table, and 1 or more a source of cases.
# `names` says which parameters the items bind.
export fn sigil_table_lines[T](rows: list[TableRow[T]], source: int64, names: string) -> list[string]:
    if rows.len() == 0:
        fail('a source of rows or cases is empty')
    if rows.len() > MAX_ITEMS:
        fail('a source gives more than 10000 rows or cases')
    let lines: list[string] = []
    for item in rows:
        let label = item.label
        if label == '' or label.contains('[') or label.contains(']') or label.contains('\n') or label.contains('\r'):
            fail(`'{label}' cannot be a label: it must not be empty or hold brackets or line breaks`)
        let print = fingerprint(`{label}\t{item.encoded}`)
        lines.append(`{source}\t{escaped(label)}\t{print}\t{names} = {escaped(item.text)}\t{escaped(item.encoded)}`)
    return lines

export fn sigil_table_write(sources: list[list[string]]) -> None:
    let lines: list[string] = []
    let cases: int64 = 0
    let size: int64 = 0
    for source in sources:
        for line in source:
            size += line.split('\t').get(4).len()
            if size > MAX_ENCODED:
                fail('a test has more than 64 MiB of encoded inputs')
            if not line.starts_with('0\t'):
                cases += 1
            lines.append(line)
    if cases > MAX_ITEMS:
        fail('a test has more than 10000 explicit cases')
    lines.append('')
    match fs.write_text(env.get('SIGIL_TEST_TABLE') ?? '/dev/stdout', '\n'.join(lines)):
        Ok(_) => None
        Err(problem) => fail(problem.message)
