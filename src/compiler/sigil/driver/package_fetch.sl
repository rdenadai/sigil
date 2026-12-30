import std.files.fs as fs
import std.files.io as io
import std.files.path as path
import std.formats.encoding as encoding
from cli_help import help_text
from std.files.io import IoError
from codegen_errors import CodegenError
from compiler_diagnostics import report_failure, SourceFailure
from lexer_core import source_lines
from package_git_fetch import materialize, read_git_index
from package_git_source import GitRequest
from package_versions import release_after, version_matches
from project_lock import OLD_CHECKSUM, LockEntry, pinned_commit, pinned_source, read_lock, render_lock
from project_manifest import ProjectManifest, find_manifest, manifest_failure, read_metadata, read_package_manifest
from project_packages import FetchResolution, cache_folder, pinned_request, request_identity, resolve_fetch_roots
from project_registry import RegistryVersion, parse_registry_index
from project_paths import canonical_path
from script_manifest import source_manifest

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn mkdtemp(pattern: ptr[byte]) -> cstring
extern 'C' fn chmod(filename: string, mode: int32) -> int32
extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn unlink(filename: string) -> int32
extern 'C' fn rmdir(directory: string) -> int32

const USAGE = 'usage: sigil fetch [--locked] [project folder or script]'

fn temporary_folder(folder: string) -> Result[string, SourceFailure]:
    let pattern = path.join(folder, '.sigil-lock-XXXXXX')
    let size = encoding.utf8(pattern).len() + 1
    unsafe:
        let memory = calloc(size, 1)
        if not memory.is_null():
            let _ = snprintf(memory, size, '%s', pattern)
            let created = mkdtemp(memory)
            let directory = created.is_null() ? '' : string(created)
            free(memory)
            if directory != '':
                return Ok(directory)
    return Err(manifest_failure(folder, `could not stage a lock file in '{folder}'`, code='E0343'))

fn publish_lock(work: string, target: string, text: string, mode: int32) -> Result[None, Error]:
    let staged = path.join(work, 'lock')
    return match fs.write_text(staged, text):
        Ok(_) => install_lock(work, staged, target, mode)
        Err(issue) => abandon_lock(work, staged, issue)

fn abandon_lock(work: string, staged: string, issue: IoError) -> Result[None, Error]:
    unsafe:
        let _ = unlink(staged)
        let _ = rmdir(work)
    return Err(issue)

fn install_lock(work: string, staged: string, target: string, mode: int32) -> Result[None, Error]:
    unsafe:
        let success = (mode < 0 or chmod(staged, mode) == 0) and rename(staged, target) == 0
        if not success:
            let _ = unlink(staged)
        let _ = rmdir(work)
        if not success:
            return Err(manifest_failure(target, `could not publish lock file '{target}'`, code='E0343'))
    return Ok(None)

fn fetch_manifest(target: string) -> Result[Option[ProjectManifest], Error]:
    let absolute = try path.absolute(target)
    let folder = fs.is_dir(absolute) ? absolute : path.parent(absolute)
    let declared = try find_manifest(folder)
    if declared is ProjectManifest:
        return Ok(declared)
    if path.extension(absolute).lower() != '.sl' or not fs.is_file(absolute):
        return Ok(None)
    let text = try read_metadata(absolute, path.name(absolute), false, document='script')
    if text is string:
        return Ok(try source_manifest(folder, path.name(absolute), source_lines(text), None))
    return Ok(None)

export fn package_target(target: string) -> Result[ProjectManifest, Error]:
    let project = try fetch_manifest(target)
    if project is not ProjectManifest:
        return Err(CodegenError { message: `no sigil.toml or '# /// sigil' script block at '{target}'` })
    return Ok(project)

fn lock_project(project: ProjectManifest) -> Result[ProjectManifest, SourceFailure]:
    if project.lock_root != '' and project.lock_root != project.root:
        return read_package_manifest(project.lock_root, path.join(project.lock_root, 'sigil.toml'))
    return Ok(project)

fn member_error(project: ProjectManifest, member: string, message: string) -> SourceFailure:
    return manifest_failure(project.filename, `workspace member '{member}': {message}`,
                            line=project.members_line, code='E0343')

