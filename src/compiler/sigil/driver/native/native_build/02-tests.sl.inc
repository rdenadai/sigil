fn test_source(filename: string) -> Result[bool, Error]:
    if filename.ends_with('_test.sl'):
        return Ok(true)
    let content = try read_metadata(filename, filename, false, document='source')
    if content is not string:
        return Ok(false)
    for line in source_lines(content):
        if line.starts_with('test') and line.len() > 4:
            let tail = line.slice(4, line.len())
            let declaration = tail.trim_start()
            if tail != declaration and declaration.starts_with('\u{27}'):
                return Ok(true)
    return Ok(false)

fn test_target_kind(target: string) -> Result[string, Error]:
    return match fs.info(target, follow=false):
        Err(issue) => issue.reason == IoReason.NotFound ? Ok('missing') : Err(issue)
        Ok(info) => Ok(info.kind)

fn discover_tests(target: string, supplied: string) -> Result[list[string], Error]:
    let kind = try test_target_kind(target)
    if kind == 'missing':
        return Err(CodegenError { message: `No such file or directory: '{supplied}'.` })
    if kind == 'directory':
        let found: list[string] = []
        for filename in try directory_sources(target):
            if try test_source(filename):
                found.append(filename)
        return Ok(found)
    if kind != 'file' or path.extension(target).lower() != '.sl':
        return Err(CodegenError { message: `Expected a regular .sl file or directory: '{target}'` })
    return Ok([target])

# Keep the path of the argument, without the empty and '.' components.
fn written_path(argument: string, relative: string = '') -> string:
    let parts: list[string] = []
    for part in `{argument}/{relative}`.split('/'):
        if part != '' and part != '.':
            parts.append(part)
    let joined = '/'.join(parts)
    if argument.starts_with('/'):
        return `/{joined}`
    return joined == '' ? '.' : joined

fn hidden_name(name: string) -> bool:
    return name.ends_with(DISCOVERY) or name.ends_with(EXPLICIT)

fn hidden_tests(nodes: list[Node]) -> set[string]:
    let found: set[string] = {}
    for declaration in nodes:
        if declaration.kind == 'TestDeclaration' and hidden_name(declaration.value):
            found.add(declaration.value)
    return found

fn parameter_names(parameters: list[Node]) -> list[string]:
    let names: list[string] = []
    for parameter in parameters:
        names.append(parameter.value)
    return names

fn generated_by_code(declaration: Node) -> bool:
    for child in declaration.children:
        if child.kind == 'TestGenerator':
            return true
    return false

fn collect_file(options: BuildOptions, suite: TestPlan, target: string, argument: string) -> Result[None, Error]:
    let source = try path.absolute(options.source)
    try prepare_packages_for_build(source)
    let units = try load_project(source)
    let coverage = suite.coverage
    if coverage is CoverageRun:
        try coverage.add_units(units)
    let entry = units.get(units.len() - 1)
    let names: list[string] = []
    let persistent = options.keep_intermediates
    let cases: list[NativeTestCase] = []
    let tables: list[TableDeclaration] = []
    let hidden = hidden_tests(entry.nodes)
    for declaration in entry.nodes:
        if declaration.kind != 'TestDeclaration' or hidden_name(declaration.value):
            continue
        let discovery = hidden.contains(`{declaration.value}{DISCOVERY}`)
        let explicit = hidden.contains(`{declaration.value}{EXPLICIT}`)
        # A retained test binary can replay every declaration by its source index,
        # even when this invocation selects only some cases (or none).
        # The rows of a table are filtered after discovery names them.
        let selected = discovery or declaration.value.contains(options.test_filter)
        let parameters = declaration.children.get(0).children.get(0).children
        if selected and parameters.len() != 0:
            persistent := true
        if not selected and not options.keep_intermediates:
            continue
        let index = names.len()
        names.append(declaration.value)
        if not discovery:
            if selected:
                cases.append(NativeTestCase { index: index, name: declaration.value, parameterized: parameters.len() != 0 })
            continue
        let found = names.len()
        names.append(`{declaration.value}{DISCOVERY}`)
        let other: Option[int64] = None
        if explicit:
            other := names.len()
            names.append(`{declaration.value}{EXPLICIT}`)
        tables.append(TableDeclaration { name: declaration.value, index: index, discovery: found, explicit: other,
                                         parameterized: parameters.len() != 0,
                                         generated: parameter_names(parameters),
                                         generated_by_code: generated_by_code(declaration) })
        cases.append(NativeTestCase { index: index, name: declaration.value, parameterized: parameters.len() != 0,
                                      table: tables.len() - 1 })
    if names.len() > 0:
        let directory = options.directory
        if persistent and path.is_absolute(directory) and source != target:
            # Failures and retained binaries share a root, but not a namespace across source folders.
            let relative = path.relative(path.parent(source), target)
            if relative is not string or relative == '..' or relative.starts_with('../'):
                return Err(CodegenError { message: `Test source outside suite: '{source}'` })
            let folder = directory
            try prepare_directory(folder)
            for component in relative.split('/'):
                if component != '' and component != '.':
                    folder := path.join(folder, component)
                    try prepare_directory(folder)
            options.directory := folder
        let compilation = TestCompilation(units, names)
        if coverage is CoverageRun:
            compilation.coverage := coverage.plan
        let plan = try make_plan(options, tests=compilation)
        let file = NativeTestFile(test_display(source), source, cases, plan)
        let below = source == target ? '' : path.relative(source, target)
        file.written := below is string ? written_path(argument, below) : file.filename
        file.tables := tables
        if options.verify:
            file.verification_units := units
        suite.tests.append(file)
    return Ok(None)

