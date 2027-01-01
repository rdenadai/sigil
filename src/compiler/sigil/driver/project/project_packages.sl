import std.files.fs as fs
import std.files.path as path
from compiler_diagnostics import Diagnostic, SourceFailure
from package_git_source import GitRequest, is_local_git
from package_git_tree import git_tree_checksum
from package_versions import release_version, version_matches
from project_lock import OLD_CHECKSUM, LockEntry, cache_leaf, pinned_source, read_lock
from project_manifest import ProjectDependency, ProjectManifest, read_package_manifest
from project_registry import read_default_index, registry_config_path
from project_paths import canonical_path, xdg_directory

const FETCH_HINT = 'run `sigil fetch`'

export class PackageResolution:
    pub local: map[string, LockEntry] = {}
    pub available: map[string, ProjectManifest] = {}
    pub pending: map[string, string] = {}
    pub remote: map[string, LockEntry] = {}
    pub missing_remote: Option[GitRequest] = None
    pub ranges: map[string, list[string]] = {}
    pub warnings: set[string] = {}
    pub stale: map[string, string] = {}
    pub default_index: Option[string] = None

fn dependency_error(origin: ProjectManifest, item: ProjectDependency, message: string, code: string) -> SourceFailure:
    let issue = Diagnostic { stage: 'analyzer', code: code, message: message, line: item.line, filename: origin.filename }
    return SourceFailure { message: message, filename: origin.filename, lines: origin.lines, entries: [issue] }

fn from_folder(base: string, folder: string) -> string:
    return path.relative(folder, base) ?? folder

fn selection(manifest: ProjectManifest, base: string) -> string:
    let source = `path+{from_folder(base, manifest.root)}`
    return manifest.has_version ? `{manifest.version} from {source}` : source

fn source_conflict(origin: ProjectManifest, item: ProjectDependency, wanted: string, chosen: string) -> SourceFailure:
    let message = `version conflict for package '{item.name}': this requires {wanted}, but another requirement chose {chosen}`
    return dependency_error(origin, item, message, 'E0340')

fn choose_path(resolved: PackageResolution, project: ProjectManifest, origin: ProjectManifest, item: ProjectDependency, replacement: Option[ProjectManifest]) -> Result[Option[ProjectManifest], SourceFailure]:
    if origin.cached:
        return Err(dependency_error(origin, item, `a git package cannot have the path dependency '{item.name}'`, 'E0343'))
    let base = project.root
    let lexical = path.normalize(path.join(origin.root, item.local_path))
    let folder = canonical_path(lexical) ?? lexical
    let relative = from_folder(base, folder)
    if folder != lexical:
        resolved.warnings.add(`warning: path dependency '{item.name}' follows a symlink to '{relative}'`)
    let remote = resolved.remote.get(item.name)
    if remote is LockEntry:
        return Err(source_conflict(origin, item, `path+{relative}`, locked_label(remote)))
    let existing = resolved.available.get(item.name)
    if existing is ProjectManifest:
        if existing.root != folder:
            return Err(source_conflict(origin, item, `path+{relative}`, selection(existing, base)))
        return Ok(None)
    if not fs.is_dir(folder):
        let message = `path dependency '{item.name}' not found at '{relative}'`
        return Err(dependency_error(origin, item, message, 'E0343'))
    let manifest = replacement is ProjectManifest and (canonical_path(replacement.root) ?? replacement.root) == folder ?
                   replacement : try read_package_manifest(folder, from_folder(base, path.join(folder, 'sigil.toml')))
    if manifest.name == '':
        let message = `dependency '{item.name}' is a workspace without a package; name the folder of a member`
        return Err(dependency_error(origin, item, message, 'E0343'))
    if manifest.name != item.name:
        let message = `dependency '{item.name}' names the package '{manifest.name}'; the key must match`
        return Err(dependency_error(origin, item, message, 'E0343'))
    if item.name == project.name and folder != (canonical_path(base) ?? base):
        let message = `version conflict for package '{item.name}': this requires path+{relative}, but the package at '{base}' has that name`
        return Err(dependency_error(origin, item, message, 'E0340'))
    resolved.available.set(item.name, manifest)
    return Ok(manifest)

