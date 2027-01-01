import std.files.fs as fs
import std.files.io as io
import std.files.path as path
from codegen_c_header import c_header, c_version_script
from codegen_errors import CodegenError
from codegen_llvm import IrFiles, llvm_library_version, llvm_object
export IrFiles
from compiler_dump import dump_frontend, dump_llvm
from source_project import load_project, load_project_text
from source_unit import CompileUnit
from codegen_scalars import c_exports, emit_scalar_ir
from codegen_test_entry import find_test_cases
from coverage_sites import CoveragePlan
from object_cache import object_cache_file, remember_object, restore_object

export fn emit_object(source: string, filename: string, destination: string, target: string = '') -> Result[None, Error]:
    let ir = try emit_scalar_ir(try load_project_text(filename, source))
    return Ok(try llvm_object(ir, destination, target=target))

export fn compile_object(filename: string, destination: string, optimized: bool = true,
                          target: string = '') -> Result[None, Error]:
    return compile_artifacts(filename, destination, optimized, target=target)

export fn compile_artifacts(filename: string, object_file: string, optimized: bool, library: bool = false,
                            header_file: string = '', version_script: string = '', ir_files: IrFiles = IrFiles {},
                            cache_object: bool = false, target: string = '') -> Result[None, Error]:
    if not filename.ends_with('.sl'):
        return Err(CodegenError { message: 'Native codegen requires a .sl source file' })
    return compile_loaded_artifacts(try load_project(filename), filename, object_file, optimized, library,
                                    header_file, version_script, ir_files, cache_object, target=target)

export fn compile_loaded_artifacts(units: list[CompileUnit], filename: string, object_file: string,
                                   optimized: bool, library: bool, header_file: string, version_script: string,
                                   ir_files: IrFiles, cache_object: bool, verbose: bool = false,
                                   target: string = '') -> Result[None, Error]:
    if verbose:
        dump_frontend(units.get(units.len() - 1))
    if header_file != '' or version_script != '':
        let exports = c_exports(units)
        if header_file != '':
            let header = try c_header(path.stem(filename), exports, units)
            try fs.write_text(header_file, header)
        if version_script != '':
            try fs.write_text(version_script, c_version_script(exports))
    if object_file != '':
        let eligible = (cache_object and not verbose and not library and header_file == '' and version_script == '' and
                        ir_files.initial == '' and ir_files.optimized == '')
        let cached = eligible ? object_cache_file(units, optimized, target) : None
        if cached is string and restore_object(cached, object_file):
            return Ok(None)
        let ir = try emit_scalar_ir(units, library=library)
        if verbose:
            dump_llvm(ir)
        try llvm_object(ir, object_file, optimized=optimized, ir_files=ir_files, target=target)
        if cached is string:
            remember_object(cached, object_file)
    return Ok(None)

# Proofs and emission share the same CompileUnits. This path does not reuse
# an object from the regular cache, whose entries contain the ordinary checks.
export async fn compile_verified_artifacts(units: list[CompileUnit], filename: string, object_file: string,
                                           optimized: bool, library: bool, header_file: string, version_script: string,
                                           ir_files: IrFiles, verbose: bool = false,
                                           target: string = '') -> Result[None, Error]:
    if verbose:
        dump_frontend(units.get(units.len() - 1))
    if header_file != '' or version_script != '':
        let exports = c_exports(units)
        if header_file != '':
            let header = try c_header(path.stem(filename), exports, units)
            try await io.write_text(header_file, header)
        if version_script != '':
            try await io.write_text(version_script, c_version_script(exports))
    if object_file != '':
        let ir = try emit_scalar_ir(units, library=library)
        if verbose:
            dump_llvm(ir)
        try llvm_object(ir, object_file, optimized=optimized, ir_files=ir_files, target=target)
    return Ok(None)

export fn compile_tests(units: list[CompileUnit], destination: string, names: list[string], optimized: bool,
                        sanitize: bool, ir_files: IrFiles = IrFiles {}, target: string = '',
                        coverage: Option[CoveragePlan] = None) -> Result[None, Error]:
    let cases = try find_test_cases(units.get(units.len() - 1), names)
    let ir = try emit_scalar_ir(units, test_cases=cases, sanitize=sanitize, coverage=coverage)
    return Ok(try llvm_object(ir, destination, optimized=optimized, sanitize=sanitize, ir_files=ir_files, target=target))

export fn llvm_version() -> string:
    return llvm_library_version()
