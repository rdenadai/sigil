import std.files.fs as fs
import std.files.path as path
import std.formats.encoding as encoding
from compiler_diagnostics import Diagnostic, SourceFailure
from project_manifest import ProjectDependency, ProjectManifest, read_package_manifest

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn realpath(filename: ptr[byte], destination: ptr[byte]) -> cstring

# Package identity is the directory the supplied path resolves to on the filesystem.
export fn canonical_path(filename: string) -> Option[string]:
    if filename.contains('\0'):
        return None
    let size = encoding.utf8(filename).len() + 1
    unsafe:
        let buffer = calloc(size, 1)
        if buffer.is_null():
            return None
        let _ = snprintf(buffer, size, '%s', filename)
        let resolved = realpath(buffer, ptr[byte]())
        free(buffer)
        if resolved.is_null():
            return None
        let text = string(resolved)
        free(ptr[byte](resolved))
        return text

export class PackageResolution:
    pub available: map[string, ProjectManifest] = {}
    pub pending: set[string] = {}

fn dependency_error(origin: ProjectManifest, item: ProjectDependency, message: string, code: string) -> SourceFailure:
    let issue = Diagnostic { stage: 'analyzer', code: code, message: message, line: item.line, filename: origin.filename }
    return SourceFailure { message: message, filename: origin.filename, lines: origin.lines, entries: [issue] }

fn from_folder(base: string, folder: string) -> string:
    return path.relative(folder, base) ?? folder

fn selection(manifest: ProjectManifest, base: string) -> string:
    let source = `path+{from_folder(base, manifest.root)}`
    return manifest.version == '' ? source : `{manifest.version} from {source}`

fn source_conflict(origin: ProjectManifest, item: ProjectDependency, wanted: string, chosen: string) -> SourceFailure:
    let message = `version conflict for package '{item.name}': this requires {wanted}, but another requirement chose {chosen}`
    return dependency_error(origin, item, message, 'E0340')

fn choose_path(resolved: PackageResolution, project: ProjectManifest, origin: ProjectManifest, item: ProjectDependency) -> Result[Option[ProjectManifest], SourceFailure]:
    let base = project.root
    let lexical = path.normalize(path.join(origin.root, item.local_path))
    let folder = canonical_path(lexical) ?? lexical
    let relative = from_folder(base, folder)
    let existing = resolved.available.get(item.name)
    if existing is ProjectManifest:
        if existing.root != folder:
            return Err(source_conflict(origin, item, `path+{relative}`, selection(existing, base)))
        return Ok(None)
    if resolved.pending.contains(item.name):
        return Err(source_conflict(origin, item, `path+{relative}`, 'a remote source'))
    if not fs.is_dir(folder):
        let message = `path dependency '{item.name}' not found at '{relative}'`
        return Err(dependency_error(origin, item, message, 'E0343'))
    let manifest = try read_package_manifest(folder, from_folder(base, path.join(folder, 'sigil.toml')))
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

export fn resolve_packages(project: ProjectManifest) -> Result[PackageResolution, SourceFailure]:
    let resolved = PackageResolution()
    let queue = [project]
    let at: int64 = 0
    loop at < queue.len():
        let origin = queue.get(at)
        at += 1
        let names = origin.dependencies.keys()
        names.sort()
        for name in names:
            let item = origin.dependencies.get(name)
            if item is ProjectDependency:
                if item.local_path != '':
                    let added = try choose_path(resolved, project, origin, item)
                    if added is ProjectManifest:
                        queue.append(added)
                else:
                    let existing = resolved.available.get(name)
                    if existing is ProjectManifest:
                        return Err(source_conflict(origin, item, 'a remote source', selection(existing, project.root)))
                    resolved.pending.add(name)
    if project.name != '':
        resolved.available.set(project.name, project)
    return Ok(resolved)