fn workspace_roots(project: ProjectManifest, replacement: Option[ProjectManifest]) -> Result[list[ProjectManifest], SourceFailure]:
    let members = project.members
    if members is not list[string]:
        return Ok([project])
    let roots: list[ProjectManifest] = []
    let names: map[string, string] = {}
    let base = canonical_path(project.root) ?? project.root
    if project.name != '':
        roots.append(project)
        names.set(project.name, base)
    for member in members:
        let folder = path.join(base, member)
        if not fs.is_dir(folder):
            return Err(member_error(project, member, 'not a folder'))
        if canonical_path(folder) != folder:
            return Err(member_error(project, member, 'a member cannot be reached through a symlink'))
        let manifest = replacement is ProjectManifest and (canonical_path(replacement.root) ?? replacement.root) == folder ?
                       replacement : try read_package_manifest(folder, path.join(folder, 'sigil.toml'))
        if manifest.members is not None:
            return Err(member_error(project, member, 'a member cannot be a workspace'))
        let previous = names.get(manifest.name)
        if previous is string:
            return Err(member_error(project, member, `the package '{manifest.name}' is already in '{previous}'`))
        names.set(manifest.name, member)
        roots.append(manifest)
    return Ok(roots)

fn describe(entry: LockEntry) -> string:
    return entry.has_version ? `{entry.version} from {entry.source}` : entry.source

fn lock_changes(old: map[string, LockEntry], entries: map[string, LockEntry], stale: list[string]) -> list[string]:
    let changes = stale.clone()
    let removed = old.keys()
    removed.sort()
    for name in removed:
        # Missing packages can have dependencies that we cannot yet enumerate.
        if stale.len() == 0 and not entries.contains(name):
            changes.append(`nothing requires '{name}'`)
    let names = entries.keys()
    names.sort()
    for name in names:
        let current = entries.get(name)
        let before = old.get(name)
        if before is not LockEntry:
            changes.append(`'{name}' is not locked`)
        else if current is LockEntry and current != before:
            changes.append(`'{name}' is locked as {describe(before)}, but it is {describe(current)}`)
    return changes

fn index_failure(request: GitRequest, index: string, message: string) -> SourceFailure:
    return manifest_failure('sigil.lock', `package '{request.name}' from the index {index}: {message}`, code='E0342')

fn matches_ranges(version: string, ranges: list[string]) -> bool:
    for constraint in ranges:
        if not version_matches(version, constraint):
            return false
    return true

fn choose_registry_version(request: GitRequest, versions: list[RegistryVersion], index: string) -> Result[RegistryVersion, SourceFailure]:
    let selected: Option[RegistryVersion] = None
    let yanked: list[string] = []
    for entry in versions:
        if matches_ranges(entry.version, request.ranges):
            if entry.yanked:
                yanked.append(entry.version)
            else:
                let previous = selected is RegistryVersion ? selected.version : ''
                if release_after(entry.version, previous):
                    selected := entry
    if selected is RegistryVersion:
        return Ok(selected)
    if yanked.len() != 0:
        let listed = ', '.join(yanked)
        let ranges = ', '.join(request.ranges)
        let message = `every version of '{request.name}' from the index {index} that matches '{ranges}' is yanked: {listed}`
        return Err(manifest_failure(request.manifest, message, line=request.line, code='E0340'))
    let constraints = ', '.join(request.ranges)
    return Err(index_failure(request, index, `no version matches '{constraints}'`))

fn report_yanked(request: GitRequest, index: string) -> None:
    let content = match read_git_index(request.name, index):
        Ok(head) => head.content
        Err(_) => ''
    if content == '':
        return
    let versions: list[RegistryVersion] = match parse_registry_index(content, request.name, index):
        Ok(entries) => entries
        Err(_) => []
    for entry in versions:
        if entry.version == request.version and entry.yanked:
            let update = ''.join(['`sigil update ', request.name, '`'])
            let _ = io.stderr().write_line(`warning: '{request.name}' {entry.version} was yanked from the index {index}; run {update} to choose another version`)
            return

fn verify_registry_version(request: GitRequest, versions: list[RegistryVersion], index: string) -> Result[RegistryVersion, SourceFailure]:
    for entry in versions:
        if entry.version == request.version and entry.repository == request.repository and entry.checksum == request.checksum:
            report_yanked(request, index)
            return Ok(entry)
    return Err(index_failure(request, index, `sigil.lock does not match the index for version {request.version}`))

