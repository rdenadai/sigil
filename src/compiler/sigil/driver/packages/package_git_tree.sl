# The byte stream is the lock-format contract of tree_checksum in src/packages/git.py.
# The digest itself uses OpenSSL EVP, which the runtime also links for its optional libraries.
import std.files.fs as fs
import std.files.path as path
import std.formats.encoding as encoding
from compiler_diagnostics import SourceFailure
from project_manifest import manifest_failure

extern 'C' fn EVP_MD_CTX_new() -> ptr[byte]
extern 'C' fn EVP_MD_CTX_free(ctx: ptr[byte]) -> None
extern 'C' fn EVP_sha256() -> ptr[byte]
extern 'C' fn EVP_DigestInit_ex(ctx: ptr[byte], algorithm: ptr[byte], engine: ptr[byte]) -> int32
extern 'C' fn EVP_DigestUpdate(ctx: ptr[byte], bytes: ptr[byte], length: int64) -> int32
extern 'C' fn EVP_DigestFinal_ex(ctx: ptr[byte], bytes: ptr[byte], size: ptr[int32]) -> int32
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], length: int64) -> int64
extern 'C' fn open(filename: string, flags: int32, ...) -> int32
extern 'C' fn close(descriptor: int32) -> int32

const CHUNK: int64 = 65536
const SHA256_BYTES: int64 = 32

fn tree_error(filename: string, message: string) -> SourceFailure:
    return manifest_failure(filename, message, code='E0342')

fn crypto_error() -> SourceFailure:
    return tree_error('sigil.lock', 'the system SHA-256 provider could not hash the package')

fn digest_update(ctx: ptr[byte], memory: ptr[byte], data: list[byte]) -> Result[None, SourceFailure]:
    unsafe:
        let offset: int64 = 0
        loop offset < data.len():
            let length = min(CHUNK, data.len() - offset)
            for index in 0..length:
                memory.offset(index).write(data.get(offset + index))
            if EVP_DigestUpdate(ctx, memory, length) != 1:
                return Err(crypto_error())
            offset += length
    return Ok(None)

fn digest_finish(ctx: ptr[byte], memory: ptr[byte]) -> Result[list[byte], SourceFailure]:
    unsafe:
        let size = ptr[int32](memory.offset(64))
        if EVP_DigestFinal_ex(ctx, memory, size) != 1 or size.read() != int32(SHA256_BYTES):
            return Err(crypto_error())
        let result: list[byte] = []
        for index in 0..SHA256_BYTES:
            result.append(memory.offset(index).read())
        return Ok(result)

fn digest_descriptor(ctx: ptr[byte], memory: ptr[byte], descriptor: int32, filename: string) -> Result[list[byte], SourceFailure]:
    unsafe:
        if EVP_DigestInit_ex(ctx, EVP_sha256(), ptr[byte]()) != 1:
            return Err(crypto_error())
        let length = read(descriptor, memory, CHUNK)
        loop length > 0:
            if EVP_DigestUpdate(ctx, memory, length) != 1:
                return Err(crypto_error())
            length := read(descriptor, memory, CHUNK)
        if length < 0:
            return Err(tree_error(filename, `could not read '{filename}' for SHA-256`))
        return digest_finish(ctx, memory)

fn digest_file(ctx: ptr[byte], memory: ptr[byte], filename: string) -> Result[list[byte], SourceFailure]:
    unsafe:
        let descriptor = sigilc_open_regular(filename, 0)
        if descriptor < 0:
            return Err(tree_error(filename, `could not open cached package file '{filename}'`))
        let result = digest_descriptor(ctx, memory, descriptor, filename)
        let _ = close(descriptor)
        return result

fn digest_content(ctx: ptr[byte], memory: ptr[byte], value: list[byte]) -> Result[list[byte], SourceFailure]:
    unsafe:
        if EVP_DigestInit_ex(ctx, EVP_sha256(), ptr[byte]()) != 1:
            return Err(crypto_error())
    try digest_update(ctx, memory, value)
    return digest_finish(ctx, memory)

