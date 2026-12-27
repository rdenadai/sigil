import std.files.fs as fs
import std.files.path as path
from codegen_c_header import c_header, c_version_script
from codegen_errors import CodegenError
from codegen_llvm import IrFiles, llvm_object
export IrFiles
from source_project import load_project, load_project_text
from source_unit import CompileUnit
from codegen_scalars import c_exports, emit_scalar_ir
from codegen_test_entry import find_test_cases

export fn emit_object(source: string, filename: string, destination: string) -> Result[None, Error]:
    let ir = try emit_scalar_ir(try load_project_text(filename, source))
    return Ok(try llvm_object(ir, destination))

export fn compile_object(filename: string, destination: string, optimized: bool = true) -> Result[None, Error]:
    return compile_artifacts(filename, destination, optimized)

export fn compile_artifacts(filename: string, object_file: string, optimized: bool, library: bool = false,
                            header_file: string = '', version_script: string = '', ir_files: IrFiles = IrFiles {}) -> Result[None, Error]:
    if not filename.ends_with('.sl'):
        return Err(CodegenError { message: 'Native codegen requires a .sl source file' })
    let units = try load_project(filename)
    if header_file != '' or version_script != '':
        let exports = c_exports(units)
        if header_file != '':
            try fs.write_text(header_file, c_header(path.stem(filename), exports))
        if version_script != '':
            try fs.write_text(version_script, c_version_script(exports))
    if object_file != '':
        let ir = try emit_scalar_ir(units, library=library)
        try llvm_object(ir, object_file, optimized=optimized, ir_files=ir_files)
    return Ok(None)

export fn compile_tests(units: list[CompileUnit], destination: string, names: list[string], optimized: bool) -> Result[None, Error]:
    let cases = try find_test_cases(units.get(units.len() - 1), names)
    let ir = try emit_scalar_ir(units, test_cases=cases)
    return Ok(try llvm_object(ir, destination, optimized=optimized))