fn fetch_registry(request: GitRequest) -> Result[LockEntry, Error]:
    let locked = request.checksum != ''
    let source = locked ? pinned_source(request.source) : request.source
    let index = source.slice(9, source.len())
    let commit = locked ? pinned_commit(request.source) : ''
    let file = try read_git_index(request.name, index, commit)
    let entries = try parse_registry_index(file.content, request.name, index)
    let chosen = locked ? try verify_registry_version(request, entries, index) : try choose_registry_version(request, entries, index)
    if cache_folder(chosen.checksum) is None:
        let git = GitRequest { name: request.name, source: `git+{chosen.repository}`, checksum: chosen.checksum, index_url: index }
        let _ = try materialize(git)
    return Ok(LockEntry { source: `{source}#{file.commit}`, version: chosen.version, has_version: true,
                          repository: chosen.repository, checksum: chosen.checksum })

fn fetch_remote(request: GitRequest) -> Result[LockEntry, Error]:
    if request.source.starts_with('registry+'):
        return fetch_registry(request)
    let package = try materialize(request)
    let version = request.checksum.starts_with(OLD_CHECKSUM) ? request.version : package.version
    return Ok(LockEntry { source: package.source, version: version, has_version: version != '',
                          checksum: package.checksum, repository: '' })

export record ManifestEdit:
    filename: string
    before: string
    after: string

export fn install_project_text(filename: string, expected: Option[string], desired: string) -> Result[None, Error]:
    let actual = try read_metadata(filename, filename, false)
    if expected != actual:
        return Err(manifest_failure(filename, `'{filename}' changed during the package command`))
    if expected == desired:
        return Ok(None)
    let mode = try publication_mode(filename, filename)
    let work = try temporary_folder(path.parent(filename))
    return publish_lock(work, filename, desired, mode)

fn replace_manifest_text(edit: ManifestEdit, restore: bool = false) -> Result[None, Error]:
    let expected = restore ? edit.after : edit.before
    let desired = restore ? edit.before : edit.after
    return install_project_text(edit.filename, expected, desired)

fn report_rollback(edit: ManifestEdit, issue: Result[None, Error], message: string) -> Result[None, Error]:
    return match replace_manifest_text(edit, restore=true):
        Ok(_) => issue
        Err(problem) => Err(manifest_failure(edit.filename, `{message}; could not restore '{edit.filename}': {problem.message}`))

fn publish_edited_lock(work: string, target: string, edit: ManifestEdit, text: string, mode: int32) -> Result[None, Error]:
    let staged = path.join(work, 'lock')
    let written = fs.write_text(staged, text)
    let staged_ok = match written:
        Ok(_) => Ok(None)
        Err(issue) => abandon_lock(work, staged, issue)
    try staged_ok
    let installed = replace_manifest_text(edit)
    let changed = match installed:
        Ok(_) => Ok(None)
        Err(_) => clear_staged_lock(work, staged, installed)
    try changed
    let final = install_lock(work, staged, target, mode)
    return match final:
        Ok(_) => final
        Err(issue) => report_rollback(edit, final, issue.message)

fn clear_staged_lock(work: string, staged: string, issue: Result[None, Error]) -> Result[None, Error]:
    unsafe:
        let _ = unlink(staged)
        let _ = rmdir(work)
    return issue

export record PackageSync:
    roots: list[ProjectManifest]
    resolution: FetchResolution

