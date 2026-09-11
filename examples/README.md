# Sigil Examples

Examples are organized by feature area. Sigil is still in development, so some files are syntax examples only until the analyzer and code generator support those constructs.

| File | Demonstrates | Current status |
|---|---|---|
| `simple.sl` | Minimal function and variable declaration | Lexes + parses + analyzes; codegen stub |
| `complex_number.sl` | Complex literals and arithmetic | Lexes + parses + analyzes; codegen stub |
| `lambda.sl` | Typed lambda assigned to a `const` | Lexes + parses; lambda analyzer pending; codegen stub |
| `string_interpolation.sl` | Backtick string templates | Lexes + parses + analyzes; codegen stub |
| `simple_class.sl` | Class attributes, methods, `self` assignment | Lexes + parses + analyzes; codegen stub |
| `basic/bool.sl` | Boolean literals and conditionals | Lexes + parses + analyzes; codegen stub |
| `basic/ternary.sl` | Ternary expression with `bool` condition | Lexes + parses + analyzes; codegen stub |
| `basic/math.sl` | Arithmetic, function calls, pipe placeholder | Lexes + parses + analyzes; codegen stub |
| `basic/byte_literal.sl` | `b'...'` literals (`new`) | Lexes + parses; analyzer literal support pending; codegen stub |
| `basic/range.sl` | `..` and `..=` ranges, `for ... in ...` (`new`) | Lexes + parses; analyzer range visitor xfails today |
| `basic/pipe_placeholder.sl` | `\|>` with `_` placeholder (`new`) | Lexes + parses; pipe analyzer pending; codegen stub |
| `basic/lambda_zero_arg.sl` | Zero-arg lambda (`new`) | Lexes + parses; lambda analyzer pending; codegen stub |
| `basic/operators.sl` | Compound assignment, walrus, bitwise, postfix increment/decrement (`new`) | Lexes + parses; analyzer/codegen pending |
| `basic/control_flow.sl` | Conditional loop, `break`, `continue` (`new`) | Lexes + parses; analyzer loop validation pending |
| `basic/imports.sl` | `import`, `from ... import`, and aliases (`new`) | Lexes + parses; module loading pending |
| `basic/match.sl` | Match expression arms and wildcard (`new`) | Lexes + parses; exhaustiveness/type checking pending |
| `basic/decorators.sl` | Decorator with arguments (`new`) | Lexes + parses; decorator application pending |
| `basic/lambda_typed.sl` | Typed lambda parameters and return (`new`) | Lexes + parses; lambda analyzer pending |
| `classes/basic.sl` | Class methods and object construction | Lexes + parses + analyzes; codegen stub |
| `classes/static.sl` | Static class members, methods, and string interpolation | Lexes + parses; class/call analyzer pending; codegen stub |

Files marked `new` are syntax examples and must lex + parse cleanly. Analyzer support is incomplete for lambdas, pipes, ranges, collections, imports, decorators, and match semantics. Codegen remains a stub, so these examples are not runnable programs yet.

Use `uv run python src/main.py examples/simple.sl --verbose` to inspect tokens, AST, analyzer output, and stub LLVM IR.
