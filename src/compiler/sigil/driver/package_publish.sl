import std.files.fs as fs
import std.files.io as io
import std.files.path as path
from cli_help import help_text
from check_command import check_command
from compiler_diagnostics import report_failure, SourceFailure
from package_fetch import install_project_text, prepare_packages_for_build
from package_git_fetch import materialize, package_git_command, run_native_publish_tests
from package_git_source import GitRequest, GitUrlProblem, git_url_problem, is_local_git, quoted_folder
from package_git_tree import package_sha256
from package_versions import release_version
from project_manifest import ProjectManifest, find_manifest, manifest_failure, read_metadata
from project_packages import cache_folder
from project_paths import canonical_path, xdg_directory
from project_registry import RegistryVersion, parse_registry_index, read_default_index, render_registry_index
from command_values import separate_value

const USAGE = 'usage: sigil publish [PROJECT] [--index INDEX] [--git URL] [--test] [--yank VERSION | --unyank VERSION]'

record PublishOptions:
    target: string
    settings: map[string, string]
    run_tests: bool = false
    help: bool = false

record PublishPlan:
    status: int32 = 0
    work: string = ''
    tree: string = ''
    project: Option[ProjectManifest] = None
    entry: Option[RegistryVersion] = None
    index: string = ''
    tests: bool = false
    executable: string = ''

fn failure(message: string) -> SourceFailure:
    return manifest_failure('sigil.toml', message, code='E0343')

fn diagnostic(message: string) -> int32:
    let _ = io.stderr().write_line(`Error: {message}`)
    return 1

fn read_options(args: list[string]) -> Result[PublishOptions, SourceFailure]:
    let target = ''
    let options: map[string, string] = {}
    let positional = false
    let run_tests = false
    let index: int64 = 1
    loop index < args.len():
        let argument = args.get(index)
        index += 1
        if not positional and argument in ['--help', '-h']:
            return Ok(PublishOptions { target: '', settings: options, help: true })
        if not positional and argument == '--':
            positional := true
        else if not positional and argument == '--test':
            run_tests := true
        else if not positional and argument.starts_with('-'):
            let equals = argument.find('=')
            let flag = equals is int64 ? argument.slice(0, equals) : argument
            if flag not in ['--index', '--git', '--yank', '--unyank']:
                return Err(failure(USAGE))
            let value = ''
            if equals is int64:
                value := argument.slice(equals + 1, argument.len())
            else:
                if index == args.len() or not separate_value(args.get(index)):
                    return Err(failure(USAGE))
                value := args.get(index)
                index += 1
            options.set(flag, value)
        else:
            if target != '':
                return Err(failure(USAGE))
            target := argument
    if options.contains('--yank') and options.contains('--unyank'):
        return Err(failure(USAGE))
    return Ok(PublishOptions { target: target == '' ? '.' : target, settings: options, run_tests: run_tests })

fn git(name: string, folder: string, operation: string, args: list[string]) -> Result[string, Error]:
    let command = ['-C', folder]
    for value in args:
        command.append(value)
    return package_git_command(name, operation, command)

fn top_level(name: string, folder: string) -> bool:
    let directory = git(name, folder, 'find repository', ['rev-parse', '--show-toplevel'])
    return match directory:
        Ok(found) => (canonical_path(found) ?? found) == folder
        Err(_) => false

fn clean(name: string, folder: string, message: string) -> Result[None, Error]:
    let status = try git(name, folder, 'status', ['status', '--porcelain', '--untracked-files=normal'])
    if status != '':
        return Err(failure(message))
    return Ok(None)

fn locate_project(target: string) -> Result[ProjectManifest, Error]:
    let folder = canonical_path(try path.absolute(target))
    if folder is not string or not fs.is_dir(folder):
        return Err(failure(`no sigil.toml in '{target}'`))
    let project = try find_manifest(folder)
    if project is not ProjectManifest or project.root != folder:
        return Err(failure(`no sigil.toml in '{target}'`))
    if project.name == '':
        return Err(failure('a workspace has no package to publish'))
    return Ok(project)

fn index_folder(project: ProjectManifest, option: string) -> Result[string, Error]:
    if fs.is_dir(option):
        let absolute = try path.absolute(option)
        let folder = canonical_path(absolute) ?? absolute
        if not top_level(project.name, folder):
            return Err(failure(`'{option}' is not the top of a git clone of an index`))
        return Ok(folder)
    let index = option == 'default' ? try read_default_index() : project.registries.get(option, '')
    if index == '':
        return Err(failure(`'{option}' is neither a folder nor a registry; name one from [registries] or configure the default`))
    let cache = xdg_directory('XDG_CACHE_HOME', '.cache')
    if cache is not string:
        return Err(failure('could not name the index clone cache'))
    let base = path.join(cache, 'sigil/index')
    let folder = path.join(base, try package_sha256(index))
    if fs.is_dir(path.join(folder, '.git')):
        let _ = try git(project.name, folder, 'pull index', ['pull', '--quiet', '--ff-only'])
    else:
        try fs.make_dir(base, parents=true)
        let _ = try package_git_command(project.name, 'clone index', ['clone', '--quiet', '--', index, folder])
    return Ok(folder)