export fn cache_folder(checksum: string) -> Option[string]:
    let name = cache_leaf(checksum)
    if name is not string:
        return None
    let base = xdg_directory('XDG_CACHE_HOME', '.cache')
    if base is not string:
        return None
    let folder = path.join(path.join(base, 'sigil/src'), name)
    return match fs.info(folder, follow=false):
        Ok(details) => details.kind == 'directory' ? canonical_path(folder) : None
        Err(_) => None

export fn request_identity(request: GitRequest) -> string:
    return `{request.name}\0{request.source}\0{request.repository}\0{request.version}\0{request.checksum}\0{'\n'.join(request.ranges)}`

export fn pinned_request(name: string, entry: LockEntry) -> GitRequest:
    return GitRequest { name: name, source: entry.source, checksum: entry.checksum,
                        repository: entry.repository, version: entry.version }

fn locked_label(entry: LockEntry) -> string:
    return entry.has_version ? `{entry.version} from {entry.source}` : entry.source

fn locked_requirement(entry: LockEntry, item: ProjectDependency) -> bool:
    return (pinned_source(entry.source) == item.source and
            (item.version_range == '' or version_matches(entry.version, item.version_range)))

fn accepts_selection(entry: LockEntry, item: ProjectDependency, unavailable: bool) -> bool:
    let source = pinned_source(entry.source)
    if item.source == 'registry' or item.source.starts_with('registry+'):
        return ((source == item.source or source == 'registry') and
                (unavailable and entry.version == '' or version_matches(entry.version, item.version_range)))
    if item.version_range == '':
        return source == item.source
    let separator = item.source.contains('?') ? '&' : '?'
    let same = (source == item.source or source.starts_with(`{item.source}{separator}tag=`) or
                source.starts_with(`{item.source}{separator}rev=`))
    return same and (unavailable and entry.version == '' or version_matches(entry.version, item.version_range))

fn attach_cached(resolved: PackageResolution, origin: ProjectManifest, item: ProjectDependency,
                 folder: string) -> Result[ProjectManifest, SourceFailure]:
    let manifest = try read_package_manifest(folder, `<{item.name}>/sigil.toml`)
    if manifest.name == '':
        let message = `dependency '{item.name}' is a workspace without a package; name the folder of a member`
        return Err(dependency_error(origin, item, message, 'E0343'))
    if manifest.name != item.name:
        let message = `dependency '{item.name}' names the package '{manifest.name}'; the key must match`
        return Err(dependency_error(origin, item, message, 'E0343'))
    let index = item.source.starts_with('registry+') ? item.source.slice(9, item.source.len()) : ''
    let cached = ProjectManifest { ...manifest, cached: true, inherited_index: index }
    resolved.available.set(item.name, cached)
    return Ok(cached)

fn remote_request(resolved: PackageResolution, origin: ProjectManifest,
                  item: ProjectDependency) -> Result[ProjectDependency, SourceFailure]:
    if item.source != '':
        if origin.cached and is_local_git(item.source.slice(4, item.source.len())):
            return Err(dependency_error(origin, item, `a fetched package cannot have the local git dependency '{item.name}'`, 'E0343'))
        return Ok(item)
    let index = item.index
    if index != '' and origin.cached and is_local_git(index):
        return Err(dependency_error(origin, item, `a fetched package cannot have the local registry dependency '{item.name}'`, 'E0343'))
    if index == '':
        index := origin.inherited_index
    if index == '':
        let configured = resolved.default_index
        if configured is string:
            index := configured
        else:
            index := try read_default_index()
            resolved.default_index := index
    return Ok(ProjectDependency { ...item, source: index == '' ? 'registry' : `registry+{index}` })

fn requirement_label(item: ProjectDependency) -> string:
    if item.source == 'registry' or item.source.starts_with('registry+'):
        let index = item.source == 'registry' ? '(none configured)' : item.source.slice(9, item.source.len())
        return `{item.version_range} from the index {index}`
    return item.version_range == '' ? item.source : `{item.source.slice(4, item.source.len())} {item.version_range}`

