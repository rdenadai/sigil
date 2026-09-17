# Examples

Runnable Sigil examples organized from basics to expert. The numbering
mirrors `docs/lang/` so each example has a matching reference page.

Implemented examples must parse today. Examples listed in
`tests/test_examples.py::RESERVED_FEATURES` use keywords or syntax that the
current parser rejects; they are documented in `docs/lang/` and re-enabled as
parser support lands. The expected state is enforced by that test.

## Layout

```
docs/examples/
  README.md
  01-basics/        (01-07, plus 07b)
  02-intermediate/  (08-17)
  03-advanced/      (15-19)
  04-expert/        (20-25)
```

## Index

| Path | Feature |
|---|---|
| `01-basics/01-comments-and-layout.sl` | Comments and indentation |
| `01-basics/02-variables.sl` | `let`, `const`, `:=` |
| `01-basics/03-primitive-types.sl` | int, float, byte, bool, string, complex |
| `01-basics/04-operators.sl` | Compound assignment, walrus, bitwise, postfix |
| `01-basics/05-strings-and-interpolation.sl` | Strings and backtick templates |
| `01-basics/06-control-flow.sl` | `if`, `loop`, `break`, `continue`, ternary |
| `01-basics/07-functions.sl` | `fn`, `function`, lambdas |
| `01-basics/07b-named-and-default-arguments.sl` | Named and default parameters |
| `02-intermediate/08-collections.sl` | Lists, arrays, tuples, sets, maps |
| `02-intermediate/09-ranges.sl` | `..`, `..=`, indexed `for` |
| `02-intermediate/10-pipe-operator.sl` | `\|>`, `f`, `f(a)`, `_` |
| `02-intermediate/11-classes.sl` | Classes, methods, `self`, inheritance |
| `02-intermediate/12-modules-and-imports.sl` | `import`, `from`, aliases |
| `02-intermediate/13-decorators.sl` | Decorator syntax |
| `02-intermediate/14-match.sl` | `match` with patterns and guards |
| `02-intermediate/15-constructors-and-c3.sl` | Constructors and C3 super delegation |
| `02-intermediate/16-implicit-self-and-positional-super.sl` | Implicit `self`; positional `super` for single inheritance; `Self` keyword |
| `02-intermediate/17-managed-fields-and-main-status.sl` | Managed field destruction; `Option[T]` field default; `main() -> int32` |
| `03-advanced/15-records.sl` | Records |
| `03-advanced/16-protocols.sl` | Protocols |
| `03-advanced/17-result-and-try.sl` | `Result`, `try`, `try expr` |
| `03-advanced/18-junctions.sl` | `any`, `all` |
| `03-advanced/19-custom-numeric-literals.sl` | `literal` suffix |
| `04-expert/20-effects.sl` | Effects and handlers |
| `04-expert/21-async-await-yield.sl` | `async`, `await`, `yield` |
| `04-expert/22-regions-and-defer.sl` | `region`, `defer`, `errdefer` |
| `04-expert/23-linear-types.sl` | `linear`, `affine` |
| `04-expert/24-hot-reload.sl` | `live`, `reloadable` |
| `04-expert/25-macros.sl` | Hygienic macros |

## Running

```sh
uv run pytest tests/test_examples.py -q
```

Use `uv run python src/main.py <example>` to inspect tokens, AST, and
analyzer output. Expert examples remain reserved syntax and are not expected
to pass the current parser; implemented examples can continue through codegen.