fn write_catalog(index: string, name: string, filename: string, existing: Option[string], entries: list[RegistryVersion],
                 message: string) -> Result[None, Error]:
    try install_project_text(filename, existing, render_registry_index(name, entries))
    let leaf = path.name(filename)
    let _ = try git(name, index, 'add index entry', ['add', '--', leaf])
    let _ = try git(name, index, 'commit index entry', ['commit', '--quiet', '-m', message, '--', leaf])
    return Ok(None)

fn print_result(message: string, index: string) -> None:
    print(message)
    print(`Push it with: git -C {index} push`)

fn change_yank(project: ProjectManifest, options: PublishOptions) -> Result[None, Error]:
    if options.settings.contains('--git') or options.run_tests:
        return Err(failure('--git and --test do not apply to --yank and --unyank'))
    let yanked = options.settings.contains('--yank')
    let version = options.settings.get(yanked ? '--yank' : '--unyank', '')
    let index = try index_folder(project, options.settings.get('--index', 'default'))
    let name = project.name
    let filename = path.join(index, `{name}.toml`)
    let prior = try read_metadata(filename, filename, false)
    let entries: list[RegistryVersion] = prior is string ? try parse_registry_index(prior, name, index) : []
    let changed: list[RegistryVersion] = []
    let found = false
    for entry in entries:
        if entry.version == version:
            if entry.yanked == yanked:
                let state = yanked ? 'already' : 'not'
                return Err(failure(`{name} {version} is {state} yanked`))
            changed.append(RegistryVersion { ...entry, yanked: yanked })
            found := true
        else:
            changed.append(entry)
    if not found:
        return Err(failure(`{name} {version} is not in the index`))
    let verb = yanked ? 'yank' : 'unyank'
    try write_catalog(index, name, filename, prior, changed, `{verb} {name} {version}`)
    let action = yanked ? 'Yanked' : 'Unyanked'
    print_result(`{action} {name} {version} in the index at {index}`, index)
    return Ok(None)

fn tag_commit(project: ProjectManifest, tag: string) -> Result[string, Error]:
    let name = project.name
    let root = project.root
    if not top_level(name, root):
        return Err(failure('the project folder must be the top of a git repository'))
    try clean(name, root, 'the git working tree is not clean; commit or remove the changes')
    let head = try git(name, root, 'resolve HEAD', ['rev-parse', '--verify', 'HEAD^{commit}'])
    let ref = ''.join([`refs/tags/{tag}`, '^{commit}'])
    let tagged = git(name, root, 'resolve release tag', ['rev-parse', '--verify', '--end-of-options', ref])
    let selected = match tagged:
        Ok(commit) => commit
        Err(_) => ''
    if head != selected:
        let hint = ''.join(['`git tag ', tag, '`'])
        return Err(failure(`HEAD must carry the tag {tag}; run {hint}`))
    return Ok(head)

fn check_dependencies(project: ProjectManifest) -> Result[None, SourceFailure]:
    for item in project.dependencies.values():
        let git_url = item.source.starts_with('git+') ? item.source.slice(4, item.source.len()) : ''
        if item.local_path != '' or is_local_git(git_url) or is_local_git(item.index):
            return Err(failure(`dependency '{item.name}' names a local folder; a published package cannot`))
    return Ok(None)

fn validate_url(project: ProjectManifest, option: Option[string]) -> Result[string, Error]:
    let url = option ?? try git(project.name, project.root, 'read origin', ['remote', 'get-url', 'origin'])
    let problem = git_url_problem(url)
    if problem is GitUrlProblem:
        return Err(manifest_failure(project.filename, `package URL: {problem.message}`, code=problem.code))
    if is_local_git(url):
        return Err(failure(`the index cannot list the local repository '{url}'`))
    return Ok(url)

fn make_tree(origin: string, into: string) -> Result[None, Error]:
    try fs.make_dir(into)
    for source in try fs.walk(origin):
        let relative = path.relative(source, origin) ?? ''
        let target = path.join(into, relative)
        let info = try fs.info(source, follow=false)
        if info.kind == 'directory':
            try fs.make_dir(target, parents=true)
        else:
            try fs.make_dir(path.parent(target), parents=true)
            if info.kind == 'link':
                let stored = try fs.read_link(source)
                try fs.make_link(stored, target)
            else if info.kind == 'file':
                try fs.copy(source, target)
                try fs.set_mode(target, info.mode)
            else:
                return Err(failure(`cannot validate package entry '{source}'`))
    return Ok(None)

