from lexer_core import source_lines

const CONTEXT: int64 = 3
const TERMINATORS = ['\n', '\r', '\u{b}', '\u{c}', '\u{1c}', '\u{1d}', '\u{1e}', '\u{85}', '\u{2028}', '\u{2029}']

record DiffLine:
    prefix: string
    text: string
    unterminated: bool = false

record Hunk:
    start: int64
    end: int64

fn ends_in_newline(source: string) -> bool:
    for ending in TERMINATORS:
        if source.ends_with(ending):
            return true
    return false

fn flush_changes(lines: list[DiffLine], removed: list[DiffLine], added: list[DiffLine]) -> None:
    for row in removed:
        lines.append(row)
    for row in added:
        lines.append(row)

# Formatting preserves each nonblank line and may discard blank lines. This pairs
# equivalent source and output lines without a general diff search.
fn diff_lines(source: string, formatted: string) -> list[DiffLine]:
    let before = source_lines(source)
    let after = source_lines(formatted)
    let final_unterminated = not ends_in_newline(source)
    let lines: list[DiffLine] = []
    let removed: list[DiffLine] = []
    let added: list[DiffLine] = []
    let old_index: int64 = 0
    let new_index: int64 = 0
    loop old_index < before.len() or new_index < after.len():
        let has_old = old_index < before.len()
        let has_new = new_index < after.len()
        let old = has_old ? before.get(old_index) : ''
        let new = has_new ? after.get(new_index) : ''
        let unterminated = has_old and old_index == before.len() - 1 and final_unterminated
        if has_old and has_new and old == new and not unterminated:
            flush_changes(lines, removed, added)
            removed := []
            added := []
            lines.append(DiffLine { prefix: ' ', text: old })
            old_index += 1
            new_index += 1
        else:
            let old_blank = old.trim() == ''
            let new_blank = new.trim() == ''
            if has_old and (not has_new or old_blank or not new_blank):
                removed.append(DiffLine { prefix: '-', text: old, unterminated: unterminated })
                old_index += 1
            if has_new and (not has_old or new_blank or not old_blank):
                added.append(DiffLine { prefix: '+', text: new })
                new_index += 1
    flush_changes(lines, removed, added)
    return lines

fn hunks(lines: list[DiffLine]) -> list[Hunk]:
    let ranges: list[Hunk] = []
    for index in 0..lines.len():
        if lines.get(index).prefix == ' ':
            continue
        let start = index >= CONTEXT ? index - CONTEXT : 0
        let limit = index + CONTEXT + 1
        let end = limit <= lines.len() ? limit : lines.len()
        if ranges.len() > 0 and start <= ranges.get(ranges.len() - 1).end:
            let previous = ranges.pop() ?? Hunk { start: start, end: end }
            ranges.append(Hunk { start: previous.start, end: end })
        else:
            ranges.append(Hunk { start: start, end: end })
    return ranges

fn hunk_range(offset: int64, count: int64) -> string:
    if count == 0:
        return `{offset},0`
    if count == 1:
        return (offset + 1).to_string()
    return `{offset + 1},{count}`

export fn unified_diff(filename: string, source: string, formatted: string) -> string:
    let lines = diff_lines(source, formatted)
    let ranges = hunks(lines)
    if ranges.len() == 0:
        return ''
    let output = [`--- {filename}\n`, `+++ {filename}\n`]
    let already_read: int64 = 0
    let already_written: int64 = 0
    let processed: int64 = 0
    for hunk in ranges:
        # The gap between two hunks consists entirely of context lines.
        let gap = hunk.start - processed
        already_read += gap
        already_written += gap
        let read: int64 = 0
        let written: int64 = 0
        for index in hunk.start..hunk.end:
            let prefix = lines.get(index).prefix
            if prefix != '+':
                read += 1
            if prefix != '-':
                written += 1
        let left = hunk_range(already_read, read)
        let right = hunk_range(already_written, written)
        output.append(`@@ -{left} +{right} @@\n`)
        for index in hunk.start..hunk.end:
            let row = lines.get(index)
            output.append(''.join([row.prefix, row.text, '\n']))
            if row.unterminated:
                output.append('\\ No newline at end of file\n')
        already_read += read
        already_written += written
        processed := hunk.end
    return ''.join(output)
