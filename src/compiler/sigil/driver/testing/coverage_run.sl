# The files that a run with coverage measures, and the bitmap that its processes share (SEP-122).
import std.files.fs as fs
import std.files.path as path
from build_workspace import temporary_directory
from codegen_errors import CodegenError
from compiler_diagnostics import SourceFailure
from coverage_options import CoverageOptions
from coverage_sites import CoveragePlan, FileSites
from property_process import read_bytes
from source_project import load_project
from source_targets import directory_sources
from source_unit import CompileUnit, parse_source

extern 'C' fn unlink(filename: string) -> int32
extern 'C' fn rmdir(directory: string) -> int32

fn canonical(filename: string) -> string:
    return match path.absolute(filename):
        Ok(absolute) => path.normalize(absolute)
        Err(_) => path.normalize(filename)

fn below(filename: string, folder: string) -> bool:
    return filename == folder or filename.starts_with(`{folder}/`)

export class CoverageRun:
    pub options: CoverageOptions
    pub plan: CoveragePlan
    # The folder and the file of the bitmap, once there is one.
    pub folder: string = ''
    pub bitmap: string = ''
    # The current folder, read before the tests run.
    pub folder_name: string = ''

    fn new(options: CoverageOptions, plan: CoveragePlan):
        self.options = options
        self.plan = plan

    fn selected(self, filename: string) -> bool:
        for excluded in self.options.exclude:
            if below(filename, excluded):
                return false
        let named = filename in self.options.sources
        if not filename.ends_with('.sl') or path.name(filename) == 'conftest.sl':
            return false
        if filename.ends_with('_test.sl') and not named:
            return false
        if self.options.sources.len() == 0:
            return true
        for source in self.options.sources:
            if below(filename, source):
                return true
        return false

    # Add the project modules of a test build. Slots that a binary already has do not move.
    pub fn add_units(self, units: list[CompileUnit]) -> Result[None, Error]:
        for unit in units:
            if unit.filename.starts_with('<') or unit.is_dependency and self.options.sources.len() == 0:
                continue
            let filename = canonical(unit.filename)
            if not self.selected(filename) or not fs.is_file(filename):
                continue
            let known = self.plan.files.get(filename)
            if known is FileSites:
                if known.source != unit.source:
                    return Err(CodegenError { message: `'{unit.filename}' changed during the test run` })
            else:
                self.plan.add(filename, unit.source, try parse_source(unit.source, unit.filename))
            self.plan.names.set(unit.filename, filename)
        return Ok(None)

    # The files of the named paths that no test imports are analyzed, so that their lines count too.
    pub fn add_paths(self) -> Result[None, Error]:
        for source in self.options.sources:
            let details = match fs.info(source, follow=false):
                Ok(found) => found.kind
                Err(_) => ''
            if details not in ['file', 'directory'] or details == 'file' and path.extension(source).lower() != '.sl':
                return Err(CodegenError { message: `--cov: '{source}' is not a Sigil file or a folder` })
            let files = details == 'file' ? [source] : try directory_sources(source)
            for filename in files:
                if self.selected(filename) and not self.plan.files.contains(filename):
                    try self.add_units(try load_project(filename))
        return Ok(None)

    # One byte for each slot, in a private folder.
    pub fn open_bitmap(self, parent: string) -> Result[None, Error]:
        self.folder_name := canonical('.')
        self.folder := try temporary_directory(parent)
        self.bitmap := path.join(self.folder, 'coverage.map')
        let bytes: list[byte] = []
        for index in 0..max(int64(1), self.plan.slots):
            bytes.append(byte(0))
        try fs.write_bytes(self.bitmap, bytes)
        return Ok(None)

    # The hits, or None when the bitmap is lost. Removes the bitmap.
    pub fn take_hits(self) -> Option[list[byte]]:
        if self.bitmap == '':
            return None
        let size = max(int64(1), self.plan.slots)
        let found = read_bytes(self.bitmap, size)
        unsafe:
            let _ = unlink(self.bitmap)
            let _ = rmdir(self.folder)
        self.bitmap := ''
        if found.len() == size:
            return found
        return None