fn sources(name: string, source: string, tree: string) -> Result[bool, Error]:
    try make_tree(source, tree)
    try prepare_packages_for_build(tree)
    let files = try fs.walk(tree)
    files.sort()
    let found = false
    for filename in files:
        let relative = path.relative(filename, tree) ?? ''
        let hidden = false
        for part in path.parts(relative):
            if part.starts_with('.'):
                hidden := true
        if not hidden and relative.ends_with('.sl'):
            let info = try fs.info(filename, follow=false)
            if info.kind == 'file':
                found := true
                if check_command(['check', filename]) != 0:
                    return Ok(false)
    if not found:
        return Err(failure(`the package '{name}' has no source files`))
    return Ok(true)

fn cleanup(work: string) -> None:
    if work != '':
        let _ = fs.remove_dir(work, recursive=true)

fn validated_plan(project: ProjectManifest, entry: RegistryVersion, tree: string, source: string,
                  work: string, options: PublishOptions) -> Result[PublishPlan, Error]:
    if not (try sources(project.name, source, tree)):
        cleanup(work)
        return Ok(PublishPlan { status: 1 })
    let executable = options.run_tests ? try fs.read_link('/proc/self/exe') : ''
    return Ok(PublishPlan { work: work, tree: tree, project: project, entry: entry,
                           index: options.settings.get('--index', 'default'), tests: options.run_tests,
                           executable: executable })

fn failed_plan(work: string, message: string) -> Result[PublishPlan, Error]:
    cleanup(work)
    return Err(failure(message))

fn stage_publish(options: PublishOptions, project: ProjectManifest) -> Result[PublishPlan, Error]:
    if options.settings.contains('--yank') or options.settings.contains('--unyank'):
        try change_yank(project, options)
        return Ok(PublishPlan {})
    let version = project.version
    if not release_version(version):
        return Err(failure('[package] version must be a release version X.Y.Z to publish'))
    try check_dependencies(project)
    let tag = `v{version}`
    let commit = try tag_commit(project, tag)
    let url = try validate_url(project, options.settings.get('--git'))
    let git_source = `git+file://{quoted_folder(project.root)}?rev={commit}`
    let request = GitRequest { name: project.name, source: git_source, checksum: '' }
    let fetched = try materialize(request)
    let folder = cache_folder(fetched.checksum)
    if folder is not string:
        return Err(failure('validated content is missing from the package cache'))
    let entry = RegistryVersion { version: version, tag: tag, repository: `{url}#{commit}`,
                                  checksum: fetched.checksum, yanked: false }
    let work = try fs.temp_dir()
    let tree = path.join(work, project.name)
    return match validated_plan(project, entry, tree, folder, work, options):
        Ok(plan) => Ok(plan)
        Err(issue) => failed_plan(work, issue.message)

fn plan(options: PublishOptions) -> Result[PublishPlan, Error]:
    if options.help:
        print(help_text('publish'))
        return Ok(PublishPlan {})
    let project = try locate_project(options.target)
    return stage_publish(options, project)

fn add_release(project: ProjectManifest, entry: RegistryVersion, option: string) -> Result[None, Error]:
    let name = project.name
    let version = entry.version
    try clean(name, project.root, 'the git working tree changed while publishing')
    let index = try index_folder(project, option)
    let filename = path.join(index, `{name}.toml`)
    let original = try read_metadata(filename, filename, false)
    let entries: list[RegistryVersion] = original is string ? try parse_registry_index(original, name, index) : []
    for existing in entries:
        if existing.version == version:
            return Err(failure(`{name} {version} is already in the index; versions are immutable`))
    entries.append(entry)
    try write_catalog(index, name, filename, original, entries, `publish {name} {version}`)
    print_result(`Published {name} {version} to the index at {index}`, index)
    return Ok(None)

fn finish_publish(plan: PublishPlan) -> int32:
    let project = plan.project
    let entry = plan.entry
    if project is not ProjectManifest or entry is not RegistryVersion:
        return plan.status
    let status = plan.tests ? run_native_publish_tests(plan.executable, path.join(plan.work, 'build'), plan.tree) : 0
    let done = status
    if status < 0:
        done := diagnostic('could not start or wait for the native test command')
    else if status == 0:
        done := match add_release(project, entry, plan.index):
            Ok(_) => 0
            Err(issue) => report_failure(issue)
    cleanup(plan.work)
    return done

fn prepare(options: PublishOptions) -> int32:
    return match plan(options):
        Ok(prepared) => finish_publish(prepared)
        Err(issue) => report_failure(issue)

fn bad_usage(message: string) -> int32:
    let _ = io.stderr().write_line(message)
    return 2

export fn publish_command(args: list[string]) -> int32:
    return match read_options(args):
        Ok(options) => prepare(options)
        Err(issue) => bad_usage(issue.message)