fn collect_tests(options: BuildOptions, suite: TestPlan) -> Result[None, Error]:
    let target = try path.absolute(options.source)
    let directory = options.directory
    let argument = options.source
    for source in try discover_tests(target, argument):
        options.source := source
        options.directory := directory
        try collect_file(options, suite, target, argument)
    let coverage = suite.coverage
    if coverage is CoverageRun:
        try coverage.add_paths()
        try prepare_destinations(coverage.options)
        if suite.tests.len() != 0:
            try coverage.open_bitmap(path.parent(suite.tests.get(0).build.work))
    return Ok(None)

# The builds of a run that does not go on, and its bitmap.
fn discard_tests(suite: TestPlan):
    let coverage = suite.coverage
    if coverage is CoverageRun:
        let _ = coverage.take_hits()
    for file in suite.tests:
        cleanup(file.build)

fn test_option_error(suite: TestPlan, message: string) -> TestPlan:
    if message.starts_with('argument '):
        let _ = io.stderr().write_line(value_problem('test', message))
    else:
        let _ = io.stderr().write_line(message)
        let _ = io.stderr().write_line(TEST_USAGE)
    suite.status := 2
    return suite

fn test_display(filename: string) -> string:
    let cwd_result = path.absolute('.')
    let cwd = match cwd_result:
        Ok(value) => path.normalize(value)
        Err(_) => ''
    let relative = path.relative(filename, cwd)
    return relative is string and relative != '..' and not relative.starts_with('../') ? relative : filename

fn bad_test_source(suite: TestPlan, filename: string, problem: Error) -> int32:
    if problem is SourceFailure:
        let display = test_display(problem.filename)
        if suite.json:
            suite.diagnostics := problem.entries
            suite.diagnostic_file := display
        else:
            let failure = SourceFailure { ...problem, filename: display }
            write_report(2, diagnostic_text(display, failure))
        return 1
    return check_failure(filename, 'text', problem)

fn conflicting_options(options: BuildOptions) -> string:
    let given = options.given
    if given.contains('--replay') and given.contains('--no-replay'):
        return '--replay cannot be combined with --no-replay'
    if given.contains('--seed') and given.contains('--random-seed'):
        return '--seed cannot be combined with --random-seed'
    if given.contains('--seed') and given.contains('--replay'):
        return '--seed cannot be combined with --replay'
    return ''

# The settings come from the manifest of the target.
fn test_settings(options: BuildOptions) -> Result[TestSettings, Error]:
    let target = try path.absolute(options.source)
    let folder = fs.is_dir(target) ? target : path.parent(target)
    return Ok(try load_test_settings(folder, options.profile))

# The command line wins over the files, and the files over the defaults.
fn apply_settings(options: BuildOptions, suite: TestPlan, settings: TestSettings):
    let given = options.given
    let written = options.properties
    suite.fail_fast := options.fail_fast or (settings.fail_fast ?? false)
    # JSON keeps the output of the tests out of stdout, whatever the files say.
    suite.capture := options.capture and (suite.json or (settings.capture ?? true))
    suite.timeout := settings.timeout
    let requested = given.contains('--seed') ? written.seed : given.contains('--random-seed') ? '' : settings.seed
    let replay = requested == ''
    if given.contains('--replay') or given.contains('--no-replay'):
        replay := given.contains('--replay')
    else if not given.contains('--seed'):
        replay := settings.replay ?? replay
    let count = given.contains('--cases') ? written.count : settings.cases ?? written.count
    let shrinks = given.contains('--max-shrinks') ? written.max_shrinks : settings.max_shrinks ?? written.max_shrinks
    suite.properties := PropertySettings { seed: property_seed(requested), count: count, max_shrinks: shrinks,
                                            replay_saved: replay }

