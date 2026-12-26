from analyzer_core import ScalarAnalysis
from codegen_errors import CodegenError
from codegen_integer import emit_integer_ir
from codegen_llvm import llvm_object
from lexer_core import scan, source_lines
from parser_core import Parser

export fn emit_object(source: string, destination: string) -> Result[None, CodegenError]:
    let lexed = scan(source_lines(source))
    if lexed.errors.len() != 0:
        let issue = lexed.errors.get(0)
        return Err(CodegenError { message: `{issue.line}:{issue.column}: {issue.message}` })
    let parsed = Parser(lexed.tokens).parse()
    if parsed.errors.len() != 0:
        let issue = parsed.errors.get(0)
        return Err(CodegenError { message: `{issue.token.line}:{issue.token.column}: {issue.message}` })
    let analyzed = ScalarAnalysis()
    analyzed.capture_types := true
    analyzed.analyze(parsed.nodes)
    if analyzed.errors.len() != 0:
        let issue = analyzed.errors.get(0)
        return Err(CodegenError { message: `{issue.token.line}:{issue.token.column} {issue.code}: {issue.message}` })
    let missing = analyzed.unsupported
    if missing is not None:
        let at = missing ?? parsed.nodes.get(0).token
        return Err(CodegenError { message: `{at.line}:{at.column}: Native analyzer has no implementation for this feature` })
    let ir = try emit_integer_ir(parsed.nodes, analyzed.annotations, analyzed.signatures, '<stdin>')
    return llvm_object(ir, destination)
