# Generate the SEP catalog from the restricted frontmatter in docs/proposals.
import std.files.fs as fs
import std.system.env as env
import std.chrono.date as date

const BEGIN: string = '<!-- BEGIN SEP INDEX -->'
const END: string = '<!-- END SEP INDEX -->'
const STATES: list[string] = ['proposed', 'accepted', 'in-progress', 'partial', 'implemented', 'reserved', 'deferred', 'rejected', 'superseded']
const TOPICS: list[string] = [
    'fundamentals', 'type-system', 'memory', 'errors', 'concurrency', 'verification',
    'toolchain', 'numerical-computing', 'networking', 'security', 'filesystem', 'media',
    'text', 'testing', 'collections', 'serialization', 'system', 'metaprogramming', 'databases'
]
const FIELDS: list[string] = [
    'sep', 'status', 'proposed', 'approved', 'implemented', 'superseded-by',
    'categories', 'depends-on', 'related'
]

record Problem:
    message: string

record Proposal:
    id: string
    file: string
    title: string
    status: string
    proposed: string
    approved: string
    implemented: string
    replacement: string
    categories: list[string]
    dependencies: list[string]
    related: list[string]

fn problem(file: string, detail: string) -> Problem:
    return Problem { message: `{file}: {detail}` }

fn identifier(value: string) -> bool:
    if value.len() != 3 or value == '000':
        return false
    for ch in value:
        if ch < c'0' or ch > c'9':
            return false
    return true

fn valid_slug(file: string) -> bool:
    let slug = file.slice(4, -3)
    if slug == '' or slug.starts_with('-') or slug.ends_with('-') or slug.contains('--'):
        return false
    for ch in slug:
        if ch != c'-' and not ch.is_digit() and (ch < c'a' or ch > c'z'):
            return false
    return true

fn read_list(file: string, fields: map[string, string], key: string) -> Result[list[string], Problem]:
    let value = fields.get(key, '')
    let items: list[string] = []
    if value == '[]' and key != 'categories':
        return Ok(items)
    if not value.starts_with('[') or not value.ends_with(']'):
        return Err(problem(file, `expected an inline list for {key}`))
    for part in value.slice(1, value.len() - 1).split(','):
        let item = part.trim()
        if key == 'categories' ? not TOPICS.contains(item) : not identifier(item):
            return Err(problem(file, `invalid {key} entry '{item}'`))
        if items.contains(item):
            return Err(problem(file, `duplicate {key} entry '{item}'`))
        items.append(item)
    if items.len() == 0:
        return Err(problem(file, `empty {key}`))
    return Ok(items)

fn valid_date(value: string) -> bool:
    if value.len() != 10 or value.starts_with('0000'):
        return false
    return match date.parse(value, 'YYYY-MM-DD'):
        Ok(day) => day.format('YYYY-MM-DD') == value
        Err(_) => false

fn validate_fields(file: string, fields: map[string, string]) -> Result[None, Problem]:
    for key in FIELDS:
        if not fields.contains(key):
            return Err(problem(file, `missing {key}`))
    let id = fields.get('sep', '')
    if not identifier(id) or not file.starts_with(`{id}-`):
        return Err(problem(file, `invalid or mismatched SEP ID '{id}'`))
    if not valid_slug(file):
        return Err(problem(file, 'expected NNN-short-name.md'))
    let status = fields.get('status', '')
    if not STATES.contains(status):
        return Err(problem(file, `unknown status '{status}'`))
    let previous = ''
    for key in ['proposed', 'approved', 'implemented']:
        let value = fields.get(key, '')
        if key == 'proposed' or value != '':
            if not valid_date(value) or value < previous:
                return Err(problem(file, `invalid or out-of-order {key} date '{value}'`))
            previous := value
    let approved = fields.get('approved', '') != ''
    let implemented = fields.get('implemented', '') != ''
    if ['accepted', 'in-progress', 'partial', 'implemented'].contains(status) and not approved:
        return Err(problem(file, `{status} requires approved date`))
    if ['reserved', 'proposed'].contains(status) and approved:
        return Err(problem(file, `{status} cannot have approved date`))
    if implemented and (not approved or not ['implemented', 'superseded'].contains(status)):
        return Err(problem(file, 'unexpected implemented date'))
    if status == 'implemented' and not implemented:
        return Err(problem(file, 'missing implemented date'))
    let replacement = fields.get('superseded-by', '')
    if status == 'superseded' ? not identifier(replacement) : replacement != '':
        return Err(problem(file, 'invalid superseded-by'))
    return Ok(None)

