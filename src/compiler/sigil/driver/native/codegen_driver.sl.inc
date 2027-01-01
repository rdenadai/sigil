from codegen_errors import CodegenError

export fn emit_object(source: string, filename: string, destination: string) -> Result[None, Error]:
    return Err(CodegenError { message: 'Build with --llvm-library to enable native object emission' })

export fn compile_object(filename: string, destination: string, optimized: bool = true) -> Result[None, Error]:
    return Err(CodegenError { message: 'Build with --llvm-library to enable native object emission' })

export fn llvm_version() -> string:
    return 'not linked'
