# Materialize a pinned Git dependency using raw blobs rather than a checkout.
import std.files.fs as fs
import std.files.path as path
import std.formats.encoding as encoding
from std.files.io import File, IoError, IoReason
from compiler_diagnostics import SourceFailure
from package_git_source import git_url_problem
from package_git_tree import git_tree_checksum, package_sha256
from package_versions import release_after, release_version, version_matches
from project_lock import OLD_CHECKSUM, cache_leaf
from project_manifest import manifest_failure
from project_paths import xdg_directory

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn mkdtemp(pattern: ptr[byte]) -> cstring
extern 'C' fn chmod(filename: string, mode: int32) -> int32
extern 'C' fn close(descriptor: int32) -> int32
extern 'C' fn flock(descriptor: int32, operation: int32) -> int32
extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn sigilc_publish_test(executable: string, build: string, tree: string) -> int32
extern 'C' fn sigilc_git_run(arguments: ptr[byte], count: int64, size: int64, input: string, output: string) -> int32

const LOCK_EX: int32 = 2

record BlobEntry:
    mode: string
    name: string
    oid: string

record TreeLink:
    name: string
    target: string

record Repository:
    url: string
    reference: string
    subtree: string
    version: string

export record GitRequest:
    name: string
    source: string
    checksum: string
    ranges: list[string] = []
    repository: string = ''
    version: string = ''
    index_url: string = ''
    manifest: string = 'sigil.lock'
    line: int64 = 0

record CommitChoice:
    commit: string
    version: string

export record FetchedGit:
    source: string
    checksum: string
    version: string

fn git_error(source: GitRequest, message: string) -> SourceFailure:
    return manifest_failure('sigil.lock', `cannot fetch package '{source.name}': {message}`, code='E0342')

fn hex_oid(text: string) -> bool:
    if text.len() not in [40, 64]:
        return false
    for letter in text:
        if not (c'0' <= letter <= c'9' or c'a' <= letter <= c'f'):
            return false
    return true

fn decode_subtree(source: GitRequest, value: string) -> Result[string, SourceFailure]:
    let bytes: list[byte] = []
    let raw = encoding.utf8(value)
    let at: int64 = 0
    loop at < raw.len():
        let octet = raw.get(at)
        if octet == b'%':
            if at + 2 >= raw.len():
                return Err(git_error(source, 'invalid encoded package folder'))
            let pair = encoding.from_utf8_lossy([raw.get(at + 1), raw.get(at + 2)])
            let decoded = encoding.from_hex(pair)
            let converted = match decoded:
                Ok(data) => Ok(data.get(0))
                Err(_) => Err(git_error(source, 'invalid encoded package folder'))
            bytes.append(try converted)
            at += 3
        else:
            bytes.append(octet)
            at += 1
    return match encoding.from_utf8(bytes):
        Ok(text) => valid_name(text) ? Ok(text) : Err(git_error(source, 'invalid package folder'))
        Err(_) => Err(git_error(source, 'invalid package folder'))

fn repository(source: GitRequest) -> Result[Repository, SourceFailure]:
    let full = source.source
    let reference = ''
    let unpinned = full
    if not full.starts_with('git+'):
        return Err(git_error(source, 'invalid Git source'))
    if source.checksum != '':
        let marker = full.find_last('#')
        if marker is not int64:
            return Err(git_error(source, 'invalid locked Git source'))
        reference := full.slice(marker + 1, full.len())
        if not hex_oid(reference):
            return Err(git_error(source, 'invalid locked Git commit'))
        unpinned := full.slice(0, marker)
    let spec = unpinned.slice(4, unpinned.len())
    let parameter = spec.find('?')
    let url = parameter is int64 ? spec.slice(0, parameter) : spec
    if git_url_problem(url) is not None:
        return Err(git_error(source, 'invalid Git URL'))
    let selector = parameter is int64 ? spec.slice(parameter + 1, spec.len()) : ''
    let subtree = ''
    if selector.starts_with('folder='):
        let end = selector.find('&') ?? selector.len()
        subtree := try decode_subtree(source, selector.slice(7, end))
        selector := end == selector.len() ? '' : selector.slice(end + 1, selector.len())
    let version = ''
    if reference == '':
        if selector.starts_with('rev=') and selector.len() > 4:
            reference := selector.slice(4, selector.len())
        else if selector.starts_with('tag=') and selector.len() > 4:
            let tag = selector.slice(4, selector.len())
            reference := `refs/tags/{tag}`
            if tag.starts_with('v') and release_version(tag.slice(1, tag.len())):
                version := tag.slice(1, tag.len())
        else if selector != '' or source.ranges.len() == 0:
            return Err(git_error(source, 'invalid Git selector'))
    return Ok(Repository { url: url, reference: reference, subtree: subtree, version: version })

