import std.formats.encoding as encoding

extern 'C' fn dprintf(descriptor: int32, format: string, ...) -> int32

export fn write_report(descriptor: int32, text: string) -> None:
    if text != '':
        let parts = text.split('\0')
        unsafe:
            for index in 0..parts.len():
                if index != 0:
                    let _ = dprintf(descriptor, '%c', 0)
                let _ = dprintf(descriptor, '%s', parts.get(index))


export record Diagnostic:
    stage: string
    message: string
    code: string = ''
    line: int64 = 0
    column: int64 = 0
    end_column: int64 = 0
    note: string = ''
    help: string = ''
    filename: string = ''
    severity: string = 'error'
    rule: string = ''

export record SourceFailure:
    message: string
    filename: string
    lines: list[string]
    entries: list[Diagnostic]
    project_root: string = ''

export fn location_message(issue: Diagnostic, filename: string) -> string:
    let code = issue.code == '' ? '' : ` {issue.code}`
    return `{filename}:{issue.line}:{issue.column}{code}: {issue.message}`

export fn json_string(value: string) -> string:
    let parts = ['"']
    for scalar in value:
        let point = int64(scalar)
        if point == 34:
            parts.append('\\"')
        else if point == 92:
            parts.append('\\\\')
        else if point < 32:
            parts.append(''.join(['\\u00', encoding.hex([byte(point)])]))
        else:
            parts.append(`{scalar}`)
    parts.append('"')
    return ''.join(parts)

fn json_optional(value: string) -> string:
    return value == '' ? 'null' : json_string(value)

fn json_position(value: int64) -> string:
    return value <= 0 ? 'null' : value.to_string()

# The names and JSON values of one diagnostic, in the order of the reference.
fn diagnostic_fields(diagnostic_file: string, issue: Diagnostic) -> list[tuple[string, string]]:
    let fields = [
        ('stage', json_string(issue.stage)),
        ('severity', json_string(issue.severity)),
        ('code', json_optional(issue.code)),
        ('message', json_string(issue.message)),
        ('file', json_string(issue.filename == '' ? diagnostic_file : issue.filename)),
        ('line', json_position(issue.line)),
        ('column', json_position(issue.column)),
        ('endLine', json_position(issue.end_column > 0 ? issue.line : 0)),
        ('endColumn', json_position(issue.end_column)),
        ('note', json_optional(issue.note)),
        ('help', json_optional(issue.help)),
    ]
    if issue.rule != '':
        fields.append(('rule', json_string(issue.rule)))
    return fields

export fn diagnostic_rows(diagnostic_file: string, entries: list[Diagnostic]) -> string:
    let rows: list[string] = []
    for issue in entries:
        let fields: list[string] = []
        for field in diagnostic_fields(diagnostic_file, issue):
            let (name, value) = field
            fields.append(`"{name}":{value}`)
        rows.append(''.join(['{', ','.join(fields), '}']))
    return ','.join(rows)

# The envelope of one file, indented as the reference writes it.
export fn diagnostic_json(filename: string, diagnostic_file: string, entries: list[Diagnostic]) -> string:
    let file = filename == '' ? 'null' : json_string(filename)
    let rows: list[string] = []
    for issue in entries:
        let fields: list[string] = []
        for field in diagnostic_fields(diagnostic_file, issue):
            let (name, value) = field
            fields.append(`      "{name}": {value}`)
        rows.append(''.join(['    {\n', ',\n'.join(fields), '\n    }']))
    let listed = rows.len() == 0 ? '[]' : ''.join(['[\n', ',\n'.join(rows), '\n  ]'])
    return ''.join(['{\n  "schema": "sigilc.diagnostics/1",\n  "file": ', file, ',\n  "diagnostics": ', listed, '\n}'])

export fn diagnostic_text(filename: string, failure: SourceFailure) -> string:
    let rows: list[string] = []
    for issue in failure.entries:
        let coded = issue.code != ''
        rows.append(coded ? `{issue.severity}[{issue.code}]: {issue.message}` : `Error: {issue.message}`)
        let diagnostic_file = issue.filename == '' ? failure.filename : issue.filename
        let location = diagnostic_file
        if issue.line > 0:
            location := `{location}:{issue.line}`
            if issue.column > 0:
                location := `{location}:{issue.column}`
        if issue.line > 0 or diagnostic_file != filename:
            rows.append(`  --> {location}`)
        if coded and diagnostic_file == failure.filename and issue.column > 0 and 1 <= issue.line and issue.line <= failure.lines.len():
            let source = failure.lines.get(issue.line - 1)
            let count = failure.lines.len().to_string().len()
            let gutter = count > 2 ? count : 2
            let number = issue.line.to_string()
            let indent = ' '.repeat(gutter)
            let separator = `{indent} |`
            let end = issue.end_column < source.len() + 1 ? issue.end_column : source.len() + 1
            let width = end > issue.column ? end - issue.column : 1
            rows.append(separator)
            rows.append(`{' '.repeat(gutter - number.len())}{number} | {source}`)
            rows.append(`{separator} {' '.repeat(issue.column - 1)}{'^'.repeat(width)}`)
        if issue.note != '':
            rows.append(`   = note: {issue.note}`)
        if issue.help != '':
            rows.append(`   = help: {issue.help}`)
    rows.append('')
    return '\n'.join(rows)

export fn report_failure(issue: Error) -> int32:
    if issue is SourceFailure and issue.entries.len() != 0:
        write_report(2, diagnostic_text(issue.filename, issue))
    else:
        write_report(2, `Error: {issue.message}\n`)
    return 1
