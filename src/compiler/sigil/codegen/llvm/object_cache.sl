import std.files.fs as fs
import std.files.path as path
import std.formats.encoding as encoding
import std.system.env as env
from codegen_llvm import llvm_cache_target
from package_git_tree import compiler_sha256, package_sha256, sha256_bytes
from project_paths import xdg_directory
from source_unit import CompileUnit

extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32
extern 'C' fn mkdtemp(pattern: ptr[byte]) -> cstring
extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn sigilc_open_regular(filename: string, require_owner: int32) -> int32
extern 'C' fn read(descriptor: int32, memory: ptr[byte], count: int64) -> int64
extern 'C' fn close(descriptor: int32) -> int32

const OBJECT_LIMIT: int64 = 67108864
const HEADER_BYTES: int64 = 65
const READ_CHUNK: int64 = 65536

# The device and inode identify the loaded image, without using its process-specific address.
fn llvm_images() -> Option[string]:
    let mappings = match fs.read_text('/proc/self/maps'):
        Ok(text) => text
        Err(_) => ''
    let images: list[string] = []
    for line in mappings.split('\n'):
        let start = line.find('/')
        if start is not int64:
            continue
        let image = line.slice(start, line.len())
        if not path.name(image).starts_with('libLLVM'):
            continue
        let attributes: list[string] = []
        for field in line.slice(0, start).split(' '):
            if field != '':
                attributes.append(field)
        if attributes.len() != 5 or not attributes.get(1).contains('x'):
            continue
        let info = match fs.info(image, follow=false):
            Ok(details) => details.kind == 'file' ? details : None
            Err(_) => None
        if info is not fs.FileInfo:
            return None
        images.append(`{attributes.get(3)}:{attributes.get(4)}:{info.size}:{info.modified_ms}:{image}`)
    if images.len() == 0:
        return None
    images.sort()
    return '\n'.join(images)

fn append_part(parts: list[string], value: string) -> None:
    parts.append(`{value.len()}:`)
    parts.append(value)

fn fingerprint(units: list[CompileUnit], optimized: bool, images: string, target: string) -> Result[string, Error]:
    let parts: list[string] = ['sigil-object-v1\n']
    append_part(parts, try compiler_sha256())
    append_part(parts, target)
    append_part(parts, images)
    append_part(parts, optimized ? 'optimized' : 'unoptimized')
    for unit in units:
        append_part(parts, unit.filename)
        append_part(parts, unit.analysis.module_name)
        append_part(parts, '\n'.join(unit.source))
    return package_sha256(''.join(parts))

export fn object_cache_file(units: list[CompileUnit], optimized: bool, target: string = '') -> Option[string]:
    if (env.get('LD_PRELOAD') ?? '') != '' or (env.get('LD_AUDIT') ?? '') != '':
        return None
    let cache = xdg_directory('XDG_CACHE_HOME', '.cache')
    if cache is not string:
        return None
    let images = llvm_images()
    # The object of a build for another target is another object, so the name of
    # the target belongs to the name of the entry.
    let name_of_target = target == '' ? llvm_cache_target() : target
    if images is not string or name_of_target == '':
        return None
    return match fingerprint(units, optimized, images, name_of_target):
        Ok(name) => path.join(path.join(cache, 'sigil/native-build/objects-v1'), name)
        Err(_) => None

fn read_entry(descriptor: int32, memory: ptr[byte]) -> Option[list[byte]]:
    unsafe:
        let bytes: list[byte] = []
        let length = read(descriptor, memory, READ_CHUNK)
        loop length > 0 and bytes.len() + length <= OBJECT_LIMIT + HEADER_BYTES:
            for index in 0..length:
                bytes.append(memory.offset(index).read())
            length := read(descriptor, memory, READ_CHUNK)
        return length == 0 ? bytes : None

fn cache_entry(filename: string) -> Option[list[byte]]:
    unsafe:
        let descriptor = sigilc_open_regular(filename, 1)
        if descriptor < 0:
            return None
        let memory = calloc(READ_CHUNK, 1)
        let data = memory.is_null() ? None : read_entry(descriptor, memory)
        free(memory)
        let _ = close(descriptor)
        return data

export fn restore_object(filename: string, destination: string) -> bool:
    let entry = cache_entry(filename)
    if entry is not list[byte] or entry.len() <= HEADER_BYTES or entry.get(64) != b'\n':
        return false
    let header: list[byte] = []
    for index in 0..64:
        header.append(entry.get(index))
    let bytes: list[byte] = []
    for index in HEADER_BYTES..entry.len():
        bytes.append(entry.get(index))
    let digest = match sha256_bytes(bytes):
        Ok(value) => value
        Err(_) => ''
    if digest == '' or digest != encoding.from_utf8_lossy(header):
        return false
    return match fs.write_bytes(destination, bytes):
        Ok(_) => true
        Err(_) => false

fn stage_folder(parent: string) -> Option[string]:
    let pattern = path.join(parent, '.object-XXXXXX')
    let size = encoding.utf8(pattern).len() + 1
    unsafe:
        let memory = calloc(size, 1)
        if memory.is_null():
            return None
        let _ = snprintf(memory, size, '%s', pattern)
        let folder = mkdtemp(memory)
        let created = folder.is_null() ? '' : string(folder)
        free(memory)
        return created == '' ? None : created

fn publish_entry(stage: string, filename: string, bytes: list[byte]) -> Result[None, Error]:
    let checksum = try sha256_bytes(bytes)
    let data = encoding.utf8(`{checksum}\n`)
    for byte_value in bytes:
        data.append(byte_value)
    let staged = path.join(stage, 'entry')
    try fs.write_bytes(staged, data)
    try fs.set_mode(staged, 384)
    unsafe:
        let _ = rename(staged, filename)
    return Ok(None)

fn store_entry(filename: string, object_file: string) -> Result[None, Error]:
    let info = try fs.info(object_file, follow=false)
    if info.kind != 'file' or info.size == 0 or info.size > OBJECT_LIMIT:
        return Ok(None)
    let bytes = try fs.read_bytes(object_file)
    if bytes.len() > OBJECT_LIMIT:
        return Ok(None)
    let parent = path.parent(filename)
    try fs.make_dir(parent, parents=true)
    let stage = stage_folder(parent)
    if stage is string:
        let _ = publish_entry(stage, filename, bytes)
        let _ = fs.remove_dir(stage, recursive=true)
    return Ok(None)

export fn remember_object(filename: string, object_file: string) -> None:
    let _ = store_entry(filename, object_file)