fn valid_name(name: string) -> bool:
    if name == '' or path.is_absolute(name) or name.contains('\0'):
        return false
    for part in name.split('/'):
        if part in ['', '.', '..'] or part.lower() == '.git':
            return false
    return true

fn temporary_folder(parent: string, source: GitRequest) -> Result[string, SourceFailure]:
    let pattern = path.join(parent, '.fetch-XXXXXX')
    let size = encoding.utf8(pattern).len() + 1
    unsafe:
        let memory = calloc(size, 1)
        if not memory.is_null():
            let _ = snprintf(memory, size, '%s', pattern)
            let created = mkdtemp(memory)
            let folder = created.is_null() ? '' : string(created)
            free(memory)
            if folder != '':
                return Ok(folder)
    return Err(git_error(source, `could not create a temporary directory in '{parent}'`))

fn invoke_git(arguments: list[string], input: string, output: string, source: GitRequest) -> Result[int32, SourceFailure]:
    let packed = encoding.utf8(`{'\0'.join(arguments)}\0`)
    unsafe:
        let memory = calloc(packed.len(), 1)
        if memory.is_null():
            return Err(git_error(source, 'could not allocate Git arguments'))
        for index in 0..packed.len():
            memory.offset(index).write(packed.get(index))
        let status = sigilc_git_run(memory, arguments.len(), packed.len(), input, output)
        free(memory)
        return Ok(status)

fn git(source: GitRequest, work: string, operation: string, args: list[string],
       input: Option[list[byte]] = None) -> Result[list[byte], Error]:
    let command = ['-c', 'protocol.ext.allow=never', '-c', 'protocol.fd.allow=never',
                   '-c', 'core.autocrlf=false', '-c', 'http.followRedirects=false']
    for argument in args:
        command.append(argument)
    let stdin = input is None ? '' : path.join(work, 'stdin')
    let stdout = path.join(work, 'stdout')
    if input is list[byte]:
        try fs.write_bytes(stdin, input)
    let status = try invoke_git(command, stdin, stdout, source)
    if status < 0:
        return Err(git_error(source, `cannot run git {operation}`))
    if status != 0:
        return Err(git_error(source, `git {operation} failed with exit status {status}`))
    return Ok(try fs.read_bytes(stdout))


fn mirror_path(source: GitRequest, url: string) -> Result[string, Error]:
    let cache = xdg_directory('XDG_CACHE_HOME', '.cache')
    if cache is not string:
        return Err(git_error(source, 'cannot name the Git mirror cache'))
    let parent = path.join(cache, 'sigil/git')
    let digest = try package_sha256(url)
    return match fs.make_dir(parent, parents=true):
        Ok(_) => Ok(path.join(parent, digest))
        Err(problem) => Err(git_error(source, problem.message))

fn close_new_lock(file: File, filename: string) -> Result[None, IoError]:
    let restricted = fs.set_mode(filename, 384)
    let closed = file.close()
    try restricted
    return closed

fn open_mirror_lock(source: GitRequest, mirror: string) -> Result[int32, Error]:
    let filename = `{mirror}.lock`
    let created = fs.create_new(filename)
    let closed = match created:
        Ok(file) => close_new_lock(file, filename)
        Err(_) => Ok(None)
    try closed
    unsafe:
        let descriptor = sigilc_open_regular(filename, 1)
        if descriptor < 0:
            return Err(git_error(source, `could not open Git mirror lock '{filename}'`))
        if flock(descriptor, LOCK_EX) != 0:
            let _ = close(descriptor)
            return Err(git_error(source, `could not lock Git mirror '{mirror}'`))
        return Ok(descriptor)

