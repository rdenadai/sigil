# What `sigil test` measures and writes: the command line over `[test.coverage]` (SEP-122).
import std.files.path as path
from codegen_errors import CodegenError
from coverage_values import Percent, read_percent, report_format
from test_settings import TestSettings

export const COVERAGE_VALUE_OPTIONS = ['--cov-report', '--cov-fail-under', '--cov-branch-fail-under']

# The options as the command line gave them.
export class CoverageArguments:
    pub requested: bool = false
    pub disabled: bool = false
    pub branch: bool = false
    pub paths: list[string] = []
    pub reports: list[string] = []
    pub fail_under: string = ''
    pub branch_fail_under: string = ''

    fn new():
        self.requested := false

    # An option without a value. False when it is not one of coverage.
    pub fn flag(self, argument: string) -> bool:
        if argument == '--cov':
            self.requested := true
        else if argument == '--no-cov':
            self.disabled := true
        else if argument == '--cov-branch':
            self.branch := true
        else:
            return false
        return true

    pub fn value(self, flag: string, text: string) -> None:
        if flag == '--cov':
            self.requested := true
            self.paths.append(text)
        else if flag == '--cov-report':
            self.reports.append(text)
        else if flag == '--cov-fail-under':
            self.fail_under := text
        else:
            self.branch_fail_under := text

    fn modifier(self) -> string:
        if self.branch:
            return '--cov-branch'
        if self.reports.len() != 0:
            return '--cov-report'
        if self.fail_under != '':
            return '--cov-fail-under'
        return self.branch_fail_under == '' ? '' : '--cov-branch-fail-under'

# The console for `term` and `term-missing`, which has no destination.
export record ReportTarget:
    format: string
    destination: string = ''

export record CoverageOptions:
    branch: bool
    sources: list[string]
    exclude: list[string]
    reports: list[ReportTarget]
    fail_under: Option[Percent]
    branch_fail_under: Option[Percent]
    # The folder that the names of the reports are relative to.
    root: string

fn default_destination(format: string) -> string:
    return match format:
        'html' => 'build/coverage'
        'json' => 'build/coverage.json'
        _ => 'build/coverage.info'

fn resolved(base: string, root: string, written: string) -> string:
    return path.normalize(path.is_absolute(written) ? written : path.join(base == '' ? root : base, written))

fn overlaps(first: string, second: string) -> bool:
    return first == second or first.starts_with(`{second}/`) or second.starts_with(`{first}/`)

fn report_targets(written: list[string], base: string, root: string) -> Result[list[ReportTarget], CodegenError]:
    let targets: list[ReportTarget] = []
    for text in written:
        let format = report_format(text)
        if format is not string:
            return Err(CodegenError { message: `argument --cov-report: invalid report '{text}' (use term, term-missing, html[:DIR], json[:FILE] or lcov[:FILE])` })
        let console = format.starts_with('term')
        let colon = text.find(':')
        let destination = ''
        if not console:
            destination := colon is int64 ? resolved(base, root, text.slice(colon + 1, text.len())) : resolved(root, root, default_destination(format))
        for other in targets:
            if console and other.destination == '' or not console and other.destination != '' and overlaps(destination, other.destination):
                return Err(CodegenError { message: `two coverage reports have the same destination: '{text}'` })
        targets.append(ReportTarget { format: format, destination: destination })
    return Ok(targets)

fn minimum(flag: string, written: string, configured: string) -> Result[Option[Percent], CodegenError]:
    let text = written == '' ? configured : written
    let found: Option[Percent] = None
    if text == '':
        return Ok(found)
    found := read_percent(text)
    if found is not Percent:
        return Err(CodegenError { message: `argument {flag}: expected a percentage from 0 to 100, got '{text}'` })
    return Ok(found)

# None when the run has no coverage.
export fn resolve_coverage(arguments: CoverageArguments, settings: TestSettings) -> Result[Option[CoverageOptions], CodegenError]:
    let off: Option[CoverageOptions] = None
    if arguments.disabled:
        let given = arguments.requested ? '--cov' : arguments.modifier()
        if given != '':
            return Err(CodegenError { message: `--no-cov cannot be combined with {given}` })
        return Ok(off)
    if not arguments.requested and not (settings.cov_enabled ?? false):
        let given = arguments.modifier()
        if given != '':
            return Err(CodegenError { message: `{given} requires coverage: add --cov` })
        return Ok(off)
    let cwd = match path.absolute('.'):
        Ok(folder) => path.normalize(folder)
        Err(issue) => ''
    let root = settings.root == '' ? cwd : settings.root
    let branch = arguments.branch or (settings.cov_branch ?? false)
    let sources: list[string] = []
    if arguments.paths.len() != 0:
        for written in arguments.paths:
            sources.append(resolved(cwd, root, written))
    else:
        for written in settings.cov_source ?? []:
            sources.append(resolved(root, root, written))
    let exclude: list[string] = []
    for written in settings.cov_exclude ?? []:
        exclude.append(resolved(root, root, written))
    let written = arguments.reports
    let base = cwd
    if written.len() == 0:
        written := settings.cov_reports ?? ['term']
        base := root
    let targets = try report_targets(written, base, root)
    let lines = try minimum('--cov-fail-under', arguments.fail_under, settings.cov_fail_under)
    let branches = try minimum('--cov-branch-fail-under', arguments.branch_fail_under, settings.cov_branch_fail_under)
    if branches is Percent and not branch:
        return Err(CodegenError { message: 'a branch minimum requires branch coverage: add --cov-branch' })
    return Ok(CoverageOptions { branch: branch, sources: sources, exclude: exclude, reports: targets,
                                fail_under: lines, branch_fail_under: branches, root: root })