fn ignore_git_directory(relative: string) -> bool:
    let parts = relative.split('/')
    for index in 0..(parts.len() - 1):
        if parts.get(index) == '.git':
            return true
    return false

fn append_entry(state: ptr[byte], memory: ptr[byte], relative: string, mode: string,
                digest: list[byte]) -> Result[None, SourceFailure]:
    let name = encoding.utf8(relative)
    let length = name.len()
    if length > 4294967295:
        return Err(tree_error(relative, 'package entry name is too long for the lock checksum'))
    try digest_update(state, memory,
                      [byte(length >> 24 & 255), byte(length >> 16 & 255), byte(length >> 8 & 255), byte(length & 255)])
    try digest_update(state, memory, name)
    try digest_update(state, memory, encoding.utf8(mode))
    try digest_update(state, memory, digest)
    return Ok(None)

fn checksum(folder: string, state: ptr[byte], entry: ptr[byte], memory: ptr[byte]) -> Result[string, Error]:
    unsafe:
        if EVP_DigestInit_ex(state, EVP_sha256(), ptr[byte]()) != 1:
            return Err(crypto_error())
    for filename in try fs.walk(folder):
        let relative = path.relative(filename, folder)
        if relative is not string or relative.starts_with('../') or relative == '..':
            return Err(tree_error(filename, 'package entry is outside the cache tree'))
        if ignore_git_directory(relative):
            continue
        let details = try fs.info(filename, follow=false)
        if details.kind == 'directory':
            continue
        if details.kind == 'file':
            let payload = try digest_file(entry, memory, filename)
            let mode = (details.mode & 64) == 0 ? 'F644' : 'F755'
            try append_entry(state, memory, relative, mode, payload)
        else if details.kind == 'link':
            # git materialization stores symlinks as links. Hash the stored target, without opening it.
            let target = try fs.read_link(filename)
            if path.name(relative) == '.git' and fs.is_dir(filename):
                continue
            let payload = try digest_content(entry, memory, encoding.utf8(target))
            try append_entry(state, memory, relative, 'L000', payload)
        else:
            return Err(tree_error(filename, `cannot hash package entry of kind '{details.kind}'`))
    return Ok(`sha256v2:{encoding.hex(try digest_finish(state, memory))}`)

export fn git_tree_checksum(folder: string) -> Result[string, Error]:
    unsafe:
        let state = EVP_MD_CTX_new()
        let entry = EVP_MD_CTX_new()
        let memory = calloc(CHUNK, 1)
        let result = state.is_null() or entry.is_null() or memory.is_null() ? Err(crypto_error()) :
                     checksum(folder, state, entry, memory)
        EVP_MD_CTX_free(state)
        EVP_MD_CTX_free(entry)
        free(memory)
        return result

export fn sha256_bytes(bytes: list[byte]) -> Result[string, Error]:
    unsafe:
        let ctx = EVP_MD_CTX_new()
        let memory = calloc(CHUNK, 1)
        if ctx.is_null() or memory.is_null():
            EVP_MD_CTX_free(ctx)
            free(memory)
            return Err(crypto_error())
        let digest = digest_content(ctx, memory, bytes)
        EVP_MD_CTX_free(ctx)
        free(memory)
        return Ok(encoding.hex(try digest))

export fn package_sha256(text: string) -> Result[string, Error]:
    return sha256_bytes(encoding.utf8(text))

# Open the executable inode through procfs even when its installed path has been replaced.
export fn compiler_sha256() -> Result[string, Error]:
    let filename = '/proc/self/exe'
    unsafe:
        let descriptor = open(filename, 0)
        if descriptor < 0:
            return Err(tree_error(filename, 'could not open the running compiler'))
        let ctx = EVP_MD_CTX_new()
        let memory = calloc(CHUNK, 1)
        let digest = ctx.is_null() or memory.is_null() ? Err(crypto_error()) : digest_descriptor(ctx, memory, descriptor, filename)
        let _ = close(descriptor)
        EVP_MD_CTX_free(ctx)
        free(memory)
        return Ok(encoding.hex(try digest))