fn initialize_mirror(source: GitRequest, work: string, mirror: string) -> Result[None, Error]:
    let regular = match fs.info(mirror, follow=false):
        Ok(details) => details.kind == 'directory'
        Err(issue) => issue.reason == IoReason.NotFound
    if not regular:
        return Err(git_error(source, `Git mirror '{mirror}' is not a directory`))
    let head = match fs.info(path.join(mirror, 'HEAD'), follow=false):
        Ok(details) => details.kind == 'file' ? 'present' : 'invalid'
        Err(issue) => issue.reason == IoReason.NotFound ? 'missing' : 'invalid'
    if head == 'invalid':
        return Err(git_error(source, `Git mirror '{mirror}' has an invalid HEAD`))
    if head == 'missing':
        let _ = try git(source, work, 'init', ['init', '--bare', '--quiet', '--', mirror])
    return Ok(None)

fn entries(source: GitRequest, raw: list[byte]) -> Result[list[BlobEntry], Error]:
    let text = try encoding.from_utf8(raw)
    let result: list[BlobEntry] = []
    let names: set[string] = {}
    for line in text.split('\0'):
        if line == '':
            continue
        let separator = line.find('\t')
        if separator is not int64:
            return Err(git_error(source, 'invalid Git tree listing'))
        let fields = line.slice(0, separator).split(' ')
        let name = line.slice(separator + 1, line.len())
        if fields.len() != 3 or not valid_name(name) or not hex_oid(fields.get(2)):
            return Err(git_error(source, 'invalid Git tree entry'))
        let kind = fields.get(1)
        let mode = fields.get(0)
        if kind == 'commit' and mode == '160000':
            continue
        if kind != 'blob' or mode not in ['100644', '100755', '120000']:
            return Err(git_error(source, `unsupported Git tree entry '{name}'`))
        if not names.add(name):
            return Err(git_error(source, `duplicate Git tree entry '{name}'`))
        result.append(BlobEntry { mode: mode, name: name, oid: fields.get(2) })
    for entry in result:
        let parents = entry.name.split('/')
        let _ = parents.pop()
        loop parents.len() > 0:
            if names.contains('/'.join(parents)):
                return Err(git_error(source, `Git tree entry '{entry.name}' goes through a file or symlink`))
            let _ = parents.pop()
    return Ok(result)

fn write_blob(source: GitRequest, stage: string, entry: BlobEntry, content: list[byte]) -> Result[None, Error]:
    let filename = path.join(stage, entry.name)
    try fs.make_dir(path.parent(filename), parents=true)
    let file = try fs.create_new(filename)
    let written = file.write_bytes(content)
    let closed = file.close()
    try written
    try closed
    unsafe:
        if entry.mode == '100755' and chmod(filename, 493) != 0:
            return Err(git_error(source, `could not set the executable mode on '{entry.name}'`))
    return Ok(None)

fn blob_size(text: string, limit: int64) -> int64:
    if text == '':
        return -1
    let size: int64 = 0
    for letter in text:
        let digit = int64(letter) - int64(c'0')
        if digit < 0 or digit > 9 or digit > limit or size > (limit - digit) // 10:
            return -1
        size := size * 10 + digit
    return size

fn next_header(source: GitRequest, response: list[byte], offset: int64, oid: string) -> Result[tuple[int64, int64], Error]:
    let end = offset
    loop end < response.len() and response.get(end) != b'\n':
        if end - offset > 96:
            return Err(git_error(source, 'invalid Git blob header'))
        end += 1
    if end == response.len():
        return Err(git_error(source, 'incomplete Git blob header'))
    let header: list[byte] = []
    for index in offset..end:
        header.append(response.get(index))
    let fields = (try encoding.from_utf8(header)).split(' ')
    if fields.len() != 3 or fields.get(0) != oid or fields.get(1) != 'blob':
        return Err(git_error(source, 'unexpected Git blob header'))
    let size = blob_size(fields.get(2), response.len())
    let start = end + 1
    if size < 0 or size >= response.len() - start or response.get(start + size) != b'\n':
        return Err(git_error(source, 'incomplete or invalid Git blob'))
    return Ok((start, size))

