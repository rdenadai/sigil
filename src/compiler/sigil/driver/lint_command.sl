import std.files.fs as fs
import std.files.io as io
import std.files.path as path
from cli_help import help_text
from codegen_errors import CodegenError
from compiler_diagnostics import Diagnostic, SourceFailure, diagnostic_json, diagnostic_text
from lint_comptime import comptime_findings
from lint_config import LintConfig, apply_config, read_config
from formatter_command import replace_source
from lexer_core import source_lines
from lint_fix import finding_position, fix_calls, fix_imports
from lint_names import name_findings
from lint_purity import pure_findings
from lint_recursion import recursion_findings
from lint_safety import safety_findings
from lint_structure import server_print_findings, structure_findings
from parser_ast import Node
from project_manifest import read_metadata
from source_project import load_project
from source_targets import directory_sources, read_target
from source_unit import parse_source

const USAGE = 'usage: sigil lint [--fix] [--format=text|json] [path ...]'

record LintOptions:
    paths: list[string]
    format: string = 'text'
    help: bool = false
    fix: bool = false

class LintRun:
    pub json: bool
    pub fix: bool
    pub status: int32 = 0
    pub findings: list[Diagnostic] = []
    pub configs: map[string, LintConfig] = {}
    pub reported_configs: set[string] = {}

    fn new(json: bool, fix: bool):
        self.json = json
        self.fix = fix

fn parse_options(args: list[string]) -> Result[LintOptions, CodegenError]:
    let paths: list[string] = []
    let format = 'text'
    let index: int64 = 1
    let positional = false
    let fix = false
    loop index < args.len():
        let arg = args.get(index)
        index += 1
        if not positional and arg in ['--help', '-h']:
            return Ok(LintOptions { paths: [], help: true })
        if not positional and arg == '--':
            positional := true
        else if not positional and arg == '--fix':
            fix := true
        else if not positional and arg == '--format' and index < args.len():
            format := args.get(index)
            index += 1
        else if not positional and arg.starts_with('--format='):
            format := arg.slice('--format='.len(), arg.len())
        else if not positional and arg.starts_with('-'):
            return Err(CodegenError { message: `Unknown option '{arg}'` })
        else:
            paths.append(arg)
    if format not in ['text', 'json']:
        return Err(CodegenError { message: 'Expected --format=text or --format=json' })
    return Ok(LintOptions { paths: paths.len() == 0 ? ['.'] : paths, format: format, fix: fix })

fn lint_diagnostics(run: LintRun, filename: string, lines: list[string], findings: list[Diagnostic]) -> None:
    for item in findings:
        if item.severity == 'error':
            run.status := 1
        if run.json:
            let file = item.filename == '' ? filename : item.filename
            run.findings.append(Diagnostic { ...item, filename: file })
    if not run.json and findings.len() > 0:
        let report = SourceFailure { message: '', filename: filename, lines: lines, entries: findings }
        let _ = io.stdout().write(diagnostic_text(filename, report))

# The entry belongs to the CLI. A dependency is named relative to the
# module root even if the entry was supplied as an absolute path.
fn lint_display(source: string, issue: SourceFailure) -> string:
    let file = issue.filename
    if source == '' or file.starts_with('<'):
        return file
    let entry = path.normalize(source)
    if issue.project_root != '':
        entry := match path.absolute(entry):
            Ok(value) => path.normalize(value)
            Err(_) => entry
    if entry == path.normalize(file):
        return source
    let root = issue.project_root == '' ? path.parent(entry) : issue.project_root
    return path.relative(file, root) ?? file

fn lint_failure(run: LintRun, issue: Error, source: string = '') -> None:
    run.status := 1
    if issue is SourceFailure:
        if not run.json and source != '':
            print(`{source}: not linted; it does not compile`)
        lint_diagnostics(run, lint_display(source, issue), issue.lines, issue.entries)
    else:
        let _ = io.stderr().write_line(`Error: {issue.message}`)

fn config_for(run: LintRun, filename: string) -> Result[LintConfig, Error]:
    let folder = path.parent(filename)
    let cached = run.configs.get(folder)
    if cached is LintConfig:
        return Ok(cached)
    let config = try read_config(filename)
    run.configs.set(folder, config)
    if config.errors.len() > 0 and run.reported_configs.add(config.filename):
        lint_diagnostics(run, config.filename, config.lines, config.errors)
    return Ok(config)

