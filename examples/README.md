# Sigil Examples

Examples are organized by feature area. Sigil is still in development, so some files are syntax examples only until the analyzer and code generator support those constructs.

| File | Demonstrates | Current status |
|---|---|---|
| `simple.sl` | Minimal function and variable declaration | Parses and analyzes; codegen still emits stub IR |
| `complex_number.sl` | Complex literals and arithmetic | Parses/analyzes for supported expressions; codegen pending |
| `lambda.sl` | Lambda assigned to a constant | Parses; analyzer lambda visitor pending |
| `string_interpolation.sl` | Backtick string templates | Basic templates parse; nested interpolation lexer fixes pending |
| `simple_class.sl` | Class attributes, methods, `self` assignment | Parses; analyzer class visitors pending |
| `basic/bool.sl` | Boolean literals and conditionals | Parses; analyzer conditional visitor pending |
| `basic/math.sl` | Arithmetic, function calls, pipe placeholder | Pipe parser/analyzer support pending |
| `basic/ternary.sl` | Ternary expression with bool condition | Parses; analyzer ternary visitor pending |
| `classes/basic.sl` | Class methods and object construction | Parses; analyzer class/call visitors pending |
| `classes/static.sl` | Static class members and string interpolation | Parses; analyzer class/call visitors pending |

Use `uv run python src/main.py examples/simple.sl --verbose` to inspect tokens, AST, analyzer output, and stub LLVM IR.
