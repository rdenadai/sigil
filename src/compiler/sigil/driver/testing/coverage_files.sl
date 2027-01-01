# Where a coverage report may go, and how it gets there (SEP-122). A report is written beside its
# destination and renamed over it, never through a link. A report replaces only a file or a folder that
# `sigil test` wrote before.
import std.files.fs as fs
import std.files.io as io
import std.files.path as path
import std.formats.encoding as encoding
from build_workspace import temporary_directory
from codegen_errors import CodegenError
from coverage_options import CoverageOptions, ReportTarget
from property_process import read_bytes

extern 'C' fn rename(source: string, destination: string) -> int32
extern 'C' fn unlink(filename: string) -> int32
extern 'C' fn rmdir(directory: string) -> int32
extern 'C' fn access(filename: string, mode: int32) -> int32
extern 'C' fn readlink(filename: string, buffer: ptr[byte], size: int64) -> int64
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None

export const LCOV_MARK = 'TN:sigil_coverage\n'
export const JSON_MARK = '{\n  "schema": "sigilc.coverage/1"'
const HTML_MARK = '.sigil-coverage'
const HTML_TEXT = 'sigil test --cov\n'

fn refused(destination: string, reason: string) -> CodegenError:
    return CodegenError { message: `cannot write the coverage report '{destination}': {reason}` }

fn kind_of(filename: string) -> string:
    return match fs.info(filename, follow=false):
        Ok(details) => details.kind
        Err(_) => ''

fn is_link(filename: string) -> bool:
    unsafe:
        let buffer = calloc(1, 1)
        let found = not buffer.is_null() and readlink(filename, buffer, 1) >= 0
        free(buffer)
        return found

fn exists(filename: string) -> bool:
    unsafe:
        return access(filename, 0) == 0

# No component of the destination may be a link, below the project or the current folder when it is
# there, and in the whole path otherwise.
fn check_links(destination: string, root: string, folder: string) -> Result[None, CodegenError]:
    let anchor = ''
    for candidate in [root, folder]:
        if destination.starts_with(`{candidate}/`) and candidate.len() > anchor.len():
            anchor := candidate
    let current = anchor
    for part in destination.slice(anchor.len(), destination.len()).split('/'):
        if part == '':
            continue
        current := `{current}/{part}`
        if is_link(current):
            return Err(refused(destination, `'{current}' is a symbolic link`))
    return Ok(None)

fn starts_as(filename: string, mark: string) -> bool:
    let wanted = encoding.utf8(mark)
    return read_bytes(filename, wanted.len()) == wanted

# A file that exists must be a report of the same format, and a folder one that `sigil test` wrote.
# This reads no more than the mark, and never follows a link.
fn check_owned(target: ReportTarget, root: string, folder: string) -> Result[None, CodegenError]:
    let destination = target.destination
    try check_links(destination, root, folder)
    if not exists(destination):
        return Ok(None)
    if target.format == 'html':
        if not starts_as(path.join(destination, HTML_MARK), HTML_TEXT):
            return Err(refused(destination, 'the folder has files that sigil test did not write'))
        return Ok(None)
    if not starts_as(destination, target.format == 'json' ? JSON_MARK : LCOV_MARK):
        return Err(refused(destination, 'it exists and is not a coverage report'))
    return Ok(None)

fn current_folder() -> string:
    return match path.absolute('.'):
        Ok(folder) => path.normalize(folder)
        Err(_) => ''

# Before any test runs: each destination is free, or is a report of an earlier run.
export fn check_destinations(options: CoverageOptions) -> Result[None, CodegenError]:
    let folder = current_folder()
    for target in options.reports:
        let destination = target.destination
        if destination == '':
            continue
        try check_links(destination, options.root, folder)
        let kind = match fs.info(destination, follow=false):
            Ok(details) => details.kind
            Err(_) => ''
        if kind == '':
            continue
        if target.format == 'html':
            if kind != 'directory':
                return Err(refused(destination, 'it exists and is not a folder'))
            let empty = match fs.walk(destination):
                Ok(entries) => entries.len() == 0
                Err(_) => false
            if not empty:
                try check_owned(target, options.root, folder)
        else:
            if kind != 'file':
                return Err(refused(destination, 'it exists and is not a file'))
            try check_owned(target, options.root, folder)
    return Ok(None)

# After the build, make the folders of the reports. The mark claims the folder of an HTML report.
export fn prepare_destinations(options: CoverageOptions) -> Result[None, CodegenError]:
    try check_destinations(options)
    for target in options.reports:
        let destination = target.destination
        if destination == '':
            continue
        let folder = target.format == 'html' ? destination : path.parent(destination)
        match fs.make_dir(folder, parents=true):
            Ok(_) => None
            Err(issue) => None
        if not fs.is_dir(folder):
            return Err(refused(destination, `cannot create the folder '{folder}'`))
        if target.format == 'html':
            let mark = path.join(folder, HTML_MARK)
            if not exists(mark):
                match fs.write_text(mark, HTML_TEXT):
                    Ok(_) => None
                    Err(issue) => None
                if not exists(mark):
                    return Err(refused(destination, 'cannot write into the folder'))
    return Ok(None)

# Write a file through a temporary folder of its own, and rename it into place.
async fn replace(destination: string, text: string) -> Result[None, CodegenError]:
    let staging = try temporary_directory(path.parent(destination))
    let staged = path.join(staging, 'report')
    let written = await io.write_text(staged, text)
    let problem = match written:
        Ok(_) => ''
        Err(issue) => issue.message
    unsafe:
        if problem == '' and rename(staged, destination) != 0:
            problem := 'could not rename the report into place'
        if problem != '':
            let _ = unlink(staged)
        let _ = rmdir(staging)
    if problem != '':
        return Err(refused(destination, problem))
    return Ok(None)

export async fn publish_file(target: ReportTarget, root: string, folder: string, text: string) -> Result[None, CodegenError]:
    try check_owned(target, root, folder)
    return await replace(target.destination, text)

# `pages` holds a file name and its text for each page.
export async fn publish_pages(target: ReportTarget, root: string, folder: string,
                              pages: list[tuple[string, string]]) -> Result[None, CodegenError]:
    try check_owned(target, root, folder)
    for (name, text) in pages:
        try await replace(path.join(target.destination, name), text)
    return Ok(None)
