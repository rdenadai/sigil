import std.files.path as path
import std.formats.toml as toml
from std.formats.json import Json
from compiler_diagnostics import Diagnostic
from lexer_core import scan, source_lines
from project_manifest import ProjectManifest, find_manifest, read_metadata

const RULES = ['unused-variable', 'unused-import', 'unreachable-code', 'shadowed-variable',
               'duplicate-match-arm', 'unused-alias', 'pure-candidate', 'comptime-candidate',
               'sql-template', 'reference-cycle', 'unconditional-recursion']
const LEVELS = ['allow', 'warn', 'deny']

export record LintConfig:
    levels: map[string, string] = {}
    errors: list[Diagnostic] = []
    filename: string = ''
    lines: list[string] = []

fn config_issue(filename: string, lines: list[string], message: string, needle: string) -> Diagnostic:
    let fallback: int64 = 0
    for index in 0..lines.len():
        let row = lines.get(index)
        let trimmed = row.trim()
        if trimmed.starts_with('[lint') or trimmed.starts_with('lint'):
            if fallback == 0:
                fallback := index + 1
        if fallback > 0:
            let found = row.find(needle)
            if found is int64:
                return Diagnostic { stage: 'lint', code: 'lint-config', message: message, filename: filename,
                                    line: index + 1, column: found + 1, end_column: found + needle.len() + 1 }
    return Diagnostic { stage: 'lint', code: 'lint-config', message: message, filename: filename, line: fallback }

fn config_table(filename: string, text: string, table: Json) -> LintConfig:
    let lines = source_lines(text)
    let errors: list[Diagnostic] = []
    let levels: map[string, string] = {}
    if table is not map[string, Json]:
        errors.append(config_issue(filename, lines, '[lint] must be a table', 'lint'))
        return LintConfig { filename: filename, lines: lines, errors: errors }
    let keys = table.keys()
    keys.sort()
    let absent: Json = None
    for key in keys:
        let names = table.get(key, absent)
        if key not in LEVELS:
            errors.append(config_issue(filename, lines, `unknown [lint] key '{key}'; use allow, warn, or deny`, key))
        else if names is not list[Json]:
            errors.append(config_issue(filename, lines, `[lint] {key} must be a list of rule names`, key))
        else:
            for name in names:
                if name is not string:
                    errors.append(config_issue(filename, lines, `[lint] {key} must be a list of rule names`, key))
                    break
                if name not in RULES:
                    errors.append(config_issue(filename, lines, `unknown lint rule '{name}'`, name))
                else:
                    let old = levels.get(name, '')
                    if old != '' and key != old:
                        errors.append(config_issue(filename, lines, `lint rule '{name}' is in both {old} and {key}`, name))
                    else:
                        levels.set(name, key)
    return LintConfig { filename: filename, lines: lines, levels: levels, errors: errors }

export fn read_config(filename: string) -> Result[LintConfig, Error]:
    let absolute = try path.absolute(filename)
    let project = try find_manifest(path.parent(absolute))
    if project is not ProjectManifest:
        return Ok(LintConfig {})
    let manifest = path.join(project.root, 'sigil.toml')
    let text = try read_metadata(manifest, manifest, true)
    if text is not string:
        return Ok(LintConfig {})
    let tables = try toml.parse(text)
    if not tables.contains('lint'):
        return Ok(LintConfig {})
    let absent: Json = None
    return Ok(config_table(manifest, text, tables.get('lint', absent)))

fn suppressions(lines: list[string]) -> map[int64, set[string]]:
    let ends: map[int64, int64] = {}
    for token in scan(lines).tokens:
        if token.kind not in ['INDENT', 'DEDENT', 'NEWLINE', 'EOF'] and token.end_column > ends.get(token.line, 0):
            ends.set(token.line, token.end_column - 1)
    let allowed: map[int64, set[string]] = {}
    for index in 0..lines.len():
        let line = lines.get(index)
        let number = index + 1
        let end = ends.get(number, 0)
        let comment = line.slice(end, line.len()).trim_start()
        if not comment.starts_with('#'):
            continue
        let directive = comment.slice(1, comment.len()).trim_start()
        if not directive.starts_with('sigil-lint:'):
            continue
        let tail = directive.slice('sigil-lint:'.len(), directive.len()).trim_start()
        let close = tail.find(')')
        if tail.starts_with('allow(') and close is int64:
            let target = end == 0 ? number + 1 : number
            if not allowed.contains(target):
                allowed.set(target, {})
            let rules = allowed.get(target, {})
            for name in tail.slice('allow('.len(), close).split(','):
                let _ = rules.add(name.trim())
    return allowed

export fn apply_config(filename: string, lines: list[string], items: list[Diagnostic], config: LintConfig) -> list[Diagnostic]:
    let result: list[Diagnostic] = []
    let skipped = suppressions(lines)
    let positions: map[int64, list[Diagnostic]] = {}
    for issue in items:
        let level = config.levels.get(issue.rule, 'warn')
        if level != 'allow' and not skipped.get(issue.line, {}).contains(issue.rule):
            let key = issue.line * 10485761 + issue.column
            if not positions.contains(key):
                positions.set(key, [])
            let severity = level == 'deny' ? 'error' : 'warning'
            positions.get(key, []).append(Diagnostic { ...issue, filename: filename, severity: severity })
    let ordered = positions.keys()
    ordered.sort()
    for key in ordered:
        for issue in positions.get(key, []):
            result.append(issue)
    return result
