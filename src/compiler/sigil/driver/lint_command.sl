import std.files.fs as fs
import std.files.io as io
import std.files.path as path
from codegen_errors import CodegenError
from compiler_diagnostics import Diagnostic, SourceFailure, diagnostic_json, diagnostic_text
from lint_config import LintConfig, apply_config, read_config
from lint_names import name_findings
from lint_safety import safety_findings
from lint_structure import structure_findings
from source_project import load_project
from source_targets import directory_sources
from source_unit import parse_source

const USAGE = 'usage: sigil lint [--format=text|json] [path ...]'

record LintOptions:
    paths: list[string]
    format: string = 'text'
    help: bool = false

class LintRun:
    pub json: bool
    pub status: int32 = 0
    pub findings: list[Diagnostic] = []
    pub configs: map[string, LintConfig] = {}
    pub reported_configs: set[string] = {}

    fn new(json: bool):
        self.json = json

fn parse_options(args: list[string]) -> Result[LintOptions, CodegenError]:
    let paths: list[string] = []
    let format = 'text'
    let index: int64 = 1
    let positional = false
    loop index < args.len():
        let arg = args.get(index)
        index += 1
        if not positional and arg in ['--help', '-h']:
            return Ok(LintOptions { paths: [], help: true })
        if not positional and arg == '--':
            positional := true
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
    return Ok(LintOptions { paths: paths.len() == 0 ? ['.'] : paths, format: format })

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

fn lint_failure(run: LintRun, issue: Error) -> None:
    run.status := 1
    if issue is SourceFailure:
        lint_diagnostics(run, issue.filename, issue.lines, issue.entries)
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

fn lint_file(run: LintRun, filename: string) -> Result[None, Error]:
    let info = try fs.info(filename, follow=false)
    if info.kind != 'file' or path.extension(filename).lower() != '.sl':
        return Err(CodegenError { message: `Expected a regular .sl file: '{filename}'` })
    let config = try config_for(run, filename)
    let units = try load_project(filename)
    let entry = units.get(units.len() - 1)
    let nodes = try parse_source(entry.source, filename)
    let findings = name_findings(nodes, entry.source, entry.analysis.annotations)
    for item in structure_findings(nodes, entry.source):
        findings.append(item)
    for item in safety_findings(nodes, entry.analysis):
        findings.append(item)
    lint_diagnostics(run, filename, entry.source, apply_config(filename, entry.source, findings, config))
    return Ok(None)

fn lint_target(run: LintRun, filename: string) -> Result[None, Error]:
    let info = try fs.info(filename, follow=false)
    if info.kind != 'directory':
        return lint_file(run, filename)
    for source in try directory_sources(filename):
        let result = lint_file(run, source)
        match result:
            Ok(_) => None
            Err(issue) => lint_failure(run, issue)
    return Ok(None)

fn run_lint(options: LintOptions) -> int32:
    if options.help:
        print(USAGE)
        return 0
    let run = LintRun(options.format == 'json')
    for filename in options.paths:
        let result = lint_target(run, filename)
        match result:
            Ok(_) => None
            Err(issue) => lint_failure(run, issue)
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