fn parse(file: string, lines: list[string]) -> Result[Proposal, Problem]:
    if lines.len() == 0 or lines.get(0) != '---':
        return Err(problem(file, 'missing frontmatter'))
    let fields: map[string, string] = {}
    let at: int64 = 1
    loop at < lines.len() and lines.get(at) != '---':
        let (key, value) = lines.get(at).split_once(':') ?? ('', '')
        if not FIELDS.contains(key):
            return Err(problem(file, `unexpected frontmatter line {at + 1}`))
        if fields.contains(key):
            return Err(problem(file, `duplicate key {key}`))
        fields.set(key, value.trim())
        at += 1
    if at >= lines.len():
        return Err(problem(file, 'missing closing frontmatter delimiter'))
    try validate_fields(file, fields)
    at += 1
    loop at < lines.len() and lines.get(at).trim() == '':
        at += 1
    if at >= lines.len() or not lines.get(at).starts_with('# '):
        return Err(problem(file, 'expected a title after frontmatter'))
    let title = lines.get(at).slice(2, lines.get(at).len()).trim()
    if title == '' or title.contains('|'):
        return Err(problem(file, 'invalid table title'))
    let status = fields.get('status', '')
    at += 1
    loop at < lines.len() and lines.get(at).trim() == '':
        at += 1
    let prefix = `> **Status:** {status}`
    if at >= lines.len() or not lines.get(at).starts_with(prefix):
        return Err(problem(file, `expected {prefix}`))
    let suffix = lines.get(at).slice(prefix.len(), prefix.len() + 1)
    if not ['', ' ', '.', ',', ':', ';'].contains(suffix):
        return Err(problem(file, `expected {prefix}`))
    return Ok(Proposal {
        id: fields.get('sep', ''), file: file, title: title, status: status,
        proposed: fields.get('proposed', ''), approved: fields.get('approved', ''),
        implemented: fields.get('implemented', ''), replacement: fields.get('superseded-by', ''),
        categories: try read_list(file, fields, 'categories'),
        dependencies: try read_list(file, fields, 'depends-on'),
        related: try read_list(file, fields, 'related')
    })

fn visit(id: string, edges: map[string, list[string]], marks: map[string, int32]) -> Result[None, Problem]:
    if marks.get(id, 0) == 1:
        return Err(problem(`SEP-{id}`, 'dependency cycle'))
    if marks.get(id, 0) == 2:
        return Ok(None)
    marks.set(id, 1)
    for target in edges.get(id, []):
        try visit(target, edges, marks)
    marks.set(id, 2)
    return Ok(None)

fn link(id: string, files: map[string, string]) -> string:
    if id == '':
        return ''
    let file = files.get(id, '')
    return `[{id}]({file})`

fn linked(ids: list[string], files: map[string, string]) -> string:
    let links: list[string] = []
    for id in ids:
        links.append(link(id, files))
    return ', '.join(links)

fn catalog(proposals: list[Proposal]) -> Result[string, Problem]:
    let files: map[string, string] = {}
    let counts: map[string, int64] = {}
    let edges: map[string, list[string]] = {}
    for p in proposals:
        if files.contains(p.id):
            return Err(problem(p.file, `duplicate SEP ID {p.id}`))
        files.set(p.id, p.file)
        counts.set(p.status, counts.get(p.status, 0) + 1)
        edges.set(p.id, p.dependencies)

    let marks: map[string, int32] = {}
    for p in proposals:
        for refs in [p.dependencies, p.related, [p.replacement]]:
            for target in refs:
                if target == p.id:
                    return Err(problem(p.file, 'self reference'))
                if target != '' and not files.contains(target):
                    return Err(problem(p.file, `unknown SEP-{target}`))
        try visit(p.id, edges, marks)

    let out = ['## Summary', '', '| Status | Count |', '| --- | ---: |']
    for status in STATES:
        out.append(`| {status} | {counts.get(status, 0)} |`)
    out.append(`| **Total** | **{proposals.len()}** |`)
    out.append('')
    out.append('## Categories')
    out.append('')
    out.append('| Category | Proposals |')
    out.append('| --- | --- |')
    for topic in TOPICS:
        let ids: list[string] = []
        for p in proposals:
            if p.categories.contains(topic):
                ids.append(p.id)
        if ids.len() > 0:
            out.append(`| {topic} | {linked(ids, files)} |`)

    out.append('')
    out.append('## SEP Index')
    out.append('')
    out.append('| SEP | Title | Status | Proposed | Approved | Implemented | Superseded by |')
    out.append('| --- | --- | --- | --- | --- | --- | --- |')
    for p in proposals:
        out.append(`| {link(p.id, files)} | {p.title} | {p.status} | {p.proposed} | {p.approved} | {p.implemented} | {p.replacement} |`)

    out.append('')
    out.append('## Dependencies and related proposals')
    out.append('')
    out.append('| SEP | Depends on | Related |')
    out.append('| --- | --- | --- |')
    for p in proposals:
        if p.dependencies.len() > 0 or p.related.len() > 0:
            out.append(`| SEP-{p.id} | {linked(p.dependencies, files)} | {linked(p.related, files)} |`)
    return Ok('\n'.join(out))

fn main() -> Result[None, Error]:
    let check = false
    let folder = ''
    for arg in env.args():
        if arg == '--check' and not check:
            check := true
        else if folder == '' and not arg.starts_with('-'):
            folder := arg
        else:
            return Err(problem('usage', 'sep_index [--check] [directory]'))
    if folder == '':
        folder := 'docs/proposals'

    # list_dir returns sorted names. The fixed-width ID prefix orders all rows.
    let proposals: list[Proposal] = []
    for file in try fs.list_dir(folder):
        if file.ends_with('.md') and file != 'README.md' and file != 'TEMPLATE.md':
            let lines = try fs.read_lines(`{folder}/{file}`)
            proposals.append(try parse(file, lines))
    if proposals.len() == 0:
        return Err(problem(folder, 'no proposals found'))
    let body = try catalog(proposals)
    let path = `{folder}/README.md`
    let original = try fs.read_text(path)
    let sections = original.split(BEGIN)
    let tail = sections.get(sections.len() - 1).split(END)
    if sections.len() != 2 or tail.len() != 2 or sections.get(0).contains(END):
        return Err(problem(path, 'expected one pair of SEP index markers'))
    let updated = `{sections.get(0)}{BEGIN}\n\n{body}\n\n{END}{tail.get(1)}`
    if updated != original:
        if check:
            return Err(problem(path, 'stale SEP index, run sep_index without --check'))
        try fs.write_text(path, updated, atomic=true)
    return Ok(None)