record FixedSource:
    lines: list[string]
    findings: list[Diagnostic]

fn fix_source(filename: string, text: string, mode: int32, nodes: list[Node],
              findings: list[Diagnostic]) -> Result[FixedSource, Error]:
    # Calls use positions in the original source. Import edits may shift them.
    let calls = fix_calls(text, findings)
    let imports = fix_imports(filename, calls.text, nodes, findings)
    let unchanged = FixedSource { lines: source_lines(text), findings: findings }
    if imports.positions.len() == 0 and calls.positions.len() == 0:
        return Ok(unchanged)
    let compiles = match load_project(filename, capture_types=false, replacement=imports.text):
        Ok(_) => true
        Err(_) => false
    if not compiles:
        return Ok(unchanged)
    let actual = try read_metadata(filename, filename, false, document='source')
    if actual != text:
        return Err(CodegenError { message: `'{filename}' changed during lint --fix` })
    try replace_source(filename, imports.text, mode)
    let remaining: list[Diagnostic] = []
    for item in findings:
        let position = finding_position(item)
        let fixed = (item.rule == 'unused-import' and imports.positions.contains(position) or
                     item.rule == 'comptime-candidate' and calls.positions.contains(position))
        if not fixed:
            remaining.append(item)
    return Ok(FixedSource { lines: source_lines(imports.text), findings: remaining })

fn failed_fix(run: LintRun, filename: string, lines: list[string], findings: list[Diagnostic], issue: Error) -> None:
    lint_failure(run, issue)
    lint_diagnostics(run, filename, lines, findings)

fn lint_file(run: LintRun, filename: string) -> Result[None, Error]:
    let source = try read_target(filename)
    let config = try config_for(run, filename)
    let units = try load_project(filename, replacement=source.text)
    let entry = units.get(units.len() - 1)
    let nodes = try parse_source(entry.source, filename)
    let findings = name_findings(nodes, entry.source, entry.analysis.annotations)
    for item in structure_findings(nodes, entry.source):
        findings.append(item)
    for item in recursion_findings(nodes, entry.analysis):
        findings.append(item)
    for item in server_print_findings(nodes, entry.analysis):
        findings.append(item)
    for item in safety_findings(nodes, entry.analysis):
        findings.append(item)
    if config.levels.get('pure-candidate', 'allow') != 'allow':
        for item in pure_findings(nodes, entry.analysis):
            findings.append(item)
    if config.levels.get('comptime-candidate', 'warn') != 'allow':
        for item in comptime_findings(nodes, entry.analysis):
            findings.append(item)
    let filtered = apply_config(filename, entry.source, findings, config)
    if run.fix:
        let fixed = fix_source(filename, source.text, source.mode, nodes, filtered)
        match fixed:
            Ok(value) => lint_diagnostics(run, filename, value.lines, value.findings)
            Err(issue) => failed_fix(run, filename, entry.source, filtered, issue)
    else:
        lint_diagnostics(run, filename, entry.source, filtered)
    return Ok(None)

fn lint_target(run: LintRun, filename: string) -> Result[None, Error]:
    let directory = match fs.info(filename, follow=false):
        Ok(info) => info.kind == 'directory'
        Err(_) => false
    if not directory:
        return lint_file(run, filename)
    for source in try directory_sources(filename):
        let result = lint_file(run, source)
        match result:
            Ok(_) => None
            Err(issue) => lint_failure(run, issue, source)
    return Ok(None)

fn run_lint(options: LintOptions) -> int32:
    if options.help:
        print(help_text('lint'))
        return 0
    let run = LintRun(options.format == 'json', options.fix)
    for filename in options.paths:
        let result = lint_target(run, filename)
        match result:
            Ok(_) => None
            Err(issue) => lint_failure(run, issue, filename)
    if run.json:
        let filename = options.paths.len() == 1 ? options.paths.get(0) : ''
        print(diagnostic_json(filename, filename, run.findings))
    return run.status

fn lint_usage(problem: CodegenError) -> int32:
    let _ = io.stderr().write_line(problem.message)
    let _ = io.stderr().write_line(USAGE)
    return 2

export fn lint_command(args: list[string]) -> int32:
    return match parse_options(args):
        Ok(options) => run_lint(options)
        Err(problem) => lint_usage(problem)
