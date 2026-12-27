from codegen_errors import CodegenError
from source_text import decode_source_text

# LLVM decimal constants need a decimal point even when a source literal has an exponent.
export fn float_constant(spelling: string) -> string:
    let text = spelling.replace('_', '').lower()
    if text.contains('.'):
        return text
    let exponent = text.find('e') ?? -1
    return exponent < 0 ? `{text}.0` : `{text.slice(0, exponent)}.0{text.slice(exponent, text.len())}`

export fn decode_text(value: string) -> Result[string, CodegenError]:
    return match decode_source_text(value):
        Ok(text) => Ok(text)
        Err(problem) => Err(CodegenError { message: problem.message })