fn choose_remote(resolved: PackageResolution, project: ProjectManifest, origin: ProjectManifest,
                 requirement: ProjectDependency, lock: map[string, LockEntry], verified: set[string],
                 verify_cached: bool = false, verify_registry: bool = false,
                 allow_unlocked: bool = false) -> Result[Option[ProjectManifest], SourceFailure]:
    let item = try remote_request(resolved, origin, requirement)
    let wanted = requirement_label(item)
    if allow_unlocked and item.source != 'registry' and item.version_range != '':
        let ranges = resolved.ranges.get(item.name, [])
        if not ranges.contains(item.version_range):
            ranges.append(item.version_range)
            ranges.sort()
            resolved.ranges.set(item.name, ranges)
    let existing = resolved.remote.get(item.name)
    if existing is LockEntry:
        if not accepts_selection(existing, item, resolved.pending.contains(item.name)):
            if allow_unlocked and item.version_range != '' and pinned_source(existing.source) == item.source:
                let ranges = resolved.ranges.get(item.name, [])
                resolved.missing_remote := GitRequest { name: item.name, source: item.source, checksum: '', ranges: ranges, manifest: origin.filename, line: item.line }
                return Ok(None)
            return Err(source_conflict(origin, item, wanted, locked_label(existing)))
        return Ok(None)
    let local_package = resolved.available.get(item.name)
    if local_package is ProjectManifest:
        return Err(source_conflict(origin, item, wanted, selection(local_package, project.root)))
    if item.name == project.name:
        let message = `version conflict for package '{item.name}': this requires {item.source}, but the package at '{project.root}' has that name`
        return Err(dependency_error(origin, item, message, 'E0340'))
    if item.source == 'registry':
        let config = registry_config_path() ?? '$HOME/.config/sigil/config.toml'
        let hint = 'no default package index is configured; set `index` under [registry] in '
        resolved.remote.set(item.name, LockEntry { source: item.source, checksum: '', version: '', has_version: false, repository: '' })
        resolved.pending.set(item.name, `{hint}{config}, or name a registry declared in [registries]`)
        return Ok(None)
    let entry = lock.get(item.name)
    if entry is not LockEntry or not locked_requirement(entry, item):
        if allow_unlocked:
            let ranges = resolved.ranges.get(item.name, [])
            resolved.missing_remote := GitRequest { name: item.name, source: item.source, checksum: '', ranges: ranges, manifest: origin.filename, line: item.line }
            return Ok(None)
        resolved.remote.set(item.name, LockEntry { source: item.source, checksum: '', version: '', has_version: false, repository: '' })
        if verify_cached:
            let change = `'{item.name}' is not locked`
            if entry is LockEntry:
                let requested = item.version_range == '' ? item.source : `{item.version_range} from {item.source}`
                let manifest = path.is_absolute(origin.filename) ? from_folder(project.root, origin.filename) : origin.filename
                change := `'{item.name}' is locked as {locked_label(entry)}, but {manifest} requires {requested}`
            resolved.stale.set(item.name, change)
        resolved.pending.set(item.name, `package '{item.name}' has no matching lock entry; {FETCH_HINT}`)
        return Ok(None)
    if entry.checksum.starts_with(OLD_CHECKSUM):
        if allow_unlocked:
            resolved.missing_remote := pinned_request(item.name, entry)
            return Ok(None)
        resolved.remote.set(item.name, LockEntry { source: item.source, checksum: '', version: '', has_version: false, repository: '' })
        resolved.pending.set(item.name, `sigil.lock uses an older checksum format; {FETCH_HINT} to lock it again`)
        return Ok(None)
    resolved.remote.set(item.name, entry)
    let folder = cache_folder(entry.checksum)
    if verify_cached and item.source.starts_with('registry+') and (verify_registry or folder is not string):
        let request = pinned_request(item.name, entry)
        if not verified.contains(request_identity(request)):
            resolved.missing_remote := request
            return Ok(None)
    if folder is not string:
        resolved.pending.set(item.name, `package '{item.name}' is not fetched; {FETCH_HINT}`)
        return Ok(None)
    if verify_cached:
        try verify_cached_tree(origin, item, entry, folder)
    let cached = try attach_cached(resolved, origin, item, folder)
    if not release_version(entry.version):
        resolved.remote.set(item.name, LockEntry { ...entry, version: cached.version, has_version: cached.has_version })
    return Ok(cached)

