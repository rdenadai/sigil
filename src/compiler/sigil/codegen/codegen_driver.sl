from codegen_errors import CodegenError
from codegen_llvm import llvm_object
from codegen_project import load_project
from codegen_scalars import emit_scalar_ir
from codegen_unit import analyze_source, parse_source

export fn emit_object(source: string, filename: string, destination: string) -> Result[None, Error]:
    let unit = try analyze_source(try parse_source(source, filename), filename, '', {})
    let ir = try emit_scalar_ir([unit])
    return Ok(try llvm_object(ir, destination))

export fn compile_object(filename: string, destination: string) -> Result[None, Error]:
    if not filename.ends_with('.sl'):
        return Err(CodegenError { message: 'Native codegen requires a .sl source file' })
    let ir = try emit_scalar_ir(try load_project(filename))
    return Ok(try llvm_object(ir, destination))
