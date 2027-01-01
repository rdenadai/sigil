# Intermediate examples

What a real program needs: collections, classes, modules, tests and the standard library.
The [language guide](../../lang/02-intermediate/README.md) explains each feature.

Run one from the repository root:

```sh
sigil run docs/examples/02-intermediate/08-collections.sl
```

## Collections and ranges

The built-in collections, their methods, and ranges.

| Program | Feature | Status |
|---|---|---|
| [`08-collections.sl`](08-collections.sl) | Lists, arrays, tuples, sets, maps | passing |
| [`08a-collection-operations.sl`](08a-collection-operations.sl) | Current array, list, set, and map operations | passing |
| [`08b-collection-iteration-and-control-flow.sl`](08b-collection-iteration-and-control-flow.sl) | Collection and tuple iteration with `for`, `break`, `continue` | passing |
| [`08c-collection-lifetimes.sl`](08c-collection-lifetimes.sl) | Collection aliases and returned values | passing |
| [`08d-collection-conversions.sl`](08d-collection-conversions.sl) | Collections converted by copying to a wider element type | passing |
| [`08e-list-methods.sl`](08e-list-methods.sl) | List methods that replace, remove, search, and sort elements | passing |
| [`08f-set-methods.sl`](08f-set-methods.sl) | Set methods that report whether they changed the set | passing |
| [`08g-map-methods.sl`](08g-map-methods.sl) | Map methods that query and remove entries | passing |
| [`08h-empty-literals.sl`](08h-empty-literals.sl) | Empty lists and maps, and `None` arms, typed by the values beside them | passing |
| [`08i-shared-objects.sl`](08i-shared-objects.sl) | One object in several collections, and a class with a list of itself | passing |
| [`08j-get-and-remove.sl`](08j-get-and-remove.sl) | `get` and `remove` by key, position, value, and end, and what each does when nothing is there | passing |
| [`09-ranges.sl`](09-ranges.sl) | `..`, `..=`, indexed `for` | passing |
| [`23-persistent-collections.sl`](23-persistent-collections.sl) | `std.data.collections`: an undo history with `PersistentVector`, versions of a map and a set, and a state in a record | passing |
| [`29-multi-map.sl`](29-multi-map.sl) | `std.data.collections`: `MultiMap`, several values for one key | passing |
| [`38-more-collections.sl`](38-more-collections.sl) | `Deque`, `PriorityQueue`, `SortedMap`, `SortedSet` and `LruCache`, with a breadth-first search and Dijkstra | passing |

## Classes and objects

Classes, inheritance, constructors and references.

| Program | Feature | Status |
|---|---|---|
| [`11-classes.sl`](11-classes.sl) | Classes, methods, `self`, inheritance | passing |
| [`11b-abstract-classes.sl`](11b-abstract-classes.sl) | Abstract classes and abstract methods | passing |
| [`11c-generic-abstract-classes.sl`](11c-generic-abstract-classes.sl) | Generic abstract classes with virtual generic methods | passing |
| [`11d-c3-next-method-resolution.sl`](11d-c3-next-method-resolution.sl) | C3 next-method resolution when an intermediate base skips the override | passing |
| [`11e-weak-references.sl`](11e-weak-references.sl) | `Weak[T]`: parents and children, a lambda that uses its object, and `Weak` in a set | passing |
| [`15-constructors-and-c3.sl`](15-constructors-and-c3.sl) | Constructors and C3 super delegation | passing |
| [`16-implicit-self-and-positional-super.sl`](16-implicit-self-and-positional-super.sl) | Implicit `self`; positional `super` for single inheritance; `Self` keyword | passing |
| [`17-managed-fields-and-main-status.sl`](17-managed-fields-and-main-status.sl) | Managed field destruction; `Option[T]` field default; `main() -> int32` | passing |
| [`35-methods-as-values.sl`](35-methods-as-values.sl) | Methods as values: of an object, a class, a protocol, and a type of the language, also `async` and with effects | passing |

## Functions, patterns and pipelines

The pipe operator, decorators, `match`, destructuring and injection.

