from codegen_errors import CodegenError
from codegen_llvm import llvm_object
from source_project import load_project, load_project_text
from codegen_scalars import emit_scalar_ir

export fn emit_object(source: string, filename: string, destination: string) -> Result[None, Error]:
    let ir = try emit_scalar_ir(try load_project_text(filename, source))
    return Ok(try llvm_object(ir, destination))

export fn compile_object(filename: string, destination: string, optimized: bool = true) -> Result[None, Error]:
    if not filename.ends_with('.sl'):
        return Err(CodegenError { message: 'Native codegen requires a .sl source file' })
    let ir = try emit_scalar_ir(try load_project(filename))
    return Ok(try llvm_object(ir, destination, optimized=optimized))
