from codegen_errors import CodegenError

export fn emit_object(source: string, destination: string) -> Result[None, CodegenError]:
    return Err(CodegenError { message: 'Build with --llvm-library to enable native object emission' })