# A stored path must stay in the private tree even when a component is followed by '..'.
fn safe_link(entry: TreeLink, links: set[string]) -> bool:
    if entry.target == '' or path.is_absolute(entry.target) or entry.target.contains('\0'):
        return false
    let parents = entry.name.split('/')
    let _ = parents.pop()
    for part in entry.target.split('/'):
        if links.contains('/'.join(parents)):
            return false
        if part == '..':
            if parents.len() == 0:
                return false
            let _ = parents.pop()
        else if part != '' and part != '.':
            parents.append(part)
    return true

fn build_links(source: GitRequest, stage: string, links: list[TreeLink]) -> Result[None, Error]:
    let names: set[string] = {}
    for entry in links:
        names.add(entry.name)
    for entry in links:
        if not safe_link(entry, names):
            return Err(git_error(source, `cannot extract '{entry.name}': its link '{entry.target}' leaves the package or traverses another symlink`))
        let filename = path.join(stage, entry.name)
        try fs.make_dir(path.parent(filename), parents=true)
        try fs.make_link(entry.target, filename)
    return Ok(None)

fn write_batch(source: GitRequest, stage: string, blobs: list[BlobEntry], data: list[byte]) -> Result[None, Error]:
    let offset: int64 = 0
    let links: list[TreeLink] = []
    for blob in blobs:
        let (start, size) = try next_header(source, data, offset, blob.oid)
        let content: list[byte] = []
        for index in start..(start + size):
            content.append(data.get(index))
        if blob.mode == '120000':
            links.append(TreeLink { name: blob.name, target: try encoding.from_utf8(content) })
        else:
            try write_blob(source, stage, blob, content)
        offset := start + size + 1
    if offset != data.len():
        return Err(git_error(source, 'unexpected data after Git blobs'))
    return build_links(source, stage, links)

fn matches_ranges(version: string, ranges: list[string]) -> bool:
    for constraint in ranges:
        if not version_matches(version, constraint):
            return false
    return true

fn highest_release(source: GitRequest, work: string, mirror: string) -> Result[string, Error]:
    let listing = try git(source, work, 'for-each-ref',
                          ['--git-dir', mirror, 'for-each-ref', '--format=%(refname:strip=2)', 'refs/tags'])
    let selected = ''
    for tag in (try encoding.from_utf8(listing)).split('\n'):
        if tag.starts_with('v'):
            let version = tag.slice(1, tag.len())
            if release_after(version, selected) and matches_ranges(version, source.ranges):
                selected := version
    if selected == '':
        let constraints = ', '.join(source.ranges)
        if source.ranges.len() > 1:
            let message = `version conflict for package '{source.name}': no vX.Y.Z tag matches '{constraints}'`
            return Err(manifest_failure(source.manifest, message, line=source.line, code='E0340'))
        return Err(git_error(source, `no vX.Y.Z tag matches '{constraints}'`))
    return Ok(selected)

fn choose_commit(source: GitRequest, repo: Repository, work: string, mirror: string) -> Result[CommitChoice, Error]:
    let version = repo.version
    let reference = repo.reference
    if reference == '':
        version := try highest_release(source, work, mirror)
        reference := `refs/tags/v{version}`
    let requested = ''.join([reference, '^{commit}'])
    let resolved = try git(source, work, 'rev-parse',
                           ['--git-dir', mirror, 'rev-parse', '--verify', '--quiet', '--end-of-options', requested])
    let commit = (try encoding.from_utf8(resolved)).trim()
    if not hex_oid(commit) or (source.checksum != '' and commit != reference):
        return Err(git_error(source, 'Git did not resolve the requested commit'))
    return Ok(CommitChoice { commit: commit, version: version })

fn select_repository_commit(source: GitRequest, repo: Repository, work: string, mirror: string) -> Result[CommitChoice, Error]:
    try initialize_mirror(source, work, mirror)
    if source.checksum != '':
        let cached = choose_commit(source, repo, work, mirror)
        let found: Option[CommitChoice] = match cached:
            Ok(selected) => selected
            Err(_) => None
        if found is CommitChoice:
            return Ok(found)
    let _ = try git(source, work, 'fetch',
                   ['--git-dir', mirror, 'fetch', '--quiet', '--force', '--prune', '--', repo.url,
                    '+refs/heads/*:refs/heads/*', '+refs/tags/*:refs/tags/*'])
    return choose_commit(source, repo, work, mirror)

