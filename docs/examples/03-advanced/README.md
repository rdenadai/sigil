# Advanced examples

The type system: how to describe data and what a function accepts.
The [language guide](../../lang/03-advanced/README.md) explains each feature.

Run one from the repository root:

```sh
sigil run docs/examples/03-advanced/15-records.sl
```

## Records, enums and unions

Data types, and `match` over them.

| Program | Feature | Status |
|---|---|---|
| [`15-records.sl`](15-records.sl) | Records | passing |
| [`15b-generic-records-as-protocol-values.sl`](15b-generic-records-as-protocol-values.sl) | Generic records used as field-only protocol values | passing |
| [`15c-hashable-record-keys.sl`](15c-hashable-record-keys.sl) | Records as hashable map keys and deduplicated set values | passing |
| [`15d-record-collection-immutability.sl`](15d-record-collection-immutability.sl) | Records deep-copy and freeze collection fields | passing |
| [`15e-union-members.sl`](15e-union-members.sl) | Unions with record, tuple, option, and class members, member comparisons, and widening | passing |
| [`15f-union-patterns.sl`](15f-union-patterns.sl) | Match a union by member type, `is` type tests, and narrowing | passing |
| [`15g-enums.sl`](15g-enums.sl) | Enums with fields, exhaustive matches, map keys, and recursive trees | passing |
| [`15h-gadts.sl`](15h-gadts.sl) | Variants with a result type, and functions that return the type of the value they match | passing |
| [`15j-union-syntax.sl`](15j-union-syntax.sl) | `A \| B` in a type, beside `Union[...]`; only the compiler written in Sigil reads it | xfail in the Python compiler, passing in the Sigil compiler |
| [`15i-type-aliases.sl`](15i-type-aliases.sl) | Second names for a union, a record, a list, and a function type, and in a refinement | passing |

## Protocols

Shared behavior, bounds, and the protocols behind operators and `for`.

| Program | Feature | Status |
|---|---|---|
| [`16-protocols.sl`](16-protocols.sl) | Protocols | passing |
| [`16b-generic-protocol-specializations.sl`](16b-generic-protocol-specializations.sl) | Generic protocol with distinct witness specializations | passing |
| [`16c-row-types.sl`](16c-row-types.sl) | Row types, closed rows and row tails | passing |
| [`16d-protocol-parents.sl`](16d-protocol-parents.sl) | Protocols that extend others, several bounds, and static requirements | passing |
| [`16e-text-of-values.sl`](16e-text-of-values.sl) | The text of records, classes, `Option`, `Result`, and collections; `Stringable` and `Sized` bounds | passing |
| [`16f-equality-and-hashing.sl`](16f-equality-and-hashing.sl) | `equals` and `hash` of a class in `==`, `in`, sets, and map keys; `Equatable` and `Hashable` bounds | passing |
| [`16g-comparable.sl`](16g-comparable.sl) | `compare` of a class in `<`, `min`, `max`, and `sort`; tuples in order; `Comparable` bounds | passing |
| [`16h-iterable.sl`](16h-iterable.sl) | `iter`, `reversed`, and `contains` of a class in `for`, pipelines, `[...x]`, and `in`; `Iterable` and `Collection` bounds | passing |
| [`16i-clone-and-derive.sl`](16i-clone-and-derive.sl) | `clone` of objects and collections, `@derive` for classes, records, and enums; `Cloneable` bounds | passing |
| [`16j-arithmetic-protocols.sl`](16j-arithmetic-protocols.sl) | `add`, `subtract`, and `negate` of a class in `+`, `-`, and `+=`; derived arithmetic of records; `Addable` bounds | passing |
| [`16k-default-parse-bounds.sl`](16k-default-parse-bounds.sl) | `default`, `parse`, `lowest`, and `highest` on types and type parameters; derived `Default` | passing |

## Errors

`Result`, `try`, and errors of several types.

| Program | Feature | Status |
|---|---|---|
| [`16l-errors-of-several-types.sl`](16l-errors-of-several-types.sl) | `Error` and `Closeable`; `try` to a protocol, type tests on a protocol value, `Self` before a static member | passing |
| [`16m-closed-error-sets.sl`](16m-closed-error-sets.sl) | `Result[T, Union[...]]`: closed error sets, forwarding into a wider set, a match over every member | passing |
| [`17-result-and-try.sl`](17-result-and-try.sl) | `Result`, `try`, `try expr` | passing |

## Generics and special values

Generic code, junctions, numeric suffixes and the monitor.

| Program | Feature | Status |
|---|---|---|
| [`18-junctions.sl`](18-junctions.sl) | Junction values, distribution, collapse, narrowing, and printing | passing |
| [`19-custom-numeric-literals.sl`](19-custom-numeric-literals.sl) | Numeric suffix declarations, conversion, signed payloads, and arithmetic | passing |
| [`20-generics.sl`](20-generics.sl) | Generic functions, classes, and bounds | passing |
| [`21-temperature-monitor.sl`](21-temperature-monitor.sl) | Monitor stage 3: records, validation, and per-reading error handling | passing |