fn start_coverage(options: BuildOptions, suite: TestPlan, found: Option[CoverageOptions]):
    if found is not CoverageOptions:
        return
    match check_destinations(found):
        Ok(_) => suite.coverage := CoverageRun(found, CoveragePlan(found.branch))
        Err(problem) => suite.status := bad_test_source(suite, options.source, problem)

fn configure(options: BuildOptions, suite: TestPlan, settings: TestSettings):
    apply_settings(options, suite, settings)
    match resolve_coverage(options.coverage, settings):
        Ok(found) => start_coverage(options, suite, found)
        Err(problem) => suite.status := test_option_error(suite, problem.message).status

fn setup_tests(options: BuildOptions, suite: TestPlan) -> TestPlan:
    if options.help:
        suite.report := false
        print(help_text('test'))
        return suite
    if options.emits != ['exe']:
        return test_option_error(suite, 'Native tests build executables')
    let problem = conflicting_options(options)
    if problem != '':
        return test_option_error(suite, problem)
    if options.output_format == 'json' and not options.capture:
        let _ = io.stderr().write_line('Error: --no-capture cannot be combined with --format=json')
        suite.status := 1
        return suite
    suite.json := options.output_format == 'json'
    suite.filter := options.test_filter
    suite.jobs := options.jobs
    suite.profile := options.profile
    match test_settings(options):
        Ok(settings) => configure(options, suite, settings)
        Err(failure) => suite.status := bad_test_source(suite, options.source, failure)
    if suite.status != 0:
        return suite
    if options.jobs != 1 and not suite.capture:
        let _ = io.stderr().write_line('Error: --no-capture cannot be combined with --jobs')
        suite.status := 1
        return suite
    if options.sanitize:
        match runtime_archive(sanitize=true):
            Ok(archive) => options.sanitizer_archive := archive
            Err(problem) => suite.status := bad_test_source(suite, options.source, problem)
        if suite.status != 0:
            return suite
    suite.status := match collect_tests(options, suite):
        Ok(_) => suite.status
        Err(problem) => bad_test_source(suite, options.source, problem)
    if suite.status != 0:
        discard_tests(suite)
        suite.tests := []
    return suite

export fn prepare_tests(args: list[string]) -> TestPlan:
    let suite = TestPlan()
    if args.len() == 0 or args.get(0) != 'test':
        return suite
    return match read_options(args):
        Ok(options) => setup_tests(options, suite)
        Err(problem) => test_option_error(suite, problem.message)

async fn find_property_arguments(suite: TestPlan) -> bool:
    for file in suite.tests:
        if file.verification_units.len() == 0:
            continue
        let names: list[string] = []
        for item in file.cases:
            if item.parameterized and item.table is None:
                names.append(item.name)
        let findings = await property_refutations(file.verification_units, names)
        let problem: Option[Diagnostic] = match findings:
            Ok(values) => None
            Err(issue) => issue
        if problem is Diagnostic:
            let diagnostic = Diagnostic { ...problem, filename: file.filename }
            suite.diagnostics.append(diagnostic)
            if not suite.json:
                let failure = SourceFailure { filename: file.filename, message: '', lines: [], entries: [diagnostic] }
                write_report(2, diagnostic_text(file.filename, failure))
            return false
        let asked: map[string, Refuting] = match findings:
            Ok(values) => values
            Err(_) => {}
        for name, found in asked:
            file.suggestions.set(name, found.arguments)
            if found.reason != '':
                write_report(2, `verify: '{name}' is not asked: {found.reason}\n`)
        # The rows of a test are asked once they are known.
        if file.tables.len() == 0:
            file.verification_units := []
    return true

# Ask the solver for arguments of the generated parameters of one row, with the row bound.
async fn ask_row(suite: TestPlan, file: NativeTestFile, table: TableDeclaration, row: ScheduledCase):
    let reason = row.unbound
    if reason == '' and table.parameterized:
        if table.generated_by_code:
            reason := 'a parameter takes its values from `from` or `@given`'
        else:
            let body = `.table.{table.name}.body`
            let found = match await row_refutations(file.verification_units, body, row.bound, table.generated.clone()):
                Ok(answer) => answer
                Err(problem) => Refuting { arguments: [], reason: problem.message }
            row.candidates := found.arguments
            reason := found.reason
    if reason != '':
        write_report(2, `verify: '{row.name}' is not asked: {reason}\n`)