fn export_tree(source: GitRequest, repo: Repository, work: string, stage: string, mirror: string) -> Result[CommitChoice, Error]:
    let chosen = try select_repository_commit(source, repo, work, mirror)
    let commit = chosen.commit
    let ref = repo.subtree == '' ? commit : `{commit}:{repo.subtree}`
    if repo.subtree != '':
        # Batch lookup distinguishes a missing path from a Git process failure.
        let answer = try git(source, work, 'cat-file', ['--git-dir', mirror, 'cat-file', '--batch-check=%(objecttype)'],
                             input=encoding.utf8(`{ref}\n`))
        let kind = encoding.from_utf8_lossy(answer).trim()
        if kind.ends_with(' missing'):
            return Err(git_error(source, `the repository has no folder '{repo.subtree}' at commit {commit}`))
        if kind != 'tree':
            return Err(git_error(source, `'{repo.subtree}' is a file or a symbolic link in the repository, not a folder`))
    let listing = try git(source, work, 'ls-tree',
                               ['--git-dir', mirror, 'ls-tree', '-r', '-z', '--full-tree', '--end-of-options', ref])
    let blobs = try entries(source, listing)
    let ids: list[string] = []
    for blob in blobs:
        ids.append(`{blob.oid}\n`)
    let bytes = try git(source, work, 'cat-file', ['--git-dir', mirror, 'cat-file', '--batch'],
                             input=encoding.utf8(''.join(ids)))
    try write_batch(source, stage, blobs, bytes)
    return Ok(chosen)

fn publish_tree(source: GitRequest, stage: string, parent: string) -> Result[string, Error]:
    let actual = try git_tree_checksum(stage)
    if source.checksum != '' and not source.checksum.starts_with(OLD_CHECKSUM) and actual != source.checksum:
        if source.index_url != '':
            let problem = `checksum of package '{source.name}' does not match: the index {source.index_url} has {source.checksum}, the fetched files have {actual}`
            return Err(git_error(source, problem))
        let message = `checksum of package '{source.name}' changed: sigil.lock has {source.checksum}, the fetched files have {actual}`
        return Err(git_error(source, message))
    let leaf = cache_leaf(actual)
    if leaf is not string:
        return Err(git_error(source, 'could not name the verified cache tree'))
    let target = path.join(parent, leaf)
    unsafe:
        if rename(stage, target) == 0:
            return Ok(actual)
    # A concurrent fetch may already have installed the same regular cache directory.
    let details = try fs.info(target, follow=false)
    if details.kind != 'directory' or (try git_tree_checksum(target)) != actual:
        return Err(git_error(source, `could not publish the verified cache tree at '{target}'`))
    return Ok(actual)

fn fetch_tree(source: GitRequest, repo: Repository, work: string, parent: string, mirror: string) -> Result[FetchedGit, Error]:
    let stage = path.join(work, 'tree')
    try fs.make_dir(stage)
    let chosen = try export_tree(source, repo, work, stage, mirror)
    let checksum = try publish_tree(source, stage, parent)
    let pinned = source.checksum == '' ? `{source.source}#{chosen.commit}` : source.source
    return Ok(FetchedGit { source: pinned, version: chosen.version, checksum: checksum })

fn fetch_tree_under_lock(source: GitRequest, repo: Repository, work: string, parent: string, mirror: string) -> Result[FetchedGit, Error]:
    let descriptor = try open_mirror_lock(source, mirror)
    let result = fetch_tree(source, repo, work, parent, mirror)
    unsafe:
        let _ = close(descriptor)
    return result

export fn materialize(source: GitRequest) -> Result[FetchedGit, Error]:
    let repo = try repository(source)
    let cache = xdg_directory('XDG_CACHE_HOME', '.cache')
    if cache is not string:
        return Err(git_error(source, 'cannot name the package cache tree'))
    let parent = path.join(cache, 'sigil/src')
    let mirror = try mirror_path(source, repo.url)
    try fs.make_dir(parent, parents=true)
    let staging = path.join(cache, 'sigil/tmp')
    try fs.make_dir(staging, parents=true)
    let work = try temporary_folder(staging, source)
    let result = fetch_tree_under_lock(source, repo, work, parent, mirror)
    let _ = fs.remove_dir(work, recursive=true)
    return result