| Program | Feature | Status |
|---|---|---|
| [`10-pipe-operator.sl`](10-pipe-operator.sl) | `\|>`, `f`, `f(a)`, `_` | passing |
| [`13-decorators.sl`](13-decorators.sl) | Function wrappers and class registration decorators | passing |
| [`14-match.sl`](14-match.sl) | `match` with patterns, guards, `Result`, and lists | passing |
| [`18-destructuring.sl`](18-destructuring.sl) | Tuple, record, and class bindings; assignment and rest | passing |
| [`18b-swap-objects.sl`](18b-swap-objects.sl) | Swap of two lists; names that take the objects of a tuple literal | passing |
| [`19-temperature-series.sl`](19-temperature-series.sl) | Monitor stage 2: filter and collect readings with a pipe | passing |
| [`42-injection.sl`](42-injection.sl) | `@inject`: what a function needs is built for a call and released when it ends | Sigil compiler only |

## Modules, packages and tests

Imports, projects with `sigil.toml`, and `test` blocks.

| Program | Feature | Status |
|---|---|---|
| [`12-modules-and-imports.sl`](12-modules-and-imports.sl) | Local module imports, aliases, and qualified functions and types | passing |
| [`12b-standard-math.sl`](12b-standard-math.sl) | Standard math constants, helpers, and native functions | passing |
| [`20-tests.sl`](20-tests.sl) | `test` blocks, the forms of `assert`, and handlers as mocks; run with `--test` | passing |
| [`20b-property-tests.sl`](20b-property-tests.sl) | Tests with parameters, and generators with `std.language.testing`; run with `--test` | passing |
| [`20c-table-tests.sl`](20c-table-tests.sl) | `@parametrize`, `@given` and `@case`; run with `sigil test`; only the compiler written in Sigil | passing |
| [`20d-coverage.sl`](20d-coverage.sl) | Line and branch coverage; run with `sigil test --cov --cov-branch`, which only the compiler written in Sigil has | passing |
| [`21-packages/main.sl`](21-packages/main.sl) | A project with a path dependency in `sigil.toml` and its `sigil.lock` | passing |
| [`21b-workspace/app/main.sl`](21b-workspace/app/main.sl) | Two packages in one workspace that share a `sigil.lock` | passing |

## Files and system

Files, program arguments, settings, logging and time.

| Program | Feature | Status |
|---|---|---|
| [`22-files.sl`](22-files.sl) | Whole files, directories, and `main() -> Result[None, IoError]` | passing |
| [`22b-open-files.sl`](22b-open-files.sl) | Open files, memory buffers, standard streams, `Reader`, and `Writer` | passing |
| [`22c-paths-and-names.sl`](22c-paths-and-names.sl) | `std.files.path`, `walk`, `glob`, `copy`, atomic writes, links, and temporary files | passing |
| [`22d-program-arguments.sl`](22d-program-arguments.sl) | `std.system.env`: program arguments and environment variables | passing |
| [`25-time.sl`](25-time.sl) | `std.chrono.time`: durations, measuring, the date, and waiting | passing |
| [`33-settings.sl`](33-settings.sl) | `std.system.settings`: a record from the environment, a file, and defaults, a `Secret`, and every mistake at once | passing |
| [`37-logging.sl`](37-logging.sl) | `std.system.log`: levels, fields, a logger with fields of its own, and JSON lines in a file | passing |

## Data formats

Text and binary formats, dates, addresses, patterns and databases.

