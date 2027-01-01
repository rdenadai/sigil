# The totals of a run with coverage, and its console, JSON and LCOV reports (SEP-122).
import std.files.path as path
from compiler_diagnostics import json_block, json_string
from coverage_files import LCOV_MARK
from coverage_options import CoverageOptions
from coverage_values import Percent, reaches
from coverage_sites import CoveragePlan, Decision, FileSites

export record DecisionHits:
    decision: Decision
    hits: list[bool]

# The counts of one file. `lines` and `hit` are line numbers in order.
export record FileHits:
    name: string
    source: list[string]
    lines: list[int64]
    hit: list[int64]
    decisions: list[DecisionHits]

export record Count:
    covered: int64 = 0
    total: int64 = 0

export record RunFacts:
    filter: string
    seed: string
    # Why the report is incomplete; empty for a complete one.
    incomplete: string
    cases: int64

export record Summary:
    files: list[FileHits]
    lines: Count
    branches: Count
    facts: RunFacts

fn shown_name(filename: string, root: string) -> string:
    let relative = path.relative(filename, root)
    return relative is string and relative != '..' and not relative.starts_with('../') ? relative : filename

export fn file_count(file: FileHits) -> Count:
    return Count { covered: file.hit.len(), total: file.lines.len() }

export fn branch_count(file: FileHits) -> Count:
    let covered: int64 = 0
    let total: int64 = 0
    for entry in file.decisions:
        for hit in entry.hits:
            total += 1
            covered += hit ? 1 : 0
    return Count { covered: covered, total: total }

# `hits` is None when the bitmap was lost: every count is then zero.
fn file_hits(sites: FileSites, hits: Option[list[byte]], root: string) -> FileHits:
    let numbers = sites.lines.keys()
    numbers.sort()
    let hit: list[int64] = []
    for number in numbers:
        if hits is list[byte]:
            if hits.get(sites.lines.get(number, 0)) != byte(0):
                hit.append(number)
    let decisions: list[DecisionHits] = []
    for decision in sites.decisions.values():
        let outcomes: list[bool] = []
        for index in 0..decision.labels.len():
            let seen = false
            if hits is list[byte]:
                seen := hits.get(decision.slot + index) != byte(0)
            outcomes.append(seen)
        decisions.append(DecisionHits { decision: decision, hits: outcomes })
    return FileHits { name: shown_name(sites.filename, root), source: sites.source, lines: numbers, hit: hit,
                      decisions: decisions }

export fn summarize(plan: CoveragePlan, hits: Option[list[byte]], options: CoverageOptions, facts: RunFacts) -> Summary:
    let names: map[string, string] = {}
    for filename in plan.files.keys():
        names.set(shown_name(filename, options.root), filename)
    let ordered = names.keys()
    ordered.sort()
    let files: list[FileHits] = []
    let lines = Count {}
    let branches = Count {}
    for name in ordered:
        let sites = plan.files.get(names.get(name, ''))
        if sites is FileSites:
            let file = file_hits(sites, hits, options.root)
            files.append(file)
            let own = file_count(file)
            let outcomes = branch_count(file)
            lines := Count { covered: lines.covered + own.covered, total: lines.total + own.total }
            branches := Count { covered: branches.covered + outcomes.covered, total: branches.total + outcomes.total }
    return Summary { files: files, lines: lines, branches: branches, facts: facts }

