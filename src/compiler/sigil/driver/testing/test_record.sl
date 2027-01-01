import std.files.io as io

# What the child of an injected test writes about its resource scopes, in the
# file that SIGIL_TEST_RECORD names (runtime/testing/scopes.c).

export record TestFailure:
    secondary: bool
    kind: string
    phase: string
    provider: string
    type_name: string
    message: string

export record CaseRecord:
    failures: list[TestFailure] = []
    # The scopes began, and nothing confirms that they were released.
    incomplete: bool = false

export fn record_path(program: string, index: string) -> string:
    return `{program}.{index}.record`

export fn record_environment(program: string, index: string) -> map[string, string]:
    # A runner that was stopped can leave a record.
    remove_record(record_path(program, index))
    let values: map[string, string] = {}
    values.set('SIGIL_TEST_RECORD', record_path(program, index))
    return values

fn parse_record(text: string) -> CaseRecord:
    let failures: list[TestFailure] = []
    let open = false
    for line in text.lines():
        let fields = line.split('\t')
        let first = fields.get(0)
        if first == 'open':
            open := true
        else if first == 'closed':
            open := false
        else if first == 'failure' and fields.len() == 7:
            failures.append(TestFailure { secondary: fields.get(1) == 'secondary', kind: fields.get(2), phase: fields.get(3),
                                          provider: fields.get(4), type_name: fields.get(5), message: fields.get(6) })
    return CaseRecord { failures: failures, incomplete: open }

# Reads and removes the record of a case that has ended.
export async fn take_record(program: string, index: string) -> CaseRecord:
    let filename = record_path(program, index)
    let text = await io.read_text(filename)
    return match text:
        Ok(written) => taken(filename, written)
        Err(_) => CaseRecord {}

fn taken(filename: string, written: string) -> CaseRecord:
    remove_record(filename)
    return parse_record(written)

fn remove_record(filename: string) -> None:
    unsafe:
        let _ = unlink(filename)

extern 'C' fn unlink(filename: string) -> int32

export fn blocks_retry(observed: CaseRecord) -> bool:
    if observed.incomplete:
        return true
    for failure in observed.failures:
        # A failure of a provider: of its setup or of its release.
        if not failure.secondary and (failure.kind == 'fixture' or failure.phase != 'body'):
            return true
    return false