fn verify_cached_tree(origin: ProjectManifest, item: ProjectDependency, entry: LockEntry,
                      folder: string) -> Result[None, SourceFailure]:
    let digest = git_tree_checksum(folder)
    let matched = match digest:
        Ok(actual) => actual == entry.checksum
        Err(_) => false
    if not matched:
        let message = `the cached files of package '{item.name}' at {folder} do not match {entry.checksum}; delete that folder and run the command again`
        return Err(dependency_error(origin, item, message, 'E0342'))
    return Ok(None)

export fn resolve_packages(project: ProjectManifest) -> Result[PackageResolution, SourceFailure]:
    let resolved = PackageResolution()
    let lock: map[string, LockEntry] = {}
    if project.dependencies.len() != 0:
        lock := try read_lock(project.lock_root == '' ? project.root : project.lock_root, project.lock_name)
    try visit_dependencies(resolved, project, [project], lock, {}, {})
    if project.name != '':
        resolved.available.set(project.name, project)
    return Ok(resolved)

# Fetch uses a queue containing every workspace root, while check starts with the entry package.
fn visit_dependencies(resolved: PackageResolution, project: ProjectManifest, roots: list[ProjectManifest],
                      lock: map[string, LockEntry], owners: map[string, string], verified: set[string],
                      fetch: bool = false, verify_registry: bool = false, allow_unlocked: bool = false,
                      replacement: Option[ProjectManifest] = None) -> Result[None, SourceFailure]:
    let queue: list[ProjectManifest] = []
    for member in roots:
        queue.append(member)
    let at: int64 = 0
    loop at < queue.len():
        let origin = queue.get(at)
        at += 1
        let names = origin.dependencies.keys()
        names.sort()
        for name in names:
            let item = origin.dependencies.get(name)
            if item is ProjectDependency:
                let added = (item.local_path != '' ? try choose_path(resolved, project, origin, item, replacement) :
                     try choose_remote(resolved, project, origin, item, lock, verified, verify_cached=fetch,
                                       verify_registry=verify_registry, allow_unlocked=allow_unlocked))
                if resolved.missing_remote is not None:
                    return Ok(None)
                if resolved.stale.contains(name):
                    continue
                if fetch and resolved.pending.contains(name):
                    let pinned = resolved.remote.get(name)
                    if pinned is LockEntry and cache_leaf(pinned.checksum) is not None:
                        resolved.missing_remote := pinned_request(name, pinned)
                        return Ok(None)
                    let reason = resolved.pending.get(name, 'package is not fetched')
                    return Err(dependency_error(origin, item, reason, 'E0342'))
                if added is ProjectManifest:
                    let owner = owners.get(name)
                    if owner is string and added.root != owner:
                        let wanted = `path+{from_folder(project.root, added.root)}`
                        let message = `version conflict for package '{name}': this requires {wanted}, but the package at '{owner}' has that name`
                        return Err(dependency_error(origin, item, message, 'E0340'))
                    if fetch and item.local_path != '':
                        let relative = from_folder(project.root, added.root)
                        let entry = LockEntry { version: added.version, has_version: added.has_version,
                                                source: `path+{relative}`, checksum: '', repository: '' }
                        resolved.local.set(name, entry)
                    queue.append(added)
    return Ok(None)

export record FetchResolution:
    entries: map[string, LockEntry]
    manifests: map[string, ProjectManifest]
    missing: Option[GitRequest]
    stale: list[string]
    warnings: set[string]

export fn resolve_fetch_roots(project: ProjectManifest, roots: list[ProjectManifest],
                              lock: map[string, LockEntry], verified: set[string], locked: bool, verify_registry: bool = true,
                              replacement: Option[ProjectManifest] = None) -> Result[FetchResolution, SourceFailure]:
    let resolved = PackageResolution()
    let owners: map[string, string] = {}
    for member in roots:
        if member.name != '':
            owners.set(member.name, canonical_path(member.root) ?? member.root)
    try visit_dependencies(resolved, project, roots, lock, owners, verified, fetch=true, verify_registry=verify_registry, allow_unlocked=not locked,
                           replacement=replacement)
    for name in resolved.remote.keys():
        let entry = resolved.remote.get(name)
        if entry is LockEntry and not resolved.stale.contains(name):
            resolved.local.set(name, entry)
    return Ok(FetchResolution { entries: resolved.local, manifests: resolved.available, missing: resolved.missing_remote, stale: resolved.stale.values(), warnings: resolved.warnings })