export fn sync_packages(selected_project: ProjectManifest, locked: bool = false, verify_registry: bool = false,
                        refresh: list[string] = [], refresh_all: bool = false,
                        edit: Option[ManifestEdit] = None) -> Result[PackageSync, Error]:
    let project = try lock_project(selected_project)
    let folder = project.lock_root == '' ? project.root : project.lock_root
    let display = project.lock_name
    let target = path.join(folder, display)
    let prior = try read_metadata(target, display, false, document=`'{display}'`)
    let old = try read_lock(folder, display)
    let replacement: Option[ProjectManifest] = edit is ManifestEdit ? selected_project : None
    let roots = try workspace_roots(project, replacement)
    let hint = 'run `sigil fetch` and commit it'
    if locked and prior is not string:
        for member in roots:
            if member.dependencies.len() != 0:
                return Err(manifest_failure(display, `no {display}; {hint}`, code='E0343'))
    let selected: map[string, LockEntry] = {}
    for name in old.keys():
        let entry = old.get(name)
        if entry is LockEntry and not refresh_all and not refresh.contains(name):
            selected.set(name, entry)
    let verified: set[string] = {}
    let resolution = try resolve_fetch_roots(project, roots, selected, verified, locked, verify_registry=verify_registry, replacement=replacement)
    let attempted: set[string] = {}
    loop resolution.missing is not None:
        let missing = resolution.missing
        if missing is GitRequest:
            let key = request_identity(missing)
            if attempted.contains(key):
                return Err(manifest_failure(display, `dependency resolution did not settle for '{missing.name}'`, code='E0340'))
            attempted.add(key)
            let entry = try fetch_remote(missing)
            if missing.checksum == '' or missing.checksum.starts_with(OLD_CHECKSUM):
                selected.set(missing.name, entry)
                if entry.source.starts_with('registry+'):
                    verified.add(request_identity(pinned_request(missing.name, entry)))
            else:
                verified.add(key)
            resolution := try resolve_fetch_roots(project, roots, selected, verified, locked, verify_registry=verify_registry, replacement=replacement)
    for warning in resolution.warnings:
        let _ = io.stderr().write_line(warning)
    for member in roots:
        if member.root != folder:
            let own_lock = path.join(member.root, 'sigil.lock')
            if fs.exists(own_lock):
                let _ = io.stderr().write_line(`warning: '{own_lock}' is not used; the workspace has one lock file`)
    let synced = PackageSync { roots: roots, resolution: resolution }
    let entries = resolution.entries
    if locked:
        let changes = lock_changes(old, entries, resolution.stale)
        if changes.len() != 0:
            let detail = '\n  '.join(changes)
            return Err(manifest_failure(display, `{display} does not match the manifest; {hint}:\n  {detail}`, code='E0343'))
        return Ok(synced)
    let rewritten = render_lock(entries)
    if (entries.len() == 0 and prior is not string) or prior == rewritten:
        if edit is ManifestEdit:
            try replace_manifest_text(edit)
        return Ok(synced)
    let mode = try publication_mode(target, display)
    let work = try temporary_folder(folder)
    if edit is ManifestEdit:
        try publish_edited_lock(work, target, edit, rewritten, mode)
    else:
        try publish_lock(work, target, rewritten, mode)
    let _ = io.stderr().write_line(`Updated {display}`)
    return Ok(synced)

fn publication_mode(target: string, display: string) -> Result[int32, SourceFailure]:
    return match fs.info(target, follow=false):
        Ok(details) => details.kind == 'file' ? Ok(details.mode) : Err(manifest_failure(display, `'{display}' is not a regular file`, code='E0343'))
        Err(_) => Ok(-1)

fn fetch(target: string, locked: bool) -> Result[None, Error]:
    let project = try package_target(target)
    let _ = try sync_packages(project, locked=locked, verify_registry=true)
    return Ok(None)

export fn fetch_command(args: list[string]) -> int32:
    let target = ''
    let locked = false
    let positional = false
    for index in 1..args.len():
        let arg = args.get(index)
        if not positional and arg in ['--help', '-h']:
            print(help_text('fetch'))
            return 0
        if not positional and arg == '--':
            positional := true
        else if not positional and arg == '--locked':
            locked := true
        else if (not positional and arg.starts_with('-')) or target != '':
            let _ = io.stderr().write_line(USAGE)
            return 2
        else:
            target := arg
    return match fetch(target == '' ? '.' : target, locked):
        Ok(_) => 0
        Err(issue) => report_failure(issue)

export fn prepare_packages_for_build(target: string) -> Result[None, Error]:
    let project = try fetch_manifest(target)
    if project is not ProjectManifest:
        return Ok(None)
    let folder = project.lock_root == '' ? project.root : project.lock_root
    let workspace = project.members is not None or folder != project.root
    if workspace or project.dependencies.len() != 0 or fs.exists(path.join(folder, project.lock_name)):
        let _ = try sync_packages(project)
    return Ok(None)