| Program | Feature | Status |
|---|---|---|
| [`27-encodings.sl`](27-encodings.sl) | `std.formats.encoding`: UTF-8, hex and base64, and errors with a position | passing |
| [`28-json-values.sl`](28-json-values.sl) | `Json` of `std.formats.json`: maps and lists whose shape a program learns when it runs | passing |
| [`28b-json-documents.sl`](28b-json-documents.sl) | `std.formats.json`: `parse`, `parse_value`, `dump`, the place of an error, and a document that the compiler checks | passing |
| [`28c-json-records.sl`](28c-json-records.sl) | `@derive(FromJson, ToJson)`: records from JSON and back, errors with a path, and a class with its own form | passing |
| [`28d-toml-documents.sl`](28d-toml-documents.sl) | `std.formats.toml`: a TOML document as a map and as records, writing one, and the place of an error | passing |
| [`29-csv.sl`](29-csv.sl) | `std.formats.csv`: `parse`, `dump`, the place of an error, and rows read and written one by one | passing |
| [`29-dates.sl`](29-dates.sl) | `std.chrono.date`: moving, comparing, writing, and reading dates, also in JSON | passing |
| [`30-sqlite.sl`](30-sqlite.sl) | `std.data.sqlite`: steps, values, records with `@derive(FromRow)`, a transaction that is undone, and rows one by one | passing |
| [`30-urls.sl`](30-urls.sl) | `std.formats.url`: the parts of a URL, links, escapes, queries, and the place of an error | passing |
| [`32-uuids.sl`](32-uuids.sl) | `std.formats.uuid`: random ones, ones in order of time, ones made from a name, and `parse` | passing |
| [`34-binary-data.sl`](34-binary-data.sl) | `std.formats.binary`: write and read a small file format, both orders of bytes, `read_exact`, and errors with a position | passing |
| [`30-regular-expressions.sl`](30-regular-expressions.sl) | `std.formats.regex`: `r'...'`, matches and their groups, `replace`, `split`, a wrong pattern, and a method named `match` | passing |
| [`41-ip-addresses.sl`](41-ip-addresses.sl) | `std.network.ip`: IP addresses and CIDR networks | passing |

## Compression and digests

Archives, gzip, digests and passwords.

| Program | Feature | Status |
|---|---|---|
| [`31-gzip.sl`](31-gzip.sl) | `std.files.gzip`: bytes in memory, a limit, a compressed file, and data in pieces | passing |
| [`36-digests.sl`](36-digests.sl) | `std.files.digest`: digests of data, files, and pieces, a message with a key, and passwords | passing |
| [`33-archives.sl`](33-archives.sl) | `std.files.archive`: write and read a ZIP and a `.tar.gz`, one entry, a limit, and unpacking | passing |

## Numbers and matrices

Matrices, linear algebra, statistics and random numbers.

| Program | Feature | Status |
|---|---|---|
| [`24-matrices.sl`](24-matrices.sl) | `Matrix[T]`, `m![...]`, and conversions with `std.numbers.matrix` | passing |
| [`24b-matrix-arithmetic.sl`](24b-matrix-arithmetic.sl) | `+`, `-`, `*` and `/` on matrices, and broadcasting | passing |
| [`24c-matrix-products.sl`](24c-matrix-products.sl) | `matmul`, `transpose`, and reductions such as `sum` and `mean` | passing |
| [`24d-matrix-masks.sl`](24d-matrix-masks.sl) | comparisons, `where`, `convert`, `sort`, and `reshape` | passing |
| [`24e-matrix-shapes.sl`](24e-matrix-shapes.sl) | `arange`, `concatenate`, `stack`, `diagonal`, `unique`, and `isclose` | passing |
| [`24f-byte-matrices.sl`](24f-byte-matrices.sl) | `Matrix[byte]`: checked arithmetic, `int64` totals, `int32` products, and conversions | Sigil compiler only |
| [`26-random.sl`](26-random.sl) | `std.numbers.random`: numbers that a seed repeats, and secure bytes | passing |
| [`36-fuzzy.sl`](36-fuzzy.sl) | `std.numbers.fuzzy`: sets with soft edges, and rules that give one number | passing |
| [`36-statistics.sl`](36-statistics.sl) | `std.numbers.stats`: mean, median, quantiles, a sample, correlation, and distances between rows; `median` and `quantile` of a matrix | passing |
| [`40-series.sl`](40-series.sl) | `std.numbers.series`: values between measurements, areas, differences, a moving average, convolution, and a pattern in a signal | passing |
| [`38-linear-algebra.sl`](38-linear-algebra.sl) | `std.numbers.linalg`: equations, a line through points, the determinant, the inverse, and a singular matrix | passing |
| [`39-clusters.sl`](39-clusters.sl) | `std.numbers.cluster`: the nearest rows, groups with `kmeans`, and the best of some seeds | passing |

`app/math.sl` is a support module of the modules example; it does not run by itself.
