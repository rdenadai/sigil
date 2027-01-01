# The HTML report of coverage: an index and one annotated page for each source file (SEP-122).
from coverage_report import Count, FileHits, Summary, branch_count, file_count, percentage

const STYLE = '<style>body{font-family:monospace}table{border-collapse:collapse}td,th{padding:0 1em;text-align:right}td.name{text-align:left}td.code{text-align:left;white-space:pre}tr.hit{background:#dfd}tr.miss{background:#fdd}tr.part{background:#ffd}</style>'

fn escaped(text: string) -> string:
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;').replace('\u{27}', '&#39;')

fn page(title: string, body: list[string]) -> string:
    let head = ['<!DOCTYPE html>', '<meta charset="utf-8">', `<title>{escaped(title)}</title>`, STYLE,
                `<h1>{escaped(title)}</h1>`]
    return `{'\n'.join([...head, ...body])}\n`

fn cells(count: Count) -> string:
    return `<td>{count.covered}/{count.total}</td><td>{percentage(count)}</td>`

fn source_page(file: FileHits, branch: bool) -> string:
    let seen: set[int64] = {}
    for number in file.hit:
        seen.add(number)
    let executable: set[int64] = {}
    for number in file.lines:
        executable.add(number)
    # The outcomes that each line misses.
    let missed: map[int64, list[string]] = {}
    for entry in file.decisions:
        for index in 0..entry.hits.len():
            if not entry.hits.get(index):
                let labels = missed.get(entry.decision.line, [])
                labels.append(entry.decision.labels.get(index))
                missed.set(entry.decision.line, labels)
    let rows = ['<p><a href="index.html">index</a></p>', '<table>']
    for index in 0..file.source.len():
        let number = index + 1
        let state = number not in executable ? '' : number not in seen ? 'miss' : missed.contains(number) ? 'part' : 'hit'
        let note = missed.contains(number) ? `not taken: {', '.join(missed.get(number, []))}` : ''
        let extra = branch ? `<td>{escaped(note)}</td>` : ''
        rows.append(`<tr class="{state}"><td>{number}</td><td class="code">{escaped(file.source.get(index))}</td>{extra}</tr>`)
    rows.append('</table>')
    return page(file.name, rows)

export fn html_pages(summary: Summary, branch: bool) -> list[tuple[string, string]]:
    let pages: list[tuple[string, string]] = []
    let rows = ['<table>', branch ? '<tr><th>File</th><th>Lines</th><th></th><th>Branches</th><th></th></tr>' : '<tr><th>File</th><th>Lines</th><th></th></tr>']
    for index in 0..summary.files.len():
        let file = summary.files.get(index)
        let filename = `file{index}.html`
        let outcomes = branch ? cells(branch_count(file)) : ''
        rows.append(`<tr><td class="name"><a href="{filename}">{escaped(file.name)}</a></td>{cells(file_count(file))}{outcomes}</tr>`)
        pages.append((filename, source_page(file, branch)))
    let total = branch ? cells(summary.branches) : ''
    rows.append(`<tr><th class="name">TOTAL</th>{cells(summary.lines)}{total}</tr>`)
    rows.append('</table>')
    if summary.facts.incomplete != '':
        rows.append(`<p>incomplete: {escaped(summary.facts.incomplete)}</p>`)
    pages.append(('index.html', page('Coverage', rows)))
    return pages
