from analyzer_scalars import prefixed_component_bits
from codegen_errors import CodegenError
from source_text import decode_source_text

# LLVM decimal constants need a decimal point even when a source literal has an exponent.
export fn float_constant(spelling: string) -> string:
    let text = spelling.replace('_', '').lower()
    if text.slice(0, min(2, text.len())) in ['0x', '0o', '0b']:
        let bits = prefixed_component_bits(text) ?? 0
        let hex = '0123456789ABCDEF'
        let encoded = '0x'
        for index in 0..16:
            let digit = (bits >> int64(60 - index * 4)) & 15
            encoded := `{encoded}{hex.slice(digit, digit + 1)}`
        return encoded
    if text.contains('.'):
        return text
    let exponent = text.find('e') ?? -1
    return exponent < 0 ? `{text}.0` : `{text.slice(0, exponent)}.0{text.slice(exponent, text.len())}`

export fn decode_text(value: string) -> Result[string, CodegenError]:
    return match decode_source_text(value):
        Ok(text) => Ok(text)
        Err(problem) => Err(CodegenError { message: problem.message })