# Two decimals, and 100.00 only when nothing is missed.
export fn percentage(count: Count) -> string:
    if count.total == 0:
        return 'N/A'
    let hundredths = (count.covered * 100000 // count.total + 5) // 10
    if count.covered < count.total:
        hundredths := min(hundredths, int64(9999))
    let fraction = string(hundredths % 100).pad_start(2, c'0')
    return `{hundredths // 100}.{fraction}%`

# The failures of the requested minimums, as messages.
export fn missed_minimums(summary: Summary, options: CoverageOptions) -> list[string]:
    let missed: list[string] = []
    let requested: list[tuple[string, Option[Percent], Count]] = [
        ('line', options.fail_under, summary.lines), ('branch', options.branch_fail_under, summary.branches)]
    for (metric, minimum, count) in requested:
        if minimum is not Percent:
            continue
        if summary.facts.incomplete != '':
            missed.append(`{metric} coverage cannot pass the minimum of {minimum.text}%: the report is incomplete`)
        else if summary.facts.cases == 0:
            missed.append(`{metric} coverage cannot pass the minimum of {minimum.text}%: no test was selected`)
        else if not reaches(minimum, count.covered, count.total):
            missed.append(`{metric} coverage {percentage(count)} is below the minimum of {minimum.text}%`)
    return missed

# The lines that were missed, as ranges of executable lines, then the outcomes.
fn missing(file: FileHits) -> string:
    let parts: list[string] = []
    let seen: set[int64] = {}
    for number in file.hit:
        seen.add(number)
    let first: int64 = 0
    let last: int64 = 0
    for number in file.lines:
        if number in seen:
            if first != 0:
                parts.append(first == last ? `{first}` : `{first}-{last}`)
                first := 0
        else:
            if first == 0:
                first := number
            last := number
    if first != 0:
        parts.append(first == last ? `{first}` : `{first}-{last}`)
    for entry in file.decisions:
        for index in 0..entry.hits.len():
            if not entry.hits.get(index):
                parts.append(`{entry.decision.line}:{entry.decision.labels.get(index)}`)
    return ', '.join(parts)

fn columns(count: Count) -> string:
    let counted = `{count.covered}/{count.total}`
    return `{counted.pad_start(7, c' ')}  {percentage(count).pad_start(8, c' ')}`

export fn console_report(summary: Summary, branch: bool, with_missing: bool) -> string:
    let width: int64 = 5
    for file in summary.files:
        width := max(width, file.name.len())
    let lines: list[string] = []
    let facts = summary.facts
    let scope: list[string] = []
    if facts.filter != '':
        scope.append(`filter '{facts.filter}'`)
    if facts.seed != '':
        scope.append(`seed {facts.seed}`)
    if scope.len() != 0:
        lines.append(`coverage with {', '.join(scope)}`)
    let header = `{'File'.pad_end(width, c' ')}  {'Lines'.pad_start(7, c' ')}  {'Covered'.pad_start(8, c' ')}`
    if branch:
        header := `{header}  {'Branches'.pad_start(8, c' ')}  {'Covered'.pad_start(8, c' ')}`
    lines.append(with_missing ? `{header}    Missing` : header)
    for file in summary.files:
        let row = `{file.name.pad_end(width, c' ')}  {columns(file_count(file))}`
        if branch:
            row := `{row}  {columns(branch_count(file))}`
        let gaps = with_missing ? missing(file) : ''
        lines.append(gaps == '' ? row : `{row}    {gaps}`)
    let total = `{'TOTAL'.pad_end(width, c' ')}  {columns(summary.lines)}`
    if branch:
        total := `{total}  {columns(summary.branches)}`
    lines.append(total)
    if facts.incomplete != '':
        lines.append(`coverage is incomplete: {facts.incomplete}`)
    return `{'\n'.join(lines)}\n`

fn numbers(values: list[int64]) -> string:
    let written: list[string] = []
    for value in values:
        written.append(value.to_string())
    return `[{', '.join(written)}]`

fn truth(value: bool) -> string:
    return value ? 'true' : 'false'

fn json_file(file: FileHits, branch: bool) -> string:
    let fields = [''.join(['"path": ', json_string(file.name)]), ''.join(['"lines": ', numbers(file.lines)]),
                  ''.join(['"hit": ', numbers(file.hit)])]
    if branch:
        let decisions: list[string] = []
        for entry in file.decisions:
            let decision = entry.decision
            let outcomes: list[string] = []
            for index in 0..entry.hits.len():
                let label = json_string(decision.labels.get(index))
                outcomes.append(''.join(['{"label": ', label, ', "hit": ', truth(entry.hits.get(index)), '}']))
            decisions.append(''.join(['{"line": ', decision.line.to_string(), ', "column": ', decision.column.to_string(),
                                      ', "end_column": ', decision.end_column.to_string(), ', "kind": ',
                                      json_string(decision.kind), ', "outcomes": [', ', '.join(outcomes), ']}']))
        fields.append(''.join(['"decisions": ', json_block(decisions, '      ', '[', ']')]))
    return json_block(fields, '    ')

fn json_count(count: Count) -> string:
    return ''.join(['{"covered": ', count.covered.to_string(), ', "total": ', count.total.to_string(), '}'])

fn json_minimum(minimum: Option[Percent], count: Count, facts: RunFacts) -> string:
    if minimum is not Percent:
        return 'null'
    let passed = facts.incomplete == '' and facts.cases != 0 and reaches(minimum, count.covered, count.total)
    return ''.join(['{"minimum": ', minimum.text, ', "passed": ', truth(passed), '}'])

export fn json_report(summary: Summary, options: CoverageOptions) -> string:
    let facts = summary.facts
    let scope: list[string] = []
    for source in options.sources:
        scope.append(json_string(shown_name(source, options.root)))
    let files: list[string] = []
    for file in summary.files:
        files.append(json_file(file, options.branch))
    let totals = [''.join(['"lines": ', json_count(summary.lines)])]
    if options.branch:
        totals.append(''.join(['"branches": ', json_count(summary.branches)]))
    let document = json_block([
        '"schema": "sigilc.coverage/1"',
        ''.join(['"scope": [', ', '.join(scope), ']']),
        ''.join(['"branch": ', truth(options.branch)]),
        ''.join(['"filter": ', json_string(facts.filter)]),
        ''.join(['"seed": ', facts.seed == '' ? 'null' : json_string(facts.seed)]),
        ''.join(['"complete": ', truth(facts.incomplete == '')]),
        ''.join(['"incomplete": ', facts.incomplete == '' ? 'null' : json_string(facts.incomplete)]),
        ''.join(['"files": ', json_block(files, '  ', '[', ']')]),
        ''.join(['"totals": ', json_block(totals, '  ')]),
        ''.join(['"thresholds": ', json_block([
            ''.join(['"lines": ', json_minimum(options.fail_under, summary.lines, facts)]),
            ''.join(['"branches": ', json_minimum(options.branch_fail_under, summary.branches, facts)]),
        ], '  ')]),
    ], '')
    return `{document}\n`

# One record for each file. A block of a branch is its decision, in the order of the source.
export fn lcov_report(summary: Summary, branch: bool) -> string:
    let lines: list[string] = []
    for file in summary.files:
        lines.append(`SF:{file.name}`)
        let seen: set[int64] = {}
        for number in file.hit:
            seen.add(number)
        for number in file.lines:
            lines.append(`DA:{number},{number in seen ? 1 : 0}`)
        let counted = file_count(file)
        lines.append(`LF:{counted.total}`)
        lines.append(`LH:{counted.covered}`)
        if branch:
            let block: int64 = 0
            for entry in file.decisions:
                let reached = false
                for hit in entry.hits:
                    reached := reached or hit
                for index in 0..entry.hits.len():
                    let taken = reached or entry.decision.line in seen ? (entry.hits.get(index) ? '1' : '0') : '-'
                    lines.append(`BRDA:{entry.decision.line},{block},{index},{taken}`)
                block += 1
            let outcomes = branch_count(file)
            lines.append(`BRF:{outcomes.total}`)
            lines.append(`BRH:{outcomes.covered}`)
        lines.append('end_of_record')
    return `{LCOV_MARK}{'\n'.join(lines)}\n`