export record GitIndex:
    commit: string
    content: string

fn index_commit(request: GitRequest, work: string, mirror: string, ref: string) -> Result[string, Error]:
    let requested = ''.join([ref, '^{commit}'])
    let resolved = try git(request, work, 'resolve index',
                           ['--git-dir', mirror, 'rev-parse', '--verify', '--quiet', '--end-of-options', requested])
    let commit = (try encoding.from_utf8(resolved)).trim()
    if not hex_oid(commit):
        return Err(git_error(request, 'Git did not resolve the requested index commit'))
    return Ok(commit)

fn select_index_commit(request: GitRequest, url: string, commit: string, work: string, mirror: string) -> Result[string, Error]:
    try initialize_mirror(request, work, mirror)
    if commit != '':
        let cached = match index_commit(request, work, mirror, commit):
            Ok(resolved) => resolved
            Err(_) => ''
        if cached == commit:
            return Ok(cached)
    let _ = try git(request, work, 'fetch index',
                    ['--git-dir', mirror, 'fetch', '--quiet', '--force', '--', url, '+HEAD:refs/sigil/index'])
    let chosen = try index_commit(request, work, mirror, commit == '' ? 'refs/sigil/index' : commit)
    if commit != '' and chosen != commit:
        return Err(git_error(request, 'Git did not resolve the requested index commit'))
    return Ok(chosen)

fn read_index(request: GitRequest, url: string, commit: string, work: string, mirror: string) -> Result[GitIndex, Error]:
    let chosen = try select_index_commit(request, url, commit, work, mirror)
    let filename = `{request.name}.toml`
    let listing = try git(request, work, 'list index',
                          ['--git-dir', mirror, 'ls-tree', '--end-of-options', chosen, '--', filename])
    if listing.len() == 0:
        return Err(git_error(request, `package '{request.name}' is not in the index {url}`))
    let bytes = try git(request, work, 'read index',
                        ['--git-dir', mirror, 'cat-file', 'blob', `{chosen}:{filename}`])
    let content = try encoding.from_utf8(bytes)
    return Ok(GitIndex { commit: chosen, content: content })

fn read_index_under_lock(request: GitRequest, url: string, commit: string, work: string, mirror: string) -> Result[GitIndex, Error]:
    let descriptor = try open_mirror_lock(request, mirror)
    let result = read_index(request, url, commit, work, mirror)
    unsafe:
        let _ = close(descriptor)
    return result

export fn read_git_index(name: string, url: string, commit: string = '') -> Result[GitIndex, Error]:
    let source = GitRequest { name: name, source: `registry+{url}`, checksum: '' }
    if git_url_problem(url) is not None or not valid_name(name) or name.contains('/') or (commit != '' and not hex_oid(commit)):
        return Err(git_error(source, 'invalid registry index request'))
    let cache = xdg_directory('XDG_CACHE_HOME', '.cache')
    if cache is not string:
        return Err(git_error(source, 'cannot name the index cache'))
    let parent = path.join(cache, 'sigil/src')
    try fs.make_dir(parent, parents=true)
    let mirror = try mirror_path(source, url)
    let work = try temporary_folder(parent, source)
    let result = read_index_under_lock(source, url, commit, work, mirror)
    let _ = fs.remove_dir(work, recursive=true)
    return result

fn git_text(request: GitRequest, work: string, operation: string, args: list[string]) -> Result[string, Error]:
    let output = try git(request, work, operation, args)
    return Ok((try encoding.from_utf8(output)).trim())

export fn package_git_command(name: string, operation: string, args: list[string]) -> Result[string, Error]:
    let request = GitRequest { name: name, source: '', checksum: '' }
    let work = try fs.temp_dir()
    let result = git_text(request, work, operation, args)
    let _ = fs.remove_dir(work, recursive=true)
    return result

export fn run_native_publish_tests(executable: string, build: string, tree: string) -> int32:
    unsafe:
        return sigilc_publish_test(executable, build, tree)
