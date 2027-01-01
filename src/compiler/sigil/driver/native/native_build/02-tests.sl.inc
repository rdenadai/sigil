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

fn collect_file(options: BuildOptions, suite: TestPlan, target: string, argument: string) -> Result[None, Error]:
    let source = try path.absolute(options.source)
    try prepare_packages_for_build(source)
    let units = try load_project(source)
    let entry = units.get(units.len() - 1)
    let names: list[string] = []
    let persistent = options.keep_intermediates
    let cases: list[NativeTestCase] = []
    for declaration in entry.nodes:
        if declaration.kind != 'TestDeclaration':
            continue
        # A retained test binary can replay every declaration by its source index,
        # even when this invocation selects only some cases (or none).
        let selected = declaration.value.contains(options.test_filter)
        if selected:
            let parameters = declaration.children.get(0).children.get(0).children
            if parameters.len() != 0:
                persistent := true
            cases.append(NativeTestCase { index: names.len(), name: declaration.value, parameterized: parameters.len() != 0 })
        if selected or options.keep_intermediates:
            names.append(declaration.value)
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
        let plan = try make_plan(options, tests=TestCompilation(units, names))
        let file = NativeTestFile(test_display(source), source, cases, plan)
        let below = source == target ? '' : path.relative(source, target)
        file.written := below is string ? written_path(argument, below) : file.filename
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
    return Ok(None)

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

fn setup_tests(options: BuildOptions, suite: TestPlan) -> TestPlan:
    if options.help:
        suite.report := false
        print(help_text('test'))
        return suite
    if options.emits != ['exe']:
        return test_option_error(suite, 'Native tests build executables')
    suite.fail_fast := options.fail_fast
    suite.capture := options.capture
    suite.properties := PropertySettings { ...options.properties, seed: property_seed(options.properties.seed),
                                            replay_saved: options.properties.seed == '' }
    if options.output_format == 'json' and not suite.capture:
        let _ = io.stderr().write_line('Error: --no-capture cannot be combined with --format=json')
        suite.status := 1
        return suite
    suite.json := options.output_format == 'json'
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
        for item in suite.tests:
            cleanup(item.build)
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
            if item.parameterized:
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
        match findings:
            Ok(values) => file.suggestions := values
            Err(_) => None
        file.verification_units := []
    return true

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

export async fn finish_tests(suite: TestPlan) -> int32:
    let results: list[TestOutcome] = []
    if suite.status != 0 or not suite.report:
        if suite.json and suite.status != 2:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return suite.status
    if not await find_property_arguments(suite):
        for file in suite.tests:
            cleanup(file.build)
        if suite.json:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return 1
    let linked = await link_test_files(suite.tests)
    if linked != 0:
        for file in suite.tests:
            cleanup(file.build)
        if suite.json:
            report_tests(results, suite.diagnostics, suite.diagnostic_file)
        return linked
    let failures: int64 = 0
    let passed: int64 = 0
    let interrupted: int32 = 0
    for file in suite.tests:
        if interrupted != 0:
            cleanup(file.build)
            continue
        if not suite.json and (not suite.fail_fast or failures == 0):
            let seeds = false
            for item in file.cases:
                seeds := seeds or item.parameterized
            let count = file.cases.len()
            let noun = count == 1 ? 'test' : 'tests'
            let seed = seeds ? ` with seed {suite.properties.seed}` : ''
            write_report(1, `running {count} {noun} from {file.written}{seed}\n`)
        for index in 0..file.cases.len():
            if suite.fail_fast and failures != 0:
                break
            let item = file.cases.get(index)
            let program = file.build.artifacts.get(0).staged
            if item.parameterized:
                let _ = property_signals(true)
            let result = (item.parameterized ?
                await run_property_case(program, file.filename, item.name, item.index, suite.capture, suite.properties,
                                        property_failure_file(path.parent(file.build.work), file.source, item.name),
                                        file.suggestions.get(item.name, [])) :
                await run_case(program, file.filename, item.name, item.index, suite.capture))
            if item.parameterized:
                interrupted := property_signals(false)
                if interrupted != 0:
                    break
            let succeeded = case_passed(result)
            if succeeded:
                passed += 1
            else:
                failures += 1
            if suite.json or not succeeded:
                results.append(TestOutcome { ...result, source: file.written })
            if not suite.json:
                report_case(result)
        cleanup(file.build)
    if interrupted != 0:
        return 128 + interrupted
    if suite.json:
        report_tests(results, suite.diagnostics, suite.diagnostic_file)
    else:
        if failures != 0:
            write_report(1, '\nfailures:\n')
            for failure in results:
                report_case_failure(failure)
        write_report(1, `\n{passed} passed, {failures} failed\n`)
    return failures == 0 ? 0 : 1
