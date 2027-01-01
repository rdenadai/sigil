# Basics examples

The core of the language: names, values, text, control flow and functions. Read them in order if you are new.
The [language guide](../../lang/01-basics/README.md) explains each feature.

Run one from the repository root:

```sh
sigil run docs/examples/01-basics/01-comments-and-layout.sl
```

## Values and operators

Bindings, primitive types, `Option` and the operators.

| Program | Feature | Status |
|---|---|---|
| [`01-comments-and-layout.sl`](01-comments-and-layout.sl) | Comments, indentation, and lines inside brackets | passing |
| [`02-variables.sl`](02-variables.sl) | `let`, `const`, `:=` | passing |
| [`03-primitive-types.sl`](03-primitive-types.sl) | int, float, byte, bool, string, complex, and the type a literal takes | passing |
| [`03b-optional-values.sl`](03b-optional-values.sl) | `Option`: tests for `None`, after which a name is the value, `??`, `?.`, and `match` | passing |
| [`04-operators.sl`](04-operators.sl) | Arithmetic, membership, identity, compound assignment, `:=` as an expression, bitwise, postfix | passing |
| [`08-builtins-and-casts.sl`](08-builtins-and-casts.sl) | Built-ins, primitive casts, and complex values | passing |
| [`08b-collection-builtins.sl`](08b-collection-builtins.sl) | `sum`, `min`, `max`, `some`, `every`, `print` of several values, `input` with a prompt, and newer casts | passing |
| [`09-chained-comparisons.sl`](09-chained-comparisons.sl) | Ordered comparison chains with single evaluation and short-circuiting | passing |

## Text

Strings, templates and string methods.

| Program | Feature | Status |
|---|---|---|
| [`05-strings-and-interpolation.sl`](05-strings-and-interpolation.sl) | Strings, backtick templates, and classes with `to_string` | passing |
| [`05b-string-methods.sl`](05b-string-methods.sl) | String methods that search, split, replace, trim, and join | passing |
| [`05c-string-order.sl`](05c-string-order.sl) | Comparing, sorting, and picking the first of strings and characters | passing |
| [`05d-text-operations.sl`](05d-text-operations.sl) | Case, parts of a text, lines, columns, and what a character is | passing |

## Control flow and functions

Branches, loops, functions, arguments and the order of evaluation.

| Program | Feature | Status |
|---|---|---|
| [`06-control-flow.sl`](06-control-flow.sl) | `if`, `loop`, `break`, `continue`, ternary | passing |
| [`06b-loops-over-pairs.sl`](06b-loops-over-pairs.sl) | `for key, value` over a map, patterns in `for` | passing |
| [`07-functions.sl`](07-functions.sl) | `fn`, `function`, lambdas and the types they take from their context | passing |
| [`07b-named-and-default-arguments.sl`](07b-named-and-default-arguments.sl) | Named and default parameters | passing |
| [`07c-local-functions-captures-and-generics.sl`](07c-local-functions-captures-and-generics.sl) | Local functions: captures, recursion, generic local functions, and bounds | passing |
| [`07d-evaluation-order.sl`](07d-evaluation-order.sl) | The order in which the parts of an expression run | passing |

## Small programs

The first stage of the temperature monitor, and a script without `main`.

| Program | Feature | Status |
|---|---|---|
| [`10-temperature-alert.sl`](10-temperature-alert.sl) | Monitor stage 1: function, conditional, and interpolation | passing |
| [`11-script-without-main.sl`](11-script-without-main.sl) | A script whose top-level statements run without `main` | passing |
