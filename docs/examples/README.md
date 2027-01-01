# Examples

One program for each feature, in the order of the [language guide](../lang/README.md).
The [feature index](../lang/features.md) leads from a feature to its program, and
the [temperature monitor tutorial](../lang/temperature-monitor.md) builds one
project from three of them.

Run a program with `sigil run`:

```sh
sigil run docs/examples/01-basics/02-variables.sl
```

A `passing` program compiles, runs, and gives the result that the tests expect. An
`xfail reserved` program shows the syntax of a [planned
feature](../lang/04-expert/planned.md), which the compiler refuses.
A program with syntax that only the compiler written in Sigil reads has a status that says so.

The numbers in the file names order the programs. They are not SEP numbers.

## Index

| Path | Feature | Status |
|---|---|---|
| [`01-basics/01-comments-and-layout.sl`](01-basics/01-comments-and-layout.sl) | Comments, indentation, and lines inside brackets | passing |
| [`01-basics/02-variables.sl`](01-basics/02-variables.sl) | `let`, `const`, `:=` | passing |
| [`01-basics/03-primitive-types.sl`](01-basics/03-primitive-types.sl) | int, float, byte, bool, string, complex, and the type a literal takes | passing |
| [`01-basics/03b-optional-values.sl`](01-basics/03b-optional-values.sl) | `Option`: tests for `None`, after which a name is the value, `??`, `?.`, and `match` | passing |
| [`01-basics/04-operators.sl`](01-basics/04-operators.sl) | Arithmetic, membership, identity, compound assignment, `:=` as an expression, bitwise, postfix | passing |
| [`01-basics/05-strings-and-interpolation.sl`](01-basics/05-strings-and-interpolation.sl) | Strings, backtick templates, and classes with `to_string` | passing |
| [`01-basics/05b-string-methods.sl`](01-basics/05b-string-methods.sl) | String methods that search, split, replace, trim, and join | passing |
| [`01-basics/05c-string-order.sl`](01-basics/05c-string-order.sl) | Comparing, sorting, and picking the first of strings and characters | passing |
| [`01-basics/05d-text-operations.sl`](01-basics/05d-text-operations.sl) | Case, parts of a text, lines, columns, and what a character is | passing |
| [`01-basics/06-control-flow.sl`](01-basics/06-control-flow.sl) | `if`, `loop`, `break`, `continue`, ternary | passing |
| [`01-basics/06b-loops-over-pairs.sl`](01-basics/06b-loops-over-pairs.sl) | `for key, value` over a map, patterns in `for` | passing |
| [`01-basics/07-functions.sl`](01-basics/07-functions.sl) | `fn`, `function`, lambdas and the types they take from their context | passing |
| [`01-basics/07b-named-and-default-arguments.sl`](01-basics/07b-named-and-default-arguments.sl) | Named and default parameters | passing |
| [`01-basics/07c-local-functions-captures-and-generics.sl`](01-basics/07c-local-functions-captures-and-generics.sl) | Local functions: captures, recursion, generic local functions, and bounds | passing |
| [`01-basics/07d-evaluation-order.sl`](01-basics/07d-evaluation-order.sl) | The order in which the parts of an expression run | passing |
| [`01-basics/08-builtins-and-casts.sl`](01-basics/08-builtins-and-casts.sl) | Built-ins, primitive casts, and complex values | passing |
| [`01-basics/09-chained-comparisons.sl`](01-basics/09-chained-comparisons.sl) | Ordered comparison chains with single evaluation and short-circuiting | passing |
| [`01-basics/10-temperature-alert.sl`](01-basics/10-temperature-alert.sl) | Monitor stage 1: function, conditional, and interpolation | passing |
| [`01-basics/11-script-without-main.sl`](01-basics/11-script-without-main.sl) | A script whose top-level statements run without `main` | passing |
| [`02-intermediate/08-collections.sl`](02-intermediate/08-collections.sl) | Lists, arrays, tuples, sets, maps | passing |
| [`02-intermediate/08a-collection-operations.sl`](02-intermediate/08a-collection-operations.sl) | Current array, list, set, and map operations | passing |
| [`02-intermediate/08b-collection-iteration-and-control-flow.sl`](02-intermediate/08b-collection-iteration-and-control-flow.sl) | Collection and tuple iteration with `for`, `break`, `continue` | passing |
| [`02-intermediate/08c-collection-lifetimes.sl`](02-intermediate/08c-collection-lifetimes.sl) | Collection aliases and returned values | passing |
| [`02-intermediate/08d-collection-conversions.sl`](02-intermediate/08d-collection-conversions.sl) | Collections converted by copying to a wider element type | passing |
| [`02-intermediate/08e-list-methods.sl`](02-intermediate/08e-list-methods.sl) | List methods that replace, remove, search, and sort elements | passing |
| [`02-intermediate/08f-set-methods.sl`](02-intermediate/08f-set-methods.sl) | Set methods that report whether they changed the set | passing |
| [`02-intermediate/08g-map-methods.sl`](02-intermediate/08g-map-methods.sl) | Map methods that query and remove entries | passing |
| [`02-intermediate/08h-empty-literals.sl`](02-intermediate/08h-empty-literals.sl) | Empty lists and maps, and `None` arms, typed by the values beside them | passing |
| [`02-intermediate/08i-shared-objects.sl`](02-intermediate/08i-shared-objects.sl) | One object in several collections, and a class with a list of itself | passing |
| [`02-intermediate/08j-get-and-remove.sl`](02-intermediate/08j-get-and-remove.sl) | `get` and `remove` by key, position, value, and end, and what each does when nothing is there | passing |
| [`02-intermediate/09-ranges.sl`](02-intermediate/09-ranges.sl) | `..`, `..=`, indexed `for` | passing |
| [`02-intermediate/10-pipe-operator.sl`](02-intermediate/10-pipe-operator.sl) | `\|>`, `f`, `f(a)`, `_` | passing |
| [`02-intermediate/11-classes.sl`](02-intermediate/11-classes.sl) | Classes, methods, `self`, inheritance | passing |
| [`02-intermediate/11b-abstract-classes.sl`](02-intermediate/11b-abstract-classes.sl) | Abstract classes and abstract methods | passing |
| [`02-intermediate/11c-generic-abstract-classes.sl`](02-intermediate/11c-generic-abstract-classes.sl) | Generic abstract classes with virtual generic methods | passing |
| [`02-intermediate/11d-c3-next-method-resolution.sl`](02-intermediate/11d-c3-next-method-resolution.sl) | C3 next-method resolution when an intermediate base skips the override | passing |
| [`02-intermediate/11e-weak-references.sl`](02-intermediate/11e-weak-references.sl) | `Weak[T]`: parents and children, a lambda that uses its object, and `Weak` in a set | passing |
| [`02-intermediate/12-modules-and-imports.sl`](02-intermediate/12-modules-and-imports.sl) | Local module imports, aliases, and qualified functions and types | passing |
| [`02-intermediate/12b-standard-math.sl`](02-intermediate/12b-standard-math.sl) | Standard math constants, helpers, and native functions | passing |
| [`02-intermediate/13-decorators.sl`](02-intermediate/13-decorators.sl) | Function wrappers and class registration decorators | passing |
| [`02-intermediate/14-match.sl`](02-intermediate/14-match.sl) | `match` with patterns, guards, `Result`, and lists | passing |
| [`02-intermediate/15-constructors-and-c3.sl`](02-intermediate/15-constructors-and-c3.sl) | Constructors and C3 super delegation | passing |
| [`02-intermediate/16-implicit-self-and-positional-super.sl`](02-intermediate/16-implicit-self-and-positional-super.sl) | Implicit `self`; positional `super` for single inheritance; `Self` keyword | passing |
| [`02-intermediate/17-managed-fields-and-main-status.sl`](02-intermediate/17-managed-fields-and-main-status.sl) | Managed field destruction; `Option[T]` field default; `main() -> int32` | passing |
| [`02-intermediate/18-destructuring.sl`](02-intermediate/18-destructuring.sl) | Tuple, record, and class bindings; assignment and rest | passing |
| [`02-intermediate/18b-swap-objects.sl`](02-intermediate/18b-swap-objects.sl) | Swap of two lists; names that take the objects of a tuple literal | passing |
| [`02-intermediate/19-temperature-series.sl`](02-intermediate/19-temperature-series.sl) | Monitor stage 2: filter and collect readings with a pipe | passing |
| [`02-intermediate/20-tests.sl`](02-intermediate/20-tests.sl) | `test` blocks, `assert_eq`, `assert_ne`, `assert_matches`, and handlers as mocks; run with `--test` | passing |
| [`02-intermediate/20b-property-tests.sl`](02-intermediate/20b-property-tests.sl) | Tests with parameters, and generators with `std.language.testing`; run with `--test` | passing |
| [`02-intermediate/21-packages/main.sl`](02-intermediate/21-packages/main.sl) | A project with a path dependency in `sigil.toml` and its `sigil.lock` | passing |
| [`02-intermediate/21b-workspace/app/main.sl`](02-intermediate/21b-workspace/app/main.sl) | Two packages in one workspace that share a `sigil.lock` | passing |
| [`02-intermediate/22-files.sl`](02-intermediate/22-files.sl) | Whole files, directories, and `main() -> Result[None, IoError]` | passing |
| [`02-intermediate/22b-open-files.sl`](02-intermediate/22b-open-files.sl) | Open files, memory buffers, standard streams, `Reader`, and `Writer` | passing |
| [`02-intermediate/22c-paths-and-names.sl`](02-intermediate/22c-paths-and-names.sl) | `std.files.path`, `walk`, `glob`, `copy`, atomic writes, links, and temporary files | passing |
| [`02-intermediate/22d-program-arguments.sl`](02-intermediate/22d-program-arguments.sl) | `std.system.env`: program arguments and environment variables | passing |
| [`02-intermediate/23-persistent-collections.sl`](02-intermediate/23-persistent-collections.sl) | `std.data.collections`: an undo history with `PersistentVector`, versions of a map and a set, and a state in a record | passing |
| [`02-intermediate/24-matrices.sl`](02-intermediate/24-matrices.sl) | `Matrix[T]`, `m![...]`, and conversions with `std.numbers.matrix` | passing |
| [`02-intermediate/24b-matrix-arithmetic.sl`](02-intermediate/24b-matrix-arithmetic.sl) | `+`, `-`, `*` and `/` on matrices, and broadcasting | passing |
| [`02-intermediate/24c-matrix-products.sl`](02-intermediate/24c-matrix-products.sl) | `matmul`, `transpose`, and reductions such as `sum` and `mean` | passing |
| [`02-intermediate/24d-matrix-masks.sl`](02-intermediate/24d-matrix-masks.sl) | comparisons, `where`, `convert`, `sort`, and `reshape` | passing |
| [`02-intermediate/24e-matrix-shapes.sl`](02-intermediate/24e-matrix-shapes.sl) | `arange`, `concatenate`, `stack`, `diagonal`, `unique`, and `isclose` | passing |
| [`02-intermediate/24f-byte-matrices.sl`](02-intermediate/24f-byte-matrices.sl) | `Matrix[byte]`: checked arithmetic, `int64` totals, `int32` products, and conversions | Sigil compiler only |
| [`02-intermediate/25-time.sl`](02-intermediate/25-time.sl) | `std.chrono.time`: durations, measuring, the date, and waiting | passing |
| [`02-intermediate/26-random.sl`](02-intermediate/26-random.sl) | `std.numbers.random`: numbers that a seed repeats, and secure bytes | passing |
| [`02-intermediate/27-encodings.sl`](02-intermediate/27-encodings.sl) | `std.formats.encoding`: UTF-8, hex and base64, and errors with a position | passing |
| [`02-intermediate/28-json-values.sl`](02-intermediate/28-json-values.sl) | `Json` of `std.formats.json`: maps and lists whose shape a program learns when it runs | passing |
| [`02-intermediate/28b-json-documents.sl`](02-intermediate/28b-json-documents.sl) | `std.formats.json`: `parse`, `parse_value`, `dump`, the place of an error, and a document that the compiler checks | passing |
| [`02-intermediate/28c-json-records.sl`](02-intermediate/28c-json-records.sl) | `@derive(FromJson, ToJson)`: records from JSON and back, errors with a path, and a class with its own form | passing |
| [`02-intermediate/28d-toml-documents.sl`](02-intermediate/28d-toml-documents.sl) | `std.formats.toml`: a TOML document as a map and as records, writing one, and the place of an error | passing |
| [`02-intermediate/29-csv.sl`](02-intermediate/29-csv.sl) | `std.formats.csv`: `parse`, `dump`, the place of an error, and rows read and written one by one | passing |
| [`02-intermediate/29-dates.sl`](02-intermediate/29-dates.sl) | `std.chrono.date`: moving, comparing, writing, and reading dates, also in JSON | passing |
| [`02-intermediate/29-multi-map.sl`](02-intermediate/29-multi-map.sl) | `std.data.collections`: `MultiMap`, several values for one key | passing |
| [`02-intermediate/38-more-collections.sl`](02-intermediate/38-more-collections.sl) | `Deque`, `PriorityQueue`, `SortedMap`, `SortedSet` and `LruCache`, with a breadth-first search and Dijkstra | passing |
| [`02-intermediate/30-sqlite.sl`](02-intermediate/30-sqlite.sl) | `std.data.sqlite`: steps, values, records with `@derive(FromRow)`, a transaction that is undone, and rows one by one | passing |
| [`02-intermediate/30-urls.sl`](02-intermediate/30-urls.sl) | `std.formats.url`: the parts of a URL, links, escapes, queries, and the place of an error | passing |
| [`02-intermediate/31-gzip.sl`](02-intermediate/31-gzip.sl) | `std.files.gzip`: bytes in memory, a limit, a compressed file, and data in pieces | passing |
| [`02-intermediate/36-digests.sl`](02-intermediate/36-digests.sl) | `std.files.digest`: digests of data, files, and pieces, a message with a key, and passwords | passing |
| [`02-intermediate/32-uuids.sl`](02-intermediate/32-uuids.sl) | `std.formats.uuid`: random ones, ones in order of time, ones made from a name, and `parse` | passing |
| [`02-intermediate/33-settings.sl`](02-intermediate/33-settings.sl) | `std.system.settings`: a record from the environment, a file, and defaults, a `Secret`, and every mistake at once | passing |
| [`02-intermediate/37-logging.sl`](02-intermediate/37-logging.sl) | `std.system.log`: levels, fields, a logger with fields of its own, and JSON lines in a file | passing |
| [`02-intermediate/33-archives.sl`](02-intermediate/33-archives.sl) | `std.files.archive`: write and read a ZIP and a `.tar.gz`, one entry, a limit, and unpacking | passing |
| [`02-intermediate/34-binary-data.sl`](02-intermediate/34-binary-data.sl) | `std.formats.binary`: write and read a small file format, both orders of bytes, `read_exact`, and errors with a position | passing |
| [`02-intermediate/30-regular-expressions.sl`](02-intermediate/30-regular-expressions.sl) | `std.formats.regex`: `r'...'`, matches and their groups, `replace`, `split`, a wrong pattern, and a method named `match` | passing |
| [`02-intermediate/35-methods-as-values.sl`](02-intermediate/35-methods-as-values.sl) | Methods as values: of an object, a class, a protocol, and a type of the language, also `async` and with effects | passing |
| [`02-intermediate/36-fuzzy.sl`](02-intermediate/36-fuzzy.sl) | `std.numbers.fuzzy`: sets with soft edges, and rules that give one number | passing |
| [`02-intermediate/36-statistics.sl`](02-intermediate/36-statistics.sl) | `std.numbers.stats`: mean, median, quantiles, a sample, correlation, and distances between rows; `median` and `quantile` of a matrix | passing |
| [`02-intermediate/40-series.sl`](02-intermediate/40-series.sl) | `std.numbers.series`: values between measurements, areas, differences, a moving average, convolution, and a pattern in a signal | passing |
| [`02-intermediate/38-linear-algebra.sl`](02-intermediate/38-linear-algebra.sl) | `std.numbers.linalg`: equations, a line through points, the determinant, the inverse, and a singular matrix | passing |
| [`02-intermediate/39-clusters.sl`](02-intermediate/39-clusters.sl) | `std.numbers.cluster`: the nearest rows, groups with `kmeans`, and the best of some seeds | passing |
| [`03-advanced/15-records.sl`](03-advanced/15-records.sl) | Records | passing |
| [`03-advanced/15b-generic-records-as-protocol-values.sl`](03-advanced/15b-generic-records-as-protocol-values.sl) | Generic records used as field-only protocol values | passing |
| [`03-advanced/15c-hashable-record-keys.sl`](03-advanced/15c-hashable-record-keys.sl) | Records as hashable map keys and deduplicated set values | passing |
| [`03-advanced/15d-record-collection-immutability.sl`](03-advanced/15d-record-collection-immutability.sl) | Records deep-copy and freeze collection fields | passing |
| [`03-advanced/15e-union-members.sl`](03-advanced/15e-union-members.sl) | Unions with record, tuple, option, and class members, member comparisons, and widening | passing |
| [`03-advanced/15f-union-patterns.sl`](03-advanced/15f-union-patterns.sl) | Match a union by member type, `is` type tests, and narrowing | passing |
| [`03-advanced/15g-enums.sl`](03-advanced/15g-enums.sl) | Enums with fields, exhaustive matches, map keys, and recursive trees | passing |
| [`03-advanced/15h-gadts.sl`](03-advanced/15h-gadts.sl) | Variants with a result type, and functions that return the type of the value they match | passing |
| [`03-advanced/15j-union-syntax.sl`](03-advanced/15j-union-syntax.sl) | `A \| B` in a type, beside `Union[...]`; only the compiler written in Sigil reads it | xfail in the Python compiler, passing in the Sigil compiler |
| [`03-advanced/15i-type-aliases.sl`](03-advanced/15i-type-aliases.sl) | Second names for a union, a record, a list, and a function type, and in a refinement | passing |
| [`03-advanced/16-protocols.sl`](03-advanced/16-protocols.sl) | Protocols | passing |
| [`03-advanced/16b-generic-protocol-specializations.sl`](03-advanced/16b-generic-protocol-specializations.sl) | Generic protocol with distinct witness specializations | passing |
| [`03-advanced/16c-row-types.sl`](03-advanced/16c-row-types.sl) | Row types, closed rows and row tails | passing |
| [`03-advanced/16d-protocol-parents.sl`](03-advanced/16d-protocol-parents.sl) | Protocols that extend others, several bounds, and static requirements | passing |
| [`03-advanced/16e-text-of-values.sl`](03-advanced/16e-text-of-values.sl) | The text of records, classes, `Option`, `Result`, and collections; `Stringable` and `Sized` bounds | passing |
| [`03-advanced/16f-equality-and-hashing.sl`](03-advanced/16f-equality-and-hashing.sl) | `equals` and `hash` of a class in `==`, `in`, sets, and map keys; `Equatable` and `Hashable` bounds | passing |
| [`03-advanced/16g-comparable.sl`](03-advanced/16g-comparable.sl) | `compare` of a class in `<`, `min`, `max`, and `sort`; tuples in order; `Comparable` bounds | passing |
| [`03-advanced/16h-iterable.sl`](03-advanced/16h-iterable.sl) | `iter`, `reversed`, and `contains` of a class in `for`, pipelines, `[...x]`, and `in`; `Iterable` and `Collection` bounds | passing |
| [`03-advanced/16i-clone-and-derive.sl`](03-advanced/16i-clone-and-derive.sl) | `clone` of objects and collections, `@derive` for classes, records, and enums; `Cloneable` bounds | passing |
| [`03-advanced/16j-arithmetic-protocols.sl`](03-advanced/16j-arithmetic-protocols.sl) | `add`, `subtract`, and `negate` of a class in `+`, `-`, and `+=`; derived arithmetic of records; `Addable` bounds | passing |
| [`03-advanced/16k-default-parse-bounds.sl`](03-advanced/16k-default-parse-bounds.sl) | `default`, `parse`, `lowest`, and `highest` on types and type parameters; derived `Default` | passing |
| [`03-advanced/16l-errors-of-several-types.sl`](03-advanced/16l-errors-of-several-types.sl) | `Error` and `Closeable`; `try` to a protocol, type tests on a protocol value, `Self` before a static member | passing |
| [`03-advanced/16m-closed-error-sets.sl`](03-advanced/16m-closed-error-sets.sl) | `Result[T, Union[...]]`: closed error sets, forwarding into a wider set, a match over every member | passing |
| [`03-advanced/17-result-and-try.sl`](03-advanced/17-result-and-try.sl) | `Result`, `try`, `try expr` | passing |
| [`03-advanced/18-junctions.sl`](03-advanced/18-junctions.sl) | Junction values, distribution, collapse, narrowing, and printing | passing |
| [`03-advanced/19-custom-numeric-literals.sl`](03-advanced/19-custom-numeric-literals.sl) | Numeric suffix declarations, conversion, signed payloads, and arithmetic | passing |
| [`03-advanced/20-generics.sl`](03-advanced/20-generics.sl) | Generic functions, classes, and bounds | passing |
| [`03-advanced/21-temperature-monitor.sl`](03-advanced/21-temperature-monitor.sl) | Monitor stage 3: records, validation, and per-reading error handling | passing |
| [`04-expert/20-effects.sl`](04-expert/20-effects.sl) | Effects and handlers | passing |
| [`04-expert/20b-effects-result-catch.sl`](04-expert/20b-effects-result-catch.sl) | Effects and Result recovery | passing |
| [`04-expert/20c-effect-input.sl`](04-expert/20c-effect-input.sl) | Answer an input request with a synchronous effect handler | passing |
| [`04-expert/20d-effect-clauses.sl`](04-expert/20d-effect-clauses.sl) | Loops, `try/catch` and forwarding in a handler clause, and a local function that waits | passing |
| [`04-expert/20e-effect-values.sl`](04-expert/20e-effect-values.sl) | The receiver of a call that waits for an argument, and values that convert in a function with effects | passing |
| [`04-expert/20f-effect-places.sl`](04-expert/20f-effect-places.sl) | `perform` in a junction, a guard, a template, and the expression of a `handle` | passing |
| [`04-expert/21-async-await.sl`](04-expert/21-async-await.sl) | Cold Tasks, async main, spawn, and await over `std.files.io` timers | passing |
| [`04-expert/21a-async-tasks.sl`](04-expert/21a-async-tasks.sl) | Async functions, cold Tasks, spawn, await, and cancel without I/O | passing |
| [`04-expert/21b-generators.sl`](04-expert/21b-generators.sl) | Generators with `yield` and `yield from`, early release, and pipelines | passing |
| [`04-expert/21c-async-files.sl`](04-expert/21c-async-files.sl) | `io.read_text`, `io.write_bytes`, and the others in async code | passing |
| [`04-expert/21d-child-processes.sl`](04-expert/21d-child-processes.sl) | `std.system.process`: run a program, talk to a child through pipes, and stop it with a signal | passing |
| [`04-expert/21e-shared-memory.sl`](04-expert/21e-shared-memory.sl) | `std.system.shared`: two child processes read one buffer and add to one total | passing |
| [`04-expert/21f-workers.sl`](04-expert/21f-workers.sl) | `std.concurrent.worker`: threads that compute in parallel, a channel, shared memory, and a worker that fails | passing |
| [`04-expert/21g-tcp-server.sl`](04-expert/21g-tcp-server.sl) | `std.network.net`: a server and its clients in one program, one Task for each client | passing |
| [`04-expert/21h-time-limits.sl`](04-expert/21h-time-limits.sl) | `time.timeout`: a client that says nothing, and one limit for several steps | passing |
| [`04-expert/21i-worker-pools.sl`](04-expert/21i-worker-pools.sl) | `std.concurrent.worker`: workers that share one queue of jobs, and a new worker for one that failed | passing |
| [`04-expert/21j-stopping-a-service.sl`](04-expert/21j-stopping-a-service.sl) | `std.system.process`: a server that answers its clients before it stops, and a limit for the rest | passing |
| [`04-expert/21m-http.sl`](04-expert/21m-http.sl) | `std.network.http`: a server and its client in one program, JSON, a body in pieces, and a handler that is called without a network | passing |
| [`04-expert/21k-async-sqlite.sl`](04-expert/21k-async-sqlite.sl) | `sqlite.connect`: the calls of `std.data.sqlite` with `await`, and a query that is cancelled | passing |
| [`04-expert/21l-tls.sl`](04-expert/21l-tls.sl) | `std.network.net` with TLS: a certificate for one day, a server and a client, and two checks that fail | passing |
| [`04-expert/21n-task-groups.sl`](04-expert/21n-task-groups.sl) | `tasks.group`: a page whose Tasks end with it, after a result, an error, and a time limit | passing |
| [`04-expert/21o-http-async-adapter.sl`](04-expert/21o-http-async-adapter.sl) | An async HTTP adapter with routing, repeated values, JSON and request errors | passing |
| [`04-expert/21p-http-sync-adapter.sl`](04-expert/21p-http-sync-adapter.sl) | The same adapter using the synchronous HTTP interface | passing |
| [`04-expert/22-regions-and-defer.sl`](04-expert/22-regions-and-defer.sl) | `region`, `defer`, `errdefer` | xfail reserved |
| [`04-expert/23-linear-types.sl`](04-expert/23-linear-types.sl) | `linear`, `affine`, and `@finishes`: a transaction and a file that must end correctly | passing |
| [`04-expert/24-hot-reload.sl`](04-expert/24-hot-reload.sl) | `live`, `reloadable` | xfail reserved |
| [`04-expert/25-macros.sl`](04-expert/25-macros.sl) | Hygienic macros | xfail reserved |
| [`04-expert/26-iterators.sl`](04-expert/26-iterators.sl) | List and range iterators | passing |
| [`04-expert/27-lazy-pipeline.sl`](04-expert/27-lazy-pipeline.sl) | Observe when a lazy pipeline runs and where `take` stops it | passing |
| [`04-expert/27b-pipeline-stages.sl`](04-expert/27b-pipeline-stages.sl) | `transform`, `filter`, `skip`, `take`, `to_list`, `reduce`, `each`, and `next` | passing |
| [`04-expert/28-c-ffi.sl`](04-expert/28-c-ffi.sl) | Call libc functions, name them with `as`, and export a Sigil function to C | passing |
| [`04-expert/28b-c-callbacks.sl`](04-expert/28b-c-callbacks.sl) | Pass Sigil functions to `qsort` as C callbacks | passing |
| [`04-expert/28c-c-structs.sl`](04-expert/28c-c-structs.sl) | `@repr(C)` structs, read and written through pointers in `unsafe:` | passing |
| [`04-expert/29-pure-functions.sl`](04-expert/29-pure-functions.sl) | `pure fn`, read-only parameters, `& {}` on a callable type, and a pure protocol method | passing |
| [`04-expert/30-contracts.sl`](04-expert/30-contracts.sl) | `requires`, `ensures`, and `invariant`, a contract that an override keeps, and `ensures` on a `Result` | passing |
| [`04-expert/30b-loop-contracts.sl`](04-expert/30b-loop-contracts.sl) | `invariant` and `decreases` of `loop` and `for` | passing |
| [`04-expert/30c-recursion-contracts.sl`](04-expert/30c-recursion-contracts.sl) | `decreases` of functions that call themselves or each other | passing |
| [`04-expert/31-refinement-types.sl`](04-expert/31-refinement-types.sl) | Types with a condition over a number, a string, a record, and another such type; `Name.from` with `try`; a property test with valid values | passing |
| [`04-expert/32-static-verification.sl`](04-expert/32-static-verification.sl) | Contracts and a refinement that `--verify` proves with z3 | passing |
| [`04-expert/32a-verified-lists.sl`](04-expert/32a-verified-lists.sl) | Records, lists and arrays that `--verify` proves with z3 | passing |
| [`04-expert/32b-verified-strings.sl`](04-expert/32b-verified-strings.sl) | Strings that `--verify` proves with z3 | passing |
| [`04-expert/32c-lemmas.sl`](04-expert/32c-lemmas.sl) | `lemma fn`: proofs by induction that the solver cannot find alone | passing |
| [`04-expert/33-comptime.sl`](04-expert/33-comptime.sl) | `comptime`: values, tables and records that the compiler computes, an array length from a function, and a fact that the build proves | passing |
| [`04-expert/34-web-service/main.sl`](04-expert/34-web-service/main.sl) | A web service in four files: settings with a secret, a router with methods as handlers, JSON, a form, an upload, cookies, a file and a stream, SQLite, a password and a session, a log, time limits, and workers that share a port | passing |

`02-intermediate/app/math.sl` is a support module imported by the runnable
modules example; it is not executed as a standalone program.

The HTTP request in [Async and Await](../lang/04-expert/02-async.md) is not a program
here, because it needs a network. It is tested against a local server.

## Tests

```sh
uv run pytest tests/test_examples.py -q
uv run pytest tests/e2e/test_example_programs.py -q
```

The first compiles every program to LLVM IR, and the second runs the passing ones
and compares their output. The `Status` column mirrors the `RESERVED_FEATURES`,
`SEMANTIC_FAILURES`, and `CODEGEN_FAILURES` tables in `tests/test_examples.py`. An
`xfail` program must fail with the expected error at the listed stage.
