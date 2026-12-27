# Materialize a pinned Git dependency using raw blobs rather than a checkout.
import std.files.fs as fs
import std.files.path as path
import std.formats.encoding as encoding
from compiler_diagnostics import SourceFailure
from package_git_source import git_url_problem
from package_git_tree import git_tree_checksum
from project_lock import cache_leaf
from project_manifest import manifest_failure
from project_paths import xdg_directory

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn mkdtemp(pattern: ptr[byte]) -> cstring
extern 'C' fn chmod(filename: string, mode: int32) -> int32
extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn sigilc_git_run(arguments: ptr[byte], count: int64, size: int64, input: string, output: string) -> int32

record BlobEntry:
    mode: string
    name: string
    oid: string

record Repository:
    url: string
    commit: string
    subtree: string

export record PinnedGit:
    name: string
    source: string
    checksum: string

fn git_error(source: PinnedGit, message: string) -> SourceFailure:
    return manifest_failure('sigil.lock', `cannot fetch package '{source.name}': {message}`, code='E0342')

fn hex_oid(text: string) -> bool:
    if text.len() not in [40, 64]:
        return false
    for letter in text:
        if not (c'0' <= letter <= c'9' or c'a' <= letter <= c'f'):
            return false
    return true

fn decode_subtree(source: PinnedGit, value: string) -> Result[string, SourceFailure]:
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

fn repository(source: PinnedGit) -> Result[Repository, SourceFailure]:
    let pinned = source.source
    let marker = pinned.find_last('#')
    if marker is not int64 or not pinned.starts_with('git+'):
        return Err(git_error(source, 'invalid locked Git source'))
    let commit = pinned.slice(marker + 1, pinned.len())
    if not hex_oid(commit):
        return Err(git_error(source, 'invalid locked Git commit'))
    let parts = pinned.slice(4, marker).split('?')
    let url = parts.get(0)
    if git_url_problem(url) is not None:
        return Err(git_error(source, 'invalid locked Git URL'))
    let subtree = ''
    if parts.len() > 1:
        for field in parts.get(1).split('&'):
            if field.starts_with('folder='):
                subtree := try decode_subtree(source, field.slice(7, field.len()))
    return Ok(Repository { url: url, commit: commit, subtree: subtree })

fn valid_name(name: string) -> bool:
    if name == '' or path.is_absolute(name) or name.contains('\0'):
        return false
    for part in name.split('/'):
        if part in ['', '.', '..'] or part.lower() == '.git':
            return false
    return true

fn temporary_folder(parent: string, source: PinnedGit) -> Result[string, SourceFailure]:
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

fn invoke_git(arguments: list[string], input: string, output: string, source: PinnedGit) -> Result[int32, SourceFailure]:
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

fn git(source: PinnedGit, work: string, operation: string, args: list[string],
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

fn entries(source: PinnedGit, raw: list[byte]) -> Result[list[BlobEntry], Error]:
    let text = try encoding.from_utf8(raw)
    let result: list[BlobEntry] = []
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
        if mode == '120000':
            return Err(git_error(source, `native materialization of symlink '{name}' is not supported yet`))
        if kind != 'blob' or mode not in ['100644', '100755']:
            return Err(git_error(source, `unsupported Git tree entry '{name}'`))
        result.append(BlobEntry { mode: mode, name: name, oid: fields.get(2) })
    return Ok(result)

fn write_blob(source: PinnedGit, stage: string, entry: BlobEntry, content: list[byte]) -> Result[None, Error]:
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

fn next_header(source: PinnedGit, response: list[byte], offset: int64, oid: string) -> Result[tuple[int64, int64], Error]:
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

fn write_batch(source: PinnedGit, stage: string, blobs: list[BlobEntry], data: list[byte]) -> Result[None, Error]:
    let offset: int64 = 0
    for blob in blobs:
        let (start, size) = try next_header(source, data, offset, blob.oid)
        let content: list[byte] = []
        for index in start..(start + size):
            content.append(data.get(index))
        try write_blob(source, stage, blob, content)
        offset := start + size + 1
    if offset != data.len():
        return Err(git_error(source, 'unexpected data after Git blobs'))
    return Ok(None)

fn export_tree(source: PinnedGit, repo: Repository, work: string, stage: string) -> Result[None, Error]:
    let mirror = path.join(work, 'repository.git')
    let _ = try git(source, work, 'init', ['init', '--bare', '--quiet', '--', mirror])
    let _ = try git(source, work, 'fetch',
                          ['--git-dir', mirror, 'fetch', '--quiet', '--force', '--prune', '--', repo.url,
                           '+refs/heads/*:refs/heads/*', '+refs/tags/*:refs/tags/*'])
    let ref = repo.subtree == '' ? ''.join([repo.commit, '^{commit}']) : `{repo.commit}:{repo.subtree}`
    if repo.subtree != '':
        let kind = try git(source, work, 'cat-file', ['--git-dir', mirror, 'cat-file', '-t', ref])
        if encoding.from_utf8_lossy(kind).trim() != 'tree':
            return Err(git_error(source, 'the requested folder is not a Git tree'))
    let listing = try git(source, work, 'ls-tree',
                               ['--git-dir', mirror, 'ls-tree', '-r', '-z', '--full-tree', '--end-of-options', ref])
    let blobs = try entries(source, listing)
    let ids: list[string] = []
    for blob in blobs:
        ids.append(`{blob.oid}\n`)
    let bytes = try git(source, work, 'cat-file', ['--git-dir', mirror, 'cat-file', '--batch'],
                             input=encoding.utf8(''.join(ids)))
    return write_batch(source, stage, blobs, bytes)

fn publish_tree(source: PinnedGit, stage: string, target: string) -> Result[None, Error]:
    let actual = try git_tree_checksum(stage)
    if actual != source.checksum:
        let message = `checksum changed: sigil.lock has {source.checksum}, the fetched files have {actual}`
        return Err(git_error(source, message))
    unsafe:
        if rename(stage, target) == 0:
            return Ok(None)
    # A concurrent fetch may already have installed the same regular cache directory.
    let details = try fs.info(target, follow=false)
    if details.kind != 'directory' or (try git_tree_checksum(target)) != source.checksum:
        return Err(git_error(source, `could not publish the verified cache tree at '{target}'`))
    return Ok(None)

fn fetch_tree(source: PinnedGit, repo: Repository, work: string, target: string) -> Result[None, Error]:
    let stage = path.join(work, 'tree')
    try fs.make_dir(stage)
    try export_tree(source, repo, work, stage)
    return publish_tree(source, stage, target)

export fn materialize(source: PinnedGit) -> Result[None, Error]:
    let repo = try repository(source)
    let cache = xdg_directory('XDG_CACHE_HOME', '.cache')
    let leaf = cache_leaf(source.checksum)
    if cache is not string or leaf is not string:
        return Err(git_error(source, 'cannot name the package cache tree'))
    let parent = path.join(cache, 'sigil/src')
    try fs.make_dir(parent, parents=true)
    let work = try temporary_folder(parent, source)
    let result = fetch_tree(source, repo, work, path.join(parent, leaf))
    let _ = fs.remove_dir(work, recursive=true)
    return result
