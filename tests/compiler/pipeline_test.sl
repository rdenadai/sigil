# Tests of the internals of the compiler. Run them with tools/compiler_tests.sl.
from lexer_core import scan
from source_unit import parse_source
from source_project import load_project_text
from codegen_scalars import emit_scalar_ir

test 'the lexer scans a line':
    assert scan(['let x = 1']).errors.len() == 0

test 'the parser accepts a function':
    assert parse_source(['fn main():', '    print(1)'], 'a.sl') matches Ok(_)

test 'a program compiles to LLVM IR':
    match load_project_text('a.sl', 'fn main():\n    print(1)\n'):
        Ok(units) => assert emit_scalar_ir(units) matches Ok(_)
        Err(problem) => assert false, 'load failed'