async fn link_test_files(files: list[NativeTestFile]) -> int32:
    for file in files:
        let executable = file.build.artifacts.get(0)
        let status = await link_artifact(file.build, executable)
        if status != 0:
            return status
        if file.build.artifacts.len() > 1:
            status := await publish_program(executable)
            if status != 0:
                return status
            for artifact in file.build.artifacts:
                if artifact.kind == 'intermediate':
                    status := publish(artifact)
                    if status != 0:
                        return status
    return 0

async fn scheduled_file(suite: TestPlan, file: NativeTestFile, lock: FileLock, filter: string) -> ScheduledFile:
    let program = file.build.artifacts.get(0).staged
    let folder = path.parent(file.build.work)
    let tables = TableFile(program, file.filename, file.written, file.source, folder, lock)
    let taken: set[string] = {}
    for item in file.cases:
        taken.add(item.name)
    let cases: list[ScheduledCase] = []
    for item in file.cases:
        let position = item.table
        if position is int64:
            let table = file.tables.get(position)
            for row in await expand_table(tables, table, filter, taken):
                if file.verification_units.len() != 0 and table.parameterized and row.failed is None:
                    await ask_row(suite, file, table, row)
                cases.append(row)
            continue
        let failures = property_failure_file(folder, file.source, item.name, lock)
        cases.append(ScheduledCase(program, file.filename, file.written, item.name, item.index, item.parameterized,
                                   failures, file.suggestions.get(item.name, [])))
    return ScheduledFile(file.written, cases)

export async fn finish_tests(suite: TestPlan) -> int32:
    let results: list[TestOutcome] = []
    if suite.status != 0 or not suite.report:
        if suite.json and suite.status != 2:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return suite.status
    if not await find_property_arguments(suite):
        discard_tests(suite)
        if suite.json:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return 1
    let linked = await link_test_files(suite.tests)
    if linked != 0:
        discard_tests(suite)
        if suite.json:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return linked
    let coverage = suite.coverage
    let files: list[ScheduledFile] = []
    for file in suite.tests:
        let scheduled = await scheduled_file(suite, file, FileLock(), suite.filter)
        if suite.timeout > 0:
            for item in scheduled.cases:
                item.environment.set('SIGIL_TEST_TIMEOUT', string(suite.timeout))
        if coverage is CoverageRun:
            for item in scheduled.cases:
                item.environment.set('SIGIL_COVERAGE_MAP', coverage.bitmap)
        if scheduled.cases.len() != 0 or file.cases.len() == 0:
            files.append(scheduled)
    let settings = ScheduleSettings { json: suite.json, fail_fast: suite.fail_fast, capture: suite.capture,
                                      properties: suite.properties, jobs: job_count(suite.jobs),
                                      profile: suite.profile }
    let totals = await run_schedule(files, settings)
    for file in suite.tests:
        cleanup(file.build)
    if totals.interrupted != 0:
        let _ = await finish_coverage(suite, files, totals)
        return 128 + totals.interrupted
    if suite.json:
        report_tests(totals.results, suite.diagnostics, suite.diagnostic_file)
    else:
        if totals.failures != 0:
            write_report(1, '\nfailures:\n')
            for failure in totals.results:
                report_case_failure(failure)
        write_report(1, `\n{totals.passed} passed, {totals.failures} failed\n`)
    let measured = await finish_coverage(suite, files, totals)
    return totals.failures == 0 ? measured : 1

# The reports and the minimums of a run with coverage, and why the counts may not be all of them.
async fn finish_coverage(suite: TestPlan, files: list[ScheduledFile], totals: ScheduleResult) -> int32:
    let coverage = suite.coverage
    if coverage is not CoverageRun:
        return 0
    let cases: int64 = 0
    let generated = false
    for file in files:
        cases += file.cases.len()
        for item in file.cases:
            generated := generated or item.parameterized
    let incomplete = totals.lost
    if totals.interrupted != 0:
        incomplete := 'the run was interrupted'
    else if totals.passed + totals.failures < cases:
        incomplete := 'the run stopped before all the tests'
    let seed = generated ? suite.properties.seed : ''
    let facts = RunFacts { filter: suite.filter, seed: seed, incomplete: incomplete, cases: cases }
    return await report_coverage(coverage, facts, suite.json)
