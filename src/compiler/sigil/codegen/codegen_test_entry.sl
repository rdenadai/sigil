from analyzer_symbols import GenericParameters, Signature
from codegen_errors import CodegenError
from source_unit import CompileUnit

export fn make_test_entry(unit: CompileUnit, name: string) -> Result[Signature, CodegenError]:
    let wanted = `test '{name}'`
    for signature in unit.analysis.signatures:
        if signature.name == wanted and unit.analysis.tests.get(wanted) is not None:
            if signature.parameters.len() != 0:
                return Err(CodegenError { message: `Native test execution does not support parameters in '{name}'` })
            let entry = Signature('main', signature.token, [], [], signature.return_type, signature.body, GenericParameters())
            entry.module_name := unit.analysis.module_name
            entry.asynchronous := signature.asynchronous
            return Ok(entry)
    return Err(CodegenError { message: `No native test named '{name}'` })
